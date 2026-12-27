"""章节摘要输出有效性校验。

真实机器上出现过：模型对某一章返回空 / 极短 / 完全跑题的内容，旧逻辑直接降级成
一百多字的转写摘录继续组装，任务仍是 SUCCESS，用户完全不知道整章内容丢了。

这里集中给出可离线单测的校验规则：
  1. 最小长度（按本章原文长度换算，短章有下限、长章有上限）
  2. 关键实体覆盖（原文里的英文术语、带单位数字、引号术语至少命中一个）
  3. 「本章无内容」这类空话识别
  4. 时间区间必须与提纲一致（模型给的时间一律被程序覆盖，这里只做兜底断言）
  5. prompt-v3：标题不得照抄本章首句前 6 个字
  6. prompt-v3：逐字直引必须能在转写里定位，时间码取该句所在分段的起始时间
"""

from __future__ import annotations

import re
from typing import Any, Optional

from app.services.long_video.text_utils import (
    dedupe_preserve,
    extract_number_facts,
    extract_terms,
    format_timestamp,
    match_norm,
    split_sentences,
)
from app.services.long_video.types import ChapterCard, ChapterOutline

# 命中即视为「空话」：这些句子不承载任何章节内容，必须重试
_EMPTY_TALK_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"本章(?:内容)?(?:为空|缺失|较短|没有)",
        r"本章(?:暂)?无(?:实质|可提取|可用)?(?:内容|信息|转写)",
        r"(?:无|没有)(?:法|可)?(?:提取|总结|概括)(?:出)?(?:任何)?(?:内容|信息)",
        r"没有(?:可用|有效|实质)的?(?:内容|信息|转写)",
        r"转写(?:内容)?(?:为空|缺失|过短)",
        r"缺少可用的?转写(?:文本|内容)",
        r"^\s*(?:n/?a|none|null|暂无|无内容|空)\s*$",
    )
)

# 最短长度 = clamp(原文长度 * 8%, 50, 300)：
# - 短章（几百字）要求 50 字，避免误杀本就简短的章节
# - 长章（7000+ 字）要求 300 字，能拦住「7079 字原文只写 175 字」这种降级
_MIN_CHARS_FLOOR = 50
_MIN_CHARS_CAP = 300
_MIN_CHARS_RATIO = 0.08

_TIME_EPS = 0.01

_WS_RE = re.compile(r"\s+")

# 标题里要去掉的编号前缀（「1.」「一、」「第 2 章：」等）
_TITLE_PREFIX_RE = re.compile(r"^(?:第\s*\d+\s*章[：:、.\s]*|\d+\s*[.、)]\s*|[一二三四五六七八九十]+\s*[、.]\s*)")

# prompt-v3：标题与本章首句的重合窗口
_TITLE_OVERLAP_WINDOW = 6


def card_text(card: ChapterCard) -> str:
    """要点卡里真正承载内容的文本（不含 index / 时间等元信息）。"""
    return " ".join(
        [*card.points, *card.evidence, card.conclusion, *card.open_questions]
    ).strip()


def card_char_count(card: ChapterCard) -> int:
    """按非空白字符统计内容长度，避免模型用换行/空格凑字数。"""
    return len(_WS_RE.sub("", card_text(card)))


def chapter_min_chars(chapter_text: str) -> int:
    """本章摘要的最低内容长度，随原文长度缩放。"""
    length = len(_WS_RE.sub("", chapter_text or ""))
    return min(_MIN_CHARS_CAP, max(_MIN_CHARS_FLOOR, int(length * _MIN_CHARS_RATIO)))


def empty_talk_reason(card: ChapterCard) -> Optional[str]:
    """命中的空话原文；没命中返回 None。"""
    for field in [*card.points, *card.evidence, *card.open_questions, card.conclusion]:
        value = (field or "").strip()
        if not value:
            continue
        for pattern in _EMPTY_TALK_PATTERNS:
            if pattern.search(value):
                return value[:40]
    return None


def key_entities(chapter_text: str, limit: int = 12) -> list[str]:
    """本章的关键实体：英文术语 / 引号术语 + 带单位的数字。"""
    entities = list(extract_terms(chapter_text, limit=limit))
    entities.extend(item["value"] for item in extract_number_facts(chapter_text, limit=limit))
    return dedupe_preserve(item for item in entities if item)


# ---------------------------------------------------------------------------
# prompt-v3：标题主题化与逐字直引
# ---------------------------------------------------------------------------


def chapter_opening(chapter_text: str) -> str:
    """本章转写的第一句（用于标题 6 字硬校验）。"""
    sentences = split_sentences(chapter_text)
    if sentences:
        return sentences[0]
    return (chapter_text or "").strip()


def normalize_title(title: str) -> str:
    """去掉编号、时间码与空白，得到可比较的标题正文。"""
    value = re.sub(r"(?:\*?)(?:Content|Screenshot)\s*-\s*\[?\d{1,2}:\d{2}(?::\d{2})?\]?", " ", str(title or ""))
    value = re.sub(r"\d{1,2}:\d{2}(?::\d{2})?", " ", value)
    value = _TITLE_PREFIX_RE.sub("", value.strip())
    return match_norm(value)


def title_overlaps_opening(title: str, chapter_text: str, window: int = _TITLE_OVERLAP_WINDOW) -> bool:
    """标题是否照抄本章首句：前 window 个字相同即视为重合。"""
    title_norm = normalize_title(title)
    opening_norm = match_norm(chapter_opening(chapter_text))
    if len(title_norm) < window or len(opening_norm) < window:
        return False
    return title_norm[:window] == opening_norm[:window]


def quote_segment_start(
    quote_text: str,
    segments: Optional[list[Any]],
    chapter: Optional[ChapterOutline] = None,
) -> Optional[float]:
    """返回包含该直引的分段起始秒数；找不到（跨段/不在本章区间）返回 None。"""
    target = match_norm(quote_text)
    if not target or not segments:
        return None
    for segment in segments:
        if isinstance(segment, dict):
            start = float(segment.get("start", 0) or 0)
            text = str(segment.get("text", "") or "")
        else:
            start = float(getattr(segment, "start", 0) or 0)
            text = str(getattr(segment, "text", "") or "")
        if chapter is not None and not (
            float(chapter.start) - _TIME_EPS <= start < float(chapter.end) - _TIME_EPS
        ):
            continue
        if target in match_norm(text):
            return start
    return None


def resolve_quote_timecode(
    quote_text: str,
    segments: Optional[list[Any]],
    chapter: Optional[ChapterOutline] = None,
) -> str:
    """直引应使用的时间码（该句起始分段）；找不到返回空串。"""
    start = quote_segment_start(quote_text, segments, chapter)
    return format_timestamp(start) if start is not None else ""


def normalize_timecode(value: Optional[str]) -> str:
    """把 1:02 / 01:02 / 1:02:03 统一成 format_timestamp 口径；无法解析返回空串。"""
    match = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", str(value or ""))
    if not match:
        return ""
    first, second, third = match.groups()
    if third is None:
        seconds = int(first) * 60 + int(second)
    else:
        seconds = int(first) * 3600 + int(second) * 60 + int(third)
    return format_timestamp(seconds)


def validate_chapter_card(
    card: ChapterCard,
    chapter: ChapterOutline,
    chapter_text: str,
    segments: Optional[list[Any]] = None,
) -> list[str]:
    """校验单章要点卡；返回问题列表，空列表表示有效。"""
    issues: list[str] = []

    # 空章：整章无知识性内容，成稿阶段降为章前编者注，不做长度/实体校验
    if card.empty:
        if not (card.empty_reason or "").strip():
            issues.append("标记为空章但没写 empty_reason")
        return issues

    text = card_text(card)
    if not text and not card.quotes:
        return ["返回为空"]

    talk = empty_talk_reason(card)
    if talk:
        issues.append(f"只写了「本章无内容」这类空话：{talk}")

    length = card_char_count(card)
    minimum = chapter_min_chars(chapter_text)
    if length < minimum:
        issues.append(f"内容过短（{length} 字，下限 {minimum} 字）")

    if abs(float(card.start) - float(chapter.start)) > _TIME_EPS or abs(
        float(card.end) - float(chapter.end)
    ) > _TIME_EPS:
        issues.append("时间区间与章节提纲不一致")

    entities = key_entities(chapter_text)
    if entities:
        card_text_folded = text.casefold()
        covered = [item for item in entities if item.casefold() in card_text_folded]
        if not covered:
            sample = "、".join(entities[:3])
            issues.append(f"未覆盖本章关键实体（{sample}）")

    # 标题不得照抄本章首句（提纲标题本身就是首句切片，只在模型改写标题时校验）
    if card.title and chapter.title and card.title.strip() != chapter.title.strip():
        if title_overlaps_opening(card.title, chapter_text):
            issues.append(f"标题与本章首句前 {_TITLE_OVERLAP_WINDOW} 个字重合，需改写成主题名词短语：{card.title}")

    # 逐字直引：允许模型留空（由程序从本章转写补齐），但给出的每条必须逐字可定位、
    # 时间码取该句起始分段；这样既不会因为「凑不出一句原话」反复重跑整章，
    # 又不会放宽真实性要求。
    for quote in card.quotes:
        quote_text = (quote.get("text") or "").strip()
        quote_ts = (quote.get("ts") or "").strip()
        if not quote_text:
            issues.append("直引缺少原文")
            continue
        if match_norm(quote_text) not in match_norm(chapter_text):
            issues.append(f"直引无法在转写中逐字定位：{quote_text[:24]}")
            continue
        if segments is None:
            continue
        resolved = resolve_quote_timecode(quote_text, segments, chapter)
        if not resolved:
            issues.append(f"直引跨分段或不在本章时间区间内：{quote_text[:24]}")
            continue
        if normalize_timecode(quote_ts) != resolved:
            issues.append(
                f"直引时间码应为该句起始分段 {resolved}（当前 {quote_ts or '缺失'}）"
            )

    return issues


def suggest_chapter_quote(
    chapter_text: str,
    segments: Optional[list[Any]],
    chapter: ChapterOutline,
) -> Optional[dict[str, str]]:
    """从本章转写里挑一句可逐字定位的原文，供程序补齐逐字直引。

    模型输出 quotes 为空时调用；时间码取该句所在分段的起始时间，绝不估算或编造。
    优先选含关键实体、长度适中的句子。
    """
    if not segments or not chapter_text:
        return None
    entities = key_entities(chapter_text, limit=20)
    candidates: list[tuple[int, int, dict[str, str]]] = []
    for sentence in split_sentences(chapter_text):
        text = sentence.strip()
        if not (12 <= len(text) <= 90):
            continue
        ts = resolve_quote_timecode(text, segments, chapter)
        if not ts:
            continue
        folded = text.casefold()
        score = sum(1 for entity in entities if entity.casefold() in folded)
        candidates.append((score, -abs(len(text) - 45), {"ts": ts, "text": text}))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return candidates[0][2]

