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
  7. 装配层：引文不得半句截断、表格/清单行不得粘正文、章节导航必须与正文对得上、
     模板句不得反复复用（真实产物里 9 种句式重复 118 处，问题不在代码模板而在提示词）
"""

from __future__ import annotations

import re
from typing import Any, Optional

from app.services.long_video.text_utils import (
    TEMPLATE_FRAMES,
    dedupe_preserve,
    extract_number_facts,
    extract_terms,
    format_timestamp,
    inline_quotes,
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


# 句读收口：引文只允许在这两类标点（或原文结尾）停下
_CLAUSE_END = "。！？!?…；;，,、：:"


def quote_ends_mid_sentence(quote_text: str, source_text: str) -> bool:
    """引文是否只截了半句：引号内自己没到句读，而原文后面还有内容。

    样本里「因为现在像XQC这样的人」后面原文还有「，靠引擎把性能…」，
    引号内停在「人」，就是半句；补上逗号（或原文到此结束）才算收口。
    """
    target = match_norm(quote_text)
    if len(target) < 4:
        return False
    if target[-1] in _CLAUSE_END:
        return False
    source = match_norm(source_text)
    position = source.find(target)
    if position < 0:
        return False
    return position + len(target) < len(source)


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

    # 逐字直引：每章至少 1 条，必须能在转写里定位，时间码取该句起始分段
    if not card.quotes:
        issues.append("缺少带时间码的逐字直引")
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


# ---------------------------------------------------------------------------
# 装配层校验：引文截断 / 表格行污染 / 章节导航错位 / 模板句复用
# ---------------------------------------------------------------------------

# 模板句允许出现的次数上限：同一句式的机械复用超过它就算体裁问题，不是内容
TEMPLATE_REPEAT_LIMIT = 3

_TIME_TOKEN_RE = re.compile(r"(\d{1,2}):(\d{2})(?::(\d{2}))?")
_RANGE_RE = re.compile(
    r"(\d{1,2}:\d{2}(?::\d{2})?)\s*(?:–|-|—|~|～|至|到)\s*(\d{1,2}:\d{2}(?::\d{2})?)"
)
_NAV_LINE_RE = re.compile(r"^(\d+)\.\s*\[([^\]]+)\]\s*(.+?)\s*$")
_CHAPTER_HEADING_RE = re.compile(
    r"^#{2,3}\s+(\d+)\.\s+(.+?)(?:\s*\[([^\]]+)\])?\s*$"
)
_CONTENT_MARKER_RE = re.compile(r"\*?Content-\[[^\]]*\]\*?")


def _timecode_seconds(value: str) -> Optional[int]:
    match = _TIME_TOKEN_RE.search(str(value or ""))
    if not match:
        return None
    first, second, third = match.groups()
    if third is None:
        return int(first) * 60 + int(second)
    return int(first) * 3600 + int(second) * 60 + int(third)


def parse_range(value: str) -> Optional[tuple[int, int]]:
    """「1:09:00–1:20:30」→ (4140, 4830)；解析不了返回 None。"""
    match = _RANGE_RE.search(str(value or ""))
    if not match:
        return None
    start = _timecode_seconds(match.group(1))
    end = _timecode_seconds(match.group(2))
    if start is None or end is None:
        return None
    return start, end


def detect_template_sentences(
    text: Optional[str], repeat_limit: int = TEMPLATE_REPEAT_LIMIT
) -> list[tuple[str, int]]:
    """统计「引文框架」模板句的复用次数，返回超过上限的句式（次数降序）。"""
    value = str(text or "")
    counts = [
        (frame, value.count(frame))
        for frame in TEMPLATE_FRAMES
        if value.count(frame) > repeat_limit
    ]
    counts.sort(key=lambda item: item[1], reverse=True)
    return counts


def truncated_inline_quotes(
    text: Optional[str], source_text: Optional[str] = None
) -> list[str]:
    """正文内嵌引文的问题：引号未闭合、只截半句、在原文里定位不到。

    「半句截断」的判据是原文位置后面还有非句读字符——不靠字数猜，
    所以 9 字还是 14 字都能识别。
    """
    issues: list[str] = []
    value = str(text or "")
    if value.count("「") != value.count("」"):
        issues.append("引号未闭合：正文里「」不配对")
    if not source_text:
        return issues
    for quote in inline_quotes(value):
        normalized = match_norm(quote)
        if len(normalized) < 4:
            continue
        if normalized not in match_norm(source_text):
            issues.append(f"引文无法在原文定位：{quote[:20]}")
            continue
        if quote_ends_mid_sentence(quote, source_text):
            issues.append(f"引文在句中截断：{quote[:20]}")
    return issues


def table_row_issues(markdown: Optional[str]) -> list[str]:
    """表格行 / 清单行的结构问题：行尾粘正文、列数不一致、空行打断表格。"""
    lines = str(markdown or "").splitlines()
    issues: list[str] = []
    expected_pipes = 0
    in_table = False
    for offset, raw in enumerate(lines, start=1):
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("|"):
            if not in_table:
                in_table = True
                expected_pipes = stripped.count("|")
            if not stripped.endswith("|"):
                issues.append(f"第 {offset} 行表尾多出正文：{stripped[:48]}")
            elif expected_pipes and stripped.count("|") != expected_pipes:
                issues.append(
                    f"第 {offset} 行列数不一致（{stripped.count('|') - 1} 列，表头 {expected_pipes - 1} 列）"
                )
            continue
        if in_table and not stripped:
            # 表格块中间出现空行：Markdown 会把表格断成两段
            following = next((item.strip() for item in lines[offset:] if item.strip()), "")
            if following.startswith("|"):
                issues.append(f"第 {offset} 行空行把表格打断")
            in_table = False
            continue
        if in_table:
            in_table = False
        if stripped.startswith(("- ", "* ")) and any(
            frame in stripped for frame in TEMPLATE_FRAMES
        ):
            issues.append(f"第 {offset} 行清单项尾粘正文：{stripped[:48]}")
    return issues


def nav_entries(markdown: Optional[str]) -> list[dict[str, Any]]:
    """「## 章节导航」里的条目：序号 / 区间原文 / 标题。"""
    lines = str(markdown or "").splitlines()
    entries: list[dict[str, Any]] = []
    in_nav = False
    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("## "):
            in_nav = stripped[3:].strip() == "章节导航"
            continue
        if not in_nav or not stripped:
            continue
        match = _NAV_LINE_RE.match(stripped)
        if not match:
            continue
        title = _CONTENT_MARKER_RE.sub(" ", match.group(3)).strip()
        entries.append(
            {
                "number": int(match.group(1)),
                "range": match.group(2).strip(),
                "title": title.split(" — ")[0].strip(),
            }
        )
    return entries


def numbered_chapter_headings(markdown: Optional[str]) -> list[dict[str, Any]]:
    """正文里带编号的章标题：序号 / 标题 / 区间（没有区间时为空串）。"""
    headings: list[dict[str, Any]] = []
    for raw in str(markdown or "").splitlines():
        stripped = _CONTENT_MARKER_RE.sub(" ", raw.strip()).strip()
        match = _CHAPTER_HEADING_RE.match(stripped)
        if not match:
            continue
        headings.append(
            {
                "number": int(match.group(1)),
                "title": match.group(2).strip(),
                "range": (match.group(3) or "").strip(),
            }
        )
    return headings


def nav_issues(
    markdown: Optional[str],
    plan: Optional[Any] = None,
) -> list[str]:
    """章节导航与正文的一致性：条数、序号、标题、区间是否对得上同一章。"""
    entries = nav_entries(markdown)
    headings = numbered_chapter_headings(markdown)
    if not entries:
        # 没有章节导航的笔记类型（干货文章 / 教程 / 会议纪要等）不做这条校验
        return []
    issues: list[str] = []
    if len(entries) != len(headings):
        issues.append(f"导航 {len(entries)} 条，正文 {len(headings)} 章，条数不一致")
    for entry, heading in zip(entries, headings):
        if entry["number"] != heading["number"]:
            issues.append(
                f"导航第 {entry['number']} 条对应到正文第 {heading['number']} 章，序号错位"
            )
        if entry["title"] and heading["title"] and entry["title"] != heading["title"]:
            issues.append(
                f"导航第 {entry['number']} 条标题「{entry['title']}」与章标题「{heading['title']}」不一致"
            )
        if heading["range"] and parse_range(entry["range"]) != parse_range(heading["range"]):
            issues.append(
                f"导航第 {entry['number']} 条区间 {entry['range']} 与本章区间 {heading['range']} 不一致"
            )
    if plan is not None:
        for entry in entries:
            span = parse_range(entry["range"])
            if span is None:
                issues.append(f"导航第 {entry['number']} 条区间无法解析：{entry['range']}")
                continue
            chapters = list(getattr(plan, "chapters", []) or [])
            starts = [c for c in chapters if int(round(float(c.start))) == span[0]]
            ends = [c for c in chapters if int(round(float(c.end))) == span[1]]
            if starts and ends and starts[0].index != ends[0].index:
                issues.append(
                    f"导航第 {entry['number']} 条区间 {entry['range']} 跨章："
                    f"起于第 {starts[0].index} 章、止于第 {ends[0].index} 章"
                )
            elif not (starts and ends) and not any(
                int(round(float(c.start))) == span[0] and int(round(float(c.end))) == span[1]
                for c in chapters
            ):
                issues.append(
                    f"导航第 {entry['number']} 条区间 {entry['range']} 与章节提纲不一致"
                )
    return issues


def assembly_issues(
    markdown: Optional[str],
    plan: Optional[Any] = None,
    source_text: Optional[str] = None,
) -> dict[str, list[str]]:
    """成稿装配问题汇总；空列表表示该项通过。"""
    templates = [
        f"模板句「{frame}」重复 {count} 次（上限 {TEMPLATE_REPEAT_LIMIT}）"
        for frame, count in detect_template_sentences(markdown)
    ]
    return {
        "quotes": truncated_inline_quotes(markdown, source_text),
        "tables": table_row_issues(markdown),
        "nav": nav_issues(markdown, plan),
        "templates": templates,
    }

