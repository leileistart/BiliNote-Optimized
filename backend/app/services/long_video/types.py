"""长视频分层摘要流水线的数据结构。

时间字段统一使用秒（float）。章节区间由 planner 计算，模型输出中的时间戳
一律会被清洗并由程序回填，避免模型编造时间。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class QualityTier(str, Enum):
    """质量档位：省钱 / 标准 / 精细。"""

    ECONOMY = "economy"
    STANDARD = "standard"
    FINE = "fine"


# 流水线阶段标识，供状态推送与 artifacts manifest 使用
STAGE_OUTLINE = "outline"
STAGE_CARDS = "cards"
STAGE_THREADS = "threads"
STAGE_COMPOSE = "compose"
STAGE_BODY = "body"
STAGE_ASSEMBLE = "assemble"
STAGE_QA = "qa"


@dataclass
class ChapterOutline:
    """章节提纲：时间连续覆盖全片，不跳段、不重叠。"""

    index: int  # 1-based
    title: str
    start: float
    end: float
    gist: str = ""
    terms: list[str] = field(default_factory=list)
    segment_start: int = 0  # 对应原始 segments 的起始下标（含）
    segment_end: int = 0  # 对应原始 segments 的结束下标（含）

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "title": self.title,
            "start": round(float(self.start), 3),
            "end": round(float(self.end), 3),
            "gist": self.gist,
            "terms": list(self.terms),
            "segment_start": self.segment_start,
            "segment_end": self.segment_end,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChapterOutline":
        return cls(
            index=int(data.get("index", 0)),
            title=str(data.get("title") or ""),
            start=float(data.get("start", 0) or 0),
            end=float(data.get("end", 0) or 0),
            gist=str(data.get("gist") or ""),
            terms=[str(item) for item in (data.get("terms") or []) if str(item).strip()],
            segment_start=int(data.get("segment_start", 0) or 0),
            segment_end=int(data.get("segment_end", 0) or 0),
        )


@dataclass
class ChapterCard:
    """章节要点卡（结构化 JSON 归一化后的对象）。

    宁缺勿凑：points / evidence / open_questions 保留列表形态，
    terms / numbers 统一为 {"term","meaning"} 与 {"value","context"}；
    quotes 为逐字直引 {"ts","text"}，ts 取该句所在转写分段的起始时间；
    visuals 为本章关键画面 {"ts","description"}，ts 取该画面所在分段的起始时间，
    成稿阶段按章节插入截图标记；
    empty=True 表示整章是无知识性内容（寒暄/广告/技术故障），成稿阶段降为章前编者注。
    """

    index: int
    title: str
    start: float
    end: float
    points: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    conclusion: str = ""
    open_questions: list[str] = field(default_factory=list)
    terms: list[dict[str, str]] = field(default_factory=list)
    numbers: list[dict[str, str]] = field(default_factory=list)
    quotes: list[dict[str, str]] = field(default_factory=list)
    visuals: list[dict[str, str]] = field(default_factory=list)
    # 本章是否已经按截图配额请求过画面（用于判断旧缓存卡片要不要重跑）
    visuals_requested: bool = False
    empty: bool = False
    empty_reason: str = ""
    status: str = "ok"  # ok / failed
    error: Optional[str] = None

    def is_usable(self) -> bool:
        if self.status != "ok":
            return False
        return bool(self.points or self.evidence or self.conclusion or self.quotes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "title": self.title,
            "start": round(float(self.start), 3),
            "end": round(float(self.end), 3),
            "points": list(self.points),
            "evidence": list(self.evidence),
            "conclusion": self.conclusion,
            "open_questions": list(self.open_questions),
            "terms": [dict(item) for item in self.terms],
            "numbers": [dict(item) for item in self.numbers],
            "quotes": [dict(item) for item in self.quotes],
            "visuals": [dict(item) for item in self.visuals],
            "visuals_requested": bool(self.visuals_requested),
            "empty": bool(self.empty),
            "empty_reason": self.empty_reason,
            "status": self.status,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChapterCard":
        return cls(
            index=int(data.get("index", 0)),
            title=str(data.get("title") or ""),
            start=float(data.get("start", 0) or 0),
            end=float(data.get("end", 0) or 0),
            points=[str(x) for x in (data.get("points") or []) if str(x).strip()],
            evidence=[str(x) for x in (data.get("evidence") or []) if str(x).strip()],
            conclusion=str(data.get("conclusion") or ""),
            open_questions=[str(x) for x in (data.get("open_questions") or []) if str(x).strip()],
            terms=[
                {"term": str(x.get("term") or ""), "meaning": str(x.get("meaning") or "")}
                for x in (data.get("terms") or [])
                if isinstance(x, dict) and str(x.get("term") or "").strip()
            ],
            numbers=[
                {"value": str(x.get("value") or ""), "context": str(x.get("context") or "")}
                for x in (data.get("numbers") or [])
                if isinstance(x, dict) and str(x.get("value") or "").strip()
            ],
            quotes=[
                {"ts": str(x.get("ts") or ""), "text": str(x.get("text") or "")}
                for x in (data.get("quotes") or [])
                if isinstance(x, dict) and str(x.get("text") or "").strip()
            ],
            visuals=[
                {"ts": str(x.get("ts") or ""), "description": str(x.get("description") or "")}
                for x in (data.get("visuals") or [])
                if isinstance(x, dict) and str(x.get("description") or "").strip()
            ],
            visuals_requested=bool(data.get("visuals_requested")),
            empty=bool(data.get("empty")),
            empty_reason=str(data.get("empty_reason") or ""),
            status=str(data.get("status") or "ok"),
            error=data.get("error"),
        )


@dataclass
class Thread:
    """全局主线：由章节要点卡归并出的 3~7 条逻辑主线。"""

    title: str
    summary: str
    chapters: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "summary": self.summary,
            "chapters": list(self.chapters),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Thread":
        chapters: list[int] = []
        for item in data.get("chapters") or data.get("chapter_indexes") or []:
            try:
                chapters.append(int(item))
            except (TypeError, ValueError):
                continue
        return cls(
            title=str(data.get("title") or ""),
            summary=str(data.get("summary") or ""),
            chapters=chapters,
        )


@dataclass
class ComposeResult:
    """成稿前置的全局文案（一句话结论 / 看点 / 可执行清单）。"""

    one_line_conclusion: str = ""
    highlights: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "one_line_conclusion": self.one_line_conclusion,
            "highlights": list(self.highlights),
            "actions": list(self.actions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComposeResult":
        return cls(
            one_line_conclusion=str(data.get("one_line_conclusion") or ""),
            highlights=[str(x) for x in (data.get("highlights") or []) if str(x).strip()],
            actions=[str(x) for x in (data.get("actions") or []) if str(x).strip()],
        )


@dataclass
class OutlinePlan:
    """章节提纲及规划元信息。"""

    chapters: list[ChapterOutline]
    duration: float
    strategy: str = "heuristic:time+topic+pause"
    warnings: list[str] = field(default_factory=list)
    signature: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "duration": round(float(self.duration), 3),
            "strategy": self.strategy,
            "warnings": list(self.warnings),
            "signature": self.signature,
            "chapters": [chapter.to_dict() for chapter in self.chapters],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OutlinePlan":
        return cls(
            chapters=[ChapterOutline.from_dict(item) for item in data.get("chapters") or []],
            duration=float(data.get("duration", 0) or 0),
            strategy=str(data.get("strategy") or "heuristic:time+topic+pause"),
            warnings=[str(x) for x in (data.get("warnings") or [])],
            signature=str(data.get("signature") or ""),
        )


@dataclass
class PipelineResult:
    """流水线一次运行的完整产出。"""

    markdown: str
    outline: OutlinePlan
    cards: list[ChapterCard]
    threads: list[Thread]
    compose: ComposeResult
    quality_tier: QualityTier
    artifacts_dir: str
    coverage: dict[str, Any]
    failed_chapters: list[int] = field(default_factory=list)
    resumed_chapters: list[int] = field(default_factory=list)
    regenerated_chapters: list[int] = field(default_factory=list)
    # 未生成完整章节的可读说明（含时间范围与原因），供前端提示「本篇有 N 章未生成完整」
    warnings: list[str] = field(default_factory=list)
    llm_calls: int = 0
