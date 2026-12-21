"""固定七段式成稿组装与时间戳回填。

七段：
  1. 一句话结论
  2. 本期看点（含全局主线）
  3. 章节导航
  4. 正文
  5. 关键数据与名词表
  6. 可执行清单
  7. 存疑与未展开

所有时间区间都由本模块根据 outline 的章节 start/end 生成，模型文本中的
时间戳已被清洗，因此不存在模型编造时间戳的问题。
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

from app.services.long_video.text_utils import (
    dedupe_preserve,
    format_duration,
    format_range,
    format_timestamp,
    sanitize_model_timestamps,
    truncate,
)
from app.services.long_video.types import ChapterCard, ComposeResult, OutlinePlan, Thread

_BODY = "__body__"

# 每种笔记类型的章节骨架：leading → body → trailing。
# general 保留原有七段式标题，兼容旧产物与既有测试；其余类型按 P0 类型骨架映射。
_TYPE_LAYOUTS: dict[str, tuple[tuple[str, str], ...]] = {
    "general": (
        ("一句话结论", "conclusion"),
        ("本期看点", "highlights"),
        ("章节导航", "nav"),
        (_BODY, "正文"),
        ("关键数据与名词表", "glossary"),
        ("可执行清单", "actions"),
        ("存疑与未展开", "questions"),
    ),
    "article": (
        ("观点标题", "conclusion"),
        ("导语", "highlights"),
        (_BODY, "道法术"),
        ("金句", "quotes"),
    ),
    "decision": (
        ("结论", "conclusion"),
        ("事实", "highlights"),
        (_BODY, "解释"),
        ("行动", "actions"),
        ("存疑", "questions"),
    ),
    "tutorial": (
        ("目标", "conclusion"),
        ("前置条件", "highlights"),
        (_BODY, "步骤"),
        ("坑", "questions"),
        ("验证", "actions"),
    ),
    "academic": (
        ("研究问题", "conclusion"),
        ("方法", "highlights"),
        ("结论", "threads"),
        (_BODY, "证据"),
        ("局限", "questions"),
        ("引用", "glossary"),
    ),
    "minutes": (
        ("议题", "nav"),
        ("结论", "highlights"),
        (_BODY, "原文"),
        ("待办", "actions"),
        ("分歧", "questions"),
    ),
    "journal": (
        ("时间线", "nav"),
        (_BODY, "片段"),
        ("感受", "highlights"),
        ("金句", "quotes"),
        ("画面", "visual"),
    ),
}

DEFAULT_NOTE_STYLE_TYPE = "general"
DEFAULT_NOTE_DEPTH = "standard"

# 深度对组装篇幅的硬性限制（brief / standard / deep）
_DEPTH_LIMITS = {
    "brief": {"highlights": 3, "actions": 5, "quotes": 3, "glossary": 5},
    "standard": {"highlights": 6, "actions": 10, "quotes": 5, "glossary": 12},
    "deep": {"highlights": 8, "actions": 14, "quotes": 6, "glossary": 30},
}


def _layout(note_style_type: Optional[str]) -> tuple[tuple[str, str], ...]:
    return _TYPE_LAYOUTS.get(note_style_type or DEFAULT_NOTE_STYLE_TYPE, _TYPE_LAYOUTS[DEFAULT_NOTE_STYLE_TYPE])


def _limits(note_depth: Optional[str]) -> dict[str, int]:
    return _DEPTH_LIMITS.get(note_depth or DEFAULT_NOTE_DEPTH, _DEPTH_LIMITS[DEFAULT_NOTE_DEPTH])


def section_titles(note_style_type: Optional[str] = None) -> list[str]:
    return [kind if title == _BODY else title for title, kind in _layout(note_style_type)]


def body_section_title(note_style_type: Optional[str] = None) -> str:
    for title, kind in _layout(note_style_type):
        if title == _BODY:
            return kind
    return "正文"


# 兼容旧调用：general 的七段式标题
SEVEN_SECTIONS = tuple(section_titles("general"))


def seven_section_headings() -> list[str]:
    return [f"## {name}" for name in SEVEN_SECTIONS]


def _card_map(cards: Iterable[ChapterCard]) -> dict[int, ChapterCard]:
    return {card.index: card for card in cards}


def _content_marker(seconds: float) -> str:
    return f"*Content-[{format_timestamp(seconds)}]"


def _table_cell(text: Optional[str]) -> str:
    value = sanitize_model_timestamps(text)
    value = value.replace("|", "\\|").replace("\n", " ")
    return value or "—"


def _strip_code_fence(text: str) -> str:
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value)
    return value.strip()


def _strip_headings(text: str) -> str:
    lines = []
    for line in _strip_code_fence(text).splitlines():
        if re.match(r"^\s{0,3}#{1,6}\s+", line):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def _conclusion_text(cards: list[ChapterCard], threads: list[Thread], compose: ComposeResult) -> str:
    conclusion = sanitize_model_timestamps(compose.one_line_conclusion)
    if not conclusion:
        for thread in threads:
            if thread.summary:
                conclusion = thread.summary
                break
    if not conclusion:
        for card in cards:
            if card.conclusion:
                conclusion = card.conclusion
                break
    return conclusion or "本视频按章节拆解后生成结构化笔记，具体结论见正文。"


def _highlight_items(cards: list[ChapterCard], compose: ComposeResult, limit: int) -> list[str]:
    highlights = [sanitize_model_timestamps(item) for item in compose.highlights if str(item).strip()]
    highlights = [item for item in highlights if item]
    if not highlights:
        for card in cards:
            for point in card.points[:2]:
                highlights.append(sanitize_model_timestamps(point))
            if len(highlights) >= limit:
                break
    highlights = dedupe_preserve(highlights)[:limit]
    if not highlights:
        highlights = ["各章节要点已按时间顺序整理，可从章节导航快速定位。"]
    return highlights


def _thread_lines(threads: list[Thread]) -> list[str]:
    lines: list[str] = []
    for idx, thread in enumerate(threads, start=1):
        summary = sanitize_model_timestamps(thread.summary)
        line = f"{idx}. **{sanitize_model_timestamps(thread.title) or f'主线 {idx}'}**"
        if summary:
            line += f"：{summary}"
        lines.append(line)
    return lines


def _nav_lines(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    include_content_markers: bool,
) -> list[str]:
    card_by_index = _card_map(cards)
    nav_lines: list[str] = []
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        chapter_title = sanitize_model_timestamps(card.title if card else chapter.title) or chapter.title
        gist = sanitize_model_timestamps(chapter.gist)
        if gist.startswith(chapter_title):
            gist = gist[len(chapter_title):].lstrip("，,。.;；:： ")
        line = f"{chapter.index}. [{format_range(chapter.start, chapter.end)}] {chapter_title}"
        if gist and gist != chapter_title:
            line += f" — {truncate(gist, 60)}"
        if include_content_markers:
            line += f" {_content_marker(chapter.start)}"
        nav_lines.append(line)
    return nav_lines


def _section_block(title: str, body: str) -> str:
    return f"## {title}\n\n{body.strip()}\n\n"


def build_leading_sections(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    threads: list[Thread],
    compose: ComposeResult,
    quality_label: str = "标准",
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
) -> list[str]:
    """生成 body 之前的段落。返回的每个元素是一段完整的 Markdown 分块。"""
    limits = _limits(note_depth)
    heading = f"# {sanitize_model_timestamps(title) or '视频笔记'}\n\n"
    meta = (
        f"> 时长 {format_duration(plan.duration)} ｜ {len(plan.chapters)} 章 ｜ "
        f"质量档位：{quality_label} ｜ 分层摘要生成\n\n"
    )
    parts = [heading + meta]

    for section_title, kind in _layout(note_style_type):
        if section_title == _BODY:
            break
        if kind == "conclusion":
            parts.append(_section_block(section_title, _conclusion_text(cards, threads, compose)))
        elif kind == "highlights":
            lines = [f"- {item}" for item in _highlight_items(cards, compose, limits["highlights"])]
            thread_lines = _thread_lines(threads)
            if thread_lines:
                lines.append("")
                lines.append("**贯穿主线**")
                lines.append("")
                lines.extend(thread_lines)
            parts.append(_section_block(section_title, "\n".join(lines)))
        elif kind == "threads":
            lines = _thread_lines(threads) or ["- 暂无可归并的跨章节主线。"]
            parts.append(_section_block(section_title, "\n".join(lines)))
        elif kind == "nav":
            lines = _nav_lines(plan, cards, include_content_markers) or ["- 暂无章节信息。"]
            parts.append(_section_block(section_title, "\n".join(lines)))
    return parts


def _card_body(card: ChapterCard) -> str:
    parts: list[str] = []
    if card.points:
        parts.append("**本章论点**\n\n" + "\n".join(f"- {point}" for point in card.points))
    if card.evidence:
        parts.append("**支撑例子或数据**\n\n" + "\n".join(f"- {item}" for item in card.evidence))
    if card.conclusion:
        parts.append(f"**本章结论**：{card.conclusion}")
    return "\n\n".join(parts)


def _failure_notice(chapter, card: ChapterCard, include_content_markers: bool) -> str:
    """章节摘要重试仍失败时的显式占位，绝不拿兜底句冒充整章内容。"""
    if include_content_markers:
        # 组装后由 replace_content_markers 换成「原片 @ mm:ss」可点击链接
        watch = _content_marker(chapter.start)
    else:
        watch = f"[{format_timestamp(chapter.start)}]"
    lines = [
        "> **本章摘要生成失败**",
        ">",
        f"> - 时间范围：[{format_range(chapter.start, chapter.end)}]",
    ]
    if card.error:
        lines.append(f"> - 原因：{sanitize_model_timestamps(card.error)}")
    lines.append(f"> - 处理：点击 {watch} 回看原片，或稍后只重跑本章")
    return "\n".join(lines)


def build_chapter_block(
    chapter,
    card: Optional[ChapterCard],
    body: str = "",
    include_content_markers: bool = False,
) -> str:
    """生成单章正文分块；时间区间始终来自 outline。"""
    if card is None:
        card = ChapterCard(
            index=chapter.index,
            title=chapter.title,
            start=chapter.start,
            end=chapter.end,
            status="failed",
            error="missing card",
        )

    heading = (
        f"### {chapter.index}. {sanitize_model_timestamps(card.title) or chapter.title} "
        f"[{format_range(chapter.start, chapter.end)}]"
    )
    if include_content_markers:
        heading += f" {_content_marker(chapter.start)}"
    parts = [heading]

    if card.status != "ok":
        parts.append(_failure_notice(chapter, card, include_content_markers))
        return "\n\n".join(part for part in parts if part) + "\n\n"

    cleaned_body = _strip_headings(body)
    if cleaned_body:
        parts.append(cleaned_body)
        if card.evidence:
            parts.append("**支撑例子或数据**\n\n" + "\n".join(f"- {item}" for item in card.evidence))
        if card.conclusion:
            parts.append(f"**本章结论**：{card.conclusion}")
    else:
        content = _card_body(card)
        if content:
            parts.append(content)

    return "\n\n".join(part for part in parts if part) + "\n\n"


def build_body_blocks(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    bodies: Optional[dict[int, str]] = None,
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
) -> list[str]:
    """生成正文段落，每章一个分块，便于流式推送。"""
    card_by_index = _card_map(cards)
    bodies = bodies or {}
    blocks: list[str] = []

    for chapter in plan.chapters:
        blocks.append(
            build_chapter_block(
                chapter=chapter,
                card=card_by_index.get(chapter.index),
                body=bodies.get(chapter.index, ""),
                include_content_markers=include_content_markers,
            )
        )

    return [f"## {body_section_title(note_style_type)}\n\n"] + blocks


def _chapter_label_map(plan: OutlinePlan) -> dict[int, str]:
    return {
        chapter.index: f"第{chapter.index}章 [{format_range(chapter.start, chapter.end)}]"
        for chapter in plan.chapters
    }


def _aggregate_terms(plan: OutlinePlan, cards: list[ChapterCard]) -> list[tuple[str, str, str]]:
    card_by_index = _card_map(cards)
    labels = _chapter_label_map(plan)
    merged: dict[str, dict] = {}
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        if not card:
            continue
        for item in card.terms:
            term = sanitize_model_timestamps(item.get("term", ""))
            if not term:
                continue
            marker = term.casefold()
            entry = merged.setdefault(marker, {"term": term, "meaning": "", "chapters": []})
            if not entry["meaning"] and item.get("meaning"):
                entry["meaning"] = sanitize_model_timestamps(item["meaning"])
            entry["chapters"].append(chapter.index)
    rows: list[tuple[str, str, str]] = []
    for entry in merged.values():
        chapter_text = "、".join(labels[idx] for idx in sorted(set(entry["chapters"])) if idx in labels)
        rows.append((entry["term"], entry["meaning"] or "—", chapter_text))
    return rows


def _aggregate_numbers(plan: OutlinePlan, cards: list[ChapterCard]) -> list[tuple[str, str, str]]:
    card_by_index = _card_map(cards)
    labels = _chapter_label_map(plan)
    merged: dict[str, dict] = {}
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        if not card:
            continue
        for item in card.numbers:
            value = sanitize_model_timestamps(item.get("value", ""))
            if not value:
                continue
            marker = value.casefold()
            entry = merged.setdefault(marker, {"value": value, "context": "", "chapters": []})
            if not entry["context"] and item.get("context"):
                entry["context"] = sanitize_model_timestamps(item["context"])
            entry["chapters"].append(chapter.index)
    rows: list[tuple[str, str, str]] = []
    for entry in merged.values():
        chapter_text = "、".join(labels[idx] for idx in sorted(set(entry["chapters"])) if idx in labels)
        rows.append((entry["value"], entry["context"] or "—", chapter_text))
    return rows


def _glossary_block(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    limit: int,
) -> str:
    term_rows = _aggregate_terms(plan, cards)[:limit]
    number_rows = _aggregate_numbers(plan, cards)[:limit]

    data_lines = [f"## {title}\n"]
    if term_rows:
        data_lines.append("### 关键术语\n")
        data_lines.append("| 术语 | 释义 | 出现章节 |")
        data_lines.append("| --- | --- | --- |")
        for term, meaning, chapters in term_rows:
            data_lines.append(f"| {_table_cell(term)} | {_table_cell(meaning)} | {chapters} |")
        data_lines.append("")
    if number_rows:
        data_lines.append("### 关键数字\n")
        data_lines.append("| 数据 | 说明 | 出现章节 |")
        data_lines.append("| --- | --- | --- |")
        for value, context, chapters in number_rows:
            data_lines.append(f"| {_table_cell(value)} | {_table_cell(context)} | {chapters} |")
        data_lines.append("")
    if not term_rows and not number_rows:
        data_lines.append("未从章节要点中提取到明确的术语或数字。")
        data_lines.append("")
    return "\n".join(data_lines).rstrip() + "\n\n"


def _actions_block(title: str, cards: list[ChapterCard], compose: ComposeResult, limit: int) -> str:
    actions = [sanitize_model_timestamps(item) for item in compose.actions if str(item).strip()]
    actions = [item for item in actions if item]
    if not actions:
        actions = [card.conclusion for card in cards if card.conclusion][:limit]
    actions = dedupe_preserve(actions)[:limit]
    if not actions:
        actions = ["按章节导航回看原片，核对关键结论与数据。"]
    action_lines = [f"## {title}\n"] + [f"- [ ] {item}" for item in actions] + [""]
    return "\n".join(action_lines).rstrip() + "\n\n"


def _questions_block(title: str, plan: OutlinePlan, cards: list[ChapterCard]) -> str:
    question_lines = [f"## {title}\n"]
    seen_questions: set[str] = set()
    for chapter in plan.chapters:
        card = next((item for item in cards if item.index == chapter.index), None)
        if not card:
            continue
        for question in card.open_questions:
            cleaned = sanitize_model_timestamps(question)
            if not cleaned or cleaned in seen_questions:
                continue
            seen_questions.add(cleaned)
            question_lines.append(
                f"- {cleaned}（第 {chapter.index} 章 · [{format_range(chapter.start, chapter.end)}]）"
            )
    failed = [card for card in cards if card.status != "ok"]
    labels = _chapter_label_map(plan)
    for card in failed:
        label = labels.get(card.index, f"第 {card.index} 章")
        question_lines.append(
            f"- {label} 的摘要生成失败，正文对应位置已标注「本章摘要生成失败」，可回看原片或只重跑该章节。"
        )
    if len(question_lines) == 1:
        question_lines.append("- 暂无；建议结合原片核对关键数据与结论。")
    question_lines.append("")
    return "\n".join(question_lines).rstrip() + "\n\n"


def _quotes_block(title: str, cards: list[ChapterCard], compose: ComposeResult, limit: int) -> str:
    quotes = [sanitize_model_timestamps(card.conclusion) for card in cards if card.conclusion]
    quotes = dedupe_preserve([quote for quote in quotes if quote])[:limit]
    if not quotes:
        quotes = _highlight_items(cards, compose, limit)
    lines = [f"## {title}\n"] + [f"> {quote}" for quote in quotes] + [""]
    return "\n".join(lines).rstrip() + "\n\n"


def _visual_block(title: str, plan: OutlinePlan, cards: list[ChapterCard]) -> str:
    card_by_index = _card_map(cards)
    lines = [f"## {title}\n"]
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        chapter_title = sanitize_model_timestamps(card.title if card else chapter.title) or chapter.title
        lines.append(
            f"- [{format_range(chapter.start, chapter.end)}] {chapter_title}：可回看本节画面"
        )
    if len(lines) == 1:
        lines.append("- 暂无可定位的画面信息。")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n\n"


def build_trailing_sections(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    compose: ComposeResult,
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
) -> list[str]:
    """生成 body 之后的段落。"""
    limits = _limits(note_depth)
    parts: list[str] = []
    in_body = False
    for section_title, kind in _layout(note_style_type):
        if section_title == _BODY:
            in_body = True
            continue
        if not in_body:
            continue
        if kind == "glossary":
            parts.append(_glossary_block(section_title, plan, cards, limits["glossary"]))
        elif kind == "actions":
            parts.append(_actions_block(section_title, cards, compose, limits["actions"]))
        elif kind == "questions":
            parts.append(_questions_block(section_title, plan, cards))
        elif kind == "highlights":
            lines = [f"- {item}" for item in _highlight_items(cards, compose, limits["highlights"])]
            parts.append(_section_block(section_title, "\n".join(lines)))
        elif kind == "quotes":
            parts.append(_quotes_block(section_title, cards, compose, limits["quotes"]))
        elif kind == "visual":
            parts.append(_visual_block(section_title, plan, cards))
        elif kind == "threads":
            # trailing 不使用主线；保留空段以避免结构缺口
            parts.append(_section_block(section_title, "- 暂无。"))
    return parts


def assemble_note(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    threads: list[Thread],
    compose: ComposeResult,
    bodies: Optional[dict[int, str]] = None,
    quality_label: str = "标准",
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
) -> tuple[str, list[str]]:
    """组装完整笔记，同时返回分块列表供流式推送。"""
    blocks = build_leading_sections(
        title=title,
        plan=plan,
        cards=cards,
        threads=threads,
        compose=compose,
        quality_label=quality_label,
        include_content_markers=include_content_markers,
        note_style_type=note_style_type,
        note_depth=note_depth,
    )
    blocks.extend(
        build_body_blocks(
            plan=plan,
            cards=cards,
            bodies=bodies,
            include_content_markers=include_content_markers,
            note_style_type=note_style_type,
        )
    )
    blocks.extend(
        build_trailing_sections(
            plan=plan,
            cards=cards,
            compose=compose,
            include_content_markers=include_content_markers,
            note_style_type=note_style_type,
            note_depth=note_depth,
        )
    )
    return "".join(blocks).strip() + "\n", blocks


def missing_sections(markdown: str, note_style_type: Optional[str] = None) -> list[str]:
    return [name for name in section_titles(note_style_type) if f"## {name}" not in (markdown or "")]
