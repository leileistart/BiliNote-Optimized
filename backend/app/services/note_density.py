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
_CONTENT_TS_RE = re.compile(r"Content-\[?(\d{1,2}):(\d{2})\]?")
_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_TABLE_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)
_MARKDOWN_MARK_RE = re.compile(r"(\*\*|__|\*|_|~~|#+|>)")
_URL_RE = re.compile(r"https?://\S+")
_QUOTE_RES = (
    re.compile(r"「([^」\n]{8,160})」"),
    re.compile(r"“([^”\n]{8,160})”"),
    re.compile(r"『([^』\n]{8,160})』"),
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
_EN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+#\-]{1,}")
_CN_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_QUOTE_STRIP_RE = re.compile(r"[\s\u3000,，.。!！?？;；:：、…·\-—_~～\"'“”‘’「」『』（）()\[\]【】《》<>/\\|*#`]+")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def min_chars_per_minute() -> float:
    return _env_float("DENSITY_MIN_CHARS_PER_MINUTE", 3)


def max_chars_per_minute() -> float:
    return _env_float("DENSITY_MAX_CHARS_PER_MINUTE", 400)


def _strip_code_and_tables(text: str) -> str:
    value = _FENCE_RE.sub(" ", text or "")
    value = _TABLE_RE.sub(" ", value)
    value = _INLINE_CODE_RE.sub(" ", value)
    return value


def count_body_chars(text: str) -> int:
    """只统计正文实义字符：去掉代码、表格、Markdown 标记、时间戳与空白。"""
    value = _strip_code_and_tables(text)
    value = _CONTENT_TS_RE.sub(" ", value)
    value = _URL_RE.sub(" ", value)
    value = _MARKDOWN_MARK_RE.sub(" ", value)
    value = re.sub(r"\s+", "", value)
    return len(value)


def parse_sections(markdown: str) -> list[dict]:
    """按 H2 切章，返回 [{heading, body, chars, start, end}]。"""
    text = markdown or ""
    matches = list(_HEADING_RE.finditer(text))
    sections: list[dict] = []
    for index, match in enumerate(matches):
        if len(match.group(1)) != 2:
            continue
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[start:end]
        sections.append(
            {
                "heading": match.group(2).strip(),
                "body": body,
                "chars": count_body_chars(body),
                "timestamps": [
                    int(m.group(1)) * 60 + int(m.group(2))
                    for m in _CONTENT_TS_RE.finditer(body)
                ],
            }
        )
    return sections


def _chapter_minutes(sections: list[dict], duration_seconds: float) -> list[float]:
    """章节时长：优先用 Content 时间戳的跨度，缺失时按时长 / 章节数均摊。"""
    duration = max(0.0, float(duration_seconds or 0))
    if not sections:
        return []
    result: list[float] = []
    for index, section in enumerate(sections):
        stamps = section.get("timestamps") or []
        if stamps:
            start = min(stamps)
            next_start = None
            for later in sections[index + 1 :]:
                if later.get("timestamps"):
                    next_start = min(later["timestamps"])
                    break
            end = next_start if next_start and next_start > start else (duration or start + 60)
        else:
            start = 0
            end = duration or 60
        minutes = max((end - start) / 60.0, 0.5)
        result.append(round(minutes, 2))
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
    value = _MARKDOWN_MARK_RE.sub("", value)
    value = re.sub(r"[…\.]{2,}", "", value)
    return _QUOTE_STRIP_RE.sub("", value).casefold()


def extract_quotes(markdown: str) -> list[str]:
    quotes: list[str] = []
    for pattern in _QUOTE_RES:
        quotes.extend(match.group(1).strip() for match in pattern.finditer(markdown or ""))
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith(">"):
            continue
        value = stripped.lstrip(">").strip()
        if len(value) < 8 or "原片引用" in value:
            continue
        # 来源链接 / 时间跳转不是直引，避免把元信息当成引用去核对
        if "http://" in value or "https://" in value or value.startswith(("来源链接", "原片", "来源：")):
            continue
        if _CONTENT_TS_RE.search(value):
            continue
        if re.match(r"^[-*]\s*\[", value):
            continue
        quotes.append(value)
    return list(dict.fromkeys(quote for quote in quotes if quote))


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


def check_note_density(
    markdown: str,
    transcript_text: str = "",
    duration_seconds: float = 0,
    *,
    min_cpm: Optional[float] = None,
    max_cpm: Optional[float] = None,
    require_quotes: bool = True,
) -> dict:
    """跑一次密度校验，返回结构化结果（不抛异常）。"""
    min_cpm = min_chars_per_minute() if min_cpm is None else min_cpm
    max_cpm = max_chars_per_minute() if max_cpm is None else max_cpm
    violations: list[dict] = []
    warnings: list[str] = []

    sections = parse_sections(markdown or "")
    minutes_list = _chapter_minutes(sections, duration_seconds)
    chapter_reports: list[dict] = []
    for section, minutes in zip(sections, minutes_list):
        # 只对真正的「章节」做密度判定；一句话结论 / 术语索引这类短节天然字数少
        is_chapter = bool(section.get("timestamps")) or bool(
            _CHAPTER_HEADING_RE.search(section["heading"])
        )
        if not is_chapter:
            continue
        cpm = round(section["chars"] / minutes, 1) if minutes else 0.0
        ok = min_cpm <= cpm <= max_cpm
        chapter_reports.append(
            {
                "heading": section["heading"],
                "chars": section["chars"],
                "minutes": minutes,
                "chars_per_minute": cpm,
                "ok": ok,
            }
        )
        if not ok:
            message = (
                f"「{section['heading']}」{cpm} 字/分钟，"
                f"超出 {min_cpm:g}~{max_cpm:g} 区间（{section['chars']} 字 / {minutes:g} 分钟）"
            )
            violations.append(
                {"code": "chapter_density", "location": section["heading"], "message": message}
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
        "checks": {
            "chapters": chapter_reports,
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
