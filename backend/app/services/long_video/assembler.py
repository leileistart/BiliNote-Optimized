"""按类型骨架组装成稿并回填时间戳。

骨架分两档，以本模块的代码为准：
  - 必选节：结构必需，固定出现（结论 / 看点 / 导航 / 正文 等），按类型映射
  - 条件可选节：只有真的产出内容才出现；没有内容整节省略，
    不留空标题，也不写「暂无」「未提取到」这类占位句

所有时间区间都由本模块根据 outline 的章节 start/end 生成，模型文本中的
时间戳已被清洗，因此不存在模型编造时间戳的问题。
"""

from __future__ import annotations

import re
from typing import Iterable, NamedTuple, Optional

from app.services.long_video.text_utils import (
    dedupe_preserve,
    format_duration,
    format_range,
    format_timestamp,
    sanitize_model_timestamps,
    strip_trailing_prose,
    truncate,
)
from app.services.long_video.types import ChapterCard, ComposeResult, OutlinePlan, Thread

_BODY = "__body__"


class Section(NamedTuple):
    """骨架里的一节：标题、内容类型、是否必选。"""

    title: str
    kind: str
    required: bool


def _sections(
    required: tuple[tuple[str, str], ...],
    optional: tuple[tuple[str, str], ...] = (),
) -> tuple[Section, ...]:
    """必选节在前（含正文），条件可选节在后；可选节的去留由内容决定。"""
    return tuple(
        Section(title=title, kind=kind, required=True) for title, kind in required
    ) + tuple(
        Section(title=title, kind=kind, required=False) for title, kind in optional
    )


# 每种笔记类型的骨架：必选节 + 条件可选节。
# 可选节一律「有内容才出现」，是否出现由 assembler 的段落构造结果判定，
# 不在标记层面假装可选，避免「可选节可以不出现」被写死的骨架抵消。
_TYPE_LAYOUTS: dict[str, tuple[Section, ...]] = {
    "general": _sections(
        required=(
            ("一句话结论", "conclusion"),
            ("本期看点", "highlights"),
            ("章节导航", "nav"),
            (_BODY, "正文"),
        ),
        optional=(
            ("关键数据与名词表", "glossary"),
            ("可执行清单", "actions"),
            ("存疑与未展开", "questions"),
        ),
    ),
    "article": _sections(
        required=(
            ("观点标题", "conclusion"),
            ("导语", "highlights"),
            (_BODY, "道法术"),
        ),
        optional=(("金句", "quotes"),),
    ),
    "decision": _sections(
        required=(
            ("结论", "conclusion"),
            ("事实", "highlights"),
            (_BODY, "解释"),
        ),
        optional=(("行动", "actions"), ("存疑", "questions")),
    ),
    "tutorial": _sections(
        required=(
            ("目标", "conclusion"),
            ("前置条件", "highlights"),
            (_BODY, "步骤"),
        ),
        optional=(("坑", "questions"), ("验证", "actions")),
    ),
    "academic": _sections(
        required=(
            ("研究问题", "conclusion"),
            ("方法", "highlights"),
            (_BODY, "证据"),
        ),
        optional=(("结论", "threads"), ("局限", "questions"), ("引用", "glossary")),
    ),
    "minutes": _sections(
        required=(
            ("议题", "nav"),
            ("结论", "highlights"),
            (_BODY, "原文"),
        ),
        optional=(("待办", "actions"), ("分歧", "questions")),
    ),
    "journal": _sections(
        required=(
            ("时间线", "nav"),
            (_BODY, "片段"),
        ),
        optional=(("感受", "highlights"), ("金句", "quotes")),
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


def _layout(note_style_type: Optional[str]) -> tuple[Section, ...]:
    return _TYPE_LAYOUTS.get(note_style_type or DEFAULT_NOTE_STYLE_TYPE, _TYPE_LAYOUTS[DEFAULT_NOTE_STYLE_TYPE])


def _limits(note_depth: Optional[str]) -> dict[str, int]:
    return _DEPTH_LIMITS.get(note_depth or DEFAULT_NOTE_DEPTH, _DEPTH_LIMITS[DEFAULT_NOTE_DEPTH])


def _section_name(section: Section) -> str:
    return section.kind if section.title == _BODY else section.title


def section_titles(note_style_type: Optional[str] = None) -> list[str]:
    return [_section_name(section) for section in _layout(note_style_type)]


def required_section_titles(note_style_type: Optional[str] = None) -> list[str]:
    return [
        _section_name(section)
        for section in _layout(note_style_type)
        if section.required
    ]


def optional_section_titles(note_style_type: Optional[str] = None) -> list[str]:
    """条件可选节：没有内容时整节省略，缺失不计入 QA 缺口。"""
    return [
        _section_name(section)
        for section in _layout(note_style_type)
        if not section.required
    ]


def body_section_title(note_style_type: Optional[str] = None) -> str:
    for section in _layout(note_style_type):
        if section.title == _BODY:
            return section.kind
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
    value = strip_trailing_prose(sanitize_model_timestamps(text))
    value = value.replace("|", "\\|").replace("\n", " ")
    return value or "—"


def _assert_table_rows(lines: list[str]) -> None:
    """渲染前断言：表格每行只能有自己的单元格，行尾不许粘正文。

    真实产物里 18 行表尾都被追加了一句「，他的原话是「…」」，表格因此既
    读不懂、也破掉列结构。这里把不变量钉死，模型再怎么改也不会漏到成稿。
    """
    for line in lines:
        if not line.startswith("|"):
            continue
        if not line.rstrip().endswith("|"):
            raise AssertionError(f"表格行尾多出正文：{line[:60]}")
        if line.count("|") < 2:
            raise AssertionError(f"表格行列数不足：{line[:60]}")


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
    highlights = [
        strip_trailing_prose(sanitize_model_timestamps(item))
        for item in compose.highlights
        if str(item).strip()
    ]
    highlights = [item for item in highlights if item]
    if not highlights:
        for card in cards:
            for point in card.points[:2]:
                highlights.append(strip_trailing_prose(sanitize_model_timestamps(point)))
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
    """章节导航：标题与区间取自正文同一份章标题，条数由可交付章决定。

    真实产物出过「导航 14 条 / 正文 15 章、第 12 条跨 §12 与 §13」的错位，
    原因是导航由模型自己编号；这里一律按正文实际章标题生成，并交给
    validation.nav_issues 校验条数与区间。
    """
    card_by_index = _card_map(cards)
    numbering = chapter_numbering(plan, cards)
    nav_lines: list[str] = []
    for chapter in plan.chapters:
        number = numbering.get(chapter.index)
        if number is None:
            continue
        card = card_by_index.get(chapter.index)
        chapter_title_text = chapter_title(chapter, card)
        gist = sanitize_model_timestamps(chapter.gist)
        if gist.startswith(chapter_title_text):
            gist = gist[len(chapter_title_text):].lstrip("，,。.;；:： ")
        line = f"{number}. [{format_range(chapter.start, chapter.end)}] {chapter_title_text}"
        if gist and gist != chapter_title_text:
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

    for section in _layout(note_style_type):
        if section.title == _BODY:
            break
        kind = section.kind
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
            parts.append(_section_block(_section_name(section), content))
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


def _visual_lines(card: ChapterCard) -> list[str]:
    """本章关键画面：说明文字 + `*Screenshot-[mm:ss]*`，由后处理替换成真实截图。"""
    lines: list[str] = []
    for visual in card.visuals:
        description = str(visual.get("description") or "").strip()
        stamp = str(visual.get("ts") or "").strip()
        if not stamp:
            continue
        block = f"*Screenshot-[{stamp}]*"
        lines.append(f"{description}\n\n{block}" if description else block)
    return lines


def chapter_title(chapter, card: Optional[ChapterCard]) -> str:
    """章标题的唯一来源：正文标题与章节导航都从这里取，避免两处写法漂移。"""
    if card is not None:
        return sanitize_model_timestamps(card.title) or chapter.title
    return chapter.title


def chapter_heading(
    chapter,
    card: Optional[ChapterCard],
    number: Optional[int] = None,
    include_content_markers: bool = False,
) -> str:
    """章标题行：`### 3. 标题 [区间]`；导航也用同一份标题与区间。"""
    heading = (
        f"### {number or chapter.index}. {chapter_title(chapter, card)} "
        f"[{format_range(chapter.start, chapter.end)}]"
    )
    if include_content_markers:
        heading += f" {_content_marker(chapter.start)}"
    return heading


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

    heading = chapter_heading(
        chapter,
        card,
        number=number,
        include_content_markers=include_content_markers,
    )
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

    visuals = _visual_lines(card)
    if visuals:
        parts.append("\n\n".join(visuals))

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
    _assert_table_rows(data_lines)
    return "\n".join(data_lines).rstrip() + "\n\n"


def _actions_block(title: str, cards: list[ChapterCard], compose: ComposeResult, limit: int) -> str:
    actions = [
        strip_trailing_prose(sanitize_model_timestamps(item))
        for item in compose.actions
        if str(item).strip()
    ]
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
            cleaned = strip_trailing_prose(sanitize_model_timestamps(question))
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
    for section in _layout(note_style_type):
        if section.title == _BODY:
            in_body = True
            continue
        if not in_body:
            continue
        title = _section_name(section)
        content = ""
        if section.kind == "glossary":
            content = _glossary_block(title, plan, cards, limits["glossary"])
        elif section.kind == "actions":
            content = _actions_block(title, cards, compose, limits["actions"])
        elif section.kind == "questions":
            content = _questions_block(title, plan, cards)
        elif section.kind == "highlights":
            lines = [f"- {item}" for item in _highlight_items(cards, compose, limits["highlights"])]
            if lines:
                content = _section_block(title, "\n".join(lines))
        elif section.kind == "quotes":
            content = _quotes_block(title, cards, limits["quotes"])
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
