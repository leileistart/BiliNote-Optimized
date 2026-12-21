"""章节摘要输出有效性校验。

真实机器上出现过：模型对某一章返回空 / 极短 / 完全跑题的内容，旧逻辑直接降级成
一百多字的转写摘录继续组装，任务仍是 SUCCESS，用户完全不知道整章内容丢了。

这里集中给出可离线单测的校验规则：
  1. 最小长度（按本章原文长度换算，短章有下限、长章有上限）
  2. 关键实体覆盖（原文里的英文术语、带单位数字、引号术语至少命中一个）
  3. 「本章无内容」这类空话识别
  4. 时间区间必须与提纲一致（模型给的时间一律被程序覆盖，这里只做兜底断言）
"""

from __future__ import annotations

import re
from typing import Optional

from app.services.long_video.text_utils import (
    dedupe_preserve,
    extract_number_facts,
    extract_terms,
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


def validate_chapter_card(
    card: ChapterCard,
    chapter: ChapterOutline,
    chapter_text: str,
) -> list[str]:
    """校验单章要点卡；返回问题列表，空列表表示有效。"""
    issues: list[str] = []
    text = card_text(card)
    if not text:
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

    return issues
