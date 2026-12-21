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
# 第三个字段是该节是否必选：必选节固定出现；可选节只在有内容时出现，没内容整节省略
# （不留空标题、不写「暂无」这类占位句），否则「可选节可以不出现」会被写死的骨架抵消。
_TYPE_LAYOUTS: dict[str, tuple[tuple[str, str, bool], ...]] = {
    "general": (
        ("一句话结论", "conclusion", True),
        ("本期看点", "highlights", True),
        ("章节导航", "nav", True),
        (_BODY, "正文", True),
        ("关键数据与名词表", "glossary", False),
        ("可执行清单", "actions", False),
        ("存疑与未展开", "questions", False),
    ),
    "article": (
        ("观点标题", "conclusion", True),
        ("导语", "highlights", True),
        (_BODY, "道法术", True),
        ("金句", "quotes", False),
    ),
    "decision": (
        ("结论", "conclusion", True),
        ("事实", "highlights", True),
        (_BODY, "解释", True),
        ("行动", "actions", False),
        ("存疑", "questions", False),
    ),
    "tutorial": (
        ("目标", "conclusion", True),
        ("前置条件", "highlights", True),
        (_BODY, "步骤", True),
        ("坑", "questions", False),
        ("验证", "actions", False),
    ),
    "academic": (
        ("研究问题", "conclusion", True),
        ("方法", "highlights", True),
        ("结论", "threads", False),
        (_BODY, "证据", True),
        ("局限", "questions", False),
        ("引用", "glossary", False),
    ),
    "minutes": (
        ("议题", "nav", True),
        ("结论", "highlights", True),
        (_BODY, "原文", True),
        ("待办", "actions", False),
        ("分歧", "questions", False),
    ),
    "journal": (
        ("时间线", "nav", True),
        (_BODY, "片段", True),
        ("感受", "highlights", False),
        ("金句", "quotes", False),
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


def _layout(note_style_type: Optional[str]) -> tuple[tuple[str, str, bool], ...]:
    return _TYPE_LAYOUTS.get(note_style_type or DEFAULT_NOTE_STYLE_TYPE, _TYPE_LAYOUTS[DEFAULT_NOTE_STYLE_TYPE])


def _limits(note_depth: Optional[str]) -> dict[str, int]:
    return _DEPTH_LIMITS.get(note_depth or DEFAULT_NOTE_DEPTH, _DEPTH_LIMITS[DEFAULT_NOTE_DEPTH])


def section_titles(note_style_type: Optional[str] = None) -> list[str]:
    return [kind if title == _BODY else title for title, kind, _required in _layout(note_style_type)]


def required_section_titles(note_style_type: Optional[str] = None) -> list[str]:
    return [
        kind if title == _BODY else title
        for title, kind, required in _layout(note_style_type)
        if required
    ]


def body_section_title(note_style_type: Optional[str] = None) -> str:
    for title, kind, _required in _layout(note_style_type):
        if title == _BODY:
            return kind
    return "正文"


# 兼容旧调用：general 的七段式标题
SEVEN_SECTIONS = tuple(section_titles("general"))


def seven_section_headings() -> list[str]:
    return [f"## {name}" for name in SEVEN_SECTIONS]


def _card_map(cards: Iterable[ChapterCard]) -> dict[int, ChapterCard]:
    return {card.index: card for card in cards}


# 章前编者注：不占章节编号，全篇最多 1 条，一个空段一句说明（篇幅随空段数增长，不写死字数）
_EDITOR_NOTE_FALLBACK = "开场寒暄、广告口播或现场技术故障"
_FIRST_SENTENCE_RE = re.compile(r"[。！？!?；;]")


def _is_empty_card(card: Optional[ChapterCard]) -> bool:
    return bool(card is not None and card.empty)


def deliverable_chapters(plan: OutlinePlan, cards: list[ChapterCard]) -> list:
    """真正进入章序列的章节：空章（寒暄/广告/技术故障）不占编号。"""
    card_by_index = _card_map(cards)
    return [
        chapter
        for chapter in plan.chapters
        if not _is_empty_card(card_by_index.get(chapter.index))
    ]


def chapter_numbering(plan: OutlinePlan, cards: list[ChapterCard]) -> dict[int, int]:
    """提纲章节号 → 成稿章节号（空章被摘掉后从第 1 章顺延）。"""
    numbering: dict[int, int] = {}
    for chapter in deliverable_chapters(plan, cards):
        numbering[chapter.index] = len(numbering) + 1
    return numbering


def _first_sentence(text: str) -> str:
    """只取一句：编者注不复述内容、不评价，避免随视频变长而膨胀。"""
    value = sanitize_model_timestamps(text)
    if not value:
        return ""
    return _FIRST_SENTENCE_RE.split(value, maxsplit=1)[0].strip()


def editor_note(plan: OutlinePlan, cards: list[ChapterCard]) -> str:
    """把无知识性内容的章合并成正文开头的一条引用块编者注。

    全篇最多 1 条、不占编号、不单列成章；只说明「这段是什么、正题从哪开始」。
    篇幅不套固定字数：每个空章一句说明，同类空段合并，空段越多句子越多。
    """
    card_by_index = _card_map(cards)
    empties = [
        chapter
        for chapter in plan.chapters
        if _is_empty_card(card_by_index.get(chapter.index))
    ]
    if not empties:
        return ""

    ranges = "、".join(format_range(chapter.start, chapter.end) for chapter in empties)
    clauses: list[str] = []
    for chapter in empties:
        sentence = _first_sentence(card_by_index[chapter.index].empty_reason)
        if sentence:
            clauses.append(sentence)
    body = "；".join(dedupe_preserve(clauses)) or _EDITOR_NOTE_FALLBACK

    numbering = chapter_numbering(plan, cards)
    following = next(
        (chapter for chapter in plan.chapters if chapter.index in numbering),
        None,
    )
    if following is not None:
        # 时间码由程序回填，不能再过 sanitize_model_timestamps，否则会被当成模型编造的时间戳删掉
        body = f"{body}，知识性内容从 {format_timestamp(following.start)} 开始"
    return f"> **编者注（{ranges}）**：{body}。\n\n"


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
    return conclusion


def _highlight_items(cards: list[ChapterCard], compose: ComposeResult, limit: int) -> list[str]:
    highlights = [sanitize_model_timestamps(item) for item in compose.highlights if str(item).strip()]
    highlights = [item for item in highlights if item]
    if not highlights:
        for card in cards:
            for point in card.points[:2]:
                highlights.append(sanitize_model_timestamps(point))
            if len(highlights) >= limit:
                break
    return dedupe_preserve(highlights)[:limit]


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
    numbering = chapter_numbering(plan, cards)
    nav_lines: list[str] = []
    for chapter in plan.chapters:
        number = numbering.get(chapter.index)
        if number is None:
            continue
        card = card_by_index.get(chapter.index)
        chapter_title = sanitize_model_timestamps(card.title if card else chapter.title) or chapter.title
        gist = sanitize_model_timestamps(chapter.gist)
        if gist.startswith(chapter_title):
            gist = gist[len(chapter_title):].lstrip("，,。.;；:： ")
        line = f"{number}. [{format_range(chapter.start, chapter.end)}] {chapter_title}"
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

    for section_title, kind, _required in _layout(note_style_type):
        if section_title == _BODY:
            break
        content = ""
        if kind == "conclusion":
            content = _conclusion_text(cards, threads, compose)
        elif kind == "highlights":
            lines = [f"- {item}" for item in _highlight_items(cards, compose, limits["highlights"])]
            thread_lines = _thread_lines(threads)
            if thread_lines:
                lines.append("")
                lines.append("**贯穿主线**")
                lines.append("")
                lines.extend(thread_lines)
            content = "\n".join(lines)
        elif kind == "threads":
            content = "\n".join(_thread_lines(threads))
        elif kind == "nav":
            content = "\n".join(
                _nav_lines(plan, cards, include_content_markers)
            )
        # 没内容就整节省略：可选节不写空标题，必选节缺内容由 QA 报缺口，都不留占位句
        if content.strip():
            parts.append(_section_block(section_title, content))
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


def _quote_lines(card: ChapterCard) -> list[str]:
    """逐字直引：`> "原话" *Content-[mm:ss]*`，时间码来自该句起始分段。"""
    lines: list[str] = []
    for quote in card.quotes:
        # 引文必须逐字保留，不能过 sanitize_model_timestamps（引文里可能本来就有 12:30 这类数字）
        text = str(quote.get("text") or "").strip()
        if not text:
            continue
        stamp = str(quote.get("ts") or "").strip()
        marker = f" *Content-[{stamp}]*" if stamp else ""
        lines.append(f'> "{text}"{marker}')
    return lines


def build_chapter_block(
    chapter,
    card: Optional[ChapterCard],
    body: str = "",
    include_content_markers: bool = False,
    number: Optional[int] = None,
) -> str:
    """生成单章正文分块；时间区间始终来自 outline，章节号由调用方按可交付章顺延。"""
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
        f"### {number or chapter.index}. {sanitize_model_timestamps(card.title) or chapter.title} "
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

    quotes = _quote_lines(card)
    if quotes:
        parts.append("\n".join(quotes))

    return "\n\n".join(part for part in parts if part) + "\n\n"


def build_body_blocks(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    bodies: Optional[dict[int, str]] = None,
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
) -> list[str]:
    """生成正文段落：开头是章前编者注，之后每章一个分块，便于流式推送。"""
    card_by_index = _card_map(cards)
    bodies = bodies or {}
    numbering = chapter_numbering(plan, cards)
    blocks: list[str] = [f"## {body_section_title(note_style_type)}\n\n"]

    note = editor_note(plan, cards)
    if note:
        blocks.append(note)

    for chapter in plan.chapters:
        number = numbering.get(chapter.index)
        if number is None:
            # 空章不占编号：已并入正文开头的编者注
            continue
        blocks.append(
            build_chapter_block(
                chapter=chapter,
                card=card_by_index.get(chapter.index),
                body=bodies.get(chapter.index, ""),
                include_content_markers=include_content_markers,
                number=number,
            )
        )

    return blocks


def _chapter_label_map(plan: OutlinePlan, cards: list[ChapterCard]) -> dict[int, str]:
    numbering = chapter_numbering(plan, cards)
    return {
        chapter.index: f"第{numbering[chapter.index]}章 [{format_range(chapter.start, chapter.end)}]"
        for chapter in plan.chapters
        if chapter.index in numbering
    }


def _aggregate_terms(plan: OutlinePlan, cards: list[ChapterCard]) -> list[tuple[str, str, str]]:
    card_by_index = _card_map(cards)
    labels = _chapter_label_map(plan, cards)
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
    labels = _chapter_label_map(plan, cards)
    # 按「数值 + 口径」归并：同名不同义的两个 10% 不能被合并成一行
    merged: dict[tuple[str, str], dict] = {}
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        if not card:
            continue
        for item in card.numbers:
            value = sanitize_model_timestamps(item.get("value", ""))
            if not value:
                continue
            context = sanitize_model_timestamps(item.get("context", ""))
            marker = (value.casefold(), context.casefold())
            entry = merged.setdefault(
                marker, {"value": value, "context": context, "chapters": []}
            )
            entry["chapters"].append(chapter.index)

    # 同一个数值出现多种口径时，给每行数值加限定语（例如「崩溃用户占比 10%」）
    contexts_by_value: dict[str, set[str]] = {}
    for entry in merged.values():
        contexts_by_value.setdefault(entry["value"].casefold(), set()).add(
            entry["context"].casefold()
        )

    rows: list[tuple[str, str, str]] = []
    for entry in merged.values():
        chapter_text = "、".join(labels[idx] for idx in sorted(set(entry["chapters"])) if idx in labels)
        displayed = entry["value"]
        if len(contexts_by_value.get(entry["value"].casefold(), set())) > 1 and entry["context"]:
            displayed = f"{truncate(entry['context'], 16)} {entry['value']}"
        rows.append((displayed, entry["context"] or "—", chapter_text))
    return rows


def _glossary_block(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    limit: int,
) -> str:
    term_rows = _aggregate_terms(plan, cards)[:limit]
    number_rows = _aggregate_numbers(plan, cards)[:limit]
    if not term_rows and not number_rows:
        return ""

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
    return "\n".join(data_lines).rstrip() + "\n\n"


def _actions_block(title: str, cards: list[ChapterCard], compose: ComposeResult, limit: int) -> str:
    actions = [sanitize_model_timestamps(item) for item in compose.actions if str(item).strip()]
    actions = dedupe_preserve([item for item in actions if item])[:limit]
    if not actions:
        # 章节结论不是动作：没有真实待办就不出这一节，也不拿结论凑清单
        return ""
    action_lines = [f"## {title}\n"] + [f"- [ ] {item}" for item in actions] + [""]
    return "\n".join(action_lines).rstrip() + "\n\n"


def _questions_block(title: str, plan: OutlinePlan, cards: list[ChapterCard]) -> str:
    lines: list[str] = []
    numbering = chapter_numbering(plan, cards)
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
            number = numbering.get(chapter.index, chapter.index)
            lines.append(
                f"- {cleaned}（第 {number} 章 · [{format_range(chapter.start, chapter.end)}]）"
            )
    failed = [card for card in cards if card.status != "ok"]
    labels = _chapter_label_map(plan, cards)
    for card in failed:
        label = labels.get(card.index, f"第 {card.index} 章")
        lines.append(
            f"- {label} 的摘要生成失败，正文对应位置已标注「本章摘要生成失败」，可回看原片或只重跑该章节。"
        )
    if not lines:
        return ""
    question_lines = [f"## {title}\n"] + lines + [""]
    return "\n".join(question_lines).rstrip() + "\n\n"


def _quotes_block(title: str, cards: list[ChapterCard], limit: int) -> str:
    quotes: list[str] = []
    for card in cards:
        for quote in card.quotes:
            text = str(quote.get("text") or "").strip()
            if not text:
                continue
            stamp = str(quote.get("ts") or "").strip()
            quotes.append(f'"{text}"{f" *Content-[{stamp}]*" if stamp else ""}')
    quotes = dedupe_preserve(quotes)[:limit]
    if not quotes:
        # 没有逐字直引就不出这一节：不拿总结句冒充原话
        return ""
    lines = [f"## {title}\n"] + [f"> {quote}" for quote in quotes] + [""]
    return "\n".join(lines).rstrip() + "\n\n"


def build_trailing_sections(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    compose: ComposeResult,
    include_content_markers: bool = False,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
) -> list[str]:
    """生成 body 之后的段落；可选节没有内容就整节省略。"""
    limits = _limits(note_depth)
    parts: list[str] = []
    in_body = False
    for section_title, kind, _required in _layout(note_style_type):
        if section_title == _BODY:
            in_body = True
            continue
        if not in_body:
            continue
        content = ""
        if kind == "glossary":
            content = _glossary_block(section_title, plan, cards, limits["glossary"])
        elif kind == "actions":
            content = _actions_block(section_title, cards, compose, limits["actions"])
        elif kind == "questions":
            content = _questions_block(section_title, plan, cards)
        elif kind == "highlights":
            lines = [f"- {item}" for item in _highlight_items(cards, compose, limits["highlights"])]
            if lines:
                content = _section_block(section_title, "\n".join(lines))
        elif kind == "quotes":
            content = _quotes_block(section_title, cards, limits["quotes"])
        if content.strip():
            parts.append(content)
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
    """缺失的必选节；可选节没有内容被省略不算缺口。"""
    return [
        name
        for name in required_section_titles(note_style_type)
        if f"## {name}" not in (markdown or "")
    ]
