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

SEVEN_SECTIONS = (
    "一句话结论",
    "本期看点",
    "章节导航",
    "正文",
    "关键数据与名词表",
    "可执行清单",
    "存疑与未展开",
)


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


def build_leading_sections(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    threads: list[Thread],
    compose: ComposeResult,
    quality_label: str = "标准",
    include_content_markers: bool = False,
) -> list[str]:
    """生成第 1~3 段。返回的每个元素是一段完整的 Markdown 分块。"""
    card_by_index = _card_map(cards)
    heading = f"# {sanitize_model_timestamps(title) or '视频笔记'}\n\n"
    meta = (
        f"> 时长 {format_duration(plan.duration)} ｜ {len(plan.chapters)} 章 ｜ "
        f"质量档位：{quality_label} ｜ 分层摘要生成\n\n"
    )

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
    conclusion = conclusion or "本视频按章节拆解后生成结构化笔记，具体结论见正文。"

    highlights = [sanitize_model_timestamps(item) for item in compose.highlights if str(item).strip()]
    highlights = [item for item in highlights if item]
    if not highlights:
        for card in cards:
            for point in card.points[:2]:
                highlights.append(sanitize_model_timestamps(point))
            if len(highlights) >= 6:
                break
    highlights = dedupe_preserve(highlights)[:6]
    if not highlights:
        highlights = ["各章节要点已按时间顺序整理，可从章节导航快速定位。"]

    parts = [heading + meta]
    parts.append("## 一句话结论\n\n" + conclusion + "\n\n")

    highlight_lines = [f"- {item}" for item in highlights]
    thread_lines: list[str] = []
    for idx, thread in enumerate(threads, start=1):
        summary = sanitize_model_timestamps(thread.summary)
        line = f"{idx}. **{sanitize_model_timestamps(thread.title) or f'主线 {idx}'}**"
        if summary:
            line += f"：{summary}"
        thread_lines.append(line)
    section = "## 本期看点\n\n" + "\n".join(highlight_lines) + "\n\n"
    if thread_lines:
        section += "**贯穿主线**\n\n" + "\n".join(thread_lines) + "\n\n"
    parts.append(section)

    nav_lines: list[str] = []
    for chapter in plan.chapters:
        card = card_by_index.get(chapter.index)
        chapter_title = sanitize_model_timestamps(card.title if card else chapter.title) or chapter.title
        gist = sanitize_model_timestamps(chapter.gist)
        if gist.startswith(chapter_title):
            gist = gist[len(chapter_title) :].lstrip("，,。.;；:： ")
        line = f"{chapter.index}. [{format_range(chapter.start, chapter.end)}] {chapter_title}"
        if gist and gist != chapter_title:
            line += f" — {truncate(gist, 60)}"
        if include_content_markers:
            line += f" {_content_marker(chapter.start)}"
        nav_lines.append(line)
    parts.append("## 章节导航\n\n" + "\n".join(nav_lines) + "\n\n")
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
            points=[chapter.gist] if chapter.gist else [],
            conclusion=chapter.gist,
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

    if card.status == "failed":
        parts.append("> 注意：本章要点卡生成失败，以下为转写摘录，可稍后只重跑该章节。")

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
) -> list[str]:
    """生成第 4 段正文，每章一个分块，便于流式推送。"""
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

    return ["## 正文\n\n"] + blocks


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


def build_trailing_sections(
    plan: OutlinePlan,
    cards: list[ChapterCard],
    compose: ComposeResult,
    include_content_markers: bool = False,
) -> list[str]:
    """生成第 5~7 段。"""
    term_rows = _aggregate_terms(plan, cards)
    number_rows = _aggregate_numbers(plan, cards)

    data_lines = ["## 关键数据与名词表\n"]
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

    actions = [sanitize_model_timestamps(item) for item in compose.actions if str(item).strip()]
    actions = [item for item in actions if item]
    if not actions:
        actions = [card.conclusion for card in cards if card.conclusion][:8]
    actions = dedupe_preserve(actions)[:10]
    if not actions:
        actions = ["按章节导航回看原片，核对关键结论与数据。"]
    action_lines = ["## 可执行清单\n"] + [f"- [ ] {item}" for item in actions] + [""]

    question_lines = ["## 存疑与未展开\n"]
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
    for card in failed:
        question_lines.append(
            f"- 第 {card.index} 章的要点卡生成失败，当前仅使用转写摘录，建议只重跑该章节。"
        )
    if len(question_lines) == 1:
        question_lines.append("- 暂无；建议结合原片核对关键数据与结论。")
    question_lines.append("")

    return [
        "\n".join(data_lines).rstrip() + "\n\n",
        "\n".join(action_lines).rstrip() + "\n\n",
        "\n".join(question_lines).rstrip() + "\n\n",
    ]


def assemble_note(
    title: str,
    plan: OutlinePlan,
    cards: list[ChapterCard],
    threads: list[Thread],
    compose: ComposeResult,
    bodies: Optional[dict[int, str]] = None,
    quality_label: str = "标准",
    include_content_markers: bool = False,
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
    )
    blocks.extend(
        build_body_blocks(
            plan=plan,
            cards=cards,
            bodies=bodies,
            include_content_markers=include_content_markers,
        )
    )
    blocks.extend(
        build_trailing_sections(
            plan=plan,
            cards=cards,
            compose=compose,
            include_content_markers=include_content_markers,
        )
    )
    return "".join(blocks).strip() + "\n", blocks


def missing_sections(markdown: str) -> list[str]:
    return [name for name in SEVEN_SECTIONS if f"## {name}" not in (markdown or "")]
