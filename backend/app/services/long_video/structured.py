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
    repeated_span,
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
    seen: set[tuple[str, str]] = set()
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
        # 同名不同义必须保留成两行：按「数值 + 口径」去重，而不是只按数值
        marker = (number.casefold(), context.casefold())
        if not number or marker in seen:
            continue
        seen.add(marker)
        result.append(
            {"value": sanitize_model_timestamps(number), "context": sanitize_model_timestamps(context)}
        )
        if len(result) >= limit:
            break
    return result


def _normalize_quotes(value: Any, limit: int = 8) -> list[dict[str, str]]:
    """逐字直引：{"ts","text"}；ts 保留原始写法，由校验环节对齐分段起点。"""
    if value is None:
        return []
    items: list[Any]
    if isinstance(value, dict):
        if "quotes" in value and isinstance(value["quotes"], (list, dict)):
            return _normalize_quotes(value["quotes"], limit)
        items = [value]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = [value]

    result: list[dict[str, str]] = []
    for item in items:
        if isinstance(item, str):
            text, ts = clean_inline(item), ""
        elif isinstance(item, dict):
            text = _as_text(
                item.get("text") or item.get("quote") or item.get("content") or item.get("原文")
            )
            ts = _as_text(item.get("ts") or item.get("time") or item.get("timestamp") or item.get("时间"))
        else:
            continue
        if not text:
            continue
        result.append({"ts": ts, "text": text})
        if len(result) >= limit:
            break
    return result


def _normalize_visuals(value: Any, limit: int = 12) -> list[dict[str, str]]:
    """本章关键画面：{"ts","description"}；ts 保留原始写法，落盘前按章节区间校正。"""
    if value is None:
        return []
    items: list[Any]
    if isinstance(value, dict):
        if "visuals" in value and isinstance(value["visuals"], (list, dict)):
            return _normalize_visuals(value["visuals"], limit)
        items = [value]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = [value]

    result: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        if isinstance(item, str):
            ts, description = "", clean_inline(item)
        elif isinstance(item, dict):
            ts = _as_text(
                item.get("ts")
                or item.get("time")
                or item.get("timestamp")
                or item.get("时间")
            )
            description = _as_text(
                item.get("description")
                or item.get("desc")
                or item.get("scene")
                or item.get("content")
                or item.get("画面")
                or item.get("描述")
            )
        else:
            continue
        if not description:
            continue
        marker = (ts, description.casefold())
        if marker in seen:
            continue
        seen.add(marker)
        result.append({"ts": ts, "description": description})
        if len(result) >= limit:
            break
    return result


_CARD_POINT_KEYS = ("points", "point", "arguments", "key_points", "论点", "要点")
_CARD_EVIDENCE_KEYS = ("evidence", "examples", "data", "supports", "支撑", "例子", "数据")
_CARD_CONCLUSION_KEYS = ("conclusion", "summary", "本章结论", "结论")
_CARD_QUESTION_KEYS = ("open_questions", "questions", "待确认问题", "疑问")
_CARD_TERM_KEYS = ("terms", "key_terms", "关键术语", "术语")
_CARD_NUMBER_KEYS = ("numbers", "key_numbers", "关键数字", "数据点")
_CARD_QUOTE_KEYS = ("quotes", "quote", "直引", "原话")
_CARD_VISUAL_KEYS = ("visuals", "visual", "screenshots", "画面")
_CARD_TITLE_KEYS = ("title", "章节标题", "标题")
_CARD_EMPTY_KEYS = ("empty", "is_empty", "无实质内容")
_CARD_EMPTY_REASON_KEYS = ("empty_reason", "reason", "空章原因")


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
    """解析单章要点卡；章节时间区间强制取自提纲，标题优先用模型给出的主题化标题。"""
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
    quotes = _normalize_quotes(_pick(data, _CARD_QUOTE_KEYS))
    visuals = _normalize_visuals(_pick(data, _CARD_VISUAL_KEYS))
    empty = bool(data.get("empty") is True or data.get("is_empty") is True)
    empty_reason = sanitize_model_timestamps(_as_text(_pick(data, _CARD_EMPTY_REASON_KEYS)))

    # 模型没给标题就沿用提纲标题；给了就用模型的主题化标题（校验阶段拦首句照抄）
    model_title = sanitize_model_timestamps(_as_text(_pick(data, _CARD_TITLE_KEYS)))
    title = truncate(model_title, 22) or outline.title

    if not empty and not (points or evidence or conclusion or quotes):
        raise StructuredOutputError("章节要点卡缺少 points / evidence / conclusion / quotes")

    return ChapterCard(
        index=outline.index,
        title=title,
        start=outline.start,
        end=outline.end,
        points=points,
        evidence=evidence,
        conclusion=conclusion,
        open_questions=questions,
        terms=terms,
        numbers=numbers,
        quotes=quotes,
        visuals=visuals,
        empty=empty,
        empty_reason=empty_reason,
        status="ok",
    )


def merge_cards(cards: list[ChapterCard], outline: ChapterOutline) -> ChapterCard:
    """把同一章节多个分片的要点卡合并成一张。

    合并阶段不允许用已写过的内容加长篇幅：与前面已有条目连续 20 字相同的
    条目直接丢弃（同一事实只保留信息最全的一处）。
    """
    usable = [card for card in cards if card.is_usable()]
    if not usable:
        if any(card.empty for card in cards):
            reasons = dedupe_preserve(card.empty_reason for card in cards if card.empty_reason)
            return empty_card(outline, "；".join(reasons))
        raise StructuredOutputError("章节所有分片的要点卡均不可用")

    points: list[str] = []
    evidence: list[str] = []
    questions: list[str] = []
    terms: list[dict[str, str]] = []
    numbers: list[dict[str, str]] = []
    quotes: list[dict[str, str]] = []
    visuals: list[dict[str, str]] = []
    conclusion = ""
    title = ""
    for card in usable:
        points.extend(card.points)
        evidence.extend(card.evidence)
        questions.extend(card.open_questions)
        terms.extend(card.terms)
        numbers.extend(card.numbers)
        quotes.extend(card.quotes)
        visuals.extend(card.visuals)
        if len(card.conclusion) > len(conclusion):
            conclusion = card.conclusion
        if not title and card.title and card.title != outline.title:
            title = card.title

    merged_terms: list[dict[str, str]] = []
    seen_terms: set[str] = set()
    for term in terms:
        marker = term["term"].casefold()
        if marker and marker not in seen_terms:
            seen_terms.add(marker)
            merged_terms.append(term)

    merged_numbers: list[dict[str, str]] = []
    seen_numbers: set[tuple[str, str]] = set()
    for number in numbers:
        marker = (number["value"].casefold(), number.get("context", "").casefold())
        if number["value"] and marker not in seen_numbers:
            seen_numbers.add(marker)
            merged_numbers.append(number)

    merged_quotes: list[dict[str, str]] = []
    seen_quotes: set[str] = set()
    for quote in quotes:
        marker = quote["text"].casefold()
        if marker and marker not in seen_quotes:
            seen_quotes.add(marker)
            merged_quotes.append(quote)

    merged_visuals: list[dict[str, str]] = []
    seen_visuals: set[tuple[str, str]] = set()
    for visual in visuals:
        marker = (visual.get("ts", ""), visual.get("description", "").casefold())
        if visual.get("description") and marker not in seen_visuals:
            seen_visuals.add(marker)
            merged_visuals.append(visual)

    return ChapterCard(
        index=outline.index,
        title=title or outline.title,
        start=outline.start,
        end=outline.end,
        points=_drop_repeated(points),
        evidence=_drop_repeated(evidence),
        conclusion=sanitize_model_timestamps(conclusion),
        open_questions=_drop_repeated(questions),
        terms=merged_terms,
        numbers=merged_numbers,
        quotes=merged_quotes,
        visuals=merged_visuals,
        status="ok",
    )


def _drop_repeated(items: list[str]) -> list[str]:
    """去掉与前文连续 20 字相同的条目，防止合并阶段靠复述加长篇幅。"""
    kept: list[str] = []
    for item in dedupe_preserve(items):
        if kept and repeated_span(item, kept):
            continue
        kept.append(item)
    return kept


def empty_card(outline: ChapterOutline, reason: str = "") -> ChapterCard:
    """整章无知识性内容：成稿阶段降为章前编者注，不占章节编号。"""
    return ChapterCard(
        index=outline.index,
        title=outline.title,
        start=outline.start,
        end=outline.end,
        empty=True,
        empty_reason=sanitize_model_timestamps(reason),
        status="ok",
    )


def failed_card(
    outline: ChapterOutline,
    error: Optional[str] = None,
    source_chars: int = 0,
) -> ChapterCard:
    """章节摘要重试仍失败：不再用转写摘录冒充整章，正文会明确标注失败。

    空卡是刻意的：调用方（assembler）看到 status != "ok" 会写「本章摘要生成失败」，
    而不是把一百多字的兜底句当成整章内容。
    """
    detail = (error or "未知原因").strip()
    if source_chars:
        detail = f"{detail}（原文约 {source_chars} 字）"
    return ChapterCard(
        index=outline.index,
        title=outline.title,
        start=outline.start,
        end=outline.end,
        points=[],
        evidence=[],
        conclusion="",
        open_questions=[],
        terms=[],
        numbers=[],
        status="failed",
        error=detail,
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
