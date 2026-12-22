"""章节规划：按时间、话题和停顿把转写切成 5~15 章。

规划完全由程序完成，不调用模型，因此可复现、可测试。评分由三部分组成：
  - 停顿：相邻 segment 之间的静默越长，越适合作为章节边界
  - 话题：边界前后窗口的字符 n-gram 相似度越低（话题切换），分数越高
  - 时间均衡：边界尽量靠近均匀分的理想位置，避免出现过短/过长章节

最终章节区间严格首尾相接：第一章从 0 开始，最后一章到视频结尾，
每一章的 end 等于下一章的 start，不跳段、不重叠。
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from app.services.long_video.quality import QualityProfile
from app.services.long_video.text_utils import (
    clean_inline,
    extract_terms,
    split_sentences,
    truncate,
)
from app.services.long_video.types import ChapterOutline, OutlinePlan

_EPS = 0.01
_MIN_CHAPTER_SECONDS = 20.0


class ChapterPlanningError(ValueError):
    """无法规划出合法章节（例如没有任何转写文本）。"""


class OutlineCoverageError(ValueError):
    """章节区间没有连续覆盖 0 到结尾。"""


def _seg_start(segment: Any) -> float:
    if isinstance(segment, dict):
        return float(segment.get("start", 0) or 0)
    return float(getattr(segment, "start", 0) or 0)


def _seg_end(segment: Any) -> float:
    if isinstance(segment, dict):
        return float(segment.get("end", 0) or 0)
    return float(getattr(segment, "end", 0) or 0)


def _seg_text(segment: Any) -> str:
    if isinstance(segment, dict):
        return str(segment.get("text", "") or "")
    return str(getattr(segment, "text", "") or "")


def _topic_tokens(text: str) -> set[str]:
    """轻量话题指纹：英文词 + 中文二元组。"""
    lowered = text.lower()
    tokens = set(re.findall(r"[a-z0-9_+#.]{2,}", lowered))
    for run in re.findall(r"[\u4e00-\u9fff]+", lowered):
        if len(run) == 1:
            tokens.add(run)
            continue
        for idx in range(len(run) - 1):
            tokens.add(run[idx : idx + 2])
    return tokens


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / max(1, len(left | right))


def _target_count(duration: float, profile: QualityProfile, available: int) -> int:
    low, high = profile.chapter_bounds(available)
    if duration <= 0:
        return low
    # 约每 7 分钟一章，再加两章；最后收敛到档位允许的区间
    base = int(round(duration / 420.0)) + 2
    return max(low, min(high, base))


def _score_candidates(segments: list[Any], duration: float, target: int) -> list[tuple[float, float]]:
    count = len(segments)
    window = max(2, count // max(1, target * 2))
    ideals = [duration * step / target for step in range(1, target)]
    spacing = max(duration / max(1, target) * 0.9, 1.0)
    scored: list[tuple[float, float]] = []

    for idx in range(1, count):
        boundary = _seg_start(segments[idx])
        if boundary <= 0 or boundary >= duration:
            continue

        gap = max(0.0, _seg_start(segments[idx]) - _seg_end(segments[idx - 1]))
        gap_score = min(1.0, gap / 2.5)

        before = " ".join(_seg_text(seg) for seg in segments[max(0, idx - window) : idx])
        after = " ".join(_seg_text(seg) for seg in segments[idx : min(count, idx + window)])
        shift_score = 1.0 - _jaccard(_topic_tokens(before), _topic_tokens(after))

        nearest_ideal = min(abs(boundary - ideal) for ideal in ideals) if ideals else 0.0
        balance_score = max(0.0, 1.0 - nearest_ideal / spacing)

        score = 0.45 * shift_score + 0.35 * gap_score + 0.20 * balance_score
        scored.append((boundary, score))

    return scored


def _choose_boundaries(segments: list[Any], duration: float, target: int) -> list[float]:
    if target <= 1 or duration <= 0:
        return []

    need = target - 1
    min_gap = max(_MIN_CHAPTER_SECONDS, duration / (max(1, target) * 2.0))
    scored = sorted(_score_candidates(segments, duration, target), key=lambda item: item[1], reverse=True)

    selected: list[float] = []
    for boundary, _score in scored:
        if any(abs(boundary - chosen) < min_gap for chosen in selected):
            continue
        selected.append(boundary)
        if len(selected) >= need:
            break

    selected.sort()

    # 候选不足时，优先切分当前最长的章节（取该区间内最接近中点的 segment 边界）
    all_candidates = sorted({_seg_start(seg) for seg in segments if 0 < _seg_start(seg) < duration})
    while len(selected) < need and all_candidates:
        edges = [0.0] + selected + [duration]
        spans = [(edges[idx + 1] - edges[idx], edges[idx], edges[idx + 1]) for idx in range(len(edges) - 1)]
        spans.sort(reverse=True)
        inserted = False
        for _span, left, right in spans:
            middle = (left + right) / 2
            usable = [
                item
                for item in all_candidates
                if left + _EPS < item < right - _EPS
                and all(abs(item - chosen) >= min_gap for chosen in selected)
            ]
            if not usable:
                continue
            selected.append(min(usable, key=lambda item: abs(item - middle)))
            selected.sort()
            inserted = True
            break
        if not inserted:
            break

    return [round(item, 3) for item in selected]


def _title_from_text(text: str, index: int, used: set[str]) -> str:
    sentences = split_sentences(text)
    candidate = clean_inline(sentences[0]) if sentences else ""
    candidate = re.sub(r"^[\d一二三四五六七八九十]+[、.\s]+", "", candidate)
    title = truncate(candidate, 22)
    if len(title) < 4:
        title = f"第{index}章" + (f"：{title}" if title else "")
    if title in used:
        title = f"{title}（{index}）"
    used.add(title)
    return title


def _gist_from_text(text: str) -> str:
    return truncate(text, 120)


def _build_chapters(
    segments: list[Any],
    boundaries: list[float],
    duration: float,
) -> list[ChapterOutline]:
    edges = [0.0] + boundaries + [duration]
    chapters: list[ChapterOutline] = []
    used_titles: set[str] = set()

    for idx in range(len(edges) - 1):
        start = edges[idx]
        end = edges[idx + 1]
        if end - start <= _EPS:
            continue

        matched: list[int] = []
        for seg_idx, segment in enumerate(segments):
            middle = (_seg_start(segment) + _seg_end(segment)) / 2
            if start - _EPS <= middle < end - _EPS or (
                idx == len(edges) - 2 and abs(middle - duration) <= _EPS
            ):
                matched.append(seg_idx)

        text = " ".join(_seg_text(segments[seg_idx]) for seg_idx in matched).strip()
        chapter_index = len(chapters) + 1
        if matched:
            segment_start, segment_end = matched[0], matched[-1]
        else:
            # -1 表示该章没有匹配到任何 segment，避免误用第 0 段
            segment_start = segment_end = -1

        chapters.append(
            ChapterOutline(
                index=chapter_index,
                title=_title_from_text(text, chapter_index, used_titles),
                start=round(start, 3),
                end=round(end, 3),
                gist=_gist_from_text(text),
                terms=extract_terms(text),
                segment_start=segment_start,
                segment_end=segment_end,
            )
        )

    return chapters


def validate_outline(
    plan: OutlinePlan,
    segments: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """校验提纲是否从 0 连续覆盖到结尾，并统计 segment 覆盖率。"""
    chapters = plan.chapters
    gaps: list[dict[str, float]] = []
    overlaps: list[dict[str, float]] = []
    previous_end = 0.0
    valid_shape = True

    for chapter in chapters:
        if chapter.start - previous_end > _EPS:
            gaps.append({"after_chapter": chapter.index - 1, "start": previous_end, "end": chapter.start})
            valid_shape = False
        elif previous_end - chapter.start > _EPS:
            overlaps.append({"after_chapter": chapter.index - 1, "start": chapter.start, "end": previous_end})
            valid_shape = False
        if chapter.end - chapter.start <= _EPS:
            valid_shape = False
        previous_end = chapter.end

    if chapters:
        if abs(chapters[0].start) > _EPS:
            gaps.insert(0, {"after_chapter": 0, "start": 0.0, "end": chapters[0].start})
            valid_shape = False
        if abs(previous_end - plan.duration) > _EPS:
            gaps.append(
                {"after_chapter": chapters[-1].index, "start": previous_end, "end": plan.duration}
            )
            valid_shape = False
    else:
        valid_shape = False

    segment_total = 0
    segment_covered = 0
    if segments is not None:
        items = list(segments)
        segment_total = len(items)
        for segment in items:
            middle = (_seg_start(segment) + _seg_end(segment)) / 2
            if any(ch.start - _EPS <= middle <= ch.end + _EPS for ch in chapters):
                segment_covered += 1

    ratio = 1.0 if segment_total == 0 else segment_covered / segment_total
    report = {
        "valid": valid_shape and ratio >= 0.999,
        "chapter_count": len(chapters),
        "duration": round(float(plan.duration), 3),
        "first_start": round(float(chapters[0].start), 3) if chapters else None,
        "last_end": round(float(chapters[-1].end), 3) if chapters else None,
        "gaps": gaps,
        "overlaps": overlaps,
        "segment_total": segment_total,
        "segment_covered": segment_covered,
        "segment_coverage_ratio": round(ratio, 6),
    }
    return report


def plan_chapters(
    segments: Iterable[Any],
    duration: float,
    profile: QualityProfile,
) -> OutlinePlan:
    """按时间、话题、停顿规划章节，并做一次强校验。"""
    items = [seg for seg in (segments or []) if _seg_text(seg).strip()]
    if not items:
        raise ChapterPlanningError("转写内容为空，无法规划章节")

    items.sort(key=lambda seg: (_seg_start(seg), _seg_end(seg)))
    resolved_duration = max(
        float(duration or 0),
        max(_seg_end(seg) for seg in items),
        max(_seg_start(seg) for seg in items),
    )
    if resolved_duration <= 0:
        raise ChapterPlanningError("视频时长无效，无法规划章节")

    target = _target_count(resolved_duration, profile, len(items))
    boundaries = _choose_boundaries(items, resolved_duration, target)
    chapters = _build_chapters(items, boundaries, resolved_duration)

    warnings: list[str] = []
    low, high = profile.chapter_bounds(len(items))
    if len(chapters) < low:
        warnings.append(f"可用转写段落较少，仅规划出 {len(chapters)} 章（目标 {low}~{high} 章）")
    if len(chapters) < 5:
        warnings.append("章节数少于 5，视频可能较短或转写段落过少")
    if len(chapters) > 15:
        warnings.append("章节数超过 15，已按档位上限收敛")

    plan = OutlinePlan(
        chapters=chapters,
        duration=round(resolved_duration, 3),
        warnings=warnings,
    )
    report = validate_outline(plan, items)
    if not report["valid"]:
        raise OutlineCoverageError(f"章节提纲未连续覆盖视频时间轴: {report}")

    return plan
