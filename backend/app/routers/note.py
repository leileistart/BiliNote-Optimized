# app/routers/note.py
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, BackgroundTasks, UploadFile, File
from pydantic import BaseModel, field_validator

from app.db import task_dao
from app.db.document_dao import upsert_document_from_note
from app.enmus.exception import NoteErrorEnum
from app.enmus.note_enums import DownloadQuality
from app.exceptions.note import NoteError
from app.gpt.note_style import resolve_note_style
from app.services.note import NoteGenerator, logger
from app.services.task_event_bus import TaskEventBus
from app.services.task_run_registry import task_run_registry
from app.services.task_serial_executor import task_serial_executor
from app.services.task_storage import cleanup_task
from app.utils.response import ResponseWrapper as R
from app.utils.url_parser import detect_platform, extract_video_id, extract_video_url_from_text
from app.validators.video_url_validator import is_supported_video_url
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse
import httpx
from app.enmus.task_status_enums import ACTIVE_STATUSES, TaskStatus

# from app.services.downloader import download_raw_audio
# from app.services.whisperer import transcribe_audio

router = APIRouter()


class RecordRequest(BaseModel):
    video_id: str
    platform: str


class VideoRequest(BaseModel):
    video_url: str
    platform: str
    quality: DownloadQuality
    screenshot: Optional[bool] = False
    link: Optional[bool] = False
    model_name: str
    provider_id: str
    task_id: Optional[str] = None
    format: Optional[list] = []
    style: str = None
    # 笔记类型 / 深度（P0）：7 种类型 × 3 档深度，未传时按旧 style 映射。
    # 与下面的内容形态 note_type 是两条不同的轴：这里是 general/article/decision/...，
    # 那里是 video/images；合并两条线时把「笔记类型」收敛到 note_style_type。
    note_style_type: Optional[str] = None
    note_depth: Optional[str] = None
    extras: Optional[str]=None
    video_understanding: Optional[bool] = False
    video_interval: Optional[int] = 0
    grid_size: Optional[list] = []
    # 长视频分层摘要质量档位：economy(省钱) / standard(标准) / fine(精细)。
    # 留空时由后端按视频时长自动判断；短视频仍走原有一次性总结。
    quality_tier: Optional[str] = None
    # 内容形态：null(自动识别) / "video"(视频) / "images"(图文)。
    # 目前只有小红书有图文通道；留空时由下载器按笔记页判断是视频还是图文。
    note_type: Optional[str] = None
    # 客户端（如浏览器插件）已经在用户浏览器里抓到字幕，直接传给后端复用，
    # 跳过 download_subtitles 和音频转写。形如：
    #   {"language": "zh", "full_text": "...", "segments": [{"start","end","text"}, ...]}
    prefetched_transcript: Optional[dict] = None
    # 失败卡重试：用 CPU 继续（仅在本地 Whisper 引擎生效，在线引擎忽略）
    force_cpu: Optional[bool] = False
    # 失败卡重试：从头重来（清掉音频 / 转写 / 草稿缓存后重新跑一遍）
    fresh: Optional[bool] = False
    # 单任务转写策略（工作台 / 生成页的高级选项）。留空表示跟随全局「音频转写配置」。
    #   transcriber_type: fast-whisper / mlx-whisper / bcut / kuaishou / groq
    #   whisper_model_size: tiny / base / small / medium / large / large-v3 ...
    #   whisper_device: auto（默认）/ cpu / cuda（仅本地 whisper 生效）
    #   language: auto（默认）/ zh / en / ja ...（仅本地 whisper 生效）
    transcriber_type: Optional[str] = None
    whisper_model_size: Optional[str] = None
    whisper_device: Optional[str] = None
    language: Optional[str] = None

    @field_validator("transcriber_type")
    def validate_transcriber_type(cls, v):
        if v is None:
            return None
        value = str(v).strip().lower()
        if not value:
            return None
        allowed = {"fast-whisper", "mlx-whisper", "bcut", "kuaishou", "groq"}
        if value not in allowed:
            raise ValueError(f"不支持的转写引擎：{v}（可选：{', '.join(sorted(allowed))}）")
        return value

    @field_validator("whisper_model_size")
    def validate_whisper_model_size(cls, v):
        if v is None:
            return None
        value = str(v).strip()
        return value or None

    @field_validator("whisper_device")
    def validate_whisper_device(cls, v):
        if v is None:
            return None
        value = str(v).strip().lower()
        if not value:
            return None
        if value not in ("auto", "cpu", "cuda"):
            raise ValueError("whisper_device 只支持 auto / cpu / cuda")
        return value

    @field_validator("language")
    def validate_language(cls, v):
        if v is None:
            return None
        value = str(v).strip()
        if not value or value.lower() == "auto":
            return None
        if not re.fullmatch(r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*", value):
            raise ValueError(f"不支持的语言代码：{v}（例如 zh / en / ja / zh-CN）")
        return value

    @field_validator("note_type")
    def validate_note_type(cls, v):
        if v is None:
            return v
        value = str(v).strip().lower()
        if value not in ("video", "images"):
            raise ValueError("note_type 只支持 null / video / images")
        return value

    @field_validator("video_url", mode="before")
    def extract_video_url(cls, v):
        # 兼容 App 分享文案 / 浏览器地址栏整段复制：先抽出真实链接再校验
        return extract_video_url_from_text(str(v))

    @field_validator("video_url")
    def validate_supported_url(cls, v):
        url = str(v)
        parsed = urlparse(url)
        if parsed.scheme in ("http", "https"):
            # 是网络链接，继续用原有平台校验
            if not is_supported_video_url(url):
                raise NoteError(code=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.code,
                                message=NoteErrorEnum.PLATFORM_NOT_SUPPORTED.message)

        return v


NOTE_OUTPUT_DIR = os.getenv("NOTE_OUTPUT_DIR", "note_results")
UPLOAD_DIR = "uploads"

# 失败重试时「从头重来」需要清掉的中间产物（不动最终结果与上传源文件）。
_TASK_CACHE_SUFFIXES = (
    "_audio.json",
    "_transcript.json",
    "_markdown.md",
    ".stream.md",
    ".gpt.checkpoint.json",
)


def _safe_task_name(task_id: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]", "_", str(task_id or "task"))


def _artifact_summary(task_id: str) -> dict:
    """失败卡「已经保留了什么」的数据源；实现放在 task_storage，任务接口共用。"""
    from app.services.task_storage import artifact_summary

    return artifact_summary(task_id, root=NOTE_OUTPUT_DIR)


def _reset_task_caches(task_id: str) -> None:
    """「从头重来」：删掉中间产物与旧日志，让本次重试重新下载 / 转写 / 总结。"""
    root = Path(NOTE_OUTPUT_DIR)
    for suffix in _TASK_CACHE_SUFFIXES:
        try:
            (root / f"{task_id}{suffix}").unlink(missing_ok=True)
        except OSError as exc:
            logger.warning(f"清理任务缓存失败 {task_id}{suffix}: {exc}")
    # 旧状态文件里的 events 也要清掉，否则「从头重来」后的执行日志仍混着上次的报错
    try:
        (root / f"{task_id}.status.json").unlink(missing_ok=True)
    except OSError as exc:
        logger.warning(f"清理旧状态文件失败 {task_id}: {exc}")
    shutil.rmtree(root / "artifacts" / _safe_task_name(task_id), ignore_errors=True)
    # FR-20：「从头重来」视为 fresh，连 24h 字幕缓存一并绕过（删除后本次会重新拉取）
    _reset_subtitle_cache(task_id)


def _reset_subtitle_cache(task_id: str) -> None:
    """删除该任务对应视频的 24h 字幕缓存（fresh=True 语义）。"""
    try:
        record = task_dao.get_task(task_id, include_params=True)
        if not record:
            return
        platform = str(record.get("platform") or "").strip().lower()
        video_id = str(record.get("video_id") or "").strip()
        if not platform or not video_id:
            return
        from app.downloaders.subtitle_engine import _cache_path

        path = _cache_path(platform, video_id)
        if path.exists():
            path.unlink(missing_ok=True)
            logger.info(f"已清除字幕缓存（fresh 重跑）：{path}")
    except Exception as exc:
        logger.warning(f"清除字幕缓存失败（不影响重试）task_id={task_id}: {exc}")


# 终态阶段：失败时用它之前的 phase 判断「卡在哪一步」
_FINISHED_PHASES = {
    TaskStatus.SUCCESS.value,
    TaskStatus.FAILED.value,
    TaskStatus.INTERRUPTED.value,
    TaskStatus.CANCELLED.value,
}


def _resolved_phase(status_content: dict, status: str) -> str:
    """失败 / 中断时回退到最后一个业务阶段，供前端渲染失败卡第一步。"""
    if status not in (TaskStatus.FAILED.value, TaskStatus.INTERRUPTED.value):
        return status
    events = status_content.get("events")
    if isinstance(events, list):
        for event in reversed(events):
            if not isinstance(event, dict):
                continue
            phase = str(event.get("phase") or "")
            if phase and phase not in _FINISHED_PHASES:
                return phase
    explicit = str(status_content.get("phase") or "")
    return explicit or status

# 图片代理白名单：域名 -> 拉图时需要带的 Referer。
# 只放行这些图片 CDN，避免 /api/image_proxy 变成可访问任意地址的开放代理。
IMAGE_PROXY_REFERERS = {
    "hdslb.com": "https://www.bilibili.com/",
    "bilibili.com": "https://www.bilibili.com/",
    "xhscdn.com": "https://www.xiaohongshu.com/",
    "xiaohongshu.com": "https://www.xiaohongshu.com/",
    "xyzcdn.net": "https://www.xiaoyuzhoufm.com/",
    "xiaoyuzhoufm.com": "https://www.xiaoyuzhoufm.com/",
    "ytimg.com": "https://www.youtube.com/",
    "douyinpic.com": "https://www.douyin.com/",
    "douyinstatic.com": "https://www.douyin.com/",
    "kuaishou.com": "https://www.kuaishou.com/",
}


def get_image_proxy_referer(url: str) -> Optional[str]:
    """按来源域名返回 Referer；不在白名单内返回 None（调用方应拒绝）。"""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    for suffix, referer in IMAGE_PROXY_REFERERS.items():
        if host == suffix or host.endswith("." + suffix):
            return referer
    return None


def _task_params_snapshot(data: VideoRequest, extras_check_result=None) -> dict:
    """任务参数快照：只存生成所需参数，不包含任何 API Key / 字幕全文。

    重试接口直接回放这份快照；prefetched_transcript 不落库（体积大），
    重试时会命中已写入的转写缓存文件。
    """
    quality = data.quality.value if hasattr(data.quality, "value") else str(data.quality)
    return {
        "video_url": data.video_url,
        "platform": data.platform,
        "quality": quality,
        "screenshot": bool(data.screenshot),
        "link": bool(data.link),
        "model_name": data.model_name,
        "provider_id": data.provider_id,
        "format": list(data.format or []),
        "style": data.style,
        "note_type": data.note_type,
        "note_style_type": data.note_style_type,
        "note_depth": data.note_depth,
        "extras": data.extras,
        # FR-21：extras 快照留痕（level / 命中的冲突与警告），事后可复盘
        "extras_check": (
            {
                "level": extras_check_result.level,
                "violations": extras_check_result.violations,
                "conflicts": extras_check_result.conflicts,
                "warnings": extras_check_result.warnings,
            }
            if extras_check_result
            else None
        ),
        "video_understanding": bool(data.video_understanding),
        "video_interval": data.video_interval or 0,
        "grid_size": list(data.grid_size or []),
        # 单任务转写策略：重试（/api/tasks/{id}/retry）直接回放这份快照
        "transcriber_type": data.transcriber_type,
        "whisper_model_size": data.whisper_model_size,
        "whisper_device": data.whisper_device,
        "language": data.language,
    }


def _persist_prefetched_transcript(task_id: str, transcript: dict) -> None:
    """把客户端预取的字幕写到 NoteGenerator 期望的转写缓存文件里。

    NoteGenerator.generate 会优先读 <task_id>_transcript.json，命中即跳过 download_subtitles
    与音频转写流程。要求字段：language(可空)/full_text/segments[{start,end,text}]
    """
    segments = transcript.get("segments") or []
    cleaned_segments = []
    for s in segments:
        text = (s.get("text") or "").strip()
        if not text:
            continue
        cleaned_segments.append({
            "start": float(s.get("start", 0)),
            "end": float(s.get("end", 0)),
            "text": text,
        })
    if not cleaned_segments:
        raise ValueError("prefetched_transcript 没有可用的 segments")

    full_text = transcript.get("full_text") or " ".join(s["text"] for s in cleaned_segments)
    payload = {
        "language": transcript.get("language") or "zh",
        "full_text": full_text,
        "segments": cleaned_segments,
    }

    os.makedirs(NOTE_OUTPUT_DIR, exist_ok=True)
    target = os.path.join(NOTE_OUTPUT_DIR, f"{task_id}_transcript.json")
    with open(target, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    logger.info(f"已写入客户端预取字幕缓存: {target} ({len(cleaned_segments)} 段)")


def run_note_task(task_id: str, video_url: str, platform: str, quality: DownloadQuality,
                  link: bool = False, screenshot: bool = False, model_name: str = None, provider_id: str = None,
                  _format: list = None, style: str = None, extras: str = None, video_understanding: bool = False,
                  video_interval=0, grid_size=[], quality_tier: str = None,
                  note_type: str = None, note_style_type: str = None, note_depth: str = None,
                  force_cpu: bool = False, transcriber_type: str = None,
                  whisper_model_size: str = None, whisper_device: str = None, language: str = None,
                  output_mode: str = None
                  ):

    if not model_name or not provider_id:
        # 默认模型兜底（D-14「模型默认跟随设置」）：批次任务 / 旧参数快照重试
        # 不带模型参数 → 按「第一个已启用且填了 Key 的供应商下的第一个模型」解析。
        # 无可用供应商时给人话。
        try:
            from app.services.capture_service import resolve_default_model

            provider_id, model_name = resolve_default_model()
            logger.info(f"未指定模型，使用默认模型 (task_id={task_id}, model={model_name})")
        except Exception as e:
            raise HTTPException(
                status_code=400,
                detail=f"{e}（本次生成未指定模型，也未找到可用默认模型）",
            ) from e

    # 排队期间被取消的任务：线程池可能已经接单，这里再兜一次，避免白跑一遍完整流程
    try:
        if task_dao.is_task_cancelled(task_id):
            logger.info(f"任务已取消，跳过执行 (task_id={task_id})")
            return
    except Exception as e:
        logger.warning(f"检查任务取消状态失败（继续执行）: {e}")

    # 任务级互斥：同一 task_id 同时只允许一个执行实例。
    # 并发重试 / 重复提交时，后到的线程拿不到租约直接返回，不启动第二个实例。
    run_token = task_run_registry.try_acquire(task_id)
    if run_token is None:
        logger.warning(f"任务已在执行，跳过重复实例 (task_id={task_id})")
        return

    try:
        task_dao.claim_run(task_id, run_token)

        def _execute_note_task():
            # force_cpu / 单任务转写策略：只在有值时传构造参数，
            # 普通任务保持零参构造，兼容既有调用方与单测里的 NoteGenerator 替身。
            generator_kwargs = {}
            if force_cpu:
                generator_kwargs["force_cpu"] = True
            if transcriber_type:
                generator_kwargs["transcriber_type"] = transcriber_type
            if whisper_model_size:
                generator_kwargs["whisper_model_size"] = whisper_model_size
            if whisper_device:
                generator_kwargs["whisper_device"] = whisper_device
            if language:
                generator_kwargs["language"] = language
            generator = NoteGenerator(**generator_kwargs) if generator_kwargs else NoteGenerator()
            return generator.generate(
                video_url=video_url,
                platform=platform,
                quality=quality,
                task_id=task_id,
                model_name=model_name,
                provider_id=provider_id,
                link=link,
                _format=_format,
                style=style,
                note_type=note_type,
                note_style_type=note_style_type,
                note_depth=note_depth,
                extras=extras,
                screenshot=screenshot,
                video_understanding=video_understanding,
                video_interval=video_interval,
                grid_size=grid_size,
                quality_tier=quality_tier,
                run_token=run_token,
                output_mode=output_mode,
            )

        logger.info(f"任务进入执行队列 (task_id={task_id})")
        note = task_serial_executor.run(_execute_note_task)
        logger.info(f"Note generated: {task_id}")
        if not note or not note.markdown:
            logger.warning(f"任务 {task_id} 执行失败，跳过保存")
            # 兜底：异常路径通常已由 NoteGenerator 标记 FAILED，这里覆盖空结果的情况。
            # 但「长视频缺口超阈值」这类已经写明 code + 原因的失败不要被通用文案盖掉。
            existing_status: dict = {}
            try:
                with open(os.path.join(NOTE_OUTPUT_DIR, f"{task_id}.status.json"), "r", encoding="utf-8") as sf:
                    loaded = json.load(sf)
                    if isinstance(loaded, dict):
                        existing_status = loaded
            except Exception:
                existing_status = {}
            if existing_status.get("status") == TaskStatus.FAILED.value and existing_status.get("code"):
                logger.info(f"任务 {task_id} 已有结构化失败原因，保留原状态")
                return
            try:
                task_dao.sync_task_status(
                    task_id, TaskStatus.FAILED, message="任务未产出笔记内容", run_id=run_token
                )
            except Exception as e:
                logger.warning(f"标记任务失败状态失败 (task_id={task_id}): {e}")
            return

        # 结果文件已在 generate() 内以「临时文件 + 原子 rename」写入，
        # 这里只做笔记库 / 向量索引 / 知识库导出等派生写入。
        # 写入笔记库（SQLite），供 /api/documents 列表与详情使用
        try:
            resolved_style_type, resolved_depth = resolve_note_style(
                note_type=note_style_type,
                note_depth=note_depth,
                style=style,
            )
            document = upsert_document_from_note(
                task_id=task_id,
                note=note,
                video_url=video_url,
                note_style_type=resolved_style_type,
                note_depth=resolved_depth,
                # FR-29：版本历史元信息（这版是按什么配置生成的，事后可复盘）
                version_meta={
                    "source": "generate",
                    "model": model_name,
                    "provider_id": provider_id,
                    "note_style_type": resolved_style_type,
                    "note_depth": resolved_depth,
                    "format": list(_format or []),
                    "extras": extras,
                },
            )
            logger.info(f"笔记已写入笔记库 (document_id={document.get('document_id') if document else None})")
        except Exception as e:
            logger.warning(f"写入笔记库失败（不影响笔记生成）: {e}")

        # 自动建立向量索引（用于 AI 问答），失败不影响笔记生成。
        # 必须走子进程隔离：主进程内 onnxruntime 与下载器原生 DLL 冲突会段错误
        # （2026-12-31 faulthandler 取证），try/except 接不住原生崩溃。
        try:
            from app.services.vector_index_runner import index_task_safe
            index_task_safe(task_id)
        except Exception as e:
            logger.warning(f"向量索引失败（不影响笔记）: {e}")

        # 知识库钩子：登记 documents 记录，并在配置允许时自动导出到 Obsidian。
        # 放在最后且整体兜底——知识库出任何问题都不能影响笔记生成结果。
        try:
            from app.services.knowledge_export import handle_note_generated
            handle_note_generated(task_id, note=note)
        except Exception as e:
            logger.warning(f"知识库导出失败（不影响笔记生成）: {e}")
    finally:
        task_run_registry.release(task_id, run_token)


@router.post('/delete_task')
def delete_task(data: RecordRequest):
    try:
        from app.db.video_task_dao import get_task_ids_by_video
        from app.services.vector_store import VectorStoreManager

        video_id = data.video_id
        platform = data.platform

        # 先取关联的 task_id（删 DB 前），才能定位并删除笔记文件与向量索引
        task_ids = get_task_ids_by_video(video_id, platform) or []
        # 新任务队列里的记录（未成功的任务不会写 video_tasks，单独查一次）
        queue_task_ids = task_dao.get_task_ids_by_video(video_id, platform)
        all_task_ids = list(dict.fromkeys(list(task_ids) + list(queue_task_ids)))

        # 已开始执行的任务不能删：后台线程可能还在写文件，先拒绝
        for tid in all_task_ids:
            record = task_dao.get_task(tid)
            if (record and record.get("status") in ACTIVE_STATUSES) or task_run_registry.is_running(tid):
                return R.error(
                    msg="任务正在执行中，请等待结束或先取消后再删除",
                    code=409,
                    data={
                        "task_id": tid,
                        "status": (record or {}).get("status"),
                    },
                )
        # 排队中的任务先取消，避免后台线程接单后继续写文件
        for tid in all_task_ids:
            record = task_dao.get_task(tid)
            if record and record.get("status") == TaskStatus.PENDING.value:
                task_dao.cancel_task(tid)

        # 删除期间占住执行租约，阻止刚好要启动 / 正在启动的后台实例继续写
        delete_tokens = {}
        for tid in all_task_ids:
            token = task_run_registry.try_acquire(tid)
            if token is None:
                for held_id, held_token in delete_tokens.items():
                    task_run_registry.release(held_id, held_token)
                return R.error(
                    msg="任务正在执行中，请等待结束或先取消后再删除",
                    code=409,
                    data={"task_id": tid},
                )
            delete_tokens[tid] = token

        try:
            # 1) 清理任务文件 / 产物 / 截图 / 独占上传源文件（必须在删 DB 记录之前，
            #    否则拿不到任务参数快照里的上传路径）
            cleanup_results = [cleanup_task(tid) for tid in all_task_ids]

            # 1.1) 删除数据库记录（旧表）
            deleted = NoteGenerator().delete_note(video_id=video_id, platform=platform)
            # 1.2) 删除新任务队列记录 + 笔记库文档，保持两个视图一致
            removed_queue = task_dao.delete_tasks_by_video(video_id, platform)
            removed_docs = 0
            for tid in all_task_ids:
                try:
                    from app.db.document_dao import delete_document
                    if delete_document(tid):
                        removed_docs += 1
                except Exception as e:
                    logger.warning(f"删除笔记库记录失败 {tid}: {e}")
            if not deleted and (removed_queue or removed_docs):
                deleted = max(len(removed_queue), removed_docs)

            # 2) 删除向量索引
            try:
                vsm = VectorStoreManager()
            except Exception as e:
                vsm = None
                logger.warning(f"向量存储不可用，跳过索引清理: {e}")
            for tid in all_task_ids:
                if vsm is not None:
                    try:
                        vsm.delete_index(tid)
                    except Exception as e:
                        logger.warning(f"删除向量索引失败 {tid}: {e}")
        finally:
            for held_id, held_token in delete_tokens.items():
                task_run_registry.release(held_id, held_token)

        msg = '删除成功' if deleted else '没有可删除的记录'
        return R.success(
            msg=msg,
            data={
                "deleted": deleted,
                "task_ids": all_task_ids,
                "cleanup": cleanup_results,
            },
        )
    except Exception as e:
        logger.error(f"删除笔记异常 (video_id={getattr(data, 'video_id', '')}): {e}", exc_info=True)
        return R.error(msg=f"删除失败：{e}")


@router.post("/upload")
async def upload(file: UploadFile = File(...)):
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    file_location = os.path.join(UPLOAD_DIR, file.filename)

    with open(file_location, "wb+") as f:
        f.write(await file.read())

    # 假设你静态目录挂载了 /uploads
    return R.success({"url": f"/uploads/{file.filename}"})


@router.post("/generate_note")
def generate_note(data: VideoRequest, background_tasks: BackgroundTasks):
    # 显式传入未知 note_style_type / note_depth 时返回 400 + 中文提示，不能落成 500。
    # 旧 style 未识别不报错，由 resolve_note_style 回退 general/standard 并记 warning。
    try:
        resolve_note_style(
            note_type=data.note_style_type,
            note_depth=data.note_depth,
            style=data.style,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # FR-21：自定义要求红线——服务端二次校验为准（前端已提前拦截一次）。
    # block → 422 EXTRAS_FORBIDDEN；warn（冲突/长句降级）→ 受理并写进 params 快照留痕。
    extras_check_result = None
    if data.extras and str(data.extras).strip():
        from app.gpt.extras_guard import check_extras

        extras_check_result = check_extras(
            data.extras,
            fmt=[f for f in (data.format or []) if f],
            note_style_type="general",
            note_depth=data.note_depth or "standard",
        )
        if extras_check_result.level == "block":
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "EXTRAS_FORBIDDEN",
                    "message": "自定义要求包含不可执行的指令，请修改后再提交",
                    "violations": extras_check_result.violations,
                },
            )

    try:
        # 就绪门禁：本地转写引擎（fast-whisper / mlx-whisper）必须等模型下载完才能跑视频，
        # 否则任务会卡在首次下载（慢 / OOM / 截断），用户只看到一个静默失败的任务。
        # 客户端已抓好字幕（prefetched_transcript）则不需要转写，跳过检查。
        if not data.prefetched_transcript:
            from app.services.transcriber_config_manager import TranscriberConfigManager
            readiness = TranscriberConfigManager().is_model_ready(
                transcriber_type=data.transcriber_type,
                model_size=data.whisper_model_size,
            )
            if not readiness["ready"]:
                logger.warning(f"拒绝 generate_note：{readiness['reason']}")
                return R.error(
                    msg=readiness["reason"],
                    code=300102,
                    data={
                        "reason": "transcriber_model_not_ready",
                        "transcriber_type": readiness["transcriber_type"],
                        "model_size": readiness["model_size"],
                        "downloading": readiness["downloading"],
                    },
                )

        # 平台以服务端识别结果为准：客户端（浏览器插件 / 旧版前端）传错 platform 时，
        # 按 URL 纠正并记 warning，避免「选了 B 站却贴了小红书链接」直接解析失败。
        platform = data.platform
        detected = detect_platform(str(data.video_url))
        if detected:
            if detected != data.platform:
                logger.warning(
                    f"平台识别与客户端不一致，以 URL 为准：client={data.platform} "
                    f"server={detected} url={data.video_url}"
                )
            platform = detected
        if data.note_type == "images" and platform != "xiaohongshu":
            return R.error(msg="图文模式目前仅支持小红书", code=300101)

        video_id = extract_video_id(data.video_url, platform)
        # if not video_id:
        #     raise HTTPException(status_code=400, detail="无法提取视频 ID")
        # existing = get_task_by_video(video_id, data.platform)
        # if existing:
        #     return R.error(
        #         msg='笔记已生成，请勿重复发起',
        #
        #     )
        if data.task_id:
            # 如果传了task_id，说明是重试！
            task_id = data.task_id
            # 内存租约仍在：状态可能刚好落到终态，也不能启动第二个实例
            if task_run_registry.is_running(task_id):
                current = task_dao.get_task(task_id) or {}
                return R.error(
                    msg="任务正在执行中，请稍后再试",
                    code=409,
                    data={"task_id": task_id, "status": current.get("status")},
                )
            logger.info(f"重试模式，复用已有 task_id={task_id}")
        else:
            # 正常新建任务
            task_id = str(uuid.uuid4())

        # 持久化任务队列：参数快照 + PENDING 状态落库，重启后仍可查/可重试。
        # 同一 video_id+platform 已有未完成任务时不再新建（dedupe）。
        record, _created, deduped = task_dao.create_task(
            task_id=task_id,
            video_id=video_id,
            platform=platform,
            video_url=data.video_url,
            params=_task_params_snapshot(data, extras_check_result),
            dedupe=not data.task_id,
        )
        task_id = record["task_id"]
        if deduped:
            logger.info(f"复用已有未完成任务 (task_id={task_id}, status={record.get('status')})")
            return R.success(
                {
                    "task_id": task_id,
                    "status": record.get("status"),
                    "deduped": True,
                },
                msg="该视频已有进行中的任务，已复用",
            )

        # 「从头重来」：在确认任务确实要重新执行之后才清缓存，避免误删正在跑的任务产物。
        if data.task_id and data.fresh:
            _reset_task_caches(task_id)
            logger.info(f"已清理任务中间产物，从头重跑 (task_id={task_id})")

        # 统一先写入 PENDING，表示已进入队列等待串行执行
        NoteGenerator()._update_status(task_id, TaskStatus.PENDING)

        # 客户端已经抓好字幕的话，写到转写缓存文件，NoteGenerator 的 cache-hit 逻辑会直接用上
        if data.prefetched_transcript:
            try:
                _persist_prefetched_transcript(task_id, data.prefetched_transcript)
            except Exception as e:
                logger.warning(f"写入预取字幕失败 (task_id={task_id}): {e}")

        background_tasks.add_task(run_note_task, task_id, data.video_url, platform, data.quality, data.link,
                                  data.screenshot, data.model_name, data.provider_id, data.format, data.style,
                                  data.extras, data.video_understanding, data.video_interval, data.grid_size,
                                  data.quality_tier, data.note_type, data.note_style_type, data.note_depth,
                                  bool(data.force_cpu), data.transcriber_type, data.whisper_model_size,
                                  data.whisper_device, data.language)
        return R.success({"task_id": task_id})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _task_payload(status_content: dict, task_id: str, status: str) -> dict:
    """组装给前端的任务状态 payload。

    统一带上 sub / progress / events / 错误三段文案，让前端能渲染
    「当前在做什么 + 进度多少 + 实时日志 + 失败原因（中文人话）」。
    """
    payload = {
        "status": status,
        "task_id": task_id,
        "sub": status_content.get("sub"),
        "progress": status_content.get("progress"),
        "message": status_content.get("message", ""),
        "events": status_content.get("events", []),
        # 降级说明：如「本篇共 15 章，其中 2 章未生成完整（13%）」
        "warnings": status_content.get("warnings") or [],
        "updated_at": status_content.get("updated_at"),
        # 心跳：最近一次有进展的时间。前端可用它区分「还在跑」和「长时间无进展」
        "last_progress_at": status_content.get("last_progress_at") or status_content.get("updated_at"),
        "is_stalled": _is_stalled(status_content, status),
        # 失败 / 中断时回退到最后一个业务阶段，失败卡据此展示「卡在哪一步」
        "phase": _resolved_phase(status_content, status),
        # 已经产出的中间产物（下载的音频 / 转写文本 / 章节卡 / 草稿），供失败卡展示
        "artifacts": _artifact_summary(task_id),
        # 内容形态：video / audio / images，前端据此隐藏截图等不适用的产物入口
        "media_type": status_content.get("media_type") or "video",
    }
    # 错误信息（仅失败时存在）：code 供前端做 i18n，title/detail/suggestion 是直接能显示的中文。
    # 同时给出 error_* 别名，让 /api/tasks、/api/tasks/{id} 与 task_status 三个接口字段一致。
    from app.enmus.error_code import TaskErrorCode
    from app.services.task_failure_copy import describe_task_error

    code = status_content.get("code")
    if status in (TaskStatus.FAILED.value, TaskStatus.INTERRUPTED.value):
        copy = describe_task_error(code, payload.get("phase"), status_content.get("message"))
        payload["code"] = code or TaskErrorCode.UNKNOWN.value
        payload["title"] = status_content.get("title") or copy["error_title"]
        payload["detail"] = status_content.get("detail") or copy["error_detail"]
        payload["suggestion"] = status_content.get("suggestion") or copy["error_suggestion"]
        payload["error_code"] = payload["code"]
        payload["error_message"] = status_content.get("message") or ""
        payload["error_title"] = payload["title"]
        payload["error_detail"] = payload["detail"]
        payload["error_suggestion"] = payload["suggestion"]
    elif code:
        payload["code"] = code
        payload["title"] = status_content.get("title") or "任务失败"
        payload["detail"] = status_content.get("detail") or ""
        payload["suggestion"] = status_content.get("suggestion") or ""
    return payload


def _is_stalled(status_content: dict, status: str) -> bool:
    """进行中任务是否已经超过阈值没有心跳（后端判定，不强制前端算）。"""
    from app.enmus.task_status_enums import ACTIVE_STATUSES

    if status not in ACTIVE_STATUSES:
        return False
    raw = status_content.get("last_progress_at") or status_content.get("updated_at")
    if not raw:
        return False
    try:
        from datetime import datetime

        last = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if last.tzinfo is not None:
            last = last.astimezone().replace(tzinfo=None)
        threshold = int(os.getenv("TASK_STALL_TIMEOUT_SECONDS", "300"))
        return (datetime.now() - last).total_seconds() > threshold
    except (TypeError, ValueError):
        return False


def _missing_result_payload(status_content: dict, task_id: str, reason: str) -> dict:
    """SUCCESS 但结果文件缺失 / 损坏：返回可操作的中断态，而不是继续 PENDING。"""
    from app.enmus.error_code import TaskErrorCode

    _title, _detail, _suggestion = TaskErrorCode.description(TaskErrorCode.TASK_INTERRUPTED)
    payload = _task_payload(status_content, task_id, TaskStatus.INTERRUPTED.value)
    payload.update(
        {
            "status": TaskStatus.INTERRUPTED.value,
            "code": TaskErrorCode.TASK_INTERRUPTED.value,
            "title": "结果文件缺失",
            "detail": reason,
            "suggestion": "在任务列表点「重试」重新生成；若反复出现，请检查磁盘空间与缓存目录权限",
            "message": reason,
            "result_missing": True,
        }
    )
    # 与 _task_payload 的 error_* 别名保持一致（这里覆盖了 title/detail/suggestion）
    payload["error_code"] = payload["code"]
    payload["error_message"] = reason
    payload["error_title"] = payload["title"]
    payload["error_detail"] = payload["detail"]
    payload["error_suggestion"] = payload["suggestion"]
    return payload


@router.get("/task_status/{task_id}")
def get_task_status(task_id: str):
    status_path = os.path.join(NOTE_OUTPUT_DIR, f"{task_id}.status.json")
    result_path = os.path.join(NOTE_OUTPUT_DIR, f"{task_id}.json")

    # 优先读状态文件
    if os.path.exists(status_path):
        try:
            with open(status_path, "r", encoding="utf-8") as f:
                status_content = json.load(f)
            if not isinstance(status_content, dict):
                raise ValueError("status file is not an object")
        except Exception as e:
            logger.warning(f"读取状态文件失败 (task_id={task_id})：{e}")
            return R.success(
                _missing_result_payload({}, task_id, f"状态文件损坏或无法读取：{e}")
            )

        status = status_content.get("status")
        message = status_content.get("message", "")

        if status == TaskStatus.SUCCESS.value:
            # 成功状态必须能读到结果文件，否则是「假成功」
            if os.path.exists(result_path):
                try:
                    with open(result_path, "r", encoding="utf-8") as rf:
                        result_content = json.load(rf)
                    if not isinstance(result_content, dict):
                        raise ValueError("result file is not an object")
                except Exception as e:
                    logger.warning(f"读取结果文件失败 (task_id={task_id})：{e}")
                    return R.success(
                        _missing_result_payload(status_content, task_id, f"结果文件损坏或无法读取：{e}")
                    )
                payload = _task_payload(status_content, task_id, status)
                payload["result"] = result_content
                # 以结果里的 audio_meta 为准（状态文件可能没来得及写 media_type）
                meta_media_type = (result_content.get("audio_meta") or {}).get("media_type")
                if meta_media_type:
                    payload["media_type"] = meta_media_type
                return R.success(payload)
            return R.success(
                _missing_result_payload(
                    status_content,
                    task_id,
                    "任务状态为成功，但结果文件不存在（可能被清理，或写入磁盘失败）",
                )
            )

        if status == TaskStatus.FAILED.value:
            # 关键：失败**不能**走 R.error！
            # 前端 axios 拦截器对 code !== 0 的响应会直接 toast.error(res.msg)，
            # 而 msg 是原始英文异常，用户根本看不懂；同时 Promise.reject 会让
            # 轮询拿不到 data，失败原因彻底丢失。
            # 改成 success + status=FAILED，把中文三段文案放进 data 让前端渲染。
            if not status_content.get("code") and message:
                # 老版本状态文件（没有 code 字段）兜底：先按 message 内容猜一个分类，
                # 再让 _task_payload 统一生成 title/detail/suggestion 与 error_* 别名
                from app.services.note import NoteGenerator

                status_content = dict(status_content)
                status_content["code"] = NoteGenerator._classify_exception(
                    Exception(message)
                ).value
            return R.success(_task_payload(status_content, task_id, status))

        # 处理中状态
        return R.success(_task_payload(status_content, task_id, status))

    # 没有状态文件，但有结果
    if os.path.exists(result_path):
        try:
            with open(result_path, "r", encoding="utf-8") as f:
                result_content = json.load(f)
        except Exception as e:
            logger.warning(f"读取结果文件失败 (task_id={task_id})：{e}")
            return R.success(_missing_result_payload({}, task_id, f"结果文件损坏或无法读取：{e}"))
        return R.success({
            "status": TaskStatus.SUCCESS.value,
            "result": result_content,
            "task_id": task_id
        })

    # 什么都没有，默认PENDING
    return R.success({
        "status": TaskStatus.PENDING.value,
        "message": "任务排队中",
        "task_id": task_id
    })


@router.get("/task_stream/{task_id}")
def task_stream(task_id: str):
    """SSE 端点：把任务的流式笔记内容实时推给前端。

    与 /task_status/{id} 的分工（双通道并存，互不依赖）：
      - 本端点只推**增量事件**（chunk 文字片段 / end 结束信号）
      - /task_status 保持不动，仍是权威状态源（阶段、进度、错误、最终结果）
      - 前端优先连 SSE；连不上或出错自动降级回轮询，功能零损失

    这样设计的好处是：即使 SSE 这套彻底失效，退化结果也只是"没有实时文字流"，
    现有的进度展示完全不受影响，不会比改造前更差。
    """
    status_path = os.path.join(NOTE_OUTPUT_DIR, f"{task_id}.status.json")

    def sse_frame(event: dict) -> str:
        """按 SSE 规范封装一帧：data 行 + 空行结束。"""
        return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    def event_gen():
        try:
            # 情况 1：任务不存在（可能是无效的 task_id）
            if not os.path.exists(status_path):
                yield sse_frame({
                    "type": "error",
                    "task_id": task_id,
                    "data": {"message": "任务不存在"},
                    "ts": time.time(),
                })
                return

            # 情况 2：任务已结束（比如用户刷新页面后才连上来）。
            # 直接给结束信号，前端收到后会去 /task_status 拉完整结果。
            try:
                with open(status_path, "r", encoding="utf-8") as f:
                    content = json.load(f)
            except Exception:
                content = {}
            status = content.get("status")
            if status in (TaskStatus.SUCCESS.value, TaskStatus.FAILED.value):
                yield sse_frame({
                    "type": "end",
                    "task_id": task_id,
                    "data": {"status": status},
                    "ts": time.time(),
                })
                return

            # 情况 3：任务进行中，走事件总线实时流式推送（纯内存，不碰磁盘）
            for event in TaskEventBus.subscribe(task_id):
                yield sse_frame(event)
        except GeneratorExit:
            # 客户端主动断开，正常退出，不算错误
            logger.info(f"SSE 客户端断开 (task_id={task_id})")
        except Exception as e:
            logger.error(f"SSE 推送异常 (task_id={task_id})：{e}", exc_info=True)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # 有备无患：若将来前面挂了 nginx 反代，这一行能阻止它缓冲流式响应
            "X-Accel-Buffering": "no",
            # 关键：main.py 全局挂了 GZipMiddleware，它会把响应攒起来压缩再发，
            # 流式数据会被憋成一坨、失去实时性。显式声明 identity 后中间件会直接透传。
            "Content-Encoding": "identity",
        },
    )


@router.get("/image_proxy")
async def image_proxy(request: Request, url: str):
    # 域名白名单 + 按来源设置 Referer：小红书 / 小宇宙的图片 CDN 会校验 Referer，
    # 同时拒绝非白名单地址，避免变成开放代理。
    referer = get_image_proxy_referer(url)
    if not referer:
        raise HTTPException(status_code=403, detail="图片域名不在白名单内，已拒绝代理")

    headers = {
        "Referer": referer,
        "User-Agent": request.headers.get("User-Agent", ""),
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, headers=headers)

            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail="图片获取失败")

            content_type = resp.headers.get("Content-Type", "image/jpeg")
            return StreamingResponse(
                resp.aiter_bytes(),
                media_type=content_type,
                headers={
                    "Cache-Control": "public, max-age=86400",  #  缓存一天
                    "Content-Type": content_type,
                }
            )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
