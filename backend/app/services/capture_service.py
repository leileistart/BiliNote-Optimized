"""手机投递：平台识别、去重键、默认模型解析、限流与入队。

与 /api/generate_note 共用同一条生成链路：
  1. 识别平台 + 提取 video_id（纯正则，不发起任何网络请求）
  2. 取「第一个可用供应商下的第一个模型」作为生成参数（只读，不写入任何密钥）
  3. task_dao.create_task 落库（同一 video_id + platform 未完成时去重）
  4. 交给 BackgroundTasks 执行 routers.note.run_note_task

注意：生成流程相关模块（note.py → 下载器 / 转写器）依赖很重，
这里一律延迟 import，保证接口层可以在离线单测环境里直接 import。
"""

import hashlib
import ipaddress
import os
import re
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.db import task_dao
from app.gpt.note_style import NOTE_DEPTHS, NOTE_TYPES, resolve_note_style
from app.utils.logger import get_logger
from app.utils.url_parser import detect_platform as _detect_platform_by_url

logger = get_logger(__name__)

# 平台 -> 允许的域名后缀（含子域）。判定只认 host，避免
# "https://example.com/?q=douyin" 这类伪链接混进来。
# 真正的判定逻辑收敛到 app.utils.url_parser.detect_platform（唯一真相源），
# 这里只保留标签表供接口提示文案使用。
PLATFORM_LABELS = {
    "bilibili": "B站",
    "youtube": "YouTube",
    "douyin": "抖音",
    "kuaishou": "快手",
    "xiaohongshu": "小红书",
    "xiaoyuzhou": "小宇宙",
}

# 投递页下拉框用的中文标签（与 app.gpt.note_style 的枚举一一对应）
NOTE_TYPE_LABELS = {
    "general": "通用笔记",
    "article": "干货文章",
    "decision": "决策简报",
    "tutorial": "教程指南",
    "academic": "学术笔记",
    "minutes": "会议纪要",
    "journal": "生活记录",
}

NOTE_DEPTH_LABELS = {
    "brief": "精简",
    "standard": "标准",
    "deep": "详细",
}

# 手机投递记录展示用状态文案
TASK_STATUS_LABELS = {
    "PENDING": "排队中",
    "PARSING": "解析中",
    "DOWNLOADING": "下载中",
    "TRANSCRIBING": "转写中",
    "SUMMARIZING": "总结中",
    "FORMATTING": "排版中",
    "SAVING": "保存中",
    "SUCCESS": "已完成",
    "FAILED": "失败",
    "INTERRUPTED": "已中断",
    "CANCELLED": "已取消",
}

# 开关落在 app_meta（单机配置，无需新表）
ENABLED_KEY = "capture_enabled"

DEFAULT_QUALITY = "medium"
DEFAULT_RATE_LIMIT = 10
DEFAULT_RATE_WINDOW = 60.0


class CaptureError(Exception):
    """投递前置条件不满足；message 为可直接展示的中文。"""


def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def detect_platform(url: str) -> Optional[str]:
    """按域名识别平台；不支持或非 http(s) 链接返回 None。

    实现委托给 app.utils.url_parser.detect_platform，避免多处维护域名表
    出现「网页端能识别、手机投递识别不了」的分裂。
    """
    return _detect_platform_by_url(url)


_VIDEO_ID_PATTERNS = {
    "bilibili": (r"BV([0-9A-Za-z]+)",),
    "youtube": (r"(?:v=|youtu\.be/|shorts/)([0-9A-Za-z_-]{11})",),
    "douyin": (r"/video/(\d+)", r"[?&]modal_id=(\d+)"),
    "kuaishou": (r"/short-video/([0-9A-Za-z_-]+)", r"/photo/([0-9A-Za-z_-]+)"),
}


def extract_capture_video_id(url: str, platform: str) -> Optional[str]:
    """提取用于去重的 video_id。

    刻意不复用 app.utils.url_parser.extract_video_id：那个函数会为了 b23.tv
    短链发 HEAD 请求解析真实地址，投递接口不应因为短链解析失败而阻塞。
    短链这里直接返回 None，由调用方退回「按 URL 去重」。
    """
    if platform == "bilibili" and _host(url) == "b23.tv":
        return None

    for pattern in _VIDEO_ID_PATTERNS.get(platform, ()):
        match = re.search(pattern, str(url or ""))
        if match:
            value = match.group(1)
            # B站的 video_id 统一带 BV 前缀，与 url_parser 的结果保持一致，
            # 这样手机投递才能和网页端已入队的同一视频任务去重。
            return f"BV{value}" if platform == "bilibili" else value
    return None


def dedupe_key(url: str, platform: str) -> str:
    """去重键：能提取 ID 就用 ID，否则用 URL 摘要兜底。"""
    video_id = extract_capture_video_id(url, platform)
    if video_id:
        return video_id
    return "url-" + hashlib.sha256(str(url).encode("utf-8")).hexdigest()[:16]


def resolve_default_model(db: Optional[Session] = None) -> Tuple[str, str]:
    """取第一个已启用且填了 Key 的供应商下的第一个模型。

    与简报生成（knowledge_briefing.default_llm_json）的选取规则一致：
    只读数据库，不读取 .env、也不写回任何密钥。
    """
    from app.db.engine import SessionLocal
    from app.db.models.models import Model
    from app.db.models.providers import Provider

    session = db or SessionLocal()
    try:
        providers = (
            session.query(Provider)
            .filter(Provider.enabled == 1)
            .order_by(Provider.created_at.asc(), Provider.id.asc())
            .all()
        )
        for provider in providers:
            if not str(provider.api_key or "").strip():
                continue
            model = (
                session.query(Model)
                .filter(Model.provider_id == provider.id)
                .order_by(Model.id.asc())
                .first()
            )
            if model is None:
                continue
            return provider.id, model.model_name
    finally:
        if db is None:
            session.close()
    raise CaptureError("后端还没有可用的模型供应商，请先在「模型供应商」页填写 API Key 并添加模型")


class RateLimiter:
    """进程内的滑动窗口限流。

    只用于手机投递这种低频入口，没必要引入 Redis；重启后清零可以接受。
    """

    def __init__(self, limit: int = DEFAULT_RATE_LIMIT, window_seconds: float = DEFAULT_RATE_WINDOW):
        self.limit = int(limit)
        self.window_seconds = float(window_seconds)
        self._hits: Dict[str, deque] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: Optional[float] = None) -> Tuple[bool, int]:
        """返回 (是否放行, 需等待的秒数)。"""
        if self.limit <= 0:
            return True, 0
        current = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and current - bucket[0] >= self.window_seconds:
                bucket.popleft()
            if len(bucket) >= self.limit:
                retry_after = max(1, int(self.window_seconds - (current - bucket[0])))
                return False, retry_after
            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        """测试用：清空所有计数。"""
        with self._lock:
            self._hits.clear()


capture_limiter = RateLimiter()


def rate_limit() -> int:
    """每次请求读环境变量，便于部署时调整；非法值退回默认 10 次/分钟。"""
    try:
        return int(os.getenv("CAPTURE_RATE_LIMIT_PER_MINUTE", str(DEFAULT_RATE_LIMIT)))
    except (TypeError, ValueError):
        return DEFAULT_RATE_LIMIT


def is_enabled() -> bool:
    """手机投递总开关；默认开启，关闭后投递接口直接 403。"""
    from app.db.migrations import get_meta

    try:
        value = get_meta(ENABLED_KEY)
    except Exception as e:
        # 配置读不出来时按「开启」处理：令牌仍然是一道门槛，不能因为
        # 读配置失败把功能整体弄挂。
        logger.warning(f"读取手机投递开关失败（按开启处理）：{e}")
        return True
    if value is None or str(value).strip() == "":
        return True
    return str(value).strip().lower() not in ("0", "false", "off", "no")


def set_enabled(enabled: bool) -> bool:
    from app.db.migrations import set_meta

    set_meta(ENABLED_KEY, "1" if enabled else "0")
    logger.info(f"手机投递已{'开启' if enabled else '关闭'}")
    return bool(enabled)


def lan_only_enabled() -> bool:
    """是否只允许局域网来源（CAPTURE_LAN_ONLY 默认开启）。"""
    raw = str(os.getenv("CAPTURE_LAN_ONLY", "1")).strip().lower()
    return raw not in ("0", "false", "off", "no")


def is_lan_client(host: Optional[str]) -> bool:
    """只允许局域网地址投递，避免把入口默认暴露到公网。

    - 非法/未知 host（例如测试客户端）放行，交由令牌把关；
    - 反向代理后面 client 是 127.0.0.1，仍属私网，不受影响。
    CAPTURE_LAN_ONLY=0 可显式关闭这条限制。
    """
    if not lan_only_enabled():
        return True
    text = str(host or "").strip()
    if not text:
        return True
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return True
    if ip.version == 6:
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is None:
            return ip.is_private or ip.is_loopback
        ip = mapped
    return bool(ip.is_private or ip.is_loopback)


def list_recent(limit: int = 10) -> List[Dict[str, Any]]:
    """最近通过手机投递入队的任务（含状态中文文案）。"""
    items = []
    for row in task_dao.list_tasks_by_source("capture", limit=limit):
        status = str(row.get("status") or "")
        items.append(
            {
                "task_id": row.get("task_id"),
                "title": row.get("title") or "",
                "video_url": row.get("video_url") or "",
                "platform": row.get("platform") or "",
                "platform_label": PLATFORM_LABELS.get(row.get("platform") or "", row.get("platform") or ""),
                "status": status,
                "status_label": TASK_STATUS_LABELS.get(status, status),
                "stage": row.get("stage") or "",
                "progress": row.get("progress") or 0,
                "created_at": row.get("created_at"),
                "status_url": f"/api/task_status/{row.get('task_id')}",
            }
        )
    return items


def note_style_options() -> Dict[str, List[Dict[str, str]]]:
    """投递页下拉框选项（中文标签 + 后端枚举值）。"""
    return {
        "types": [
            {"value": value, "label": NOTE_TYPE_LABELS.get(value, value)} for value in NOTE_TYPES
        ],
        "depths": [
            {"value": value, "label": NOTE_DEPTH_LABELS.get(value, value)} for value in NOTE_DEPTHS
        ],
    }


def enqueue_capture(
    background_tasks,
    url: str,
    note: Optional[str] = None,
    db: Optional[Session] = None,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    source: str = "capture",
    transcriber_type: Optional[str] = None,
    whisper_model_size: Optional[str] = None,
    whisper_device: Optional[str] = None,
    language: Optional[str] = None,
) -> Dict[str, Any]:
    """把一条外部投递（手机 / agent）的视频放进现有任务队列，返回任务信息。

    source 只影响任务来源标记；转写四件套（引擎 / 模型 / 设备 / 语言）
    留空时跟随全局「音频转写配置」，与网页端未指定时的行为一致。
    """
    url = str(url or "").strip()
    platform = detect_platform(url)
    if platform is None:
        raise CaptureError("只支持 B站 / YouTube / 抖音 / 快手 链接，请检查链接是否完整")

    # 显式传入的类型 / 深度不认识时给 400，而不是静默回退
    try:
        resolved_type, resolved_depth = resolve_note_style(
            note_type=note_style_type, note_depth=note_depth
        )
    except ValueError as e:
        raise CaptureError(str(e))

    provider_id, model_name = resolve_default_model(db=db)

    params = {
        "video_url": url,
        "platform": platform,
        "quality": os.getenv("CAPTURE_DOWNLOAD_QUALITY", DEFAULT_QUALITY),
        "screenshot": False,
        "link": False,
        "model_name": model_name,
        "provider_id": provider_id,
        "format": [],
        "style": None,
        "note_style_type": resolved_type,
        "note_depth": resolved_depth,
        "extras": None,
        "video_understanding": False,
        "video_interval": 0,
        "grid_size": [],
        # 来源标记：便于区分「手机投递」/「agent 提交」与网页/插件发起的任务
        "source": source,
        "note": (note or "").strip(),
        # 单任务转写策略（可空 = 跟随全局配置）
        "transcriber_type": transcriber_type,
        "whisper_model_size": whisper_model_size,
        "whisper_device": whisper_device,
        "language": language,
    }

    task_id = str(uuid.uuid4())
    video_key = dedupe_key(url, platform)
    record, _created, deduped = task_dao.create_task(
        task_id=task_id,
        video_id=video_key,
        platform=platform,
        video_url=url,
        params=params,
        title=(note or "").strip() or None,
        dedupe=True,
    )
    task_id = record["task_id"]

    # 复用的任务以它自己的参数快照为准，避免响应里报的和实际在跑的不一致
    if deduped and isinstance(record.get("params"), dict):
        resolved_type = record["params"].get("note_style_type") or resolved_type
        resolved_depth = record["params"].get("note_depth") or resolved_depth

    payload = {
        "task_id": task_id,
        "platform": platform,
        "status": record.get("status"),
        "deduped": bool(deduped),
        "note_style_type": resolved_type,
        "note_depth": resolved_depth,
        # 状态页地址：/api/task_status/{task_id} 是权威状态源（含阶段、进度、错误原因）
        "status_url": f"/api/task_status/{task_id}",
        # 电脑端任务队列页（手机投递页上给一个可点入口）
        "queue_url": "/queue",
    }
    if deduped:
        logger.info(f"手机投递命中已有任务，直接复用 (task_id={task_id}, platform={platform})")
        return payload

    # 非复用的情况下，若同一视频以前跑过，提示一句「又投了一次」，避免用户以为没生效
    previous = task_dao.latest_task_by_video(video_key, platform, exclude_task_id=task_id)
    if previous:
        payload["previous_task"] = {
            "task_id": previous.get("task_id"),
            "status": previous.get("status"),
            "status_label": TASK_STATUS_LABELS.get(
                str(previous.get("status") or ""), str(previous.get("status") or "")
            ),
            "created_at": previous.get("created_at"),
        }

    _mark_pending(task_id)
    _enqueue_note(background_tasks, task_id, url, platform, params)
    logger.info(f"手机投递已入队 (task_id={task_id}, platform={platform})")
    return payload



def _mark_pending(task_id: str) -> None:
    """与 /api/generate_note 一致：先写 PENDING 状态，前端轮询立刻能拿到。"""
    from app.enmus.task_status_enums import TaskStatus
    from app.services.note import NoteGenerator

    NoteGenerator()._update_status(task_id, TaskStatus.PENDING)


def _enqueue_note(background_tasks, task_id: str, url: str, platform: str, params: Dict[str, Any]) -> None:
    from app.enmus.note_enums import DownloadQuality
    from app.routers.note import run_note_task

    try:
        quality = DownloadQuality(params.get("quality") or DEFAULT_QUALITY)
    except ValueError:
        quality = DownloadQuality.medium

    background_tasks.add_task(
        run_note_task,
        task_id,
        url,
        platform,
        quality,
        False,                     # link
        False,                     # screenshot
        params.get("model_name"),
        params.get("provider_id"),
        [],                        # format
        None,                      # style（旧字段，类型/深度走下面两个）
        None,                      # extras
        False,                     # video_understanding
        0,                         # video_interval
        [],                        # grid_size
        # 以下为关键字参数，位置顺序与 run_note_task 签名保持一致
        None,                      # quality_tier
        None,                      # note_type（内容形态，投递页不涉及图文）
        params.get("note_style_type"),
        params.get("note_depth"),
        False,                     # force_cpu
        params.get("transcriber_type"),
        params.get("whisper_model_size"),
        params.get("whisper_device"),
        params.get("language"),
    )
