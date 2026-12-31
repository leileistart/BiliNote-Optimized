"""FR-20（书童 2.0）：统一字幕获取引擎。

所有平台、所有入口（单条、批量、收藏夹、MCP、重试）共用一条字幕优先级链：

    ① 人工字幕（平台提供的人工 CC）
    ② 平台 AI 字幕（B站：WBI /x/player/wbi/v2 → 风控回退 /x/player/v2）
    ③ yt-dlp 字幕（--skip-download 只拉字幕）
    ④ 音频转录（整条字幕链全部无果才走，由调用方 note.py 继续，本引擎不管）

优先级链的 ①②③ 由各平台适配器实现（B站直拉 API 已天然先人工后 AI；
其余平台走 downloader.download_subtitles，内部用 yt-dlp）。
本引擎在其外层补三件事：
  1. 刹车参数统一下发（最多补拉轮数 / 轮间退避 / 到片尾即停 / 无新增即停）；
  2. 24h 本地缓存（fresh=True 时绕过）；
  3. 结果元数据透出（source / fallback / segments / rounds / cached / elapsed_ms）。

调用点：app/services/note.py 生成链路入口。**禁止**在其它模块直接调平台接口取字幕。
"""

import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Optional

from app.models.transcriber_model import TranscriptResult
from app.utils.logger import get_logger
from app.utils.url_parser import extract_video_id

logger = get_logger(__name__)

# ---------------- 刹车参数（可用环境变量覆盖；见开发需求文档 §3.3） ----------------
SUBTITLE_MAX_ROUNDS = int(os.getenv("SUBTITLE_MAX_ROUNDS", "3"))
SUBTITLE_ROUND_DELAY_MS = int(os.getenv("SUBTITLE_ROUND_DELAY_MS", "400"))  # 实际退避取随机 300–500ms
SUBTITLE_TAIL_MARGIN_S = float(os.getenv("SUBTITLE_TAIL_MARGIN_S", "5"))
SUBTITLE_STOP_ON_NO_NEW = os.getenv("SUBTITLE_STOP_ON_NO_NEW", "true").strip().lower() != "false"
SUBTITLE_CACHE_TTL_H = float(os.getenv("SUBTITLE_CACHE_TTL_H", "24"))
SUBTITLE_STOP_ON_RISK = os.getenv("SUBTITLE_STOP_ON_RISK", "true").strip().lower() != "false"

# 缓存根目录：沿用任务数据目录（note_results），缓存放 cache/subtitles/<platform>/ 下
_CACHE_ROOT = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results")) / "cache" / "subtitles"


class SubtitleOutcome:
    """一次字幕解析的完整结果：字幕本体 + 可透出的元数据。"""

    def __init__(
        self,
        transcript: Optional[TranscriptResult],
        source: str,
        fallback: str = "none",
        segments: int = 0,
        rounds: int = 0,
        cached: bool = False,
        elapsed_ms: int = 0,
        reason_code: str = "",
        reason: str = "",
    ):
        self.transcript = transcript
        self.source = source
        self.fallback = fallback
        self.segments = segments
        self.rounds = rounds
        self.cached = cached
        self.elapsed_ms = elapsed_ms
        self.reason_code = reason_code
        self.reason = reason

    @property
    def ok(self) -> bool:
        return self.transcript is not None and bool(self.transcript.segments)

    def meta(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "fallback": self.fallback,
            "segments": self.segments,
            "rounds": self.rounds,
            "cached": self.cached,
            "elapsed_ms": self.elapsed_ms,
            "reason_code": self.reason_code,
        }

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"SubtitleOutcome(source={self.source}, segments={self.segments}, cached={self.cached}, ok={self.ok})"


def _cache_path(platform: str, video_id: str) -> Path:
    safe_id = "".join(c for c in str(video_id) if c.isalnum() or c in "-_") or "unknown"
    return _CACHE_ROOT / platform / f"{safe_id}.json"


def _load_cache(platform: str, video_id: str) -> Optional[dict]:
    path = _cache_path(platform, video_id)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        logger.warning(f"字幕缓存读取失败，将重新拉取（{path}）：{e}")
        return None
    created_at = payload.get("created_at") or 0
    if time.time() - float(created_at) > SUBTITLE_CACHE_TTL_H * 3600:
        return None
    return payload


def _save_cache(platform: str, video_id: str, payload: dict) -> None:
    path = _cache_path(platform, video_id)
    tmp = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)  # 原子替换，避免并发写坏文件
    except Exception as e:
        logger.warning(f"字幕缓存写入失败（{path}）：{e}")


def _transcript_from_cache(payload: dict) -> Optional[TranscriptResult]:
    try:
        segments = payload.get("segments") or []
        from app.models.transcriber_model import TranscriptSegment

        segments = [
            TranscriptSegment(start=float(s.get("start", 0)), end=float(s.get("end", 0)), text=str(s.get("text", "")))
            for s in segments
        ]
        full_text = payload.get("full_text") or " ".join(s.text for s in segments)
        return TranscriptResult(
            language=payload.get("language") or "",
            full_text=full_text,
            segments=segments,
            raw=payload.get("raw") or {},
        )
    except Exception as e:
        logger.warning(f"字幕缓存反序列化失败，将重新拉取：{e}")
        return None


def _resolve_bilibili(video_url: str, fresh: bool) -> SubtitleOutcome:
    """B站：人工字幕 → AI 字幕（WBI，风控回退 player/v2）→ 无果交给上层转录。"""
    from app.downloaders.bilibili_subtitle import (
        BilibiliSubtitleFetcher,
        DEFAULT_MAX_ROUNDS,
        DEFAULT_TAIL_MARGIN_S,
    )

    fetcher = BilibiliSubtitleFetcher()
    result, meta = fetcher.fetch_subtitles_ex(
        video_url,
        max_rounds=SUBTITLE_MAX_ROUNDS if not fresh else 0,
        tail_margin_s=SUBTITLE_TAIL_MARGIN_S,
        stop_on_no_new=SUBTITLE_STOP_ON_NO_NEW,
    )
    source = meta.get("source") or ("bilibili_ai" if fetcher.last_track_type == "ai" else "bilibili_manual")
    return SubtitleOutcome(
        transcript=result,
        source=source or "bilibili_ai",
        fallback=meta.get("fallback", "none"),
        segments=meta.get("segments", len(result.segments) if result else 0),
        rounds=meta.get("rounds", 0),
        elapsed_ms=meta.get("elapsed_ms", 0),
        reason_code=meta.get("reason_code", fetcher.last_reason_code),
        reason=fetcher.last_reason,
    )


def _resolve_via_downloader(platform: str, video_url: str, downloader) -> SubtitleOutcome:
    """其余平台：交给 downloader.download_subtitles（内部 yt-dlp 优先字幕轨）。"""
    started = time.monotonic()
    source_map = {
        "youtube": "yt_dlp",
        "douyin": f"{platform}_subtitle",
        "kuaishou": f"{platform}_subtitle",
        "xiaohongshu": f"{platform}_subtitle",
        "xiaoyuzhou": f"{platform}_subtitle",
    }
    source = source_map.get(platform, f"{platform}_subtitle")
    try:
        result = downloader.download_subtitles(video_url)
    except Exception as e:
        logger.warning(f"[{platform}] 平台字幕获取失败：{e}")
        return SubtitleOutcome(
            transcript=None,
            source=source,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            reason_code="download_subtitles_failed",
            reason=str(e),
        )
    if not result or not result.segments:
        return SubtitleOutcome(
            transcript=None,
            source=source,
            elapsed_ms=int((time.monotonic() - started) * 1000),
            reason_code="no_subtitle",
            reason="平台未返回可用字幕轨",
        )
    return SubtitleOutcome(
        transcript=result,
        source=source,
        segments=len(result.segments),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )


def resolve_subtitle(
    platform: str,
    video_url: str,
    *,
    fresh: bool = False,
    downloader=None,
) -> SubtitleOutcome:
    """统一字幕入口：缓存 → 平台适配器（人工/AI 字幕）→ 无果返回未命中。

    - fresh=True（「从头重来」重试）绕过缓存并禁用补拉（尽快失败交给上层决策）；
    - 返回的 SubtitleOutcome.ok 为 False 时，调用方继续走音频转录兜底。
    """
    started = time.monotonic()
    platform = str(platform or "").strip().lower()

    video_id = extract_video_id(video_url, platform) or ""
    if video_id and not fresh:
        payload = _load_cache(platform, video_id)
        if payload:
            transcript = _transcript_from_cache(payload)
            if transcript is not None:
                logger.info(
                    f"[{platform}] 命中字幕缓存（24h 内）：{len(transcript.segments)} 段，"
                    f"source={payload.get('source')}"
                )
                return SubtitleOutcome(
                    transcript=transcript,
                    source=payload.get("source") or f"{platform}_subtitle",
                    fallback=payload.get("fallback", "none"),
                    segments=len(transcript.segments),
                    rounds=payload.get("rounds", 0),
                    cached=True,
                    elapsed_ms=int((time.monotonic() - started) * 1000),
                )

    if platform == "bilibili":
        outcome = _resolve_bilibili(video_url, fresh=fresh)
    elif downloader is not None:
        outcome = _resolve_via_downloader(platform, video_url, downloader)
    else:
        return SubtitleOutcome(
            transcript=None,
            source=f"{platform}_subtitle",
            elapsed_ms=0,
            reason_code="no_downloader",
            reason="未提供平台下载器，无法拉取字幕",
        )

    if outcome.ok and video_id:
        # 字幕缓存（fresh 拉到的结果也回写，供后续任务复用）
        _save_cache(
            platform,
            video_id,
            {
                "created_at": time.time(),
                "source": outcome.source,
                "fallback": outcome.fallback,
                "language": outcome.transcript.language,
                "full_text": outcome.transcript.full_text,
                "segments": [asdict(s) for s in outcome.transcript.segments],
                "raw": outcome.transcript.raw or {},
                "rounds": outcome.rounds,
            },
        )
    return outcome
