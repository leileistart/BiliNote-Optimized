"""结构化输出解析与兜底。

模型返回的 JSON 可能被代码块包裹、带尾逗号、字段名中英混杂，
这里统一做容错解析和归一化。章节时间戳一律以提纲为准，模型给的时间会被覆盖。
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Iterable, Optional

from app.services.long_video.text_utils import (
    clean_inline,
    dedupe_preserve,
    extract_number_facts,
    extract_terms,
    sanitize_model_timestamps,
    split_sentences,
    truncate,
)
from app.services.long_video.types import ChapterCard, ChapterOutline, ComposeResult, Thread


class StructuredOutputError(ValueError):
    """模型输出无法解析为约定的结构化 JSON。"""


def _strip_fence(text: str) -> str:
    value = (text or "").strip()
    fence = re.search(r"```(?:json|JSON)?\s*(.*?)```", value, re.DOTALL)
    if fence:
        value = fence.group(1).strip()
    return value


def _balanced_slice(text: str, start: int) -> Optional[str]:
    """从 start 处的 { 或 [ 开始，返回配对的 JSON 子串（正确处理字符串与转义）。"""
    opener = text[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        char = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


def _repair_json(text: str) -> str:
    repaired = re.sub(r",\s*([}\]])", r"\1", text)
    return repaired


def extract_json(text: str) -> Any:
    """从模型文本中提取第一个可解析的 JSON 对象/数组。"""
    if not text or not str(text).strip():
        raise StructuredOutputError("模型返回为空，无法解析 JSON")

    value = _strip_fence(str(text))
    attempts = [value]
    for idx, char in enumerate(value):
        if char in "{[":
            candidate = _balanced_slice(value, idx)
            if candidate:
                attempts.append(candidate)
                break

    for candidate in attempts:
        for variant in (candidate, _repair_json(candidate)):
            try:
                return json.loads(variant)
            except (json.JSONDecodeError, TypeError):
                continue
    raise StructuredOutputError(f"无法从模型输出中解析 JSON：{truncate(value, 120)}")


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return clean_inline(value)
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _as_list(value: Any, limit: int = 40) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = split_sentences(value)
        if not parts:
            return []
        # 单行多要点用换行/分号区分；普通句子保留整句
        if "\n" in value:
            parts = [part.strip() for part in value.splitlines() if part.strip()]
        return dedupe_preserve(parts)[:limit]
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, (list, tuple, set)):
        return []

    result: list[str] = []
    for item in value:
        if isinstance(item, dict):
            text = ""
            for key in ("text", "content", "point", "description", "value", "内容", "要点", "描述"):
                if item.get(key):
                    text = _as_text(item.get(key))
                    break
            if not text:
                text = _as_text(", ".join(str(v) for v in item.values() if v))
        else:
            text = _as_text(item)
        if text:
            result.append(text)
    return dedupe_preserve(result)[:limit]


def _normalize_terms(value: Any, limit: int = 30) -> list[dict[str, str]]:
    if value is None:
        return []
    items: list[Any]
    if isinstance(value, dict):
        # 支持 {"术语": "释义"} 与 {"terms": [...]} 两种形态
        if "terms" in value and isinstance(value["terms"], (list, dict)):
            return _normalize_terms(value["terms"], limit)
        items = [{"term": key, "meaning": item} for key, item in value.items()]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = [value]

    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            term, meaning = clean_inline(item), ""
        elif isinstance(item, dict):
            term = _as_text(
                item.get("term") or item.get("name") or item.get("术语") or item.get("名称")
            )
            meaning = _as_text(
                item.get("meaning")
                or item.get("definition")
                or item.get("explain")
                or item.get("释义")
                or item.get("说明")
                or item.get("解释")
            )
        else:
            continue
        marker = term.casefold()
        if not term or marker in seen:
            continue
        seen.add(marker)
        result.append({"term": sanitize_model_timestamps(term), "meaning": sanitize_model_timestamps(meaning)})
        if len(result) >= limit:
            break
    return result


def _normalize_numbers(value: Any, limit: int = 30) -> list[dict[str, str]]:
    if value is None:
        return []
    items: list[Any]
    if isinstance(value, dict):
        if "numbers" in value and isinstance(value["numbers"], (list, dict)):
            return _normalize_numbers(value["numbers"], limit)
        items = [{"value": key, "context": item} for key, item in value.items()]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = [value]

    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            number, context = clean_inline(item), ""
        elif isinstance(item, dict):
            number = _as_text(
                item.get("value")
                or item.get("number")
                or item.get("数据")
                or item.get("数字")
                or item.get("数值")
            )
            context = _as_text(
                item.get("context")
                or item.get("description")
                or item.get("meaning")
                or item.get("上下文")
                or item.get("说明")
            )
        else:
            continue
        marker = number.casefold()
        if not number or marker in seen:
            continue
        seen.add(marker)
        result.append(
            {"value": sanitize_model_timestamps(number), "context": sanitize_model_timestamps(context)}
        )
        if len(result) >= limit:
            break
    return result


_CARD_POINT_KEYS = ("points", "point", "arguments", "key_points", "论点", "要点")
_CARD_EVIDENCE_KEYS = ("evidence", "examples", "data", "supports", "支撑", "例子", "数据")
_CARD_CONCLUSION_KEYS = ("conclusion", "summary", "本章结论", "结论")
_CARD_QUESTION_KEYS = ("open_questions", "questions", "待确认问题", "疑问")
_CARD_TERM_KEYS = ("terms", "key_terms", "关键术语", "术语")
_CARD_NUMBER_KEYS = ("numbers", "key_numbers", "关键数字", "数据点")


def _pick(data: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, "", [], {}):
            return data[key]
    return None


def _sanitize_list(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        cleaned = sanitize_model_timestamps(value)
        if cleaned:
            result.append(cleaned)
    return dedupe_preserve(result)


def parse_chapter_card(raw: str, outline: ChapterOutline) -> ChapterCard:
    """解析单章要点卡；时间区间强制取自提纲。"""
    data = extract_json(raw)
    if isinstance(data, list):
        data = next((item for item in data if isinstance(item, dict)), None)
    if not isinstance(data, dict):
        raise StructuredOutputError("章节要点卡不是 JSON 对象")
    for wrapper in ("card", "chapter", "data", "result"):
        if isinstance(data.get(wrapper), dict):
            data = data[wrapper]
            break

    points = _sanitize_list(_as_list(_pick(data, _CARD_POINT_KEYS)))
    evidence = _sanitize_list(_as_list(_pick(data, _CARD_EVIDENCE_KEYS)))
    conclusion = sanitize_model_timestamps(_as_text(_pick(data, _CARD_CONCLUSION_KEYS)))
    questions = _sanitize_list(_as_list(_pick(data, _CARD_QUESTION_KEYS)))
    terms = _normalize_terms(_pick(data, _CARD_TERM_KEYS))
    numbers = _normalize_numbers(_pick(data, _CARD_NUMBER_KEYS))

    if not (points or evidence or conclusion):
        raise StructuredOutputError("章节要点卡缺少 points / evidence / conclusion")

    return ChapterCard(
        index=outline.index,
        title=outline.title,
        start=outline.start,
        end=outline.end,
        points=points,
        evidence=evidence,
        conclusion=conclusion,
        open_questions=questions,
        terms=terms,
        numbers=numbers,
        status="ok",
    )


def merge_cards(cards: list[ChapterCard], outline: ChapterOutline) -> ChapterCard:
    """把同一章节多个分片的要点卡合并成一张。"""
    usable = [card for card in cards if card.is_usable()]
    if not usable:
        raise StructuredOutputError("章节所有分片的要点卡均不可用")

    points: list[str] = []
    evidence: list[str] = []
    questions: list[str] = []
    terms: list[dict[str, str]] = []
    numbers: list[dict[str, str]] = []
    conclusion = ""
    for card in usable:
        points.extend(card.points)
        evidence.extend(card.evidence)
        questions.extend(card.open_questions)
        terms.extend(card.terms)
        numbers.extend(card.numbers)
        if len(card.conclusion) > len(conclusion):
            conclusion = card.conclusion

    merged_terms: list[dict[str, str]] = []
    seen_terms: set[str] = set()
    for term in terms:
        marker = term["term"].casefold()
        if marker and marker not in seen_terms:
            seen_terms.add(marker)
            merged_terms.append(term)

    merged_numbers: list[dict[str, str]] = []
    seen_numbers: set[str] = set()
    for number in numbers:
        marker = number["value"].casefold()
        if marker and marker not in seen_numbers:
            seen_numbers.add(marker)
            merged_numbers.append(number)

    return ChapterCard(
        index=outline.index,
        title=outline.title,
        start=outline.start,
        end=outline.end,
        points=_sanitize_list(points),
        evidence=_sanitize_list(evidence),
        conclusion=sanitize_model_timestamps(conclusion),
        open_questions=_sanitize_list(questions),
        terms=merged_terms,
        numbers=merged_numbers,
        status="ok",
    )


def fallback_card(outline: ChapterOutline, chapter_text: str, error: Optional[str] = None) -> ChapterCard:
    """章节生成失败时，用转写原文构造可用的兜底卡（明确标记 failed）。"""
    sentences = [item for item in split_sentences(chapter_text) if len(clean_inline(item)) >= 6]
    points = _sanitize_list(sentences[:4])
    if not points and outline.gist:
        points = [sanitize_model_timestamps(outline.gist)]
    evidence = _sanitize_list([item for item in sentences if re.search(r"\d", item)][:3])
    numbers = extract_number_facts(chapter_text)
    conclusion = sanitize_model_timestamps(sentences[-1]) if sentences else sanitize_model_timestamps(outline.gist)
    terms = [{"term": term, "meaning": ""} for term in (outline.terms or extract_terms(chapter_text))]

    return ChapterCard(
        index=outline.index,
        title=outline.title,
        start=outline.start,
        end=outline.end,
        points=points or ["（本章缺少可用转写文本，仅保留章节位置）"],
        evidence=evidence,
        conclusion=conclusion,
        open_questions=[],
        terms=terms,
        numbers=numbers,
        status="failed",
        error=error,
    )


def parse_threads(raw: str, valid_chapters: Iterable[int]) -> list[Thread]:
    """解析全局主线，过滤不存在的章节号。"""
    data = extract_json(raw)
    if isinstance(data, dict):
        items = data.get("threads") or data.get("mainlines") or data.get("lines") or data.get("主线")
        if isinstance(items, dict):
            items = list(items.values())
    else:
        items = data
    if not isinstance(items, list):
        raise StructuredOutputError("全局主线不是数组")

    valid = {int(item) for item in valid_chapters}
    threads: list[Thread] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        thread = Thread.from_dict(item)
        thread.title = sanitize_model_timestamps(clean_inline(thread.title))
        thread.summary = sanitize_model_timestamps(clean_inline(thread.summary))
        thread.chapters = [idx for idx in thread.chapters if idx in valid]
        if thread.title or thread.summary:
            threads.append(thread)
    if not threads:
        raise StructuredOutputError("全局主线为空")
    return threads


def parse_compose(raw: str) -> ComposeResult:
    data = extract_json(raw)
    if isinstance(data, list):
        data = next((item for item in data if isinstance(item, dict)), None)
    if not isinstance(data, dict):
        raise StructuredOutputError("成稿文案不是 JSON 对象")
    for wrapper in ("compose", "result", "data"):
        if isinstance(data.get(wrapper), dict):
            data = data[wrapper]
            break

    conclusion = sanitize_model_timestamps(
        _as_text(
            data.get("one_line_conclusion")
            or data.get("conclusion")
            or data.get("一句话结论")
            or data.get("结论")
        )
    )
    highlights = _sanitize_list(
        _as_list(data.get("highlights") or data.get("本期看点") or data.get("看点"))
    )
    actions = _sanitize_list(
        _as_list(data.get("actions") or data.get("checklist") or data.get("可执行清单"))
    )
    if not conclusion and not highlights and not actions:
        raise StructuredOutputError("成稿文案为空")
    return ComposeResult(one_line_conclusion=conclusion, highlights=highlights, actions=actions)


def fallback_threads(cards: list[ChapterCard], min_threads: int = 3, max_threads: int = 7) -> list[Thread]:
    """按章节顺序把要点卡归并为 3~7 条主线（确定性兜底）。"""
    if not cards:
        return []
    if len(cards) <= min_threads:
        count = len(cards)
    else:
        count = min(max_threads, max(min_threads, round(len(cards) / 2)))
    size = max(1, math.ceil(len(cards) / count))

    threads: list[Thread] = []
    for start in range(0, len(cards), size):
        group = cards[start : start + size]
        if not group:
            continue
        first, last = group[0], group[-1]
        title = f"主线：{first.title}" if first.index == last.index else f"主线：{first.title} → {last.title}"
        summary = "；".join(card.conclusion or (card.points[0] if card.points else "") for card in group)
        threads.append(
            Thread(
                title=truncate(title, 40),
                summary=truncate(summary, 160),
                chapters=[card.index for card in group],
            )
        )

    while len(threads) > max_threads:
        tail = threads.pop()
        threads[-1].chapters.extend(tail.chapters)
        threads[-1].summary = truncate(f"{threads[-1].summary}；{tail.summary}", 200)
    return threads


def fallback_compose(cards: list[ChapterCard], threads: list[Thread]) -> ComposeResult:
    """不调用模型时的全局文案兜底。"""
    conclusion = ""
    if threads:
        conclusion = threads[0].summary
    if not conclusion:
        for card in cards:
            if card.conclusion:
                conclusion = card.conclusion
                break
    if not conclusion and cards:
        conclusion = cards[0].points[0] if cards[0].points else cards[0].title

    highlights: list[str] = []
    for card in cards:
        for point in card.points[:2]:
            highlights.append(point)
        if len(highlights) >= 6:
            break
    if not highlights:
        highlights = [card.conclusion for card in cards if card.conclusion][:6]

    actions = [card.conclusion for card in cards if card.conclusion][:8]
    return ComposeResult(
        one_line_conclusion=truncate(conclusion, 160),
        highlights=dedupe_preserve(highlights)[:6],
        actions=dedupe_preserve(actions)[:8],
    )
