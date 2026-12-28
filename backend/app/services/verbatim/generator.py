"""书面原文生成器：逐块清洗 → 校验 → 重试 / 降级 → 程序拼接。"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

from app.models.transcriber_model import TranscriptSegment
from app.services.long_video.structured import StructuredOutputError, extract_json
from app.services.long_video.text_utils import (
    extract_number_facts,
    extract_terms,
    format_timestamp,
    sanitize_model_timestamps,
    truncate,
)
from app.services.verbatim.blocks import VerbatimBlock, block_max_chars, split_into_blocks
from app.services.verbatim.cleaner import fallback_heading, fallback_paragraphs
from app.services.verbatim.prompts import (
    PROMPT_VERSION,
    RETRY_SUFFIX,
    SYSTEM_PROMPT,
    build_user_prompt,
)
from app.services.verbatim.quality import (
    analyze_speaker_labels,
    eight_gram_overlap,
    evaluate_paragraphs,
    filler_rate,
    min_eight_gram,
    min_retention,
    normalize_text,
    retention_ratio,
    strip_speaker_labels,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

_ALLOWED_DROP_CATEGORIES = {
    "filler",
    "repetition",
    "ad",
    "greeting",
    "off_topic",
    "noise",
    "duplicate",
}
_TS_RE = re.compile(r"^\s*\[?(\d{1,3}):(\d{2})(?::(\d{2}))?\]?\s*")

# spec 2.6：原文内联进结果 JSON，但超过这个字符数只写 {task_id}.verbatim.md，
# 并把 markdown 置 null，避免长视频原文撑大 /api/task_status 响应体。
VERBATIM_INLINE_MARKDOWN_MAX = 200_000


def parse_timestamp(value: Any) -> Optional[float]:
    """把 mm:ss / h:mm:ss 转成秒；无法解析返回 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _TS_RE.match(str(value))
    if not match:
        return None
    first, second, third = match.groups()
    if third is not None:
        return int(first) * 3600 + int(second) * 60 + int(third)
    return int(first) * 60 + int(second)


@dataclass
class VerbatimParagraph:
    text: str
    ts: Optional[float] = None


@dataclass
class VerbatimBlockResult:
    index: int
    chapter_index: int
    chapter_title: str
    is_chapter_start: bool
    start: float
    heading: str
    paragraphs: list[VerbatimParagraph]
    dropped: list[dict] = field(default_factory=list)
    degraded: bool = False
    warnings: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(paragraph.text for paragraph in self.paragraphs if paragraph.text.strip())


@dataclass
class VerbatimResult:
    markdown: str
    status: str
    source_chars: int
    output_chars: int
    ratio: float
    blocks: int
    chapters: int
    degraded_blocks: list[int]
    dropped: dict
    model: str
    prompt_version: str
    duration_ms: int
    qa: dict
    error: Optional[str] = None
    block_artifacts: list[dict] = field(default_factory=list)

    def to_dict(self, *, file_path: str = "") -> dict:
        markdown = self.markdown or ""
        inline_omitted = len(markdown) > VERBATIM_INLINE_MARKDOWN_MAX
        payload = {
            "schema": "pageboy.verbatim/v1",
            "status": self.status,
            "markdown": None if inline_omitted else self.markdown,
            "markdown_omitted": inline_omitted,
            "file": file_path,
            "source_chars": self.source_chars,
            "output_chars": self.output_chars,
            "ratio": self.ratio,
            "blocks": self.blocks,
            "chapters": self.chapters,
            "degraded_blocks": self.degraded_blocks,
            "dropped": self.dropped,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "duration_ms": self.duration_ms,
            "qa": self.qa,
            "error": self.error,
            "retryable": self.status == "failed",
        }
        return payload


def _clean_paragraph_text(value: Any) -> str:
    text = sanitize_model_timestamps(str(value or ""))
    text = _TS_RE.sub("", text).strip()
    return text


def _normalize_paragraphs(raw: Any, block: VerbatimBlock) -> tuple[list[VerbatimParagraph], list[str]]:
    warnings: list[str] = []
    items = raw if isinstance(raw, list) else []
    starts = [float(getattr(seg, "start", 0) or 0) for seg in block.segments]
    paragraphs: list[VerbatimParagraph] = []

    for item in items:
        if isinstance(item, str):
            text, ts_raw = _clean_paragraph_text(item), None
        elif isinstance(item, dict):
            text = _clean_paragraph_text(item.get("text") or item.get("content") or "")
            ts_raw = item.get("ts") or item.get("time")
        else:
            continue
        if not text:
            continue
        if len(text) > 300:
            warnings.append(f"段落超过 300 字（{len(text)}），已保留但建议拆分")
        ts = parse_timestamp(ts_raw)
        if ts is None:
            paragraphs.append(VerbatimParagraph(text=text, ts=None))
            continue
        # ts 必须能吸附到本块某个分段起点（±3 秒），否则丢弃模型编的时间
        nearest = min(starts, key=lambda start: abs(start - ts)) if starts else None
        if nearest is None or abs(nearest - ts) > 3:
            warnings.append(f"模型时间戳 {ts_raw} 无法对应原文分段，已丢弃")
            paragraphs.append(VerbatimParagraph(text=text, ts=None))
        else:
            paragraphs.append(VerbatimParagraph(text=text, ts=nearest))
    return paragraphs, warnings


def _normalize_dropped(raw: Any, block: VerbatimBlock) -> tuple[list[dict], list[str]]:
    warnings: list[str] = []
    items = raw if isinstance(raw, list) else []
    result: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        category = str(item.get("category") or "").strip()
        if category not in _ALLOWED_DROP_CATEGORIES:
            warnings.append(f"未知删除类别 {category or '(空)'}，已忽略")
            continue
        start = parse_timestamp(item.get("start"))
        end = parse_timestamp(item.get("end"))
        if start is None or end is None or end < start:
            warnings.append("删除区间格式非法，已忽略")
            continue
        if start < block.start - 3 or end > block.end + 3:
            warnings.append("删除区间越出本块范围，已忽略")
            continue
        result.append(
            {
                "start": format_timestamp(start),
                "end": format_timestamp(end),
                "category": category,
                "note": truncate(str(item.get("note") or ""), 60),
            }
        )
    return result, warnings


def _effective_source(
    block: VerbatimBlock, dropped: list[dict]
) -> tuple[str, list[TranscriptSegment]]:
    """排除在 dropped 中合法声明删除的分段，避免删广告 / 重复触发保留率误判。

    dropped 区间已由 _normalize_dropped 校验过格式与块边界；这里按分段中点
    判断是否被覆盖，只影响校验基准，不改变原始转写与落盘内容。
    """
    if not dropped:
        return block.source_text, list(block.segments)
    intervals = []
    for item in dropped:
        start = parse_timestamp(item.get("start"))
        end = parse_timestamp(item.get("end"))
        if start is not None and end is not None and end >= start:
            intervals.append((start, end))
    if not intervals:
        return block.source_text, list(block.segments)
    kept = []
    for seg in block.segments:
        start = float(getattr(seg, "start", 0) or 0)
        end = float(getattr(seg, "end", start) or start)
        mid = (start + end) / 2 if end > start else start
        if any(lo <= mid <= hi for lo, hi in intervals):
            continue
        kept.append(seg)
    if not kept:
        return block.source_text, list(block.segments)
    return "\n".join(str(seg.text or "").strip() for seg in kept if str(seg.text or "").strip()), kept


class VerbatimGenerator:
    """按块调用模型并做程序侧硬校验；失败块降级为确定性轻清洗。"""

    def __init__(
        self,
        *,
        llm: Any,
        transcript: Any,
        title: str = "",
        media_type: str = "video",
        duration: float = 0,
        chapters: Optional[Sequence[object]] = None,
        glossary: Optional[Sequence[str]] = None,
        task_id: str = "",
        on_stage: Optional[Any] = None,
    ):
        self.llm = llm
        self.transcript = transcript
        self.title = title or ""
        self.media_type = media_type or "video"
        self.duration = float(duration or 0)
        self.chapters = list(chapters or [])
        self.glossary = [str(item).strip() for item in (glossary or []) if str(item).strip()]
        self.task_id = task_id
        self.on_stage = on_stage
        self.model_name = str(getattr(llm, "model_name", "") or getattr(getattr(llm, "gpt", None), "model", "") or "")

    # ---------------- 单块 ----------------

    def _messages(self, block: VerbatimBlock, previous_tail: str, warnings: list[str]) -> list[dict]:
        user = build_user_prompt(
            title=self.title,
            media_type=self.media_type,
            start=format_timestamp(block.start),
            end=format_timestamp(block.end),
            chapter_title=block.chapter_title,
            glossary_hint="、".join(self.glossary[:20]),
            previous_tail=previous_tail,
            segments=block.segments_text(),
        )
        if warnings:
            user += RETRY_SUFFIX.format(warnings="；".join(warnings))
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]

    def _parse_block(self, raw: str, block: VerbatimBlock) -> tuple[list[VerbatimParagraph], list[dict], str, list[str]]:
        data = extract_json(raw)
        if isinstance(data, list):
            data = next((item for item in data if isinstance(item, dict)), None)
        if not isinstance(data, dict):
            raise StructuredOutputError("书面原文块不是 JSON 对象")
        for wrapper in ("block", "data", "result"):
            if isinstance(data.get(wrapper), dict):
                data = data[wrapper]
                break

        paragraphs, warnings = _normalize_paragraphs(data.get("paragraphs"), block)
        dropped, drop_warnings = _normalize_dropped(data.get("dropped"), block)
        warnings.extend(drop_warnings)
        heading = sanitize_model_timestamps(str(data.get("heading") or ""))
        heading = truncate(heading, 24)
        if not paragraphs:
            raise StructuredOutputError("书面原文块没有任何段落")
        return paragraphs, dropped, heading, warnings

    def _validate(
        self,
        block: VerbatimBlock,
        paragraphs: list[VerbatimParagraph],
        dropped: Optional[list[dict]] = None,
    ) -> dict:
        source_text, segments = _effective_source(block, dropped or [])
        return evaluate_paragraphs(
            source_text=source_text,
            paragraphs=[paragraph.text for paragraph in paragraphs],
            segments=segments,
        )

    def _fallback(self, block: VerbatimBlock, warnings: list[str]) -> VerbatimBlockResult:
        paragraphs = [
            VerbatimParagraph(text=item.text, ts=item.ts)
            for item in fallback_paragraphs(block.segments)
        ]
        return VerbatimBlockResult(
            index=block.index,
            chapter_index=block.chapter_index,
            chapter_title=block.chapter_title,
            is_chapter_start=block.is_chapter_start,
            start=block.start,
            heading=fallback_heading(block.segments) if block.is_chapter_start or not block.chapter_title else "",
            paragraphs=paragraphs,
            dropped=[],
            degraded=True,
            warnings=warnings,
            metrics={},
        )

    def _run_block(self, block: VerbatimBlock, previous_tail: str) -> VerbatimBlockResult:
        warnings: list[str] = []
        last_error = ""
        # 单次尝试：宁可保真降级为确定性轻清洗，也不为格式重烧一次 token
        for attempt in range(1):
            try:
                raw = self.llm.complete(self._messages(block, previous_tail, warnings), temperature=0.2)
                paragraphs, dropped, heading, parse_warnings = self._parse_block(raw, block)
                qa = self._validate(block, paragraphs, dropped)
                warnings.extend(parse_warnings)
                if qa["passed"]:
                    return VerbatimBlockResult(
                        index=block.index,
                        chapter_index=block.chapter_index,
                        chapter_title=block.chapter_title,
                        is_chapter_start=block.is_chapter_start,
                        start=block.start,
                        heading=heading,
                        paragraphs=paragraphs,
                        dropped=dropped,
                        warnings=warnings,
                        metrics=qa["metrics"],
                    )
                warnings.extend(qa["warnings"])
            except Exception as exc:  # 解析失败 / 网络失败都走同一条降级链路
                last_error = f"{type(exc).__name__}: {exc}"
                warnings.append(f"第 {attempt + 1} 次整理失败：{last_error}")

        logger.warning(
            "书面原文块降级 (task_id=%s, block=%s)：%s",
            self.task_id,
            block.index,
            "；".join(warnings[-4:]) or last_error or "未知原因",
        )
        return self._fallback(block, warnings)

    # ---------------- 整篇 ----------------

    def run(self) -> VerbatimResult:
        started = time.monotonic()
        blocks = split_into_blocks(
            self.transcript.segments or [], self.chapters,
            max_chars=block_max_chars(self.model_name),
        )
        if not blocks:
            raise ValueError("转写为空，无法生成书面原文")

        results: list[VerbatimBlockResult] = []
        previous_tail = ""
        for block in blocks:
            if self.on_stage:
                try:
                    self.on_stage(block.index + 1, len(blocks))
                except Exception:
                    pass
            result = self._run_block(block, previous_tail)
            results.append(result)
            previous_tail = " ".join(paragraph.text for paragraph in result.paragraphs[-2:])

        markdown = self._render(results)
        # 全局保留率 / 8-gram 同样排除合法声明删除的区间，避免「删广告反而降级」
        source_text = "\n".join(
            _effective_source(block, result.dropped)[0]
            for block, result in zip(blocks, results)
        )
        raw_output_text = "\n".join(result.text for result in results)
        output_text, label_count, label_ratio = analyze_speaker_labels(raw_output_text)
        ratio = retention_ratio(source_text, output_text)
        overlap = eight_gram_overlap(source_text, output_text)
        degraded = [result.index for result in results if result.degraded]

        qa_warnings: list[str] = []
        for result in results:
            for warning in result.warnings:
                qa_warnings.append(f"第 {result.index + 1} 块：{warning}")
        if ratio < min_retention():
            qa_warnings.append(
                f"整体保留率 {ratio:.2f} 低于下限 {min_retention():.2f}"
            )
        if overlap < min_eight_gram():
            qa_warnings.append(
                f"整体 8-gram 重合度 {overlap:.2f} 低于下限 {min_eight_gram():.2f}"
            )

        dropped_counts: dict[str, int] = {}
        for result in results:
            for item in result.dropped:
                category = item.get("category") or "other"
                dropped_counts[category] = dropped_counts.get(category, 0) + 1

        status = (
            "partial"
            if (degraded or ratio < min_retention() or overlap < min_eight_gram())
            else "ok"
        )
        chapters = len({result.chapter_index for result in results if result.chapter_index}) or 1
        source_chars = sum(block.source_chars for block in blocks)
        output_chars = sum(
            len(strip_speaker_labels(paragraph.text))
            for result in results
            for paragraph in result.paragraphs
        )

        source_numbers = {
            normalize_text(item["value"]) for item in extract_number_facts(source_text, limit=40)
        }
        output_norm = normalize_text(output_text)
        number_recall = (
            round(sum(1 for item in source_numbers if item and item in output_norm) / len(source_numbers), 4)
            if source_numbers
            else 1.0
        )
        source_terms = {term.casefold() for term in extract_terms(source_text, limit=40)}
        term_recall = (
            round(sum(1 for term in source_terms if term and term in output_norm) / len(source_terms), 4)
            if source_terms
            else 1.0
        )

        qa = {
            "retention": ratio,
            "eight_gram": overlap,
            "filler_rate": filler_rate(output_text),
            "number_recall": number_recall,
            "term_recall": term_recall,
            "speaker_labels": label_count,
            "speaker_label_ratio": label_ratio,
            "timestamp_valid": all(
                result.paragraphs and result.paragraphs[0].ts is not None
                for result in results
            ),
            "degraded_blocks": degraded,
            "warnings": list(dict.fromkeys(qa_warnings))[:60],
        }

        return VerbatimResult(
            markdown=markdown,
            status=status,
            source_chars=source_chars,
            output_chars=output_chars,
            ratio=ratio,
            blocks=len(results),
            chapters=chapters,
            degraded_blocks=degraded,
            dropped=dropped_counts,
            model=self.model_name,
            prompt_version=PROMPT_VERSION,
            duration_ms=int((time.monotonic() - started) * 1000),
            qa=qa,
            block_artifacts=[
                {
                    "index": item.index,
                    "chapter": item.chapter_title,
                    "start": item.start,
                    "degraded": item.degraded,
                    "warnings": item.warnings,
                    "metrics": item.metrics,
                    "paragraphs": [
                        {"ts": format_timestamp(paragraph.ts) if paragraph.ts is not None else "", "text": paragraph.text}
                        for paragraph in item.paragraphs
                    ],
                    "dropped": item.dropped,
                }
                for item in results
            ],
        )

    def _render(self, results: list[VerbatimBlockResult]) -> str:
        lines: list[str] = []
        current_chapter: Optional[str] = None
        for position, result in enumerate(results):
            chapter = (result.chapter_title or "").strip()
            if chapter and chapter != current_chapter:
                lines.append(f"## {chapter}")
                current_chapter = chapter
            elif chapter and chapter == current_chapter and result.heading and not result.is_chapter_start:
                lines.append(f"**{result.heading}**")
            elif not chapter and result.heading:
                if position == 0:
                    lines.append(f"## {result.heading}")
                else:
                    lines.append(f"**{result.heading}**")

            previous_ts: Optional[float] = None
            for index, paragraph in enumerate(result.paragraphs):
                text = paragraph.text.strip()
                if not text:
                    continue
                ts = paragraph.ts
                if index == 0:
                    ts = ts if ts is not None else result.start
                if ts is not None and (previous_ts is None or ts - previous_ts >= 45):
                    if lines and lines[-1].strip() and not lines[-1].startswith("*Content-"):
                        lines.append("")
                    lines.append(f"*Content-[{format_timestamp(ts)}]*")
                    lines.append("")
                    previous_ts = ts
                lines.append(text)
                lines.append("")
        return "\n".join(lines).strip() + "\n"


def result_start(result: VerbatimBlockResult) -> Optional[float]:
    return result.start
