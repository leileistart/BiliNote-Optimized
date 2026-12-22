"""确定性轻清洗与降级兜底。

模型块失败（超时 / JSON 坏 / 硬指标不过）时使用：正则删填充词、按句子合并、
保留原顺序与全部实义内容，保证「宁可口水，也不丢信息」。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from app.models.transcriber_model import TranscriptSegment

_FILLER_RE = re.compile(
    r"(?:嗯+|啊+|呃+|额+|哦+|唉+|诶+|就是说|然后呢|怎么说呢|你知道吗|对吧|对不对)"
)
_REPEAT_RE = re.compile(r"([\u4e00-\u9fff]{1,4})\1+")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])")
_MARKER_RE = re.compile(r"\*?(?:Content|Screenshot)-\[?\d{1,3}:\d{2}\]?\*?")


@dataclass
class FallbackParagraph:
    text: str
    ts: float


def clean_segment_text(text: str) -> str:
    value = _MARKER_RE.sub("", str(text or ""))
    value = _FILLER_RE.sub("", value)
    value = _REPEAT_RE.sub(r"\1", value)
    value = re.sub(r"\s+", " ", value).strip(" ，,、；;")
    return value


def _merge_sentences(text: str, max_chars: int = 220) -> list[str]:
    sentences = [part.strip() for part in _SENTENCE_SPLIT_RE.split(text) if part.strip()]
    paragraphs: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > max_chars:
            paragraphs.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        paragraphs.append(current)
    return paragraphs or ([text] if text else [])


def fallback_paragraphs(segments: Sequence[TranscriptSegment]) -> list[FallbackParagraph]:
    """把原始分段按顺序轻度清洗，不删段、不合并跨话题内容。"""
    paragraphs: list[FallbackParagraph] = []
    for seg in segments or []:
        cleaned = clean_segment_text(getattr(seg, "text", ""))
        if not cleaned:
            continue
        for part in _merge_sentences(cleaned):
            paragraphs.append(FallbackParagraph(text=part, ts=float(getattr(seg, "start", 0) or 0)))
    return paragraphs


def fallback_heading(segments: Sequence[TranscriptSegment], limit: int = 18) -> str:
    """用首句做一个克制的块标题；没有明确主题就留空。"""
    for seg in segments or []:
        cleaned = clean_segment_text(getattr(seg, "text", ""))
        if len(cleaned) >= 8:
            return cleaned[:limit]
    return ""
