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
import os
import re
import threading
import time
import uuid
from collections import deque
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.db import task_dao
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 平台 -> 允许的域名后缀（含子域）。判定只认 host，避免
# "https://example.com/?q=douyin" 这类伪链接混进来。
PLATFORM_HOSTS: Dict[str, Tuple[str, ...]] = {
    "bilibili": ("bilibili.com", "b23.tv"),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "douyin": ("douyin.com", "iesdouyin.com"),
    "kuaishou": ("kuaishou.com", "chenzhongtech.com"),
}

PLATFORM_LABELS = {
    "bilibili": "B站",
    "youtube": "YouTube",
    "douyin": "抖音",
    "kuaishou": "快手",
}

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
    """按域名识别平台；不支持或非 http(s) 链接返回 None。"""
    text = str(url or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        return None
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    for platform, suffixes in PLATFORM_HOSTS.items():
        for suffix in suffixes:
            if host == suffix or host.endswith("." + suffix):
                return platform
    return None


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


def enqueue_capture(
    background_tasks,
    url: str,
    note: Optional[str] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """把一条手机投递的视频放进现有任务队列，返回任务信息。"""
    url = str(url or "").strip()
    platform = detect_platform(url)
    if platform is None:
        raise CaptureError("只支持 B站 / YouTube / 抖音 / 快手 链接，请检查链接是否完整")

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
        "extras": None,
        "video_understanding": False,
        "video_interval": 0,
        "grid_size": [],
        # 来源标记：便于之后区分「手机投递」与网页/插件发起的任务
        "source": "capture",
        "note": (note or "").strip(),
    }

    task_id = str(uuid.uuid4())
    record, _created, deduped = task_dao.create_task(
        task_id=task_id,
        video_id=dedupe_key(url, platform),
        platform=platform,
        video_url=url,
        params=params,
        title=(note or "").strip() or None,
        dedupe=True,
    )
    task_id = record["task_id"]

    payload = {
        "task_id": task_id,
        "platform": platform,
        "status": record.get("status"),
        "deduped": bool(deduped),
        # 状态页地址：/api/task_status/{task_id} 是权威状态源（含阶段、进度、错误原因）
        "status_url": f"/api/task_status/{task_id}",
        # 电脑端任务队列页（手机投递页上给一个可点入口）
        "queue_url": "/queue",
    }
    if deduped:
        logger.info(f"手机投递命中已有任务，直接复用 (task_id={task_id}, platform={platform})")
        return payload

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
        None,                      # style
        None,                      # extras
        False,                     # video_understanding
        0,                         # video_interval
        [],                        # grid_size
    )
