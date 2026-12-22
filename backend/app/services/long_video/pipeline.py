"""长视频分层摘要端到端编排。

步骤：
  1. 章节规划（时间 + 话题 + 停顿，程序生成，5~15 章）
  2. 章节要点卡（逐章结构化 JSON，支持按请求字节预算分片）
  3. 全局主线归并（3~7 条）
  4. 成稿前置文案（一句话结论 / 看点 / 可执行清单）
  5. 七段式组装（正文按章节生成，时间戳由程序回填）
  6. 质量校验（提纲覆盖、章节完整性、七段结构、时间戳回填）

断点续跑：
  - 提纲、每章要点卡、主线、文案、正文都落在 artifacts 目录
  - 默认复用已成功产物；rerun_failed=True 时只重跑失败/缺失章节
  - force=True 时全部重跑
"""

from __future__ import annotations

import hashlib
import inspect
import json
import time
from typing import Any, Callable, Optional

from app.gpt.note_style import resolve_note_style
from app.gpt.screenshot_policy import screenshot_total_limit
from app.services.long_video.artifacts import ArtifactStore
from app.services.long_video.assembler import (
    body_section_title,
    build_chapter_block,
    build_leading_sections,
    build_trailing_sections,
    chapter_numbering,
    deliverable_chapters,
    editor_note,
    missing_sections,
    required_section_titles,
    section_titles,
)
from app.services.long_video.budget import split_text_by_budget
from app.services.long_video.planner import plan_chapters, validate_outline
from app.services.long_video.prompts import (
    PROMPT_VERSION,
    body_messages,
    card_messages,
    chapter_timecodes,
    compose_messages,
    threads_messages,
)
from app.services.long_video.quality import QualityProfile
from app.services.long_video.structured import (
    StructuredOutputError,
    fallback_compose,
    fallback_threads,
    failed_card,
    merge_cards,
    parse_chapter_card,
    parse_compose,
    parse_threads,
)
from app.services.long_video.text_utils import format_range, sanitize_model_timestamps
from app.services.long_video.types import (
    STAGE_ASSEMBLE,
    STAGE_BODY,
    STAGE_CARDS,
    STAGE_COMPOSE,
    STAGE_OUTLINE,
    STAGE_QA,
    STAGE_THREADS,
    ChapterCard,
    ComposeResult,
    OutlinePlan,
    PipelineResult,
    Thread,
)
from app.services.long_video.validation import (
    assembly_issues,
    normalize_timecode,
    validate_chapter_card,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

_EPS = 0.01
DEFAULT_MAX_REQUEST_BYTES = 45 * 1024 * 1024

# 装配层四类问题的中文名，用于把校验结果写进 warnings
_ASSEMBLY_LABELS = {
    "quotes": "引文截断",
    "tables": "表格行污染",
    "nav": "章节导航错位",
    "templates": "模板句复用",
}


def _assembly_warnings(assembly: dict[str, list[str]]) -> list[str]:
    """装配层校验结果 → 给用户看的 warnings（每类最多报 2 条 + 汇总）。"""
    warnings: list[str] = []
    for key, label in _ASSEMBLY_LABELS.items():
        issues = list(assembly.get(key) or [])
        for issue in issues[:2]:
            warnings.append(f"{label}：{issue}")
        if len(issues) > 2:
            warnings.append(f"{label}：另有 {len(issues) - 2} 处同类问题，详见质量报告")
    return warnings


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


class LongVideoNotePipeline:
    def __init__(
        self,
        llm: Any,
        store: ArtifactStore,
        profile: QualityProfile,
        *,
        title: str = "",
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        force: bool = False,
        rerun_failed: bool = True,
        include_content_markers: bool = False,
        note_style_type: Optional[str] = None,
        note_depth: Optional[str] = None,
        screenshot_quota: int = 0,
        card_retries: int = 2,
        retry_backoff: float = 1.0,
        sleep: Optional[Callable[[float], None]] = None,
        on_chunk: Optional[Callable[[str], None]] = None,
        on_stage: Optional[Callable[[str, str, Optional[int]], None]] = None,
    ):
        self.llm = llm
        self.store = store
        self.profile = profile
        self.title = title or "视频笔记"
        self.note_style_type, self.note_depth = resolve_note_style(
            note_type=note_style_type, note_depth=note_depth
        )
        self.max_request_bytes = int(max_request_bytes or DEFAULT_MAX_REQUEST_BYTES)
        self.force = bool(force)
        self.rerun_failed = bool(rerun_failed)
        self.include_content_markers = bool(include_content_markers)
        # 每章最多登记几张关键画面；0 表示本章不插图，卡片提示词也不要求 visuals
        self.screenshot_quota = max(0, int(screenshot_quota or 0))
        # 单章输出校验失败后的重试次数与指数退避基数（测试可传 0 关掉等待）
        self.card_retries = max(0, int(card_retries))
        self.retry_backoff = max(0.0, float(retry_backoff))
        self._sleep = sleep or time.sleep
        self.on_chunk = on_chunk
        self.on_stage = on_stage
        self.llm_calls = 0
        self.call_log: list[str] = []
        # 走了确定性兜底的阶段（主线 / 成稿文案），用于 warnings 里说明降级
        self._fallback_stages: list[str] = []

    def _record_fallback(self, stage: str) -> None:
        if stage not in self._fallback_stages:
            self._fallback_stages.append(stage)

    # ---------------- 主流程 ----------------

    def run(self, transcript: Any, duration: float = 0.0) -> PipelineResult:
        segments = list(getattr(transcript, "segments", None) or [])
        if not segments:
            raise ValueError("转写结果没有 segments，无法执行长视频分层摘要")

        self._segments_snapshot = segments
        resolved_duration = max(
            float(duration or 0),
            max(_seg_end(seg) for seg in segments),
            max(_seg_start(seg) for seg in segments),
        )
        signature = self._signature(segments, resolved_duration)
        compose_key = self._compose_key(signature)

        self._stage(STAGE_OUTLINE, "规划章节结构（时间 + 话题 + 停顿）", 2)
        plan = self._load_or_plan(segments, resolved_duration, signature)
        self.store.save_transcript(transcript, signature)
        self.store.save_outline(plan)

        cards, failed, resumed, regenerated = self._build_cards(plan, segments)

        self._stage(STAGE_THREADS, "归并全局主线", 65)
        threads = self._build_threads(cards, signature)

        self._stage(STAGE_COMPOSE, "生成一句话结论、看点与可执行清单", 70)
        compose = self._build_compose(plan, cards, threads, compose_key)

        self.store.ensure_bodies_signature(signature)
        markdown = self._assemble_and_stream(plan, cards, threads, compose, signature)
        warnings = self._degradation_warnings(plan, cards)

        self._stage(STAGE_QA, "校验覆盖率、类型骨架与时间戳回填", 96)
        qa = self._build_qa(plan, cards, threads, markdown, failed, resumed, regenerated)
        warnings.extend(_assembly_warnings(qa.get("assembly") or {}))
        qa["warnings"] = list(warnings)
        self.store.save_qa(qa)
        self.store.save_note(markdown)
        self.store.update_manifest(
            status="success" if qa.get("passed") else "partial",
            signature=signature,
            compose_key=compose_key,
            prompt_version=PROMPT_VERSION,
            note_style_type=self.note_style_type,
            note_depth=self.note_depth,
            quality_tier=self.profile.tier.value,
            quality_label=self.profile.label,
            chapter_count=len(plan.chapters),
            failed_chapters=failed,
            warnings=warnings,
            llm_calls=self.llm_calls,
            call_log=self.call_log,
            artifacts_dir=str(self.store.root),
        )

        return PipelineResult(
            markdown=markdown,
            outline=plan,
            cards=cards,
            threads=threads,
            compose=compose,
            quality_tier=self.profile.tier,
            artifacts_dir=str(self.store.root),
            coverage=qa,
            failed_chapters=failed,
            resumed_chapters=resumed,
            regenerated_chapters=regenerated,
            warnings=warnings,
            llm_calls=self.llm_calls,
        )

    # ---------------- 阶段 1：提纲 ----------------

    def _signature(self, segments: list[Any], duration: float) -> str:
        payload = {
            "version": 1,
            "tier": self.profile.tier.value,
            "duration": round(float(duration), 3),
            "title": self.title,
            "screenshot_quota": self.screenshot_quota,
            "segments": [
                {"start": round(_seg_start(seg), 3), "end": round(_seg_end(seg), 3), "text": _seg_text(seg)}
                for seg in segments
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _compose_key(self, signature: str) -> str:
        """合成缓存键：类型 / 深度 / 提示词版本变化都要重新合成。

        章节卡（cards/chapter_XX.json）不带这个键，所以切换类型时仍可复用。
        """
        payload = {
            "version": PROMPT_VERSION,
            "base_signature": signature,
            "note_style_type": self.note_style_type,
            "note_depth": self.note_depth,
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _load_or_plan(self, segments: list[Any], duration: float, signature: str) -> OutlinePlan:
        if not self.force:
            cached = self.store.load_outline(signature)
            if cached is not None:
                report = validate_outline(cached, segments)
                if report["valid"]:
                    self._stage(STAGE_OUTLINE, "复用已保存的章节提纲", 4)
                    return cached

        plan = plan_chapters(segments, duration, self.profile)
        plan.signature = signature
        return plan

    # ---------------- 阶段 2：章节要点卡 ----------------

    def _card_matches_outline(self, card: ChapterCard, outline) -> bool:
        return (
            card.index == outline.index
            and abs(card.start - outline.start) <= _EPS
            and abs(card.end - outline.end) <= _EPS
        )

    def _build_cards(
        self, plan: OutlinePlan, segments: list[Any]
    ) -> tuple[list[ChapterCard], list[int], list[int], list[int]]:
        cards: list[ChapterCard] = []
        failed: list[int] = []
        resumed: list[int] = []
        regenerated: list[int] = []
        total = max(1, len(plan.chapters))

        for position, chapter in enumerate(plan.chapters, start=1):
            existing = None if self.force else self.store.load_card(chapter.index)
            if existing is not None and not self._card_matches_outline(existing, chapter):
                existing = None

            if (
                existing is not None
                and existing.status == "ok"
                and (self.screenshot_quota <= 0 or existing.visuals_requested)
            ):
                cards.append(existing)
                resumed.append(chapter.index)
                self._stage(STAGE_CARDS, f"复用第 {chapter.index} 章要点卡", 5 + int(55 * position / total))
                continue
            if existing is not None and existing.status != "ok" and not self.rerun_failed:
                cards.append(existing)
                resumed.append(chapter.index)
                failed.append(chapter.index)
                self._stage(STAGE_CARDS, f"复用第 {chapter.index} 章失败标记", 5 + int(55 * position / total))
                continue

            chapter_segments = self._chapter_segments(chapter, segments)
            chapter_text = "\n".join(
                _seg_text(segment).strip() for segment in chapter_segments if _seg_text(segment).strip()
            )
            prev_title = cards[-1].title if cards else ""
            try:
                if not chapter_text.strip():
                    raise StructuredOutputError("章节没有可用转写文本")
                card = self._generate_card(chapter, chapter_text, chapter_segments, prev_title)
                regenerated.append(chapter.index)
            except Exception as exc:  # 单章失败不阻断整条流水线
                logger.error(
                    f"[long_video] 第 {chapter.index} 章摘要生成失败"
                    f"（已重试 {self.card_retries} 次，原文 {len(chapter_text)} 字）：{exc}"
                )
                card = failed_card(chapter, str(exc), source_chars=len(chapter_text))
                card.visuals_requested = self.screenshot_quota > 0
                failed.append(chapter.index)

            self.store.save_card(card)
            cards.append(card)
            progress = 5 + int(55 * position / total)
            if card.status == "ok":
                self._stage(STAGE_CARDS, f"第 {chapter.index}/{len(plan.chapters)} 章要点卡完成：{card.title}", progress)
            else:
                self._stage(
                    STAGE_CARDS,
                    f"第 {chapter.index} 章摘要生成失败（已重试 {self.card_retries} 次），正文将标注",
                    progress,
                )

        return cards, failed, resumed, regenerated

    def _chapter_segments(self, chapter, segments: list[Any]) -> list[Any]:
        """本章对应的原始转写分段（用于直引时间码回查与可用时间码提示）。"""
        if 0 <= chapter.segment_start <= chapter.segment_end < len(segments):
            return segments[chapter.segment_start : chapter.segment_end + 1]
        return [
            segment
            for segment in segments
            if chapter.start - _EPS
            <= ((_seg_start(segment) + _seg_end(segment)) / 2)
            < chapter.end - _EPS
        ]

    def _chapter_text(self, chapter, segments: list[Any]) -> str:
        selected = self._chapter_segments(chapter, segments)
        return "\n".join(_seg_text(segment).strip() for segment in selected if _seg_text(segment).strip())

    def _generate_card(
        self,
        chapter,
        chapter_text: str,
        chapter_segments: Optional[list[Any]] = None,
        prev_title: str = "",
    ) -> ChapterCard:
        """生成单章要点卡：输出不合格就重试，重试仍失败则抛错交给上层显式标注。

        真实机器上出现过模型单次返回空 / 极短 / 跑题，旧逻辑一次为空就降级成
        一百多字的转写摘录，导致整章内容丢失且任务仍是成功。这里必须校验 + 重试。
        """
        attempts = self.card_retries + 1
        last_reason = "章节要点卡生成失败"
        for attempt in range(1, attempts + 1):
            try:
                card = self._generate_card_once(chapter, chapter_text, chapter_segments, prev_title)
                issues = validate_chapter_card(
                    card, chapter, chapter_text, segments=chapter_segments
                )
                if not issues:
                    return card
                last_reason = "；".join(issues)
                logger.warning(
                    f"[long_video] 第 {chapter.index} 章要点卡未通过校验"
                    f"（第 {attempt}/{attempts} 次）：{last_reason}"
                )
            except Exception as exc:
                last_reason = str(exc) or exc.__class__.__name__
                logger.warning(
                    f"[long_video] 第 {chapter.index} 章要点卡生成异常"
                    f"（第 {attempt}/{attempts} 次）：{last_reason}"
                )
            if attempt < attempts and self.retry_backoff > 0:
                delay = self.retry_backoff * (2 ** (attempt - 1))
                self._stage(
                    STAGE_CARDS,
                    f"第 {chapter.index} 章摘要无效，{delay:.0f} 秒后第 {attempt + 1} 次重试",
                )
                self._sleep(delay)
        raise StructuredOutputError(f"连续 {attempts} 次未取得有效章节摘要：{last_reason}")

    def _generate_card_once(
        self,
        chapter,
        chapter_text: str,
        chapter_segments: Optional[list[Any]] = None,
        prev_title: str = "",
    ) -> ChapterCard:
        timecodes = chapter_timecodes(chapter, chapter_segments or [])

        def builder(part_text: str, *_args, **_kwargs) -> list[dict[str, str]]:
            return card_messages(
                self.title, chapter, part_text, self.profile,
                timecodes=timecodes, prev_title=prev_title,
                screenshot_quota=self.screenshot_quota,
            )

        parts = split_text_by_budget(chapter_text, builder, self.max_request_bytes)
        partials: list[ChapterCard] = []
        for idx, part in enumerate(parts, start=1):
            messages = card_messages(
                self.title,
                chapter,
                part,
                self.profile,
                part_index=idx,
                part_total=len(parts),
                timecodes=timecodes,
                prev_title=prev_title,
                screenshot_quota=self.screenshot_quota,
            )
            raw = self._call(messages, kind=f"card:{chapter.index}", temperature=0.25)
            partials.append(parse_chapter_card(raw, chapter))
        card = merge_cards(partials, chapter)
        self._clamp_visuals(card, chapter)
        return card

    def _clamp_visuals(self, card: ChapterCard, chapter) -> None:
        """只保留落在本章区间内、时间码可解析的关键画面，并截到本章配额。"""
        card.visuals_requested = self.screenshot_quota > 0
        if self.screenshot_quota <= 0:
            card.visuals = []
            return
        kept: list[dict[str, str]] = []
        for visual in card.visuals:
            stamp = normalize_timecode(visual.get("ts"))
            if not stamp:
                continue
            fields = [int(item) for item in stamp.split(":")]
            if len(fields) == 2:
                total = fields[0] * 60 + fields[1]
            elif len(fields) == 3:
                total = fields[0] * 3600 + fields[1] * 60 + fields[2]
            else:
                continue
            if not (float(chapter.start) - _EPS <= total < float(chapter.end) - _EPS):
                continue
            kept.append({"ts": stamp, "description": visual.get("description", "")})
            if len(kept) >= self.screenshot_quota:
                break
        card.visuals = kept

    # ---------------- 阶段 3：全局主线 ----------------

    def _build_threads(self, cards: list[ChapterCard], signature: str) -> list[Thread]:
        cached = None if self.force else self.store.load_threads(signature)
        if cached is not None:
            if cached["status"] == "ok" or not self.rerun_failed:
                if cached["status"] != "ok":
                    self._record_fallback("全局主线归并")
                return cached["threads"]

        if not cards:
            return []

        try:
            raw = self._call(
                threads_messages(self.title, cards), kind="threads", temperature=0.3
            )
            threads = parse_threads(raw, [card.index for card in cards])
            if len(cards) >= 3 and not 3 <= len(threads) <= 7:
                raise StructuredOutputError(f"全局主线数量 {len(threads)} 不在 3~7 之间")
            status = "ok"
        except Exception as exc:
            logger.warning(f"[long_video] 全局主线归并失败，使用确定性兜底：{exc}")
            threads = fallback_threads(cards)
            status = "fallback"
            self._record_fallback("全局主线归并")

        self.store.save_threads(threads, signature, status=status)
        return threads

    # ---------------- 阶段 4：全局文案 ----------------

    def _build_compose(
        self, plan: OutlinePlan, cards: list[ChapterCard], threads: list[Thread], compose_key: str
    ) -> ComposeResult:
        cached = None if self.force else self.store.load_composition(compose_key)

        if self.profile.compose_mode == "none":
            if cached is not None:
                return cached["composition"]
            compose = fallback_compose(cards, threads)
            self.store.save_composition(compose, compose_key, status="deterministic")
            return compose

        if cached is not None and cached["status"] == "ok":
            return cached["composition"]
        if cached is not None and cached["status"] != "ok" and not self.rerun_failed:
            if cached["status"] == "fallback":
                self._record_fallback("成稿全局文案")
            return cached["composition"]

        try:
            raw = self._call(
                compose_messages(self.title, cards, threads, note_depth=self.note_depth),
                kind="compose",
                temperature=0.3,
            )
            compose = parse_compose(raw)
            status = "ok"
        except Exception as exc:
            logger.warning(f"[long_video] 成稿文案生成失败，使用确定性兜底：{exc}")
            compose = fallback_compose(cards, threads)
            status = "fallback"
            self._record_fallback("成稿全局文案")

        self.store.save_composition(compose, compose_key, status=status)
        return compose

    # ---------------- 阶段 5：组装 + 流式 ----------------

    def _assemble_and_stream(
        self,
        plan: OutlinePlan,
        cards: list[ChapterCard],
        threads: list[Thread],
        compose: ComposeResult,
        signature: str,
    ) -> str:
        self._stage(STAGE_ASSEMBLE, f"按「{self.note_style_type}/{self.note_depth}」骨架组装成稿（时间戳程序回填）", 93)
        card_by_index = {card.index: card for card in cards}
        self._limit_total_visuals(plan, cards)
        blocks: list[str] = []

        leading = build_leading_sections(
            title=self.title,
            plan=plan,
            cards=cards,
            threads=threads,
            compose=compose,
            quality_label=self.profile.label,
            include_content_markers=self.include_content_markers,
            note_style_type=self.note_style_type,
            note_depth=self.note_depth,
        )
        for block in leading:
            blocks.append(block)
            self._emit(block)

        body_header = f"## {body_section_title(self.note_style_type)}\n\n"
        blocks.append(body_header)
        self._emit(body_header)

        note = editor_note(plan, cards)
        if note:
            blocks.append(note)
            self._emit(note)

        numbering = chapter_numbering(plan, cards)
        total = max(1, len(plan.chapters))
        for position, chapter in enumerate(plan.chapters, start=1):
            number = numbering.get(chapter.index)
            if number is None:
                # 空章不占编号：已并入正文开头的编者注
                continue
            card = card_by_index.get(chapter.index)
            body = ""
            if (
                self.profile.body_mode == "llm"
                and card is not None
                and card.status == "ok"
            ):
                body = self._load_or_generate_body(chapter, card, signature, plan.duration)
                self._stage(
                    STAGE_BODY,
                    f"撰写正文 {position}/{len(plan.chapters)}：{chapter.title}",
                    75 + int(15 * position / total),
                )
            block = build_chapter_block(
                chapter=chapter,
                card=card,
                body=body,
                include_content_markers=self.include_content_markers,
                number=number,
            )
            blocks.append(block)
            self._emit(block)

        trailing = build_trailing_sections(
            plan=plan,
            cards=cards,
            compose=compose,
            include_content_markers=self.include_content_markers,
            note_style_type=self.note_style_type,
            note_depth=self.note_depth,
        )
        for block in trailing:
            blocks.append(block)
            self._emit(block)

        return "".join(blocks).strip() + "\n"

    def _limit_total_visuals(self, plan: OutlinePlan, cards: list[ChapterCard]) -> None:
        """按整篇总上限裁剪各章 visuals；单章配额已在卡片阶段截过。"""
        remaining = screenshot_total_limit(
            self.note_style_type,
            self.note_depth,
            chapter_count=len(plan.chapters),
        )
        if remaining <= 0:
            for card in cards:
                card.visuals = []
            return
        card_by_index = {card.index: card for card in cards}
        for chapter in plan.chapters:
            card = card_by_index.get(chapter.index)
            if card is None:
                continue
            allowed = min(self.screenshot_quota, remaining)
            card.visuals = card.visuals[:allowed]
            remaining -= len(card.visuals)

    def _load_or_generate_body(
        self, chapter, card: ChapterCard, signature: str, total_duration: float = 0.0
    ) -> str:
        if not self.force:
            cached = self.store.load_body(chapter.index)
            if cached.strip():
                return cached
        try:
            raw = self._call(
                body_messages(
                    self.title,
                    chapter,
                    card,
                    self.profile,
                    total_duration=total_duration,
                    note_depth=self.note_depth,
                ),
                kind=f"body:{chapter.index}",
                temperature=0.5,
            )
            body = sanitize_model_timestamps(raw)
            self.store.save_body(chapter.index, body)
            return body
        except Exception as exc:
            logger.warning(f"[long_video] 第 {chapter.index} 章正文生成失败，回退到要点列表：{exc}")
            return ""

    # ---------------- 阶段 6：质量校验 ----------------

    def _degradation_warnings(self, plan: OutlinePlan, cards: list[ChapterCard]) -> list[str]:
        """把「哪些环节降级了」整理成给用户看的 warnings。"""
        warnings = [
            f"{stage}生成失败，已用确定性兜底（内容会偏简）" for stage in self._fallback_stages
        ]
        failed_cards = [card for card in cards if card.status != "ok"]
        if not failed_cards:
            return warnings
        total = max(1, len(plan.chapters))
        ratio = len(failed_cards) / total
        warnings.extend(
            f"第 {card.index} 章 [{format_range(card.start, card.end)}] 摘要生成失败："
            f"{card.error or '未知原因'}"
            for card in failed_cards
        )
        warnings.append(
            f"本篇共 {total} 章，其中 {len(failed_cards)} 章未生成完整（{ratio:.0%}），"
            "正文对应位置已标注「本章摘要生成失败」"
        )
        return warnings

    def _build_qa(
        self,
        plan: OutlinePlan,
        cards: list[ChapterCard],
        threads: list[Thread],
        markdown: str,
        failed: list[int],
        resumed: list[int],
        regenerated: list[int],
    ) -> dict[str, Any]:
        segments = self._segments_snapshot
        outline_report = validate_outline(plan, segments)
        missing = missing_sections(markdown, self.note_style_type)
        # 装配层校验：引文是否半句截断、表格/清单行是否粘正文、导航是否与正文对得上、
        # 模板句是否被机械复用（真实产物四类缺陷的兜底检测）
        assembly = assembly_issues(
            markdown,
            plan,
            source_text="".join(_seg_text(segment) for segment in segments),
        )
        # 空章（寒暄/广告/技术故障）已并入章前编者注，不占编号，也不参与区间核对
        deliverable = deliverable_chapters(plan, cards)
        ranges_present = all(
            format_range(chapter.start, chapter.end) in markdown for chapter in deliverable
        )
        ok_cards = sum(1 for card in cards if card.status == "ok")
        threads_ok = len(cards) < 3 or 3 <= len(threads) <= 7
        total_chapters = max(1, len(plan.chapters))
        passed = (
            outline_report["valid"]
            and not missing
            and ranges_present
            and not failed
            and threads_ok
            and not assembly["tables"]
            and not assembly["nav"]
        )
        return {
            "version": 1,
            "quality_tier": self.profile.tier.value,
            "quality_label": self.profile.label,
            "note_style_type": self.note_style_type,
            "note_depth": self.note_depth,
            "prompt_version": PROMPT_VERSION,
            "passed": passed,
            "outline": outline_report,
            "cards": {
                "expected": len(plan.chapters),
                "ok": ok_cards,
                "failed": failed,
                "empty": [card.index for card in cards if card.empty],
                "failed_ratio": round(len(failed) / total_chapters, 4),
                "resumed": resumed,
                "regenerated": regenerated,
            },
            "threads": {"count": len(threads), "within_3_7": threads_ok},
            "note": {
                "missing_sections": missing,
                "chapter_ranges_present": ranges_present,
                "numbered_chapters": len(deliverable),
                "editor_note": bool([card for card in cards if card.empty]),
                "section_titles": section_titles(self.note_style_type),
                "required_sections": required_section_titles(self.note_style_type),
                "section_count": len(section_titles(self.note_style_type)) - len(missing),
                "program_timestamps_backfilled": ranges_present,
            },
            "llm_calls": self.llm_calls,
            "assembly": assembly,
        }

    # ---------------- LLM 调用 / 推送 ----------------

    def _call(self, messages: list[dict[str, Any]], kind: str, temperature: float = 0.3) -> str:
        self.llm_calls += 1
        self.call_log.append(kind)
        model = self.profile.resolve_model(getattr(self.llm, "model_name", None))

        kwargs: dict[str, Any] = {}
        try:
            parameters = inspect.signature(self.llm.complete).parameters
            accepts_any = any(
                param.kind == inspect.Parameter.VAR_KEYWORD for param in parameters.values()
            )
            if accepts_any or "model" in parameters:
                kwargs["model"] = model
            if accepts_any or "temperature" in parameters:
                kwargs["temperature"] = temperature
        except (TypeError, ValueError):
            pass

        result = self.llm.complete(messages, **kwargs)
        return str(result or "").strip()

    def _emit(self, text: str) -> None:
        if not text or self.on_chunk is None:
            return
        try:
            self.on_chunk(text)
        except Exception as exc:
            logger.warning(f"[long_video] on_chunk 回调异常（已忽略）：{exc}")

    def _stage(self, stage: str, message: str, progress: Optional[int] = None) -> None:
        if self.on_stage is None:
            return
        try:
            self.on_stage(stage, message, progress)
        except Exception as exc:
            logger.warning(f"[long_video] on_stage 回调异常（已忽略）：{exc}")
