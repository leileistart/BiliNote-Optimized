"""书面原文的切块规则。

不整篇通读：长视频按提纲章节做一级边界，章内 / 短视频按段落聚合到上限字符数。
切块只在分段边界发生，保证不会把一句话切成两半。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, Optional, Sequence

from app.models.transcriber_model import TranscriptSegment
from app.services.long_video.text_utils import format_timestamp


def block_max_chars(model: Optional[str] = None) -> int:
    """按模型输入预算换算单块可容纳的中文字符数。

    旧实现固定 3000 字，3 万字转写要切 10 块、每块一次模型调用；
    现在按上下文窗口切尽量少的大块，可用 VERBATIM_BLOCK_CHARS 覆盖。
    """
    override = os.getenv("VERBATIM_BLOCK_CHARS")
    if override:
        return max(200, int(override))
    from app.gpt.token_budget import TokenBudget

    budget = TokenBudget.resolve(model or "")
    # 中文约 4/3 token/字，留 15% 给提示词、时间码与上文尾巴
    return max(3000, int(budget.input_tokens * 0.85 * 0.75))


def block_min_chars() -> int:
    return int(os.getenv("VERBATIM_BLOCK_MIN_CHARS", "300"))


@dataclass
class VerbatimChapter:
    index: int
    title: str
    start: float
    end: float


@dataclass
class VerbatimBlock:
    index: int
    start: float
    end: float
    segments: list[TranscriptSegment]
    chapter_index: int = 0
    chapter_title: str = ""
    is_chapter_start: bool = False

    @property
    def source_text(self) -> str:
        return "\n".join(str(seg.text or "").strip() for seg in self.segments if str(seg.text or "").strip())

    @property
    def source_chars(self) -> int:
        return sum(len(str(seg.text or "").strip()) for seg in self.segments)

    def segments_text(self) -> str:
        lines = []
        for seg in self.segments:
            text = str(seg.text or "").strip()
            if not text:
                continue
            lines.append(f"[{format_timestamp(seg.start)}] {text}")
        return "\n".join(lines)


def _group_segments(
    segments: Sequence[TranscriptSegment],
    *,
    max_chars: int,
    min_chars: int,
    start_index: int,
    chapter_index: int,
    chapter_title: str,
) -> list[VerbatimBlock]:
    """把连续分段按 max_chars 聚合；尾块不足 min_chars 时并入上一块。"""
    groups: list[list[TranscriptSegment]] = []
    current: list[TranscriptSegment] = []
    current_chars = 0

    for seg in segments:
        text = str(seg.text or "").strip()
        if not text:
            continue
        # 单段本身超过上限时也只能独立成块，绝不在句子中间切
        if current and current_chars + len(text) > max_chars:
            groups.append(current)
            current = []
            current_chars = 0
        current.append(seg)
        current_chars += len(text)

    if current:
        if groups and current_chars < min_chars:
            groups[-1].extend(current)
        else:
            groups.append(current)

    blocks: list[VerbatimBlock] = []
    for offset, group in enumerate(groups):
        blocks.append(
            VerbatimBlock(
                index=start_index + offset,
                start=float(group[0].start or 0),
                end=float(group[-1].end or group[-1].start or 0),
                segments=group,
                chapter_index=chapter_index,
                chapter_title=chapter_title,
                is_chapter_start=offset == 0,
            )
        )
    return blocks


def split_into_blocks(
    segments: Sequence[TranscriptSegment],
    chapters: Optional[Iterable[object]] = None,
    *,
    max_chars: Optional[int] = None,
    min_chars: Optional[int] = None,
) -> list[VerbatimBlock]:
    """按章节优先、字符上限兜底切块。

    chapters 支持 ChapterOutline（有 start/end/title/index 属性）或同名字典。
    """
    clean_segments = [
        seg for seg in (segments or []) if str(getattr(seg, "text", "") or "").strip()
    ]
    if not clean_segments:
        return []

    max_chars = max(200, max_chars or block_max_chars())
    min_chars = max(0, min_chars if min_chars is not None else block_min_chars())

    chapter_list: list[VerbatimChapter] = []
    for item in chapters or []:
        if item is None:
            continue
        if isinstance(item, dict):
            title = str(item.get("title") or "").strip()
            start = float(item.get("start") or 0)
            end = float(item.get("end") or 0)
            index = int(item.get("index") or len(chapter_list) + 1)
        else:
            title = str(getattr(item, "title", "") or "").strip()
            start = float(getattr(item, "start", 0) or 0)
            end = float(getattr(item, "end", 0) or 0)
            index = int(getattr(item, "index", len(chapter_list) + 1) or len(chapter_list) + 1)
        if end <= start:
            continue
        chapter_list.append(VerbatimChapter(index=index, title=title, start=start, end=end))

    if not chapter_list:
        return _group_segments(
            clean_segments,
            max_chars=max_chars,
            min_chars=min_chars,
            start_index=0,
            chapter_index=0,
            chapter_title="",
        )

    chapter_list.sort(key=lambda chapter: chapter.start)
    blocks: list[VerbatimBlock] = []
    assigned: set[int] = set()

    for chapter in chapter_list:
        in_chapter: list[TranscriptSegment] = []
        for seg in clean_segments:
            if id(seg) in assigned:
                continue
            start = float(getattr(seg, "start", 0) or 0)
            if chapter.start <= start < chapter.end:
                in_chapter.append(seg)
                assigned.add(id(seg))
        if not in_chapter:
            continue
        blocks.extend(
            _group_segments(
                in_chapter,
                max_chars=max_chars,
                min_chars=min_chars,
                start_index=len(blocks),
                chapter_index=chapter.index,
                chapter_title=chapter.title,
            )
        )

    # 提纲没有覆盖到的分段（片头 / 片尾 / 时间轴误差）追加成无章节块，不能丢内容
    leftovers = [seg for seg in clean_segments if id(seg) not in assigned]
    if leftovers:
        blocks.extend(
            _group_segments(
                leftovers,
                max_chars=max_chars,
                min_chars=min_chars,
                start_index=len(blocks),
                chapter_index=0,
                chapter_title="",
            )
        )

    for idx, block in enumerate(blocks):
        block.index = idx
    return blocks
