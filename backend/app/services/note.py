import json
import logging
import os
import re
import threading
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple, Union
from urllib.parse import quote

from pydantic import HttpUrl
from dotenv import load_dotenv

from app.downloaders.base import Downloader
from app.db.video_task_dao import delete_task_by_video, insert_video_task
from app.db.task_dao import sync_task_status
from app.enmus.exception import NoteErrorEnum, ProviderErrorEnum
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import TaskStatus
from app.enmus.note_enums import DownloadQuality
from app.exceptions.note import AudioEngineLimitError, NoteError
from app.exceptions.provider import ProviderError
from app.gpt.base import GPT
from app.gpt.gpt_factory import GPTFactory
from app.gpt.model_capabilities import supports_image_input
from app.gpt.note_style import note_style_v2_enabled, resolve_note_style
from app.gpt.screenshot_policy import (
    enforce_screenshot_limit,
    screenshot_quota_per_chapter,
    screenshot_skip_note,
    screenshot_total_limit,
)
from app.models.audio_model import AudioDownloadResult
from app.models.gpt_model import GPTSource
from app.models.model_config import ModelConfig
from app.models.notes_model import AudioDownloadResult, NoteResult
from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.services.constant import SUPPORT_PLATFORM_MAP
from app.services.note_density import check_note_density, density_warnings
from app.services.provider import ProviderService
from app.services.task_event_bus import TaskEventBus
from app.services.task_run_registry import task_run_registry
from app.services.task_storage import atomic_write_json, write_note_result
from app.services.verbatim import VerbatimGenerator
from app.services.verbatim.prompts import PROMPT_VERSION as VERBATIM_PROMPT_VERSION
from app.services.verbatim.store import (
    write_block_artifacts,
    write_verbatim_file,
)
from app.transcriber.base import Transcriber
from app.transcriber.transcriber_provider import get_transcriber, _transcribers
from app.utils.note_helper import replace_content_markers, prepend_source_link
from app.utils.screenshot_marker import extract_screenshot_timestamps
from app.utils.video_helper import generate_screenshot
from app.utils.video_reader import VideoReader

# ------------------ 环境变量与全局配置 ------------------

# 从 .env 文件中加载环境变量
load_dotenv()

# 后端 API 地址与端口（若有需要可以在代码其他部分使用 BACKEND_BASE_URL）
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost")
BACKEND_PORT = os.getenv("BACKEND_PORT", "8483")
BACKEND_BASE_URL = f"{API_BASE_URL}:{BACKEND_PORT}"

# 输出目录（用于缓存音频、转写、Markdown 文件，以及存储截图）
NOTE_OUTPUT_DIR = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))
NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
IMAGE_OUTPUT_DIR = os.getenv("OUT_DIR", "./static/screenshots")
# 图片基础 URL（用于生成 Markdown 中的图片链接，需前端静态目录对应）
IMAGE_BASE_URL = os.getenv("IMAGE_BASE_URL", "/static/screenshots")

# 流式输出落盘节流间隔（秒）。
# 流式内容以 append 模式写入 {task_id}.stream.md，只写增量，
# 所以间隔长短**不改变总写入量**（总量恒等于笔记大小），只影响写入次数。
# 关键：这个值不影响前端看到的流畅度——实时推送走内存事件队列，与落盘完全解耦。
# 想更护盘就调大（如 5），想更频繁就调小（如 1）。
STREAM_FLUSH_SECONDS = float(os.getenv("STREAM_FLUSH_SECONDS", "2"))

# 长视频章节摘要失败比例超过该阈值时，任务不能判 SUCCESS：
# 缺口太大意味着笔记不可信，宁可显式失败（笔记草稿与章节卡仍保留，可只重跑失败章节）。
LONG_VIDEO_FAILED_CHAPTER_RATIO = float(os.getenv("LONG_VIDEO_FAILED_CHAPTER_RATIO", "0.3"))

# 书面原文：转写太短没有整理价值；超过上限会超出模型上下文，直接跳过并提示
VERBATIM_MIN_SOURCE_CHARS = int(os.getenv("VERBATIM_MIN_SOURCE_CHARS", "200"))
VERBATIM_MAX_SOURCE_CHARS = int(os.getenv("VERBATIM_MAX_SOURCE_CHARS", "150000"))

# 图文笔记：模型偶尔仍会输出时间戳 / 截图标记，这里统一清掉
# （图文没有时间轴，截图标记也没有对应视频帧）。
_CONTENT_MARKER_RE = re.compile(
    r"\*?Content-(?:\[(\d{2}):(\d{2})\]|(\d{2}):(\d{2}))\*?"
)
_SCREENSHOT_MARKER_RE = re.compile(
    r"\*?Screenshot-(?:\[(\d{2}):(\d{2})\]|(\d{2}):(\d{2}))\*?"
)


# 日志配置
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)


def _now_iso() -> str:
    """返回本地时区的 ISO8601 时间戳（前端 JS Date 可解析）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def should_fail_for_degradation(degradation: Optional[dict]) -> bool:
    """长视频章节缺口超过阈值才判失败；少量缺失只挂 warnings 保持成功。"""
    if not degradation:
        return False
    return float(degradation.get("failed_ratio") or 0.0) > LONG_VIDEO_FAILED_CHAPTER_RATIO


def first_failure_reason(warnings: Optional[list[str]], limit: int = 160) -> str:
    """从降级 warnings 里挑出首条具体失败原因，供任务状态 message 直接透出。"""
    for warning in warnings or []:
        text = str(warning or "").strip()
        if "摘要生成失败" in text or "章未生成完整" in text:
            return text[:limit] + ("…" if len(text) > limit else "")
    return ""


def _supports_skip_download(downloader) -> bool:
    """判断下载器是否支持 skip_download（只取元信息不下载）。

    基类 Downloader.download 声明了这个参数，但不是每个子类都实现了
    （如抖音 / 快手 / 本地下载器）。直接传会 TypeError，所以调用前先探测。
    """
    import inspect
    try:
        return "skip_download" in inspect.signature(downloader.download).parameters
    except (TypeError, ValueError):
        return False


def _supports_stream(gpt) -> bool:
    """判断 GPT 实现是否支持流式回调 on_chunk。

    项目里 GPT 有多个实现（UniversalGPT / QwenGPT 等），只有 UniversalGPT
    加了 on_chunk 参数。探测不到就退回同步调用，功能完全不受影响。
    """
    import inspect
    try:
        return "on_chunk" in inspect.signature(gpt.summarize).parameters
    except (TypeError, ValueError):
        return False


def _fmt_dur(seconds: float) -> str:
    """把秒数格式化成「4分12秒」这种中文口语，用于进度文案。"""
    try:
        total = int(seconds or 0)
    except (TypeError, ValueError):
        return "未知"
    minutes, sec = divmod(total, 60)
    if minutes <= 0:
        return f"{sec}秒"
    return f"{minutes}分{sec:02d}秒"


def _cache_file_valid(path: Path) -> bool:
    """缓存文件必须存在且大小 > 0 才允许复用。"""
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _load_transcript_cache(path: Path) -> Optional[TranscriptResult]:
    """读取转写 / 字幕缓存；缺失、为空或内容损坏时返回 None（调用方重跑该阶段）。"""
    if not _cache_file_valid(path):
        if path.exists():
            logger.warning(f"转写缓存为空，将重新生成 ({path})")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        full_text = data.get("full_text")
        if not isinstance(full_text, str) or not full_text.strip():
            logger.warning(f"转写缓存内容不完整，将重新生成 ({path})")
            return None
        segments = [TranscriptSegment(**seg) for seg in (data.get("segments") or [])]
        return TranscriptResult(
            language=data.get("language"),
            full_text=full_text,
            segments=segments,
        )
    except Exception as e:
        logger.warning(f"加载转写缓存失败，将重新生成：{e}")
        return None


def _load_audio_cache(path: Path, require_media_file: bool) -> Optional[AudioDownloadResult]:
    """读取音频元信息缓存。

    require_media_file=True 时还要求缓存里引用的音频文件真实存在且非空，
    避免「缓存 JSON 在、音频文件被清掉」导致后续转写报磁盘错误。
    """
    if not _cache_file_valid(path):
        if path.exists():
            logger.warning(f"音频缓存为空，将重新下载 ({path})")
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        audio = AudioDownloadResult(**data)
    except Exception as e:
        logger.warning(f"读取音频缓存失败，将重新下载：{e}")
        return None
    if require_media_file:
        media = audio.file_path
        try:
            exists = bool(media) and Path(media).is_file() and Path(media).stat().st_size > 0
        except OSError:
            exists = False
        if not exists:
            logger.warning(f"音频缓存引用的文件缺失或为空（{media}），将重新下载")
            return None
    return audio


def _create_stream_sink(
    task_id: Optional[str],
    stream_file: Optional[Path],
    flush_interval: float = STREAM_FLUSH_SECONDS,
):
    """构造流式输出的"下沉器"：模型每吐出一段文字，就分两路处理。

    双轨设计（护盘与体验解耦，这是本方案的要点）：
      轨道一（实时）：立刻 publish 到内存事件总线 → SSE 推给前端，全程不碰磁盘
      轨道二（落盘）：先在内存里攒着，每隔 flush_interval 秒以 **append 模式**写一次

    append 模式是关键：每次只把新增的几十字节接到文件末尾，而不是把
    "到目前为止的全部内容"重写一遍。所以总写入量恒定约等于笔记本身大小，
    不会随任务变长而平方级膨胀。

    :return: (on_chunk, flush)
        on_chunk(text) —— 传给 gpt.summarize 的流式回调
        flush()        —— 强制把缓冲区写盘（任务结束或异常时调用，尽量不丢内容）
    """
    state = {"buf": [], "last_flush": time.time(), "written": 0}
    lock = threading.RLock()

    def _flush_locked():
        if not state["buf"]:
            return
        data = "".join(state["buf"])
        state["buf"].clear()
        state["last_flush"] = time.time()
        if not stream_file:
            return
        try:
            with stream_file.open("a", encoding="utf-8") as f:
                f.write(data)
            state["written"] += len(data)
        except Exception as e:
            logger.error(f"流式内容落盘失败 (task_id={task_id})：{e}")

    def on_chunk(text: str):
        if not text:
            return
        # 轨道一：实时推给前端（纯内存，零磁盘写入）
        if task_id:
            TaskEventBus.publish_chunk(task_id, text)
        # 轨道二：缓冲 + 节流落盘
        with lock:
            state["buf"].append(text)
            if time.time() - state["last_flush"] >= flush_interval:
                _flush_locked()

    def flush():
        with lock:
            _flush_locked()

    return on_chunk, flush


# 阶段内子状态常量（前端按这些字符串渲染具体描述 / 实时日志图标）
SUB = {
    # PARSING
    "URL_VALIDATING": "URL 校验中",
    "TRANSCRIBER_READY_CHECK": "转写引擎就绪检查",
    "PLATFORM_PARSED": "平台信息已解析",
    "IMAGES_PARSING": "解析图文笔记",
    "IMAGES_READY": "图文配图已就绪",
    # DOWNLOADING
    "SUBTITLE_TRYING": "尝试抓取平台字幕",
    "SUBTITLE_GOT": "已抓到字幕，跳过音频下载",
    "SUBTITLE_MISSING": "视频无字幕，将下载音频转录",
    "VIDEO_FETCHING": "下载视频中",
    "VIDEO_DONE": "视频下载完成",
    "AUDIO_FETCHING": "下载音频中",
    "AUDIO_DONE": "音频下载完成",
    # TRANSCRIBING
    "MODEL_LOADING": "加载转写模型",
    "TRANSCRIBING": "音频转录中",
    "TRANSCRIBE_DONE": "转录完成",
    # SUMMARIZING
    "LLM_CALLING": "调用 LLM 生成笔记",
    "CHAPTER_PLANNING": "规划章节结构",
    "CHAPTER_CARDS": "生成章节要点卡",
    "THREADS_MERGING": "归并全局主线",
    "NOTE_COMPOSING": "组装七段式成稿",
    "QUALITY_CHECKING": "质量校验",
    "LLM_MERGING": "合并分段笔记",
    "SUMMARIZE_DONE": "总结完成",
    # SAVING
    "WRITING_FILES": "写入笔记文件",
    "WRITING_DB": "写入数据库",
    "INDEXING_VECTOR": "构建向量索引",
    "SAVING_DONE": "保存完成",
}


class NoteGenerator:
    """
    NoteGenerator 用于执行视频/音频下载、转写、GPT 生成笔记、插入截图/链接、
    以及将任务信息写入状态文件与数据库等功能。
    """

    def __init__(
        self,
        force_cpu: bool = False,
        transcriber_type: Optional[str] = None,
        whisper_model_size: Optional[str] = None,
        whisper_device: Optional[str] = None,
        language: Optional[str] = None,
    ):
        from app.services.transcriber_config_manager import TranscriberConfigManager
        config_manager = TranscriberConfigManager()
        cfg_type = config_manager.get_transcriber_type()
        cfg_size = config_manager.get_whisper_model_size()

        # 单任务覆盖：工作台/生成页可以按任务指定引擎、模型档位与设备。
        # 空值表示跟随全局「音频转写配置」。
        override_type = str(transcriber_type or "").strip()
        override_size = str(whisper_model_size or "").strip()
        override_device = str(whisper_device or "").strip().lower()
        self.transcriber_type: str = override_type or cfg_type
        self.model_size: str = override_size or cfg_size
        # auto 等价于「跟随全局 / WHISPER_DEVICE 环境变量」，只有明确选 cpu/cuda 才算覆盖，
        # 否则默认提交的 auto 会把用户环境里的 CPU 策略顶掉。
        self.device: Optional[str] = (
            override_device if override_device in ("cpu", "cuda") else None
        )
        self.language: Optional[str] = (
            None
            if str(language or "").strip().lower() in ("", "auto")
            else str(language).strip()
        )
        self.force_cpu: bool = bool(force_cpu)
        # 有任务级覆盖时不走全局单例缓存：单例可能已按旧模型/设备初始化，
        # 直接复用会让 UI 上的选择静默失效。
        self._has_task_overrides: bool = bool(
            override_type or override_size or self.device
        )
        self.transcriber: Transcriber = self._init_transcriber()
        self.video_path: Optional[Path] = None
        self.video_img_urls=[]
        # 当前执行实例 token / task_id：用于状态写入的旧实例防护与截图目录隔离
        self._run_token: Optional[str] = None
        self._task_id: Optional[str] = None
        # 长视频分层摘要的降级信息（失败章节 / warnings / 失败比例）
        self._long_video_degradation: Optional[dict] = None
        # 长视频提纲章节（供书面原文沿用同一套章节边界）
        self._long_video_chapters: list = []
        # 密度校验结构化结果（出稿后跑一次，只写 warnings 不判失败）
        self._density_result: Optional[dict] = None
        logger.info("NoteGenerator 初始化完成")


    # ---------------- 公有方法 ----------------

    def generate(
        self,
        video_url: Union[str, HttpUrl],
        platform: str,
        quality: DownloadQuality = DownloadQuality.medium,
        task_id: Optional[str] = None,
        model_name: Optional[str] = None,
        provider_id: Optional[str] = None,
        link: bool = False,
        screenshot: bool = False,
        _format: Optional[List[str]] = None,
        style: Optional[str] = None,
        note_type: Optional[str] = None,
        note_style_type: Optional[str] = None,
        note_depth: Optional[str] = None,
        extras: Optional[str] = None,
        output_path: Optional[str] = None,
        video_understanding: bool = False,
        video_interval: int = 0,
        grid_size: Optional[List[int]] = None,
        quality_tier: Optional[str] = None,
        run_token: Optional[str] = None,
        output_mode: Optional[str] = None,
    ) -> NoteResult | None:
        """
        主流程：按步骤依次下载、转写、GPT 总结、截图/链接处理、存库、返回 NoteResult。

        :param video_url: 视频或音频链接
        :param platform: 平台名称，对应 SUPPORT_PLATFORM_MAP 中的键
        :param quality: 下载音频的质量枚举
        :param task_id: 用于标识本次任务的唯一 ID，亦用于状态文件和缓存文件命名
        :param model_name: GPT 模型名称
        :param provider_id: 模型供应商 ID
        :param link: 是否在笔记中插入视频片段链接
        :param screenshot: 是否在笔记中替换 Screenshot 标记为图片
        :param _format: 包含 'link' 或 'screenshot' 等字符串的列表，决定后续处理
        :param style: GPT 生成笔记的风格（旧参数，V2 开启时用于映射类型/深度）
        :param note_style_type: 笔记类型（general/article/decision/tutorial/academic/minutes/journal）
        :param note_depth: 笔记深度（brief/standard/deep）
        :param extras: 额外参数，传递给 GPT
        :param output_path: 下载输出目录（可选）
        :param video_understanding: 是否需要视频拼图理解（生成缩略图）
        :param video_interval: 视频帧截取间隔（秒），仅在 video_understanding 为 True 时生效
        :param grid_size: 生成缩略图时的网格大小，如 [3, 3]
        :param note_type: 内容形态 null / video / images（图文通道目前仅小红书支持）
        :param run_token: 本次执行实例 token（任务级互斥租约），用于阻止旧实例写入状态
        :return: NoteResult 对象，包含 markdown 文本、转写结果和音频元信息
        """
        if grid_size is None:
            grid_size = []

        self._run_token = run_token
        self._task_id = task_id
        self._long_video_degradation = None
        self._long_video_chapters = []
        self._density_result = None
        # FR-35：verbatim_only = 只出书面原文，不调总结模型、不建笔记正文
        self._output_mode = str(output_mode or "").strip().lower() or None

        try:
            logger.info(f"开始生成笔记 (task_id={task_id})")
            self._update_status(task_id, TaskStatus.PARSING, sub="URL_VALIDATING")

            # 获取下载器与 GPT 实例
            try:
                downloader = self._get_downloader(platform)
            except NoteError:
                raise
            except Exception as e:
                # 把下载器实例化失败归类到平台不支持
                logger.error(f"下载器实例化失败：{e}")
                self._update_status(
                    task_id, TaskStatus.PARSING,
                    sub="URL_VALIDATING",
                    code=TaskErrorCode.PLATFORM_NOT_SUPPORTED,
                    message=str(e),
                )
                raise
            gpt = self._get_gpt(model_name, provider_id)
            self._emit_event(task_id, "progress", TaskStatus.PARSING.value, sub="PLATFORM_PARSED",
                             message=f"已识别平台：{platform}，开始处理")

            # 截图选项与视频理解解耦：
            # - 截图：只在「类型/深度配额 > 0」且模型支持图片时启用；
            # - 视频理解：独立开关，决定是否把抽帧拼图交给模型。
            # 不满足条件时不拦截任务，只跳过截图并在产物中标注原因。
            resolved_style_type, resolved_style_depth = resolve_note_style(
                note_type=note_style_type,
                note_depth=note_depth,
                style=style,
            )
            media_type = getattr(downloader, "media_type", "video")
            formats = list(_format or [])
            screenshot_requested = bool(screenshot) or "screenshot" in formats
            screenshot_quota = screenshot_quota_per_chapter(
                resolved_style_type, resolved_style_depth
            )
            screenshot_skip_reason = ""
            video_understanding_skip_reason = ""
            screenshot_enabled = bool(screenshot_requested and screenshot_quota > 0)
            video_understanding_enabled = bool(video_understanding)
            if screenshot_enabled and media_type == "audio":
                screenshot_enabled = False
            if media_type == "audio":
                # 纯音频没有画面，视频理解也不应触发任何视频下载
                video_understanding_enabled = False
            effective_model = getattr(gpt, "model", None) or model_name or ""
            model_supports_image = supports_image_input(effective_model)
            if screenshot_enabled and not model_supports_image:
                screenshot_enabled = False
                screenshot_skip_reason = screenshot_skip_note(effective_model)
                self._emit_event(
                    task_id, "warning", TaskStatus.PARSING.value,
                    sub="SCREENSHOT_SKIPPED",
                    message=(
                        f"当前模型 {effective_model} 不支持图片输入，"
                        "本次跳过原片截图，任务继续生成"
                    ),
                )
            if video_understanding_enabled and not model_supports_image:
                video_understanding_enabled = False
                video_understanding_skip_reason = (
                    f"> **视频理解已跳过**：当前模型 {effective_model} 不支持图片输入，"
                    "本次未做画面辅助总结，任务继续生成。需要该功能请改用 Gemini、GPT-4o 等支持图片的模型。"
                )
                self._emit_event(
                    task_id, "warning", TaskStatus.PARSING.value,
                    sub="VIDEO_UNDERSTANDING_SKIPPED",
                    message=(
                        f"当前模型 {effective_model} 不支持图片输入，"
                        "本次跳过视频理解，任务继续生成"
                    ),
                )
            # 提示词里只保留当前真正生效的截图格式
            formats = [item for item in formats if item != "screenshot"]
            if screenshot_enabled:
                formats.append("screenshot")
            _format = formats

            # 缓存文件路径
            audio_cache_file = NOTE_OUTPUT_DIR / f"{task_id}_audio.json"
            transcript_cache_file = NOTE_OUTPUT_DIR / f"{task_id}_transcript.json"
            markdown_cache_file = NOTE_OUTPUT_DIR / f"{task_id}_markdown.md"

            # 0. 图文通道：小红书图文笔记没有音视频，直接取配图 + 正文进入总结，
            #    跳过 _download_media / _get_transcript（也就不碰 ffmpeg 与转写器）。
            #    note_type 显式为 video 时一律走视频通道；显式 images 时解析失败直接报错。
            normalized_note_type = str(note_type or "").strip().lower()
            image_source = None
            if platform == "xiaohongshu" and normalized_note_type != "video":
                image_source = self._try_build_image_source(
                    downloader=downloader,
                    video_url=video_url,
                    explicit=normalized_note_type == "images",
                )

            if image_source is not None:
                audio_meta = image_source
                transcript = self._build_image_transcript(audio_meta)
                self._update_status(
                    task_id, TaskStatus.PARSING, sub="IMAGES_READY",
                    media_type="images",
                    message=f"已解析图文笔记：{len(audio_meta.images or [])} 张配图",
                )
                self._emit_event(
                    task_id, "success", TaskStatus.PARSING.value, sub="IMAGES_READY",
                    message=f"图文笔记解析完成，共 {len(audio_meta.images or [])} 张配图（跳过音频下载与转写）",
                )
            else:
                # 1. 获取字幕/转写：优先缓存 → 平台字幕 → 音频转写
                transcript = None

                # 尝试读取缓存（文件必须存在且非空，否则重跑字幕 / 转写阶段）
                if transcript_cache_file.exists():
                    logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
                    transcript = _load_transcript_cache(transcript_cache_file)
                    if transcript is not None:
                        logger.info(f"已从缓存加载转写结果，共 {len(transcript.segments)} 段")

                # 缓存没有，走 FR-20 统一字幕引擎：人工字幕 → 平台 AI 字幕 → yt-dlp 字幕
                # （④ 音频转录在本函数后面，字幕链全无果才走）
                subtitle_outcome = None
                if transcript is None:
                    logger.info("尝试获取平台字幕（优先于音频下载）...")
                    self._update_status(task_id, TaskStatus.PARSING, sub="SUBTITLE_TRYING")
                    try:
                        from app.downloaders.subtitle_engine import resolve_subtitle

                        subtitle_outcome = resolve_subtitle(platform, video_url, downloader=downloader)
                        transcript = subtitle_outcome.transcript
                        if transcript and transcript.segments:
                            _sub_label = {
                                "bilibili_manual": "B站人工字幕",
                                "bilibili_ai": "B站 AI 字幕",
                                "yt_dlp": "平台字幕（yt-dlp）",
                            }.get(subtitle_outcome.source, "平台字幕")
                            _fallback_label = (
                                "（风控回退）" if subtitle_outcome.fallback == "legacy_player" else ""
                            )
                            logger.info(
                                f"成功获取平台字幕，来源 {_sub_label}{_fallback_label}，"
                                f"共 {len(transcript.segments)} 段（补拉 {subtitle_outcome.rounds} 轮）"
                            )
                            self._emit_event(
                                task_id, "success", TaskStatus.PARSING.value,
                                sub="SUBTITLE_GOT",
                                message=(
                                    f"已抓到{_sub_label}{_fallback_label}（{len(transcript.segments)} 段），跳过音频下载"
                                ),
                            )
                            transcript_cache_file.write_text(
                                json.dumps(asdict(transcript), ensure_ascii=False, indent=2),
                                encoding="utf-8",
                            )
                            # 字幕元数据写进任务 params，任务详情据此显示来源徽标
                            try:
                                from app.db.task_dao import merge_task_params

                                merge_task_params(task_id, {"subtitle": subtitle_outcome.meta()})
                            except Exception:
                                pass
                        else:
                            transcript = None
                            logger.info(
                                "平台无可用字幕，将下载音频后转写"
                                + (f"（原因：{subtitle_outcome.reason_code}）" if subtitle_outcome.reason_code else "")
                            )
                            self._emit_event(
                                task_id, "info", TaskStatus.DOWNLOADING.value,
                                sub="SUBTITLE_MISSING",
                                code=TaskErrorCode.SUBTITLE_UNAVAILABLE,
                                message="原视频没有可用字幕，将下载音频后用 Whisper 转录",
                            )
                    except Exception as e:
                        logger.warning(f"获取平台字幕失败: {e}，将下载音频后转写")
                        self._emit_event(
                            task_id, "warning", TaskStatus.DOWNLOADING.value,
                            sub="SUBTITLE_MISSING",
                            code=TaskErrorCode.SUBTITLE_DOWNLOAD_FAILED,
                            message=f"字幕获取失败（{type(e).__name__}），已自动切换 Whisper",
                        )
                        transcript = None

                # 2. 下载音频/视频
                # 有字幕时只提取元信息；需要截图（正文插图）或视频理解（画面辅助总结）时下载视频
                has_transcript = transcript is not None
                need_full_download = not has_transcript or screenshot_enabled or video_understanding_enabled

                if need_full_download:
                    _media_label = "视频" if (screenshot_enabled or video_understanding_enabled) else "音频"
                    _start_msg = f"开始下载{_media_label}"
                else:
                    _start_msg = "已有字幕，仅获取视频标题等基本信息（不下载文件）"
                self._emit_event(
                    task_id, "info", TaskStatus.DOWNLOADING.value,
                    sub="AUDIO_FETCHING",
                    message=_start_msg,
                )
                audio_meta = self._download_media(
                    downloader=downloader,
                    video_url=video_url,
                    quality=quality,
                    audio_cache_file=audio_cache_file,
                    status_phase=TaskStatus.DOWNLOADING,
                    platform=platform,
                    output_path=output_path,
                    screenshot=screenshot_enabled,
                    video_understanding=video_understanding_enabled,
                    video_interval=video_interval,
                    grid_size=grid_size,
                    skip_download=not need_full_download,
                )

                # 3. 如果前面没拿到字幕，走转写流程
                if transcript is None:
                    transcript = self._get_transcript(
                        downloader=downloader,
                        video_url=video_url,
                        audio_file=audio_meta.file_path,
                        transcript_cache_file=transcript_cache_file,
                        status_phase=TaskStatus.TRANSCRIBING,
                        task_id=task_id,
                        duration=float(audio_meta.duration or 0),
                    )

            # 3. 第一级：书面原文（保守清洗、完整落盘）。原始转写只进模型这一遍。
            verbatim = self._generate_verbatim(
                task_id=task_id,
                transcript=transcript,
                audio_meta=audio_meta,
                gpt=gpt,
            )

            # FR-35：仅转写原文任务——书面原文写完即成功，跳过总结与正文产出。
            # 阅读页「原文」页展示 verbatim；content 用占位提示（不假装修出笔记）。
            if self._output_mode == "verbatim_only":
                placeholder = (
                    "（这是一条「仅转写原文」任务，没有生成总结笔记。"
                    "完整书面原文请切换到「原文」页查看。）"
                )
                self._update_status(
                    task_id, TaskStatus.SAVING, sub="WRITING_FILES",
                    message="原文已整理完成，正在保存",
                )
                verbatim_result = NoteResult(
                    markdown=placeholder,
                    transcript=transcript,
                    audio_meta=audio_meta,
                    verbatim=verbatim,
                )
                try:
                    write_note_result(task_id, verbatim_result)
                except Exception as e:
                    logger.error(f"结果文件写入失败 (task_id={task_id})：{e}", exc_info=True)
                    self._update_status(
                        task_id, TaskStatus.FAILED,
                        message=f"结果文件写入失败：{e}",
                        code=TaskErrorCode.DISK_IO_ERROR,
                    )
                    TaskEventBus.finish(task_id, TaskStatus.FAILED.value)
                    return None
                try:
                    self._save_metadata(video_id=audio_meta.video_id, platform=platform, task_id=task_id)
                except Exception as e:
                    logger.warning(f"保存任务记录失败（不影响原文产出）: {e}")
                self._update_status(
                    task_id, TaskStatus.SUCCESS, sub="SAVING_DONE",
                    message="仅转写完成（未生成总结笔记）",
                    media_type=audio_meta.media_type,
                )
                TaskEventBus.finish(task_id, TaskStatus.SUCCESS.value)
                logger.info(f"仅转写任务完成 (task_id={task_id})")
                return verbatim_result

            # 4. 第二级：基于书面原文生成总结笔记，保留时间码映射
            summary_transcript = self._build_summary_transcript(transcript, verbatim)
            screenshot_limit = screenshot_total_limit(
                resolved_style_type,
                resolved_style_depth,
                chapter_count=1,
            )
            markdown = self._summarize_text(
                audio_meta=audio_meta,
                transcript=summary_transcript,
                gpt=gpt,
                markdown_cache_file=markdown_cache_file,
                link=link,
                screenshot=screenshot_enabled,
                formats=_format or [],
                style=style,
                note_style_type=note_style_type,
                note_depth=note_depth,
                extras=extras,
                video_img_urls=self.video_img_urls,
                quality_tier=quality_tier,
                note_type=audio_meta.media_type,
                images=audio_meta.images or [],
                screenshot_quota=screenshot_quota,
            )

            # 4. 产物后处理：图文补配图位（无截图占位 / 无时间戳链接），
            #    其余形态按用户勾选的 link / screenshot 处理。
            if audio_meta.media_type != "images" and not screenshot_enabled:
                # 截图未启用（精简档 0 张 / 模型不支持图片 / 纯音频）：
                # 清掉模型可能写出的标记，避免留下无法兑现的假截图
                markdown = enforce_screenshot_limit(markdown, 0)
            if audio_meta.media_type == "images":
                markdown = self._finalize_image_markdown(markdown, audio_meta)
            elif _format:
                markdown = self._post_process_markdown(
                    markdown=markdown,
                    video_path=self.video_path,
                    formats=_format,
                    audio_meta=audio_meta,
                    platform=platform,
                    media_type=audio_meta.media_type,
                    task_id=task_id,
                    screenshot_limit=screenshot_limit,
                    screenshot_fallback_reason=screenshot_skip_reason,
                )

            markdown = prepend_source_link(markdown, str(video_url))

            # 4.5 出稿后密度校验：失败只写 warnings / 日志，不阻断任务
            # 深度与长视频质量档是两件事：深度只管「写多细」，质量档只管长视频怎么切章。
            # 这里用本次实际生效的深度（resolve_note_style 的结果，含旧 style 映射与
            # 类型默认值），不再拿 quality_tier 顶替缺省深度。
            self._density_result = self._run_density_check(
                task_id=task_id,
                markdown=markdown,
                transcript=transcript,
                audio_meta=audio_meta,
                note_depth=resolved_style_depth,
            )

            # 4.7 采集阶段的跳过说明前置到正文最前；放在密度校验与书面原文之后，
            #     避免这类运维提示污染两者的输入
            skip_notes = [
                note for note in (screenshot_skip_reason, video_understanding_skip_reason) if note
            ]
            if skip_notes:
                markdown = "\n\n".join(skip_notes) + "\n\n" + markdown

            result = NoteResult(
                markdown=markdown,
                transcript=transcript,
                audio_meta=audio_meta,
                verbatim=verbatim,
            )

            # 5. 先原子写结果文件，再写 SUCCESS：避免「状态成功但结果文件不存在」。
            self._update_status(task_id, TaskStatus.SUMMARIZING, sub="SUMMARIZE_DONE")
            self._update_status(task_id, TaskStatus.SAVING, sub="WRITING_FILES",
                                message=f"笔记已生成（{len(markdown)} 字符），开始保存")
            try:
                write_note_result(task_id, result)
            except Exception as e:
                logger.error(f"结果文件写入失败 (task_id={task_id})：{e}", exc_info=True)
                self._update_status(
                    task_id, TaskStatus.FAILED,
                    message=f"结果文件写入失败：{e}",
                    code=TaskErrorCode.DISK_IO_ERROR,
                )
                TaskEventBus.finish(task_id, TaskStatus.FAILED.value)
                return None

            self._update_status(task_id, TaskStatus.SAVING, sub="WRITING_DB")
            try:
                self._save_metadata(video_id=audio_meta.video_id, platform=platform, task_id=task_id)
            except Exception as e:
                logger.error(f"保存任务记录失败（不影响笔记产出）: {e}")
                self._emit_event(
                    task_id, "warning", TaskStatus.SAVING.value,
                    sub="WRITING_DB",
                    code=TaskErrorCode.DATABASE_ERROR,
                    message=f"写入数据库失败，但笔记文件已保存：{e}",
                )

            # 6. 完成：长视频若有章节没生成完整，先看缺口比例再决定终态
            degradation = self._long_video_degradation or {}
            warnings = list(degradation.get("warnings") or [])
            if self._density_result is not None:
                warnings.extend(density_warnings(self._density_result))
            verbatim_status = (verbatim or {}).get("status")
            if verbatim_status == "partial":
                warnings.append("书面原文部分段落自动整理失败，已用轻度清洗兜底")
            elif verbatim_status == "failed":
                warnings.append("书面原文生成失败，可在阅读页点「重试」单独补生成")
            failed_ratio = float(degradation.get("failed_ratio") or 0.0)
            if should_fail_for_degradation(degradation):
                reason = first_failure_reason(warnings)
                message = (
                    f"{len(degradation.get('failed_chapters') or [])}/"
                    f"{degradation.get('total_chapters')} 章摘要未生成完整"
                    f"（{failed_ratio:.0%}，阈值 {LONG_VIDEO_FAILED_CHAPTER_RATIO:.0%}），"
                    "笔记不完整，已判为失败；章节卡已保留，可只重跑失败章节"
                    + (f"；首个失败原因：{reason}" if reason else "")
                )
                logger.error(f"长视频摘要缺口超阈值 (task_id={task_id})：{message}")
                self._update_status(
                    task_id, TaskStatus.FAILED,
                    message=message,
                    code=TaskErrorCode.SUMMARIZE_INCOMPLETE,
                    warnings=warnings,
                )
                TaskEventBus.finish(task_id, TaskStatus.FAILED.value)
                return None

            self._update_status(task_id, TaskStatus.SUCCESS, sub="SAVING_DONE",
                                message="笔记生成成功", media_type=audio_meta.media_type,
                                warnings=warnings or None)
            # 通知 SSE 订阅方：任务结束，可以关闭连接去拉最终结果了
            TaskEventBus.finish(task_id, TaskStatus.SUCCESS.value)
            logger.info(f"笔记生成成功 (task_id={task_id})")
            return result

        except Exception as exc:
            logger.error(f"生成笔记流程异常 (task_id={task_id})：{exc}", exc_info=True)
            code = self._classify_exception(exc)
            self._update_status(task_id, TaskStatus.FAILED, message=str(exc), code=code)
            TaskEventBus.finish(task_id, TaskStatus.FAILED.value)
            return None

    @staticmethod
    def delete_note(video_id: str, platform: str) -> int:
        """
        删除数据库中对应 video_id 与 platform 的任务记录

        :param video_id: 视频 ID
        :param platform: 平台标识
        :return: 删除的记录数
        """
        logger.info(f"删除笔记记录 (video_id={video_id}, platform={platform})")
        return delete_task_by_video(video_id, platform)

    # ---------------- 私有方法 ----------------

    def _init_transcriber(self) -> Transcriber:
        """
        根据环境变量 TRANSCRIBER_TYPE 动态获取并实例化转写器
        """
        if self.transcriber_type not in _transcribers:
            logger.error(f"未找到支持的转写器：{self.transcriber_type}")
            raise Exception(f"不支持的转写器：{self.transcriber_type}")

        logger.info(f"使用转写器：{self.transcriber_type}（模型 {self.model_size}）")
        # 「用 CPU 继续」或任务级覆盖：跳过单例缓存，单独建实例。
        # 单例缓存里的实例可能已经按别的模型/设备初始化，复用它会让选择失效。
        if self.transcriber_type == "fast-whisper" and (
            self.force_cpu or getattr(self, "_has_task_overrides", False)
        ):
            from app.transcriber.whisper import WhisperTranscriber

            device = "cpu" if self.force_cpu else getattr(self, "device", None)
            logger.info(f"按任务参数创建独立 WhisperTranscriber（model={self.model_size}, device={device or 'auto'}）")
            return WhisperTranscriber(model_size=self.model_size, device=device)
        # 必须把设置页保存的模型大小传下去：此前只传类型，环境变量 / 默认 'base'
        # 会盖掉用户选择，导致「设置页选了 tiny / base，实际加载的是另一个」。
        kwargs = {"transcriber_type": self.transcriber_type, "model_size": self.model_size}
        device = getattr(self, "device", None)
        # 在线引擎没有 GPU/CPU 概念，只在本地 whisper 上传 device。
        if self.transcriber_type == "fast-whisper" and device:
            kwargs["device"] = device
        return get_transcriber(**kwargs)

    def _get_gpt(self, model_name: Optional[str], provider_id: Optional[str]) -> GPT:
        """
        根据 provider_id 获取对应的 GPT 实例
        :param model_name: GPT 模型名称
        :param provider_id: 供应商 ID
        :return: GPT 实例
        """
        provider = ProviderService.get_provider_by_id(provider_id)
        if not provider:
            logger.error(f"[get_gpt] 未找到模型供应商: provider_id={provider_id}")
            raise ProviderError(code=ProviderErrorEnum.NOT_FOUND,message=ProviderErrorEnum.NOT_FOUND.message)
        logger.info(f"创建 GPT 实例 {provider_id}")
        config = ModelConfig(
            api_key=provider["api_key"],
            base_url=provider["base_url"],
            model_name=model_name,
            provider=provider["type"],
            name=provider["name"],
        )
        return GPTFactory().from_config(config)

    def _get_downloader(self, platform: str) -> Downloader:
        """
        根据平台名称获取对应的下载器实例

        :param platform: 平台标识，需在 SUPPORT_PLATFORM_MAP 中
        :return: 对应的 Downloader 子类实例
        """
        downloader_cls = SUPPORT_PLATFORM_MAP.get(platform)
        logger.debug(f"实例化下载器 -  {platform}")
        instance = None
        if not downloader_cls:
            logger.error(f"不支持的平台：{platform}")
            raise NoteError(code=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.code,
                            message=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.message)
        try:
            instance = downloader_cls
        except Exception as e:
            logger.error(f"实例化下载器失败：{e}")


        logger.info(f"使用下载器：{downloader_cls.__class__}")
        return instance

    def _update_status(
        self,
        task_id: Optional[str],
        status: Union[str, TaskStatus],
        message: Optional[str] = None,
        code: Optional[TaskErrorCode] = None,
        sub: Optional[str] = None,
        progress: Optional[int] = None,
        append_event: bool = True,
        media_type: Optional[str] = None,
        warnings: Optional[List[str]] = None,
    ):
        """创建或更新 {task_id}.status.json。

        字段：
        - status: 大状态（PARSING / DOWNLOADING / TRANSCRIBING / SUMMARIZING / SAVING / SUCCESS / FAILED）
        - sub: 阶段内子状态（如 SUBTITLE_TRYING / AUDIO_FETCHING），前端按 SUB 映射成中文
        - progress: 0-100，当前大状态内的进度（可空）
        - code / title / detail / suggestion: 错误码 + 三段友好文案（仅失败时存在）
        - message: 原始 str(exc)，保留供调试
        - warnings: 降级说明（如「本篇有 2 章未生成完整」），成功 / 部分成功时也会带
        - events: 事件追加流（最多保留最近 200 条），前端渲染实时日志面板
        - updated_at: ISO 时间戳
        - last_progress_at: 最近一次有进展的时间（心跳），用于区分「还在跑」与「无进展」
        """
        if not task_id:
            return
        # 旧执行实例：租约已被新实例接管后，不允许再覆盖状态文件 / 数据库状态
        if self._run_token and not task_run_registry.is_current(task_id, self._run_token):
            logger.warning(
                f"忽略旧执行实例的状态写入 (task_id={task_id}, run_token={self._run_token})"
            )
            return

        NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        status_file = NOTE_OUTPUT_DIR / f"{task_id}.status.json"
        status_value = status.value if isinstance(status, TaskStatus) else status
        logger.info(f"写入状态文件: {status_file} 当前状态: {status_value} sub={sub} progress={progress}")

        # 读取已有 status.json，保留 events 列表
        events: List[dict] = []
        if status_file.exists():
            try:
                existing = json.loads(status_file.read_text(encoding="utf-8"))
                if isinstance(existing.get("events"), list):
                    events = existing["events"]
            except Exception:
                events = []

        now = _now_iso()
        data: dict = {
            "status": status_value,
            "events": events,
            "updated_at": now,
            "last_progress_at": now,
        }
        if self._run_token:
            data["run_id"] = self._run_token
        if media_type is not None:
            data["media_type"] = media_type
        elif status_file.exists():
            # 保留之前写入的内容形态（后续状态更新没有显式传时不要丢）
            try:
                previous = json.loads(status_file.read_text(encoding="utf-8"))
                if previous.get("media_type"):
                    data["media_type"] = previous["media_type"]
            except Exception:
                pass
        if sub is not None:
            data["sub"] = sub
        if progress is not None:
            data["progress"] = max(0, min(100, int(progress)))
        if message:
            data["message"] = message
        if warnings is not None:
            data["warnings"] = list(warnings)
        elif status_file.exists():
            # 保留已写入的降级说明（后续状态更新没有显式传时不要丢）
            try:
                previous = json.loads(status_file.read_text(encoding="utf-8"))
                if previous.get("warnings"):
                    data["warnings"] = previous["warnings"]
            except Exception:
                pass
        if code is not None:
            data["code"] = code.value
            title, detail, suggestion = TaskErrorCode.description(code)
            data["title"] = title
            data["detail"] = detail
            data["suggestion"] = suggestion
            # 四段式：设备类错误额外给出「影响」（本次是否还能出笔记 / 会不会再崩）
            impact = TaskErrorCode.impact_of(code)
            if impact:
                data["impact"] = impact

        if append_event:
            raw_message = None
            if code is not None:
                # 出错时日志也显示中文，原始英文异常单独放 raw 字段备查
                _title, _detail, _sug = TaskErrorCode.description(code)
                event_message = f"{_title}：{_detail}"
                raw_message = message
            else:
                event_message = message
                if not event_message:
                    if sub and sub in SUB:
                        event_message = SUB[sub]
                    else:
                        event_message = f"进入 {status_value} 阶段" + (f" / {sub}" if sub else "")
            event: dict = {
                "ts": now,
                "level": "error" if code is not None else "progress",
                "phase": status_value,
                "sub": sub,
                "code": code.value if code else None,
                "message": event_message,
            }
            if raw_message:
                event["raw"] = raw_message

            # 去重：同一个异常常被内层 _handle_exception 和外层 generate 各写一次，
            # 日志里会出现两条一模一样的，前端看着像"失败了两次"。
            last_event = events[-1] if events else None
            is_duplicate = bool(
                last_event
                and last_event.get("level") == event["level"]
                and last_event.get("code") == event["code"]
                and last_event.get("message") == event["message"]
            )
            if not is_duplicate:
                events.append(event)

        # 最多保留 200 条
        data["events"] = events[-200:]

        try:
            # First create a temporary file
            temp_file = status_file.with_suffix('.tmp')

            # Write to temporary file
            with temp_file.open('w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)

            # Atomic rename operation
            temp_file.replace(status_file)

            logger.info(f"状态文件写入成功: {status_file}")
        except Exception as e:
            logger.error(f"写入状态文件失败 (task_id={task_id})：{e}")
            # Try to write error to file directly as fallback
            try:
                with status_file.open('w', encoding='utf-8') as f:
                    f.write(f"Error writing status: {str(e)}")

            except Exception as fe:
                logger.error(f"回写错误状态文件也失败 (task_id={task_id}): {fe}")

        # 镜像到 SQLite 任务队列，供任务列表 / 详情 / 重启恢复使用。
        # 状态文件仍是前端权威来源，这里出错只记日志，不影响生成流程。
        try:
            sync_task_status(
                task_id,
                status_value,
                stage=sub,
                progress=progress,
                error_code=code.value if code is not None else None,
                message=message,
                run_id=self._run_token,
            )
        except Exception as e:
            logger.warning(f"任务状态同步数据库失败 (task_id={task_id})：{e}")

    def _emit_event(
        self,
        task_id: Optional[str],
        level: str,
        phase: str,
        sub: Optional[str] = None,
        message: Optional[str] = None,
        code: Optional[TaskErrorCode] = None,
        progress: Optional[int] = None,
    ):
        """只追加一条事件，不切换大状态。用于"字幕获取失败，自动切到 Whisper"这种细颗粒日志。"""
        if not task_id:
            return
        if self._run_token and not task_run_registry.is_current(task_id, self._run_token):
            logger.warning(
                f"忽略旧执行实例的事件写入 (task_id={task_id}, run_token={self._run_token})"
            )
            return

        NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        status_file = NOTE_OUTPUT_DIR / f"{task_id}.status.json"

        events: List[dict] = []
        current_sub = sub
        current_progress = progress
        current_media_type = None
        if status_file.exists():
            try:
                existing = json.loads(status_file.read_text(encoding="utf-8"))
                if isinstance(existing.get("events"), list):
                    events = existing["events"]
                # 不覆盖既有 sub / progress / media_type，只在未传时保留
                if current_sub is None:
                    current_sub = existing.get("sub")
                if current_progress is None:
                    current_progress = existing.get("progress")
                current_media_type = existing.get("media_type")
            except Exception:
                pass

        now = _now_iso()
        raw_message = None
        if code is not None:
            _title, _detail, _sug = TaskErrorCode.description(code)
            event_message = message or f"{_title}：{_detail}"
            if message:
                raw_message = message
        else:
            event_message = message
            if not event_message and sub and sub in SUB:
                event_message = SUB[sub]
        event: dict = {
            "ts": now,
            "level": level,
            "phase": phase,
            "sub": current_sub,
            "code": code.value if code else None,
            "message": event_message or "",
        }
        if raw_message:
            event["raw"] = raw_message
        events.append(event)

        # 重写整个文件以保持原子性
        data: dict = {
            "status": phase,
            "events": events[-200:],
            "updated_at": now,
            "last_progress_at": now,
        }
        if self._run_token:
            data["run_id"] = self._run_token
        if current_sub is not None:
            data["sub"] = current_sub
        if current_progress is not None:
            data["progress"] = max(0, min(100, int(current_progress)))
        if current_media_type:
            data["media_type"] = current_media_type
        if code is not None:
            data["code"] = code.value
            title, detail, suggestion = TaskErrorCode.description(code)
            data["title"] = title
            data["detail"] = detail
            data["suggestion"] = suggestion
            # 四段式：设备类错误额外给出「影响」（本次是否还能出笔记 / 会不会再崩）
            impact = TaskErrorCode.impact_of(code)
            if impact:
                data["impact"] = impact

        try:
            temp_file = status_file.with_suffix('.tmp')
            with temp_file.open('w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            temp_file.replace(status_file)
        except Exception as e:
            logger.error(f"追加事件失败 (task_id={task_id})：{e}")

        # 心跳同步数据库：事件也是「有进展」的信号
        try:
            from app.db.task_dao import touch_task
            touch_task(task_id, run_id=self._run_token)
        except Exception as e:
            logger.warning(f"刷新任务心跳失败 (task_id={task_id})：{e}")

    @staticmethod
    def _classify_exception(exc: BaseException) -> TaskErrorCode:
        """根据异常类型 / 字符串内容映射到 TaskErrorCode，用于错误三段文案。"""
        # 平台下载器 / 预检显式带错误码时直接采用（如小红书 Cookie 失效、小宇宙整档播客）
        task_code = getattr(exc, "task_error_code", None)
        if isinstance(task_code, TaskErrorCode):
            return task_code

        # 设备类：WhisperDeviceError 自带 reason_code（gpu_cudnn_missing 等），
        # gpu_probe_crashed 对外归并为 gpu_probe_failed（设备错误码只暴露 9 个）
        device_code = getattr(exc, "reason_code", None)
        if isinstance(device_code, str) and device_code:
            if device_code == "gpu_probe_crashed":
                return TaskErrorCode.GPU_PROBE_FAILED
            if device_code in TaskErrorCode._value2member_map_:
                return TaskErrorCode(device_code)

        raw = str(exc).lower()

        # 网络层
        if isinstance(exc, TimeoutError) or any(t in raw for t in ("timed out", "timeout", "read timed out")):
            return TaskErrorCode.NETWORK_TIMEOUT
        if any(t in raw for t in (
            "connectionerror", "connection refused", "connection reset",
            "name or service not known", "getaddrinfo failed", "ssl:",
            "remotedisconnected", "aborted",
        )):
            return TaskErrorCode.NETWORK_UNREACHABLE

        # LLM：限流 / 鉴权 / 模型不存在 / 配额 / 格式
        if "error code: 429" in raw or "rate limit" in raw or "tpm limit" in raw or "rpm limit" in raw:
            return TaskErrorCode.LLM_RATE_LIMITED
        if "error code: 401" in raw or "error code: 403" in raw or "invalid_api_key" in raw:
            return TaskErrorCode.LLM_AUTH_FAILED
        if "error code: 404" in raw or "model_not_found" in raw or "no endpoints" in raw:
            return TaskErrorCode.LLM_MODEL_UNAVAILABLE

        # 视频本身不存在 / 已删除 / 私密 / 地区限制
        # 放在 LLM 404 判断之后，避免把 "model_not_found" 误判成"视频丢了"
        if any(t in raw for t in (
            "unable to download webpage", "video unavailable", "http error 404",
            "稿件不存在", "视频不存在", "视频已失效", "private video",
            "this video is not available", "video has been removed",
        )):
            return TaskErrorCode.VIDEO_NOT_FOUND
        if "insufficient_user_quota" in raw or "预扣费额度失败" in raw or "insufficient quota" in raw or "you exceeded your current quota" in raw:
            return TaskErrorCode.LLM_QUOTA_EXCEEDED
        if "temperature" in raw and ("does not support" in raw or "unsupported_value" in raw or "only the default" in raw):
            return TaskErrorCode.LLM_TEMPERATURE_UNSUPPORTED
        # LLM 返回了非 JSON / 被截断的内容（OpenRouter 免费模型高负载时常见）
        if any(t in raw for t in (
            "jsondecodeerror", "expecting value", "unexpected token",
            "bad_response_status_code", "response_content",
        )):
            return TaskErrorCode.LLM_INVALID_RESPONSE

        # 转写
        if isinstance(exc, FileNotFoundError) and "model" in raw:
            return TaskErrorCode.WHISPER_MODEL_NOT_READY
        # 设备 / GPU：原生崩溃的日志特征（ctranslate2 加载 cuDNN 失败会直接 fail-fast，
        # 进程级退出码 0xC0000409）。按缺失的库名细分，方便前端给出「放哪个 DLL」的建议。
        if "0xc0000409" in raw or "-1073740791" in raw or "fail-fast" in raw:
            return TaskErrorCode.GPU_RUNTIME_CRASHED
        if any(t in raw for t in ("could not locate cudnn", "cannot load symbol cudnn", "cudnn_ops64_9", "cudnn_cnn64_9")):
            return TaskErrorCode.GPU_CUDNN_MISSING
        if "cublas64_12" in raw or "cublaslt64_12" in raw:
            return TaskErrorCode.GPU_CUBLAS_MISSING
        if "cudart64_12" in raw:
            return TaskErrorCode.GPU_CUDA_RUNTIME_MISSING

        # 系统层：先用字符串判（普通 Exception 也带这些文案），再回退到异常类型
        if any(t in raw for t in ("no space left", "errno 28", "disk full", "not enough space")):
            return TaskErrorCode.DISK_IO_ERROR
        if isinstance(exc, (OSError, IOError, PermissionError)):
            return TaskErrorCode.DISK_IO_ERROR

        return TaskErrorCode.UNKNOWN

    def _handle_exception(self, task_id, exc):
        logger.error(f"任务异常 (task_id={task_id})", exc_info=True)
        error_message = getattr(exc, 'detail', str(exc))
        if isinstance(error_message, dict):
            try:
                error_message = json.dumps(error_message, ensure_ascii=False)
            except Exception:
                error_message = str(error_message)
        code = self._classify_exception(exc)
        self._update_status(task_id, TaskStatus.FAILED, message=str(error_message), code=code)

    def _download_media(
        self,
        downloader: Downloader,
        video_url: Union[str, HttpUrl],
        quality: DownloadQuality,
        audio_cache_file: Path,
        status_phase: TaskStatus,
        platform: str,
        output_path: Optional[str],
        screenshot: bool,
        video_understanding: bool,
        video_interval: int,
        grid_size: List[int],
        skip_download: bool = False,
    ) -> AudioDownloadResult | None:
        """
        1. 检查音频缓存；若不存在，则根据需要下载音频或视频（若需截图/可视化）。
        2. 如果需要视频，则先下载视频并生成缩略图集，再下载音频。
        3. 返回 AudioDownloadResult

        :param downloader: Downloader 实例
        :param video_url: 视频/音频链接
        :param quality: 音频下载质量
        :param audio_cache_file: 本地缓存 JSON 文件路径
        :param status_phase: 对应的状态枚举，如 TaskStatus.DOWNLOADING
        :param platform: 平台标识
        :param output_path: 下载输出目录（可为 None）
        :param screenshot: 是否需要在笔记中插入截图
        :param video_understanding: 是否需要生成缩略图
        :param video_interval: 视频截帧间隔
        :param grid_size: 缩略图网格尺寸
        :return: AudioDownloadResult 对象
        """
        task_id = audio_cache_file.stem.split("_")[0]
        self._update_status(task_id, status_phase, sub="AUDIO_FETCHING",
                            message="正在准备下载资源")

        # 已有缓存：JSON 必须非空，且（需要音频时）引用文件必须真实存在
        if audio_cache_file.exists():
            logger.info(f"检测到音频缓存 ({audio_cache_file})，尝试读取")
            cached = _load_audio_cache(audio_cache_file, require_media_file=not skip_download)
            if cached is not None:
                self._emit_event(task_id, "info", status_phase.value, sub="AUDIO_DONE",
                                 message="命中本地音频缓存，跳过下载")
                return cached

        # 有字幕且不需要截图/视频理解时，只提取元信息不下载文件
        if skip_download:
            logger.info("已有字幕，仅提取视频元信息（不下载音视频）")
            try:
                dl_kwargs: dict = dict(
                    video_url=video_url,
                    quality=quality,
                    output_dir=output_path,
                    need_video=False,
                )
                if _supports_skip_download(downloader):
                    dl_kwargs["skip_download"] = True
                else:
                    # 该平台下载器没实现 skip_download，只能完整下载（不影响结果，只是慢一点）
                    logger.warning(
                        f"{type(downloader).__name__} 不支持 skip_download，将退回完整下载"
                    )
                audio = downloader.download(**dl_kwargs)
                audio_cache_file.write_text(
                    json.dumps(asdict(audio), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                logger.info(f"元信息提取完成 ({audio_cache_file})")
                self._emit_event(task_id, "success", status_phase.value, sub="AUDIO_DONE",
                                 message=f"元信息提取完成：{audio.title}")
                return audio
            except Exception as exc:
                logger.warning(f"元信息提取失败，将尝试完整下载: {exc}")
                self._emit_event(task_id, "warning", status_phase.value, sub="AUDIO_FETCHING",
                                 code=TaskErrorCode.AUDIO_DOWNLOAD_FAILED,
                                 message=f"元信息提取失败，将尝试完整下载：{exc}")

        # 判断是否需要下载视频（纯音频播客永远不需要）
        media_type = getattr(downloader, "media_type", "video")
        need_video = (screenshot or video_understanding) and media_type != "audio"
        # 只有「视频理解」需要把抽帧拼图交给模型；截图只负责后续本地截帧，
        # 两者不能互相绑定。
        need_grid = bool(video_understanding) and media_type != "audio"
        if media_type == "audio" and (screenshot or video_understanding):
            self._emit_event(
                task_id, "info", status_phase.value, sub="AUDIO_FETCHING",
                message="该内容为纯音频节目，已自动忽略「截图 / 视频理解」选项",
            )
        if need_grid and not grid_size:
            grid_size = [2, 2]

        frame_interval = video_interval if video_interval and video_interval > 0 else 6
        if need_video:
            try:
                logger.info("开始下载视频")
                self._emit_event(task_id, "progress", status_phase.value, sub="VIDEO_FETCHING",
                                 message="下载视频中（用于截图 / 视频理解）")
                video_path_str = downloader.download_video(video_url)
                self.video_path = Path(video_path_str)
                logger.info(f"视频下载完成：{self.video_path}")
                self._emit_event(task_id, "success", status_phase.value, sub="VIDEO_DONE",
                                 message=f"视频下载完成：{self.video_path.name}")

                if need_grid and grid_size:
                    self.video_img_urls = VideoReader(
                        video_path=str(self.video_path),
                        grid_size=tuple(grid_size),
                        frame_interval=frame_interval,
                        unit_width=960,
                        unit_height=540,
                        save_quality=80,
                        task_id=task_id,
                    ).run()
                    self._emit_event(task_id, "info", status_phase.value, sub="VIDEO_DONE",
                                     message=f"已生成 {len(self.video_img_urls)} 张缩略图")
                else:
                    logger.info("本次未启用视频理解，跳过抽帧拼图生成")
            except Exception as exc:
                logger.error(f"视频下载失败：{exc}")
                self._handle_exception(task_id, exc)
                raise

        # 下载音频
        try:
            logger.info("开始下载音频")
            _quality_label = quality.value if hasattr(quality, "value") else str(quality)
            self._emit_event(task_id, "progress", status_phase.value, sub="AUDIO_FETCHING",
                             message=f"下载音频中（质量：{_quality_label}）")
            audio = downloader.download(
                video_url=video_url,
                quality=quality,
                output_dir=output_path,
                need_video=need_video,
            )
            audio_cache_file.write_text(json.dumps(asdict(audio), ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info(f"音频下载并缓存成功 ({audio_cache_file})")
            self._emit_event(task_id, "success", status_phase.value, sub="AUDIO_DONE",
                             message=f"音频下载完成：{audio.title}")
            return audio
        except Exception as exc:
            logger.error(f"音频下载失败：{exc}")
            self._handle_exception(task_id, exc)
            raise


    def _get_transcript(
        self,
        downloader: Downloader,
        video_url: str,
        audio_file: str,
        transcript_cache_file: Path,
        status_phase: TaskStatus,
        task_id: Optional[str] = None,
        duration: float = 0,
    ) -> TranscriptResult | None:
        """
        优先获取平台字幕，没有则 fallback 到音频转写

        :param downloader: 下载器实例
        :param video_url: 视频链接
        :param audio_file: 音频文件路径（用于 fallback 转写）
        :param transcript_cache_file: 缓存文件路径
        :param status_phase: 状态枚举
        :param task_id: 任务 ID
        :param duration: 音频时长（秒），用于转写引擎容量预检
        :return: TranscriptResult 对象
        """
        self._update_status(task_id, status_phase)

        # 已有缓存（存在且非空、内容完整）才复用
        if transcript_cache_file.exists():
            logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
            cached = _load_transcript_cache(transcript_cache_file)
            if cached is not None:
                self._emit_event(task_id, "info", status_phase.value, sub="TRANSCRIPT_DONE",
                                 message=f"命中文字缓存（{len(cached.segments)} 段），跳过转录")
                return cached

        # 1. 先尝试获取平台字幕
        logger.info("尝试获取平台字幕...")
        try:
            transcript = downloader.download_subtitles(video_url)
            if transcript and transcript.segments:
                logger.info(f"成功获取平台字幕，共 {len(transcript.segments)} 段")
                # 缓存结果
                transcript_cache_file.write_text(
                    json.dumps(asdict(transcript), ensure_ascii=False, indent=2),
                    encoding="utf-8"
                )
                return transcript
            else:
                logger.info("平台无可用字幕，将使用音频转写")
        except Exception as e:
            logger.warning(f"获取平台字幕失败: {e}，将使用音频转写")

        # 2. Fallback 到音频转写
        return self._transcribe_audio(
            audio_file=audio_file,
            transcript_cache_file=transcript_cache_file,
            status_phase=status_phase,
            duration=duration,
        )

    def _ensure_transcriber_capacity(self, audio_file: str, duration: float = 0) -> None:
        """在线转写引擎的容量预检（当前只对 Groq 的单文件 18MB 限制生效）。

        超过上限时在调用引擎之前就失败，并给出「改用本地 Whisper / 必剪」的
        中文建议，避免用户对着 Groq 的 413 报错猜原因。
        """
        if self.transcriber_type != "groq":
            return
        limit = int(os.getenv("GROQ_MAX_AUDIO_BYTES", str(18 * 1024 * 1024)))
        actual = 0
        try:
            if audio_file and os.path.exists(audio_file):
                actual = os.path.getsize(audio_file)
        except OSError:
            actual = 0
        # 还没下载到文件时按 64kbps mp3 估算：每秒约 8000 字节
        estimated = int(float(duration or 0) * 8000)
        size = max(actual, estimated)
        if size <= limit:
            return
        raise AudioEngineLimitError(
            f"音频约 {size / (1024 * 1024):.1f}MB，超过 Groq 单文件上限 "
            f"{limit / (1024 * 1024):.0f}MB（时长约 {_fmt_dur(duration)}）"
        )

    def _transcribe_audio(
        self,
        audio_file: str,
        transcript_cache_file: Path,
        status_phase: TaskStatus,
        duration: float = 0,
    ) -> TranscriptResult | None:
        """
        1. 检查转写缓存；若存在则尝试加载，否则调用转写器生成并缓存。
        2. 返回 TranscriptResult 对象

        :param audio_file: 音频文件本地路径
        :param transcript_cache_file: 转写结果缓存路径
        :param status_phase: 对应的状态枚举，如 TaskStatus.TRANSCRIBING
        :param duration: 音频时长（秒），用于在线引擎容量预检
        :return: TranscriptResult 对象
        """
        task_id = transcript_cache_file.stem.split("_")[0]
        self._update_status(task_id, status_phase)

        # 已有缓存（存在且非空、内容完整）才复用；损坏 / 为空则重新转写
        if transcript_cache_file.exists():
            logger.info(f"检测到转写缓存 ({transcript_cache_file})，尝试读取")
            cached = _load_transcript_cache(transcript_cache_file)
            if cached is not None:
                return cached

        # 容量预检：超限的音频不要发给在线引擎（Groq 18MB），直接给中文建议
        self._ensure_transcriber_capacity(audio_file, duration)

        # 调用转写器
        self._emit_event(task_id, "progress", status_phase.value, sub="MODEL_LOADING",
                         message=f"加载转写模型 {self.model_size}（首次会慢一些）")
        try:
            logger.info("开始转写音频")

            # 进度回调：实时更新 progress 字段，每 10% 追加一条日志事件（避免刷屏）
            state = {"last_logged": -10}

            def _on_progress(pct: int, current_sec: float = 0, total_sec: float = 0):
                self._update_status(
                    task_id, status_phase, sub="TRANSCRIBING", progress=pct, append_event=False
                )
                if pct - state["last_logged"] >= 10 or pct >= 100:
                    state["last_logged"] = pct
                    msg = f"转录中… {pct}%"
                    if total_sec > 0:
                        msg += f"（已处理 {_fmt_dur(current_sec)} / 共 {_fmt_dur(total_sec)}）"
                    self._emit_event(
                        task_id, "progress", status_phase.value,
                        sub="TRANSCRIBING", message=msg, progress=pct,
                    )

            language = getattr(self, "language", None)
            call_kwargs = {"file_path": audio_file}
            if language:
                call_kwargs["language"] = language
            try:
                transcript = self.transcriber.transcript(on_progress=_on_progress, **call_kwargs)
            except TypeError:
                # 该转写器（bcut / groq / kuaishou 等）不支持进度回调 / language，
                # 逐级退回普通调用，避免把「不支持参数」误判成转写失败。
                logger.info("当前转写器不支持进度回调或语言参数，使用普通调用")
                try:
                    transcript = self.transcriber.transcript(**call_kwargs)
                except TypeError:
                    transcript = self.transcriber.transcript(file_path=audio_file)

            transcript_cache_file.write_text(json.dumps(asdict(transcript), ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info(f"转写并缓存成功 ({transcript_cache_file})")
            self._emit_event(
                task_id, "success", status_phase.value, sub="TRANSCRIBE_DONE",
                message=f"转录完成，共 {len(transcript.segments) if transcript and transcript.segments else 0} 段",
                progress=100,
            )
            return transcript
        except Exception as exc:
            logger.error(f"音频转写失败：{exc}")
            self._handle_exception(task_id, exc)
            raise

    def _try_build_image_source(
        self,
        downloader: Downloader,
        video_url: Union[str, HttpUrl],
        explicit: bool = False,
    ) -> Optional[AudioDownloadResult]:
        """尝试走图文通道：拿到配图即返回，视频笔记返回 None 交回视频通道。"""
        builder = getattr(downloader, "build_image_source", None)
        if not callable(builder):
            if explicit:
                raise NoteError(
                    code=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.code,
                    message="该平台暂不支持图文模式",
                )
            return None
        logger.info(f"尝试图文通道解析（explicit={explicit}）")
        return builder(str(video_url), explicit=explicit)

    @staticmethod
    def _build_image_transcript(audio_meta: AudioDownloadResult) -> TranscriptResult:
        """把图文正文 + 配图信息组装成 segments（没有时间轴，start 统一为 0）。

        保证 segments 非空：每段正文一条，每张配图一条；两者都没有时给一条兜底文案，
        否则下游 GPT 的 chunk 逻辑会因为空列表直接报错。
        """
        raw_info = audio_meta.raw_info or {}
        desc = str(raw_info.get("description") or "").strip()
        segments: List[TranscriptSegment] = []
        for line in desc.splitlines():
            text = line.strip()
            if text:
                segments.append(TranscriptSegment(start=0, end=0, text=text))
        for idx, _url in enumerate(audio_meta.images or []):
            segments.append(TranscriptSegment(start=0, end=0, text=f"配图 {idx + 1}"))
        if not segments:
            segments.append(TranscriptSegment(start=0, end=0, text="（该图文笔记没有文字正文）"))

        full_text = "\n".join(seg.text for seg in segments)
        return TranscriptResult(
            language="zh",
            full_text=full_text,
            segments=segments,
            raw={"source": "xiaohongshu_images", "images": audio_meta.images or []},
        )

    @staticmethod
    def _proxy_image_url(url: str) -> str:
        """本地图片代理地址：前端直接请求可绕过小红书等站点的 Referer 校验。"""
        return f"/api/image_proxy?url={quote(str(url), safe='')}"

    def _finalize_image_markdown(self, markdown: str, audio_meta: AudioDownloadResult) -> str:
        """图文产物收尾：清掉时间戳/截图标记，追加配图区（保证至少 1 张图）。"""
        text = _CONTENT_MARKER_RE.sub(
            lambda m: f"[{m.group(1) or m.group(3)}:{m.group(2) or m.group(4)}]",
            markdown or "",
        )
        text = _SCREENSHOT_MARKER_RE.sub("", text).rstrip()

        images = list(audio_meta.images or [])
        if not images:
            # 0 图降级：纯文字笔记，不报错也不留空的配图标题
            return text

        truncated = int((audio_meta.raw_info or {}).get("images_truncated") or 0)
        lines = ["", "## 配图", ""]
        for idx, url in enumerate(images):
            lines.append(f"![配图 {idx + 1}]({self._proxy_image_url(url)})")
            lines.append("")
        if truncated:
            lines.append(f"> 本篇笔记共 {len(images) + truncated} 张图，仅保留前 {len(images)} 张。")
        return text + "\n" + "\n".join(lines)

    def _run_density_check(
        self,
        *,
        task_id: str,
        markdown: str,
        transcript: TranscriptResult,
        audio_meta: AudioDownloadResult,
        note_depth: Optional[str] = None,
    ) -> Optional[dict]:
        """出稿后跑一次密度校验；异常与不通过都不影响任务终态。"""
        try:
            transcript_text = str(getattr(transcript, "full_text", "") or "")
            if not transcript_text:
                transcript_text = "\n".join(
                    str(getattr(seg, "text", "") or "") for seg in (transcript.segments or [])
                )
            result = check_note_density(
                markdown,
                transcript_text=transcript_text,
                duration_seconds=float(getattr(audio_meta, "duration", 0) or 0),
                note_depth=note_depth,
                require_quotes=(getattr(audio_meta, "media_type", "video") or "video") != "images",
            )
            try:
                target = NOTE_OUTPUT_DIR / "artifacts" / task_id / "density.json"
                atomic_write_json(target, result)
            except Exception as exc:
                logger.warning(f"密度校验结果落盘失败 (task_id={task_id})：{exc}")
            if not result.get("passed"):
                logger.warning(
                    f"密度校验未通过 (task_id={task_id}, {result.get('violation_count')} 项)："
                    f"{'；'.join((result.get('warnings') or [])[:4])}"
                )
                self._emit_event(
                    task_id, "warning", TaskStatus.SAVING.value,
                    sub="DENSITY_CHECK",
                    message=f"密度校验发现 {result.get('violation_count')} 处问题，已写入 warnings",
                )
            else:
                logger.info(f"密度校验通过 (task_id={task_id})")
            return result
        except Exception as exc:
            logger.warning(f"密度校验执行失败（忽略，不影响笔记）(task_id={task_id})：{exc}")
            return None

    @staticmethod
    def _build_summary_transcript(
        transcript: TranscriptResult,
        verbatim: Optional[dict],
    ) -> TranscriptResult:
        """把书面原文还原成带时间码的转写对象，供第 2 级总结使用。

        书面原文是流水线第一级；笔记只读这一份干净文本，不再重复消费原始转写。
        原文缺失 / 失败时回退原始转写，保证任务不中断。
        """
        if not verbatim or verbatim.get("status") not in ("ok", "partial"):
            return transcript
        markdown = verbatim.get("markdown")
        if not markdown:
            file_path = verbatim.get("file")
            if not file_path:
                return transcript
            try:
                markdown = Path(file_path).read_text(encoding="utf-8")
            except OSError:
                return transcript
        if not markdown or not markdown.strip():
            return transcript

        ts_re = re.compile(r"^\*Content-\[(\d{1,2}:\d{2}(?::\d{2})?)\]\*$")
        heading_re = re.compile(r"^(#{1,6}\s|\*\*.+\*\*$)")
        items: list[tuple[float, str]] = []
        current_ts = 0.0
        for raw_line in markdown.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            match = ts_re.match(line)
            if match:
                parts = [int(part) for part in match.group(1).split(":")]
                if len(parts) == 2:
                    current_ts = parts[0] * 60 + parts[1]
                else:
                    current_ts = parts[0] * 3600 + parts[1] * 60 + parts[2]
                continue
            if heading_re.match(line):
                continue
            items.append((current_ts, line))
        if not items:
            return transcript

        segments: list[TranscriptSegment] = []
        for index, (start, text) in enumerate(items):
            next_start = items[index + 1][0] if index + 1 < len(items) else start
            end = next_start if next_start > start else start + max(1.0, len(text) / 4.0)
            segments.append(TranscriptSegment(start=start, end=end, text=text))
        return TranscriptResult(
            language=transcript.language,
            full_text="\n".join(seg.text for seg in segments),
            segments=segments,
            raw=transcript.raw,
        )

    def _generate_verbatim(
        self,
        *,
        task_id: str,
        transcript: TranscriptResult,
        audio_meta: AudioDownloadResult,
        gpt: GPT,
        summary_markdown: str = "",
    ) -> dict:
        """生成书面原文。任何异常都收敛为 status=failed，绝不向上抛。"""
        enabled = os.getenv("NOTE_VERBATIM_ENABLED", "true").strip().lower()
        if enabled in ("0", "false", "no", "off"):
            return self._verbatim_skipped("disabled", "书面原文已通过 NOTE_VERBATIM_ENABLED 关闭")

        if (getattr(audio_meta, "media_type", "video") or "video") == "images":
            return self._verbatim_skipped("images", "图文笔记本身已是文字，不重复生成书面原文")

        source_text = str(getattr(transcript, "full_text", "") or "")
        if not source_text.strip():
            source_text = "\n".join(
                str(getattr(seg, "text", "") or "") for seg in (transcript.segments or [])
            )
        source_len = len(source_text.strip())
        if source_len < VERBATIM_MIN_SOURCE_CHARS:
            return self._verbatim_skipped(
                "source_too_short", f"转写仅 {source_len} 字，低于 {VERBATIM_MIN_SOURCE_CHARS} 字下限"
            )
        if source_len > VERBATIM_MAX_SOURCE_CHARS:
            return self._verbatim_skipped(
                "over_limit",
                f"转写 {source_len} 字超过 {VERBATIM_MAX_SOURCE_CHARS} 字上限，可调高 VERBATIM_MAX_SOURCE_CHARS",
            )

        try:
            from app.services.long_video.llm import UniversalGPTTextAdapter

            self._update_status(
                task_id, TaskStatus.SUMMARIZING, sub="VERBATIM_CLEANING",
                message="第一步：正在整理书面原文（去口水、补标点、断句分段）",
            )
            self._emit_event(
                task_id, "progress", TaskStatus.SUMMARIZING.value, sub="VERBATIM_CLEANING",
                message="正在按块整理书面原文（去口水、断句、标点与错字修正）",
            )
            generator = VerbatimGenerator(
                llm=UniversalGPTTextAdapter(gpt),
                transcript=transcript,
                title=getattr(audio_meta, "title", "") or "",
                media_type=getattr(audio_meta, "media_type", "video") or "video",
                duration=float(getattr(audio_meta, "duration", 0) or 0),
                chapters=self._long_video_chapters,
                glossary=None,
                task_id=task_id,
                on_stage=lambda current, total: self._emit_event(
                    task_id, "progress", TaskStatus.SUMMARIZING.value,
                    sub="VERBATIM_CLEANING",
                    message=f"正在整理书面原文（{current}/{total} 块）",
                    progress=int(current * 100 / max(1, total)),
                ),
            )
            generated = generator.run()
            file_path = write_verbatim_file(task_id, generated.markdown)
            payload = generated.to_dict(file_path=str(file_path))
            try:
                write_block_artifacts(
                    task_id,
                    blocks=generated.block_artifacts,
                    manifest={
                        "task_id": task_id,
                        "model": generated.model,
                        "status": generated.status,
                        "blocks": generated.blocks,
                        "degraded_blocks": generated.degraded_blocks,
                        "ratio": generated.ratio,
                        "qa": generated.qa,
                    },
                )
            except Exception as exc:
                logger.warning(f"书面原文块产物落盘失败 (task_id={task_id})：{exc}")

            log = logger.info if generated.status == "ok" else logger.warning
            log(
                f"书面原文生成完成 (task_id={task_id}, status={generated.status}, "
                f"{generated.output_chars} 字, ratio={generated.ratio:.2f}, "
                f"8-gram={generated.qa.get('eight_gram')}, blocks={generated.blocks}, "
                f"degraded={generated.degraded_blocks})"
            )
            self._emit_event(
                task_id,
                "success" if generated.status == "ok" else "warning",
                TaskStatus.SUMMARIZING.value,
                sub="VERBATIM_DONE",
                message=(
                    f"书面原文生成完成（{generated.output_chars} 字，保留率 {generated.ratio:.0%}）"
                    if generated.status == "ok"
                    else f"书面原文部分段落降级（{len(generated.degraded_blocks)} 块已轻度清洗兜底）"
                ),
            )
            return payload
        except Exception as exc:
            logger.error(f"书面原文生成失败 (task_id={task_id})：{exc}", exc_info=True)
            self._emit_event(
                task_id, "warning", TaskStatus.SUMMARIZING.value, sub="VERBATIM_FAILED",
                message="书面原文生成失败，总结不受影响；可在阅读页单独重试",
            )
            return {
                "schema": "pageboy.verbatim/v1",
                "status": "failed",
                "markdown": None,
                "file": "",
                "source_chars": source_len,
                "output_chars": 0,
                "ratio": 0.0,
                "blocks": 0,
                "chapters": 0,
                "degraded_blocks": [],
                "dropped": {},
                "model": getattr(gpt, "model", None) or "",
                "prompt_version": VERBATIM_PROMPT_VERSION,
                "duration_ms": 0,
                "qa": {"warnings": [str(exc)]},
                "error": str(exc),
                "retryable": True,
            }

    @staticmethod
    def _verbatim_skipped(reason: str, message: str) -> dict:
        return {
            "schema": "pageboy.verbatim/v1",
            "status": "skipped",
            "reason": reason,
            "message": message,
            "markdown": None,
            "file": "",
            "source_chars": 0,
            "output_chars": 0,
            "ratio": 0.0,
            "blocks": 0,
            "chapters": 0,
            "degraded_blocks": [],
            "dropped": {},
            "model": "",
            "prompt_version": VERBATIM_PROMPT_VERSION,
            "duration_ms": 0,
            "qa": {"warnings": [message]},
            "error": None,
            "retryable": False,
        }

    def _summarize_text(
        self,
        audio_meta: AudioDownloadResult,
        transcript: TranscriptResult,
        gpt: GPT,
        markdown_cache_file: Path,
        link: bool,
        screenshot: bool,
        formats: List[str],
        style: Optional[str],
        note_type: Optional[str],
        note_style_type: Optional[str],
        note_depth: Optional[str],
        extras: Optional[str],
        video_img_urls: List[str],
        quality_tier: Optional[str] = None,
        images: Optional[List[str]] = None,
        screenshot_quota: int = 0,
    ) -> str | None:
        """
        调用 GPT 对转写结果进行总结，生成 Markdown 文本并缓存。

        长视频（或显式指定质量档位）走分层摘要流水线：
        章节规划 → 章节要点卡 → 全局主线 → 七段式成稿；
        短视频保持原有一次性总结 + 分片合并逻辑不变。

        :param audio_meta: AudioDownloadResult 元信息
        :param transcript: TranscriptResult 转写结果
        :param gpt: GPT 实例
        :param markdown_cache_file: Markdown 缓存路径
        :param link: 是否在笔记中插入链接
        :param screenshot: 是否在笔记中生成截图占位
        :param formats: 包含 'link' 或 'screenshot' 的列表
        :param style: GPT 输出风格（旧参数）
        :param note_type: 内容形态 video / audio / images（透传给 Prompt，避免措辞错位）
        :param note_style_type: 笔记类型（V2）
        :param note_depth: 笔记深度（V2）
        :param extras: GPT 额外参数
        :param quality_tier: 质量档位 economy / standard / fine（空则按视频长度自动判断）
        :param images: 图文笔记的配图地址
        :return: 生成的 Markdown 字符串
        """
        # markdown_cache_file 形如 {task_id}_markdown.md，stem 是 "{task_id}_markdown"，
        # 必须去掉后缀才是真正的 task_id（否则状态会写到 _markdown.status.json 去）
        task_id = markdown_cache_file.stem.replace("_markdown", "")
        self._update_status(task_id, TaskStatus.SUMMARIZING, sub="LLM_CALLING",
                            media_type=note_type)

        model_name_display = getattr(gpt, "model", None) or "LLM"
        is_images = (note_type or "") == "images"
        if is_images:
            # 图文没有时间轴与视频帧：即使用户勾了跳转/截图也不让模型产出标记
            formats = []
            link = False
            screenshot = False

        # 流式输出准备：正文实时推前端（内存），同时 append 方式节流落盘
        stream_file = NOTE_OUTPUT_DIR / f"{task_id}.stream.md"
        try:
            stream_file.unlink(missing_ok=True)  # 重试时清掉旧的，避免内容叠加
        except OSError:
            pass
        on_chunk, flush_stream = _create_stream_sink(task_id, stream_file)

        # 统一两级串行链路：不再按 25 分钟 / 12000 字硬切两套产品。
        # 旧长视频分层代码冻结保留，仅显式开启 PAGEBOY_LEGACY_LONG_VIDEO=1 时回滚。
        legacy = os.getenv("PAGEBOY_LEGACY_LONG_VIDEO", "0").strip().lower() in ("1", "true", "yes")
        use_long_video = (
            self._should_use_long_pipeline(transcript, audio_meta, quality_tier)
            if legacy else False
        )

        try:
            if use_long_video:
                # 长视频 P1：类型 / 深度同样生效，旧 style 走同一套映射与默认深度
                long_note_style_type, long_note_depth = resolve_note_style(
                    note_type=note_style_type, note_depth=note_depth, style=style
                )
                markdown = self._summarize_long_video(
                    audio_meta=audio_meta,
                    transcript=transcript,
                    gpt=gpt,
                    task_id=task_id,
                    quality_tier=quality_tier,
                    link=link,
                    formats=formats,
                    on_chunk=on_chunk,
                    note_style_type=long_note_style_type,
                    note_depth=long_note_depth,
                    screenshot_quota=screenshot_quota if screenshot else 0,
                )
            else:
                # V2：解析类型 + 深度；关闭 feature flag 时保持旧 style 路径
                resolved_note_style_type = None
                resolved_note_depth = None
                if note_style_v2_enabled():
                    resolved_note_style_type, resolved_note_depth = resolve_note_style(
                        note_type=note_style_type, note_depth=note_depth, style=style
                    )
                    logger.info(
                        "笔记类型/深度解析：type=%s, depth=%s%s",
                        resolved_note_style_type,
                        resolved_note_depth,
                        f"（旧 style={style}）" if style else "",
                    )
                source = GPTSource(
                    title=audio_meta.title,
                    segment=transcript.segments,
                    tags=audio_meta.raw_info.get("tags", []),
                    screenshot=screenshot,
                    video_img_urls=video_img_urls,
                    link=link,
                    _format=formats,
                    style=style,
                    note_type=note_type,
                    note_style_type=resolved_note_style_type,
                    note_depth=resolved_note_depth,
                    extras=extras,
                    checkpoint_key=task_id,
                    images=images or [],
                    unified=True,
                )
                stream_enabled = _supports_stream(gpt)
                if stream_enabled:
                    self._emit_event(
                        task_id, "progress", TaskStatus.SUMMARIZING.value, sub="LLM_CALLING",
                        message=f"调用模型 {model_name_display} 生成笔记（内容会实时显示）",
                    )
                else:
                    self._emit_event(
                        task_id, "progress", TaskStatus.SUMMARIZING.value, sub="LLM_CALLING",
                        message=f"调用模型 {model_name_display} 生成笔记（长视频可能需要几分钟）",
                    )
                markdown = gpt.summarize(source, on_chunk=on_chunk) if stream_enabled else gpt.summarize(source)

            # 空内容守卫：模型返回空笔记不得静默记成功（2026-12-31 实机 bug：
            # 免费思考型模型偶发 content 为空，管线没检查 → 0 字笔记标 SUCCESS）。
            # 空内容 = 本次生成失败 → 抛错走 FAILED，用户可重试或换模型。
            if not (markdown or "").strip():
                raise RuntimeError(
                    "模型返回了空笔记（常见于免费模型限流或思考型模型只输出思考链）："
                    "请点「重试」再来一次，或到「设置 → 模型供应商」换个模型"
                )

            flush_stream()
            markdown_cache_file.write_text(markdown, encoding="utf-8")
            logger.info(f"GPT 总结并缓存成功 ({markdown_cache_file})")
            self._emit_event(
                task_id, "success", TaskStatus.SUMMARIZING.value, sub="SUMMARIZE_DONE",
                message=f"笔记生成完成（{len(markdown or '')} 字符）",
            )
            # 成功：清理临时流式文件（失败时保留，方便排查断点）
            try:
                stream_file.unlink(missing_ok=True)
            except OSError:
                pass
            return markdown
        except Exception as exc:
            flush_stream()  # 尽量保住已经生成的内容
            logger.error(f"GPT 总结失败：{exc}")
            self._handle_exception(task_id, exc)
            raise

    @staticmethod
    def _should_use_long_pipeline(
        transcript: TranscriptResult,
        audio_meta: AudioDownloadResult,
        quality_tier: Optional[str],
    ) -> bool:
        """判断是否走长视频分层摘要。

        - 显式指定质量档位（非 auto）时强制使用，方便用户/测试按档位验证
        - 否则按时长或转写字符数触发，阈值可用环境变量调整
        """
        enabled = os.getenv("LONG_VIDEO_PIPELINE_ENABLED", "true").strip().lower()
        if enabled in ("0", "false", "no", "off"):
            return False

        raw_tier = str(quality_tier or "").strip().lower()
        explicit_tiers = {
            "economy", "cheap", "standard", "normal", "fine", "detailed",
            "省钱", "标准", "精细",
        }
        if raw_tier in explicit_tiers:
            return True

        segments = transcript.segments or []
        duration = float(getattr(audio_meta, "duration", 0) or 0)
        if duration <= 0 and segments:
            duration = max(float(getattr(seg, "end", 0) or 0) for seg in segments)
        chars = len(getattr(transcript, "full_text", "") or "")

        min_seconds = int(os.getenv("LONG_VIDEO_MIN_SECONDS", "1500"))
        min_chars = int(os.getenv("LONG_VIDEO_MIN_CHARS", "12000"))
        return duration >= min_seconds or chars >= min_chars

    def _summarize_long_video(
        self,
        audio_meta: AudioDownloadResult,
        transcript: TranscriptResult,
        gpt: GPT,
        task_id: str,
        quality_tier: Optional[str],
        link: bool,
        formats: List[str],
        on_chunk,
        note_style_type: Optional[str] = None,
        note_depth: Optional[str] = None,
        screenshot_quota: int = 0,
    ) -> str:
        """执行长视频分层摘要，并把结构化中间产物落到任务 artifacts 目录。"""
        from app.services.long_video.artifacts import ArtifactStore
        from app.services.long_video.llm import UniversalGPTTextAdapter
        from app.services.long_video.pipeline import LongVideoNotePipeline
        from app.services.long_video.quality import get_quality_profile

        profile = get_quality_profile(quality_tier)
        self._emit_event(
            task_id, "progress", TaskStatus.SUMMARIZING.value, sub="CHAPTER_PLANNING",
            message=f"长视频分层摘要（{profile.label}档）：先规划章节，再逐章生成要点卡",
        )

        pipeline = LongVideoNotePipeline(
            llm=UniversalGPTTextAdapter(gpt),
            store=ArtifactStore(NOTE_OUTPUT_DIR, task_id),
            profile=profile,
            title=audio_meta.title or "",
            max_request_bytes=int(
                getattr(gpt, "max_request_bytes", 45 * 1024 * 1024) or 45 * 1024 * 1024
            ),
            # 同一 task_id 重试时复用已成功产物，只重跑失败/缺失章节
            rerun_failed=True,
            include_content_markers=bool(link or "link" in (formats or [])),
            note_style_type=note_style_type,
            note_depth=note_depth,
            screenshot_quota=screenshot_quota,
            on_chunk=on_chunk,
            on_stage=lambda stage, message, progress: self._emit_long_stage(
                task_id, stage, message, progress
            ),
        )
        result = pipeline.run(transcript=transcript, duration=float(audio_meta.duration or 0))
        # 书面原文复用同一套章节边界，保证两份产物的章标题完全一致
        self._long_video_chapters = list(getattr(result.outline, "chapters", []) or [])
        total_chapters = max(1, len(result.outline.chapters))
        failed_ratio = len(result.failed_chapters) / total_chapters
        self._long_video_degradation = (
            {
                "warnings": list(result.warnings),
                "failed_chapters": list(result.failed_chapters),
                "total_chapters": total_chapters,
                "failed_ratio": failed_ratio,
            }
            if result.warnings
            else None
        )
        logger.info(
            f"长视频分层摘要完成 (task_id={task_id}, tier={profile.tier.value}, "
            f"章节={len(result.outline.chapters)}, 失败章节={result.failed_chapters}, "
            f"LLM 调用={result.llm_calls}, artifacts={result.artifacts_dir})"
        )
        if result.warnings:
            # 不能静默：日志、任务事件、状态文件三处都要能看到缺口
            logger.warning(
                f"长视频分层摘要存在降级 (task_id={task_id})："
                f"失败章节={result.failed_chapters}（{failed_ratio:.0%}）"
            )
            for warning in result.warnings:
                logger.warning(f"[long_video] {warning}")
            if result.failed_chapters:
                reason = first_failure_reason(result.warnings)
                message = (
                    f"本篇有 {len(result.failed_chapters)} 章未生成完整"
                    f"（第 {'、'.join(str(index) for index in result.failed_chapters)} 章），"
                    "正文对应位置已标注「本章摘要生成失败」，可回看原片或只重跑失败章节"
                    + (f"；首个失败原因：{reason}" if reason else "")
                )
                sub = "CHAPTERS_INCOMPLETE"
            else:
                message = "；".join(result.warnings)
                sub = "NOTE_DEGRADED"
            self._emit_event(
                task_id, "warning", TaskStatus.SUMMARIZING.value,
                sub=sub,
                message=message,
            )
        return result.markdown

    def _emit_long_stage(
        self,
        task_id: str,
        stage: str,
        message: str,
        progress: Optional[int],
    ) -> None:
        """把流水线阶段映射成前端认识的 sub，并推送进度事件。"""
        from app.services.long_video.types import (
            STAGE_ASSEMBLE,
            STAGE_BODY,
            STAGE_CARDS,
            STAGE_COMPOSE,
            STAGE_OUTLINE,
            STAGE_QA,
            STAGE_THREADS,
        )

        sub_map = {
            STAGE_OUTLINE: "CHAPTER_PLANNING",
            STAGE_CARDS: "CHAPTER_CARDS",
            STAGE_THREADS: "THREADS_MERGING",
            STAGE_COMPOSE: "NOTE_COMPOSING",
            STAGE_BODY: "NOTE_COMPOSING",
            STAGE_ASSEMBLE: "NOTE_COMPOSING",
            STAGE_QA: "QUALITY_CHECKING",
        }
        sub = sub_map.get(stage, "LLM_CALLING")
        if progress is not None:
            self._update_status(
                task_id, TaskStatus.SUMMARIZING, sub=sub, progress=progress, append_event=False
            )
        self._emit_event(
            task_id, "progress", TaskStatus.SUMMARIZING.value,
            sub=sub, message=message, progress=progress,
        )

    def _post_process_markdown(
        self,
        markdown: str,
        video_path: Optional[Path],
        formats: List[str],
        audio_meta: AudioDownloadResult,
        platform: str,
        media_type: str = "video",
        task_id: Optional[str] = None,
        screenshot_limit: Optional[int] = None,
        screenshot_fallback_reason: str = "",
    ) -> str:
        """
        对生成的 Markdown 做后期处理：插入截图和/或插入链接。

        :param markdown: 原始 Markdown 字符串
        :param video_path: 本地视频路径（可为 None）
        :param formats: 包含 'link' 或 'screenshot' 的列表
        :param audio_meta: AudioDownloadResult 元信息，用于链接替换
        :param platform: 平台标识，用于链接替换
        :param media_type: 内容形态；纯音频时跳过截图（没有视频帧可截）
        :param task_id: 任务 ID，截图按 static/screenshots/{task_id}/ 隔离
        :param screenshot_limit: 整篇截图上限，与提示词配额一致
        :param screenshot_fallback_reason: 截图被跳过的可读原因（模型不支持图片等）
        :return: 处理后的 Markdown 字符串
        """
        effective_formats = list(formats or [])
        if media_type == "audio" and "screenshot" in effective_formats:
            # 播客没有画面：用户勾了截图也只能忽略，不能让流程失败
            logger.info("纯音频内容跳过截图插入")
            effective_formats = [f for f in effective_formats if f != "screenshot"]

        if "screenshot" in effective_formats:
            # 先按配额截断，模型多写的标记不会突破上限；未传配额时保持旧调用行为
            if screenshot_limit is not None:
                markdown = enforce_screenshot_limit(markdown, screenshot_limit)
            if video_path:
                try:
                    markdown = self._insert_screenshots(markdown, video_path, task_id=task_id)
                except Exception as exc:
                    logger.warning(f"截图插入失败，保留占位块：{exc}")
                    markdown = self._replace_screenshot_markers(markdown, "截图处理失败")
            else:
                reason = screenshot_fallback_reason or "本地视频不可用"
                logger.warning(f"没有可用的本地视频，截图改为占位块：{reason}")
                markdown = self._replace_screenshot_markers(markdown, reason)

        if "link" in effective_formats:
            try:
                markdown = replace_content_markers(markdown, video_id=audio_meta.video_id, platform=platform)
            except Exception as e:
                logger.warning(f"链接插入失败，跳过该步骤：{e}")

        return markdown

    @staticmethod
    def _screenshot_placeholder(timestamp: int, reason: str) -> str:
        """截图失败占位块：不留下破图，也不丢整篇笔记。"""
        hours, remainder = divmod(max(0, int(timestamp)), 3600)
        minutes, seconds = divmod(remainder, 60)
        label = (
            f"{hours}:{minutes:02d}:{seconds:02d}"
            if hours
            else f"{minutes:02d}:{seconds:02d}"
        )
        detail = f"（{reason}）" if reason else ""
        return f"> **截图生成失败**（{label}）{detail}：该时间点的画面未能提取，可回看原片。"

    def _replace_screenshot_markers(self, markdown: str, reason: str) -> str:
        """把所有截图标记替换成占位块。"""
        matches = extract_screenshot_timestamps(markdown)
        for marker, ts in matches:
            markdown = markdown.replace(
                marker, self._screenshot_placeholder(ts, reason), 1
            )
        return markdown

    def _insert_screenshots(
        self, markdown: str, video_path: Path, task_id: Optional[str] = None
    ) -> str:
        """
        扫描 Markdown 文本中所有 Screenshot 标记，并替换为实际生成的截图链接。

        单张截图失败只替换成占位块，绝不返回 None、不丢整篇笔记；
        所有截图都失败时保留占位块并记 warning。

        :param markdown: 含有 *Screenshot-mm:ss 或 Screenshot-[mm:ss] 标记的 Markdown 文本
        :param video_path: 本地视频文件路径
        :param task_id: 任务 ID，截图落到 static/screenshots/{task_id}/screenshot_XXX.jpg
        :return: 替换后的 Markdown 字符串
        """
        task_id = task_id or self._task_id
        matches: List[Tuple[str, int]] = extract_screenshot_timestamps(markdown)
        if not matches:
            return markdown

        succeeded = 0
        failed = 0
        for idx, (marker, ts) in enumerate(matches):
            try:
                img_path = generate_screenshot(
                    str(video_path), str(IMAGE_OUTPUT_DIR), ts, idx, task_id=task_id
                )
                filename = Path(img_path).name
                # 构建前端可访问的 URL，例如 /static/screenshots/{task_id}/screenshot_000.jpg
                if task_id:
                    img_url = f"{IMAGE_BASE_URL.rstrip('/')}/{task_id}/{filename}"
                else:
                    img_url = f"{IMAGE_BASE_URL.rstrip('/')}/{filename}"
                markdown = markdown.replace(marker, f"![]({img_url})", 1)
                succeeded += 1
            except Exception as exc:
                failed += 1
                logger.warning(f"生成截图失败，使用占位块 (timestamp={ts})：{exc}")
                markdown = markdown.replace(
                    marker, self._screenshot_placeholder(ts, "画面提取失败"), 1
                )

        if failed and not succeeded:
            logger.warning(
                f"全部截图生成失败（{failed} 张），已写入占位块 (task_id={task_id})"
            )
        elif failed:
            logger.warning(f"部分截图生成失败：成功 {succeeded} 张，失败 {failed} 张 (task_id={task_id})")
        return markdown

    @staticmethod
    def _extract_screenshot_timestamps(markdown: str) -> List[Tuple[str, int]]:
        """
        从 Markdown 文本中提取所有 '*Screenshot-mm:ss' 或 'Screenshot-[mm:ss]' 标记，
        返回 [(原始标记文本, 时间戳秒数), ...] 列表。

        :param markdown: 原始 Markdown 文本
        :return: 标记与对应时间戳秒数的列表
        """
        return extract_screenshot_timestamps(markdown)

    def _save_metadata(self, video_id: str, platform: str, task_id: str) -> None:
        """
        将生成的笔记任务记录插入数据库

        :param video_id: 视频 ID
        :param platform: 平台标识
        :param task_id: 任务 ID
        """
        try:
            insert_video_task(video_id=video_id, platform=platform, task_id=task_id)
            logger.info(f"已保存任务记录到数据库 (video_id={video_id}, platform={platform}, task_id={task_id})")
        except Exception as e:
            logger.error(f"保存任务记录失败：{e}")
