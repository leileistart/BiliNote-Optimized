"""笔记密度校验：把评分卡里的机器可判定项程序化。

判定项：
1. 每章字数 / 分钟（章节时间跨度来自 Content 时间戳，缺失时按时长均摊）
2. 连续 20 字重复（同一 20 字片段出现两次及以上）
3. 术语 / 数字节是否为空壳（只有占位词、没有术语或数字）
4. 未替换占位符（{term} / TODO / 「暂无」兜底句等）
5. 直引能否在转写里逐字定位

输出结构化结果；调用方（生成流程）只把 violations 写进 warnings 并记日志，
不直接判任务失败。单测 / 排查也可以直接跑 backend/scripts/density_check.py。
"""

from __future__ import annotations

import os
import re
from typing import Any, Optional, Sequence

from app.services.long_video.text_utils import match_norm

SCHEMA = "bilinote.density/v1"
_WINDOW = 20

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
# Content 时间码：兼容 mm:ss 与 h:mm:ss，例如 Content-[05:30] / Content-[1:02:30] / Content-05:30
_CONTENT_TS_RE = re.compile(
    r"Content-(?:\[(\d{1,3}):(\d{2})(?::(\d{2}))?\]|(\d{1,3}):(\d{2})(?::(\d{2}))?)"
)
_ORIGINAL_TS_RE = re.compile(
    r"[\[(]?原片\s*@\s*(\d{1,3}):(\d{2})(?::(\d{2}))?[\])]?(?:\([^)]*\))?"
)
_BARE_TS_RE = re.compile(r"[\[(]\d{1,3}:\d{2}(?::\d{2})?[\])]")
_TIME_TOKEN = r"\d{1,3}(?::\d{2}){1,2}"
# 章标题里的显式区间：[05:00–08:30] / [1:02:30–1:05:00]
_RANGE_RE = re.compile(
    rf"\[\s*({_TIME_TOKEN})\s*[–—~\-至]\s*({_TIME_TOKEN})\s*\]"
)
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_TABLE_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_MARKDOWN_MARK_RE = re.compile(r"(\*\*|__|\*|_|~~|#+|>)")
_URL_RE = re.compile(r"https?://\S+")
_QUOTE_RES = (
    re.compile(r"「([^」\n]{8,160})」"),
    re.compile(r"“([^”\n]{8,160})”"),
    re.compile(r"『([^』\n]{8,160})』"),
    re.compile(r'"([^"\n]{8,160})"'),
)
_PLACEHOLDER_PATTERNS = (
    (re.compile(r"\{\{[^{}\n]{1,40}\}\}"), "双花括号占位符"),
    (re.compile(r"\{[^{}\n]{1,40}\}"), "花括号占位符"),
    (re.compile(r"\[(?:待补充|待填|TBD|TODO|占位)\]", re.IGNORECASE), "方括号占位符"),
    (re.compile(r"\bTODO\b"), "TODO"),
    (re.compile(r"\bTBD\b"), "TBD"),
    (re.compile(r"\bX{3,}\b"), "XXX 占位"),
    (re.compile(r"未从章节要点中提取到"), "兜底句"),
    (re.compile(r"暂无[；;，,]?\s*建议结合原片核对"), "兜底句"),
    (re.compile(r"各章节要点已按时间顺序整理"), "兜底句"),
    (re.compile(r"按章节导航回看原片"), "兜底句"),
    (re.compile(r"可回看本节画面"), "兜底句"),
)
_EMPTY_BODY_RE = re.compile(r"^(?:暂无|无|未提及|略|—+|-+|N/A|待补充|待定)[。.!！]?$", re.IGNORECASE)
_TERM_SECTION_RE = re.compile(r"(术语|名词|关键词|关键数据|数字|数据点)")
_CHAPTER_HEADING_RE = re.compile(r"(章节|详解|正文|第[一二三四五六七八九十\d]+[章节部分]|部分|chapter)", re.IGNORECASE)
# 长视频正文的 H2 标题随笔记风格变化；只有这些节下的 H3 才是正文章节
_BODY_HEADING_RE = re.compile(r"^(正文|道法术|解释|步骤|证据|原文|片段)$")
_AUX_SECTION_RE = re.compile(
    r"(一句话结论|结论|总结|本期看点|看点|章节导航|导航|目录|术语|名词|关键词|"
    r"关键数据|行动建议|可执行|问题|延伸|附录|引用|来源)"
)
_BULLET_RE = re.compile(r"^(?:[-*+]|\d+[.、])\s+(?!\[[ xX]\])\S")
_POINTS_HEADING = "**本章论点**"

# 评分卡：精简 / 标准 / 详细 三档的字数密度下限
_SCORECARD_MIN_CPM = {"brief": 60.0, "standard": 90.0, "deep": 120.0}
_DEPTH_ALIASES = {
    "brief": "brief",
    "精简": "brief",
    "economy": "brief",
    "省钱": "brief",
    "standard": "standard",
    "标准": "standard",
    "normal": "standard",
    "deep": "deep",
    "详细": "deep",
    "fine": "deep",
    "精细": "deep",
}
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+#\-]{1,}")
_CN_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_QUOTE_STRIP_RE = re.compile(r"[\s\u3000,，.。!！?？;；:：、…·\-—_~～\"'“”‘’「」『』（）()\[\]【】《》<>/\\|*#`]+")


def _normalize_depth(note_depth: Optional[str]) -> str:
    key = str(note_depth or "").strip().lower()
    return _DEPTH_ALIASES.get(key, "standard")


def _env_number(name: str) -> Optional[float]:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def min_chars_per_minute(note_depth: Optional[str] = None) -> float:
    """密度下限：优先读深度专属配置，其次全局配置，最后回落到评分卡。"""
    depth = _normalize_depth(note_depth)
    specific = _env_number(f"DENSITY_MIN_CHARS_PER_MINUTE_{depth.upper()}")
    if specific is not None:
        return specific
    global_value = _env_number("DENSITY_MIN_CHARS_PER_MINUTE")
    if global_value is not None:
        return global_value
    return _SCORECARD_MIN_CPM[depth]


def max_chars_per_minute() -> float:
    return _env_number("DENSITY_MAX_CHARS_PER_MINUTE") or 400.0


def max_topics_per_chapter() -> int:
    value = _env_number("DENSITY_MAX_TOPICS_PER_CHAPTER")
    return int(value) if value is not None else 2


def _strip_code_and_tables(text: str) -> str:
    value = _FENCE_RE.sub(" ", text or "")
    value = _TABLE_RE.sub(" ", value)
    value = _INLINE_CODE_RE.sub(" ", value)
    return value


def count_body_chars(text: str) -> int:
    """只统计正文实义字符：去掉代码、表格、Markdown 标记、时间戳与空白。"""
    value = _strip_code_and_tables(text)
    value = _CONTENT_TS_RE.sub(" ", value)
    value = _ORIGINAL_TS_RE.sub(" ", value)
    value = _BARE_TS_RE.sub(" ", value)
    value = _URL_RE.sub(" ", value)
    value = _MARKDOWN_MARK_RE.sub(" ", value)
    value = re.sub(r"\s+", "", value)
    return len(value)


def _clock_seconds(first: Any, second: Any, third: Any = None) -> int:
    first, second = int(first), int(second)
    if third is not None:
        return first * 3600 + second * 60 + int(third)
    return first * 60 + second


def _ts_seconds(match: re.Match) -> int:
    """Content 时间码转秒：有第三段按 h:mm:ss，否则按 mm:ss。"""
    groups = match.groups()
    if len(groups) == 6:
        first, second, third = groups[:3]
        if first is None:
            first, second, third = groups[3:]
    else:
        first, second, third = groups
    return _clock_seconds(first, second, third)


def _timestamps(text: str) -> list[int]:
    """收集正文里的时间码：Content 标记，以及链接化之后的「原片 @ h:mm:ss」。"""
    values = [_ts_seconds(match) for match in _CONTENT_TS_RE.finditer(text)]
    values.extend(
        _clock_seconds(*match.groups()) for match in _ORIGINAL_TS_RE.finditer(text)
    )
    return values


def _clock_token(token: str) -> int:
    """把 mm:ss / h:mm:ss 标题区间转成秒。"""
    parts = [int(item) for item in token.split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return parts[0] * 60 + parts[1]


def _heading_range(heading: str) -> tuple[Optional[int], Optional[int]]:
    match = _RANGE_RE.search(heading or "")
    if not match:
        return None, None
    return _clock_token(match.group(1)), _clock_token(match.group(2))


def _section_end(matches: list[re.Match], index: int, text_len: int) -> int:
    """当前标题的结束位置：下一个同级或更高级标题，避免 H2 在第一个 H3 处被截断。"""
    level = len(matches[index].group(1))
    for later in matches[index + 1 :]:
        if len(later.group(1)) <= level:
            return later.start()
    return text_len


def parse_sections(markdown: str) -> list[dict]:
    """解析章节：``## 正文`` 下挂 ``### N.`` 时以小节为章，短内容直接以 H2 为章。

    返回值每项带 ``chapter`` 标记，供密度判定区分真正章节与结论 / 导航 / 术语等辅助节。
    """
    text = markdown or ""
    matches = list(_HEADING_RE.finditer(text))
    has_subchapters = False
    for index, match in enumerate(matches):
        if len(match.group(1)) != 2:
            continue
        if not _BODY_HEADING_RE.match(match.group(2).strip()):
            continue
        end = _section_end(matches, index, len(text))
        if any(
            len(later.group(1)) == 3 and match.end() <= later.start() < end
            for later in matches[index + 1 :]
        ):
            has_subchapters = True
            break

    sections: list[dict] = []
    for index, match in enumerate(matches):
        if len(match.group(1)) != 2:
            continue
        end = _section_end(matches, index, len(text))
        is_body_heading = bool(_BODY_HEADING_RE.match(match.group(2).strip()))
        children = (
            [
                (child_index, child)
                for child_index, child in enumerate(matches)
                if child_index > index
                and len(child.group(1)) == 3
                and match.end() <= child.start() < end
            ]
            if is_body_heading
            else []
        )
        if children:
            for child_index, child in children:
                child_end = _section_end(matches, child_index, len(text))
                child_end = min(child_end, end)
                body = text[child.end() : child_end]
                heading = child.group(2).strip()
                range_start, range_end = _heading_range(heading)
                heading_timestamps = _timestamps(heading)
                sections.append(
                    {
                        "heading": heading,
                        "body": body,
                        "chars": count_body_chars(body),
                        "timestamps": heading_timestamps + _timestamps(body),
                        "heading_timestamps": heading_timestamps,
                        "range_start": range_start,
                        "range_end": range_end,
                        "level": 3,
                        "chapter": True,
                    }
                )
            continue
        body = text[match.end() : end]
        heading = match.group(2).strip()
        range_start, range_end = _heading_range(heading)
        heading_timestamps = _timestamps(heading)
        sections.append(
            {
                "heading": heading,
                "body": body,
                "chars": count_body_chars(body),
                "timestamps": heading_timestamps + _timestamps(body),
                "heading_timestamps": heading_timestamps,
                "range_start": range_start,
                "range_end": range_end,
                "level": 2,
                # 正文用 H3 分章时，其余 H2（结论 / 导航 / 术语）不是章节；
                # 短内容没有 H3 时 H2 直接成章，但辅助节仍然排除
                "chapter": not has_subchapters
                and not _AUX_SECTION_RE.search(heading),
            }
        )
    return sections


def _section_start(section: dict) -> Optional[int]:
    """章节起点优先级：标题显式区间 > 标题时间码 > 正文全部时间码。"""
    if section.get("range_start") is not None:
        return int(section["range_start"])
    heading_stamps = section.get("heading_timestamps") or []
    if heading_stamps:
        return min(heading_stamps)
    stamps = section.get("timestamps") or []
    return min(stamps) if stamps else None


def _chapter_minutes(sections: list[dict], duration_seconds: float) -> list[float]:
    """章节时长：标题区间优先，其次 Content 时间码边界，最后按时长兜底。"""
    duration = max(0.0, float(duration_seconds or 0))
    if not sections:
        return []
    total_minutes = duration / 60.0 if duration else 0.0
    default_span = total_minutes / len(sections) if total_minutes else 1.0
    starts = [_section_start(section) for section in sections]

    result: list[float] = []
    previous_end = 0
    for index, section in enumerate(sections):
        start = starts[index]
        has_explicit_start = (
            section.get("range_start") is not None
            or bool(section.get("heading_timestamps"))
        )
        # 缺少起点，或只有正文稀疏标记且明显晚于上一章结束时，按相邻章连续处理
        if start is None or (
            not has_explicit_start and previous_end and start > previous_end + 60
        ):
            start = previous_end
        if not has_explicit_start and start < previous_end:
            start = previous_end

        end = section.get("range_end")
        if end is None or end <= start:
            next_start = next(
                (value for value in starts[index + 1 :] if value is not None and value > start),
                None,
            )
            if next_start is not None:
                end = next_start
            elif duration > start:
                end = duration
            else:
                stamps = section.get("timestamps") or []
                end = max(stamps) + 60 if stamps else start + default_span
        if end <= start:
            end = start + max(default_span, 0.5)

        result.append(round((end - start) / 60.0, 2))
        previous_end = end
    return result


def find_repeated_spans(text: str, window: int = _WINDOW) -> list[dict]:
    """找出重复出现（≥2 次）的连续 window 字片段，合并重叠窗口。"""
    paragraphs = [p.strip() for p in re.split(r"\n{2,}|\n", text or "") if p.strip()]
    windows: dict[str, list[tuple[int, int]]] = {}
    for p_index, paragraph in enumerate(paragraphs):
        norm = match_norm(_MARKDOWN_MARK_RE.sub("", paragraph))
        if len(norm) < window:
            continue
        seen_in_para: set[str] = set()
        for offset in range(0, len(norm) - window + 1):
            piece = norm[offset : offset + window]
            if piece in seen_in_para:
                continue
            seen_in_para.add(piece)
            windows.setdefault(piece, []).append((p_index, offset))

    repeated: list[dict] = []
    reported: set[str] = set()
    covered: dict[int, list[tuple[int, int]]] = {}
    for piece, locations in windows.items():
        if len(locations) < 2:
            continue
        if piece in reported:
            continue
        if any(piece in other or other in piece for other in reported):
            continue
        # 同一处重复的相邻滑动窗口不再重复报
        if any(
            any(abs(offset - seen) < window // 2 for seen, _ in covered.get(p_index, []))
            for p_index, offset in locations
        ):
            continue
        reported.add(piece)
        for p_index, offset in locations:
            covered.setdefault(p_index, []).append((offset, offset + window))
        repeated.append(
            {
                "span": piece,
                "count": len(locations),
                "paragraphs": sorted({p_index + 1 for p_index, _ in locations}),
            }
        )
        if len(repeated) >= 20:
            break
    return repeated


def _normalize_quote(text: str) -> str:
    value = _CONTENT_TS_RE.sub("", text or "")
    value = _ORIGINAL_TS_RE.sub("", value)
    value = _BARE_TS_RE.sub("", value)
    value = _MARKDOWN_MARK_RE.sub("", value)
    value = re.sub(r"[…\.]{2,}", "", value)
    return _QUOTE_STRIP_RE.sub("", value).casefold()


def _has_quote_marks(text: str) -> bool:
    return any(pattern.search(text) for pattern in _QUOTE_RES)


def _quote_from_line(line: str) -> str:
    """从一行引用块里取出原话；优先取引号内文本，去掉时间码与列表符号。"""
    value = line.strip()
    value = re.sub(r"^\s*[-*]\s*", "", value)
    for pattern in _QUOTE_RES:
        match = pattern.search(value)
        if match:
            return match.group(1).strip()
    value = _CONTENT_TS_RE.sub("", value)
    value = _ORIGINAL_TS_RE.sub("", value)
    value = _BARE_TS_RE.sub("", value)
    value = _MARKDOWN_MARK_RE.sub("", value)
    return value.strip(" \t-—…")


def _is_non_quote_block(lines: list[str]) -> bool:
    """编者注、提示块、来源元信息、失败提示都不是直引。"""
    text = "\n".join(lines)
    plain = _MARKDOWN_MARK_RE.sub("", text).strip()
    if not plain:
        return True
    if "编者注" in text or "本章摘要生成失败" in text or "原片引用" in text:
        return True
    if re.search(r"\[!(?:NOTE|TIP|WARNING|IMPORTANT|CAUTION)\]", text, re.IGNORECASE):
        return True
    first = next((line.strip() for line in plain.splitlines() if line.strip()), "")
    if first.startswith(
        ("时长", "来源", "提示", "注意", "注：", "说明：", "处理：", "原因：", "本章摘要")
    ):
        return True
    return False


def _iter_quote_blocks(markdown: str):
    """按空行切出连续引用块，返回 (块文本行, 块后剩余文本)。"""
    lines = (markdown or "").splitlines(keepends=True)
    buffer: list[str] = []
    offset = 0
    start = 0
    for line in lines:
        if line.lstrip().startswith(">"):
            if not buffer:
                start = offset
            buffer.append(line)
        else:
            if buffer:
                yield [item.lstrip().lstrip(">").strip() for item in buffer], (
                    start,
                    offset,
                    markdown[offset:],
                )
                buffer = []
        offset += len(line)
    if buffer:
        yield [item.lstrip().lstrip(">").strip() for item in buffer], (
            start,
            offset,
            "",
        )


def extract_quotes(markdown: str) -> list[str]:
    """只抽取符合直引格式的引用块：带 ``*Content-[时间码]*`` 或位于章末直引区。"""
    quotes: list[str] = []
    for lines, (_, block_end, rest) in _iter_quote_blocks(markdown):
        if _is_non_quote_block(lines):
            continue
        text = "\n".join(lines)
        has_marker = bool(_CONTENT_TS_RE.search(text) or _ORIGINAL_TS_RE.search(text))
        next_heading = _HEADING_RE.search(rest)
        after_block = rest[: next_heading.start()] if next_heading else rest
        at_chapter_end = not after_block.strip()
        if not has_marker and not at_chapter_end:
            continue
        for line in lines:
            if not line.strip() or not _has_quote_marks(line):
                continue
            quote = _quote_from_line(line)
            if len(quote) < 8:
                continue
            quotes.append(quote)
    return list(dict.fromkeys(quote for quote in quotes if quote))


def count_parallel_topics(body: str) -> int:
    """统计单章并列主题数：优先数「本章论点」的列表项，没有时取最大连续列表块。"""
    lines = (body or "").splitlines()
    points = 0
    in_points = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(_POINTS_HEADING):
            in_points = True
            continue
        if in_points and stripped.startswith("**") and stripped.endswith("**"):
            in_points = False
        if in_points and _BULLET_RE.match(stripped):
            points += 1
    if points:
        return points

    best = 0
    current = 0
    for line in lines:
        stripped = line.strip()
        if _BULLET_RE.match(stripped) and len(line) - len(line.lstrip()) <= 3:
            current += 1
            best = max(best, current)
        elif stripped:
            current = 0
    return best


def _has_real_terms(body: str) -> bool:
    value = _strip_code_and_tables(body)
    value = _MARKDOWN_MARK_RE.sub(" ", value)
    if _NUMBER_RE.search(value):
        return True
    english = [token for token in _EN_TOKEN_RE.findall(value) if len(token) >= 2]
    if english:
        return True
    chinese = [token for token in _CN_TOKEN_RE.findall(value) if token not in ("暂无", "没有", "未提及")]
    return bool(chinese)


def _is_chapter_section(section: dict) -> bool:
    if "chapter" in section:
        return bool(section["chapter"])
    return bool(section.get("timestamps")) or bool(
        _CHAPTER_HEADING_RE.search(section["heading"])
    )


def check_note_density(
    markdown: str,
    transcript_text: str = "",
    duration_seconds: float = 0,
    *,
    note_depth: Optional[str] = None,
    min_cpm: Optional[float] = None,
    max_cpm: Optional[float] = None,
    max_topics: Optional[int] = None,
    require_quotes: bool = True,
) -> dict:
    """跑一次密度校验，返回结构化结果（不抛异常）。

    密度下限默认按笔记深度从评分卡读取（精简 60 / 标准 90 / 详细 120 字/分钟），
    也可用 ``DENSITY_MIN_CHARS_PER_MINUTE[_BRIEF|_STANDARD|_DEEP]`` 覆盖。
    低于阈值只产出 warnings，不决定任务终态。
    """
    depth = _normalize_depth(note_depth)
    min_cpm = min_chars_per_minute(depth) if min_cpm is None else min_cpm
    max_cpm = max_chars_per_minute() if max_cpm is None else max_cpm
    max_topics = max_topics_per_chapter() if max_topics is None else max_topics
    violations: list[dict] = []
    warnings: list[str] = []

    sections = parse_sections(markdown or "")
    chapter_sections = [section for section in sections if _is_chapter_section(section)]
    minutes_list = _chapter_minutes(chapter_sections, duration_seconds)
    chapter_reports: list[dict] = []
    for section, minutes in zip(chapter_sections, minutes_list):
        raw_cpm = section["chars"] / minutes if minutes else 0.0
        cpm = round(raw_cpm, 2)
        topics = count_parallel_topics(section["body"])
        # 用未四舍五入的实测值比较阈值，避免 89.9x 被显示成 90.0 后误判通过
        ok = min_cpm <= raw_cpm <= max_cpm
        chapter_reports.append(
            {
                "heading": section["heading"],
                "chars": section["chars"],
                "minutes": minutes,
                "chars_per_minute": cpm,
                "min_chars_per_minute": min_cpm,
                "max_chars_per_minute": max_cpm,
                "topics": topics,
                "ok": ok,
            }
        )
        if not ok:
            message = (
                f"「{section['heading']}」{cpm} 字/分钟，"
                f"超出 {min_cpm:g}~{max_cpm:g} 区间（{section['chars']} 字 / {minutes:g} 分钟）"
            )
            violations.append(
                {
                    "code": "chapter_density",
                    "level": "warning",
                    "location": section["heading"],
                    "message": message,
                }
            )
        if topics > max_topics:
            message = (
                f"「{section['heading']}」含 {topics} 个并列主题，"
                f"超过单章上限 {max_topics} 个，建议拆章或合并同类项"
            )
            violations.append(
                {
                    "code": "too_many_topics",
                    "level": "warning",
                    "location": section["heading"],
                    "message": message,
                }
            )

    total_minutes = float(duration_seconds or 0) / 60.0
    chapters_minutes = round(sum(item["minutes"] for item in chapter_reports), 2)
    timeline = {
        "total_minutes": round(total_minutes, 2),
        "chapters_minutes": chapters_minutes,
        "delta_minutes": round(chapters_minutes - total_minutes, 2),
    }
    if total_minutes > 0:
        for item in chapter_reports:
            if len(chapter_reports) > 1 and item["minutes"] > total_minutes * 0.9:
                message = (
                    f"「{item['heading']}」时长 {item['minutes']:g} 分钟，"
                    f"接近或超过整篇总时长 {total_minutes:g} 分钟，疑似时间码解析异常"
                )
                violations.append(
                    {
                        "code": "chapter_duration_outlier",
                        "level": "warning",
                        "location": item["heading"],
                        "message": message,
                    }
                )
        tolerance = max(1.0, total_minutes * 0.25)
        if len(chapter_reports) > 1 and abs(chapters_minutes - total_minutes) > tolerance:
            message = (
                f"章节时长合计 {chapters_minutes:g} 分钟，与整篇总时长 "
                f"{total_minutes:g} 分钟相差 {timeline['delta_minutes']:g} 分钟，"
                "疑似章节时间码或首尾边界解析异常"
            )
            violations.append(
                {
                    "code": "chapter_timeline_mismatch",
                    "level": "warning",
                    "location": "章节时长",
                    "message": message,
                }
            )

    repeated = find_repeated_spans(markdown or "")
    for item in repeated:
        message = f"连续 {_WINDOW} 字重复 {item['count']} 次：{item['span']}"
        violations.append(
            {"code": "repeated_span", "location": f"第 {item['paragraphs']} 段", "message": message}
        )

    empty_sections: list[str] = []
    placeholders: list[dict] = []
    for section in sections:
        heading = section["heading"]
        body = section["body"]
        body_without_markup = _MARKDOWN_MARK_RE.sub("", _strip_code_and_tables(body)).strip()
        normalized_body = re.sub(r"\s+", "", body_without_markup)
        is_term_section = bool(_TERM_SECTION_RE.search(heading))
        if not normalized_body or _EMPTY_BODY_RE.match(normalized_body):
            empty_sections.append(heading)
            violations.append(
                {"code": "empty_shell", "location": heading, "message": f"「{heading}」正文为空或只有占位词"}
            )
        elif is_term_section and not _has_real_terms(body):
            empty_sections.append(heading)
            violations.append(
                {
                    "code": "empty_shell",
                    "location": heading,
                    "message": f"「{heading}」没有可索引的术语或数字，属于空壳节",
                }
            )
        for pattern, label in _PLACEHOLDER_PATTERNS:
            for match in pattern.finditer(body):
                placeholders.append(
                    {"location": heading, "text": match.group(0), "label": label}
                )
                violations.append(
                    {
                        "code": "placeholder",
                        "location": heading,
                        "message": f"未替换占位符（{label}）：{match.group(0)}",
                    }
                )

    unsupported_quotes: list[dict] = []
    transcript_norm = _QUOTE_STRIP_RE.sub("", transcript_text or "").casefold()
    if require_quotes and transcript_norm:
        for quote in extract_quotes(markdown or ""):
            normalized = _normalize_quote(quote)
            if not normalized:
                continue
            # 省略号切开后要求每一段都能在转写里找到，避免用拼接句冒充直引
            parts = [part for part in re.split(r"…+|\.{3,}", quote) if len(_normalize_quote(part)) >= 8]
            candidates = parts or [quote]
            if any(_normalize_quote(part) not in transcript_norm for part in candidates):
                unsupported_quotes.append({"quote": quote, "reason": "not_in_transcript"})
                violations.append(
                    {
                        "code": "quote_not_locatable",
                        "location": "直引",
                        "message": f"直引无法在转写中逐字定位：{quote[:40]}",
                    }
                )

    for violation in violations:
        warnings.append(f"[密度校验] {violation['message']}")

    return {
        "schema": SCHEMA,
        "passed": not violations,
        "thresholds": {
            "note_depth": depth,
            "min_chars_per_minute": min_cpm,
            "max_chars_per_minute": max_cpm,
            "max_topics_per_chapter": max_topics,
        },
        "checks": {
            "chapters": chapter_reports,
            "timeline": timeline,
            "repeated_spans": repeated,
            "empty_shell_sections": empty_sections,
            "placeholders": placeholders,
            "unsupported_quotes": unsupported_quotes,
        },
        "violations": violations,
        "warnings": warnings,
        "violation_count": len(violations),
    }


def density_warnings(result: dict, limit: int = 8) -> list[str]:
    """把结构化结果压缩成状态文件里的 warnings（最多 limit 条）。"""
    warnings = list(result.get("warnings") or [])
    if len(warnings) > limit:
        remaining = len(warnings) - limit
        warnings = warnings[:limit] + [f"[密度校验] 另有 {remaining} 条问题，详见 artifacts/density.json"]
    return warnings
