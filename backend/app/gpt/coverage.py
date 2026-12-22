"""生成结果的覆盖率校验。

长视频被切成多块后，任何一块被截断、被模型省略或合并时丢掉，用户看到的都是
一份「看起来完整、其实少了十几分钟」的笔记。这里在生成后做两道校验：

1. **时间段覆盖**：每块转写的时间区间，在对应笔记里至少要有一个时间标记
   （``*Content-[mm:ss]`` / ``*Screenshot-[mm:ss]``）落在区间内，否则判定该块丢失；
2. **关键实体与术语保留**：从转写里抽取高频术语、专有名词与数字，检查它们是否
   出现在笔记里，算出覆盖率并列出缺口。

抽查结果用于「重跑对应块」和「显式标注」，绝不静默丢弃。阈值均可通过环境变量调整。
"""

import os
import re
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence, Tuple

# 时间标记：mm:ss 或 hh:mm:ss（分钟/秒都做范围限制，避免误吃 IP:端口 之类的数字）
TIME_MARKER_RE = re.compile(r"(?:(\d{1,2}):)?([0-5]?\d):([0-5]\d)")
# 英文术语 / 专有名词 / 缩写（Transformer、GPT-4o、C++、C#、BERT-base 等）
TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9_+\-.#]{1,}")
# 数字、百分比、小数（2023、45%、3.14、1,000 不在本期处理）
NUM_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?%?)")

_EN_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "you", "your", "are", "was",
    "were", "have", "has", "had", "not", "but", "can", "could", "will", "would", "just",
    "they", "them", "then", "than", "what", "when", "where", "which", "who", "how", "why",
    "all", "any", "our", "out", "one", "two", "get", "got", "new", "use", "using", "used",
    "also", "into", "over", "more", "most", "some", "such", "only", "very", "here", "there",
    "because", "about", "after", "before", "between", "other", "these", "those", "its",
    "let", "lets", "like", "make", "made", "need", "want", "see", "look", "say", "said",
    "now", "still", "even", "well", "good", "best", "way", "thing", "things", "part",
    "people", "time", "times", "first", "last", "next", "yes", "okay", "ok", "then",
    "does", "did", "doing", "been", "being", "his", "her", "him", "she", "he", "it", "we",
    "my", "me", "us", "as", "at", "by", "in", "of", "on", "or", "to", "be", "is", "if",
    "so", "do", "an", "a", "i", "no", "up", "down", "off", "per", "vs", "etc",
}

DEFAULT_MAX_TERMS = 40
# 覆盖率低于此阈值才重跑该块：重跑等于再付一次该块的输入+输出成本，阈值不能太高
DEFAULT_RETRY_TERM_THRESHOLD = 0.6
# 低于此阈值才在笔记末尾显式标注缺口
DEFAULT_ANNOTATE_TERM_THRESHOLD = 0.5
DEFAULT_MARKER_TOLERANCE_SECONDS = 90.0
DEFAULT_MAX_RETRIES = 1


def format_timestamp(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, sec = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes:02d}:{sec:02d}"


def extract_marker_seconds(text: str) -> List[int]:
    markers: List[int] = []
    for match in TIME_MARKER_RE.finditer(text or ""):
        hours, minutes, seconds = match.groups()
        markers.append(int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds))
    return markers


def extract_key_terms(text: str, limit: int = DEFAULT_MAX_TERMS) -> List[str]:
    """抽取关键术语/实体：英文术语、专有名词，以及足够有区分度的数字。

    只做字符级启发式（不引 NLP 依赖），按出现次数排序，取前 ``limit`` 个。
    """
    if not text:
        return []
    candidates: List[Tuple[int, str]] = []
    for match in TERM_RE.finditer(text):
        term = match.group(0).strip(".-_#")
        if len(term) < 3:
            continue
        if term.lower() in _EN_STOPWORDS:
            continue
        if term.isdigit():
            continue
        candidates.append((match.start(), term))
    for match in NUM_RE.finditer(text):
        number = match.group(1)
        digits = re.sub(r"\D", "", number)
        # 单/双位纯数字噪声太大，只保留百分比或 3 位以上数字（年份、指标、金额）
        if "%" not in number and len(digits) < 3:
            continue
        candidates.append((match.start(), number))

    counts: dict = {}
    first_seen: dict = {}
    canonical: dict = {}
    for position, term in candidates:
        key = term.lower()
        canonical.setdefault(key, term)
        counts[key] = counts.get(key, 0) + 1
        first_seen.setdefault(key, position)

    ranked = sorted(counts, key=lambda key: (-counts[key], first_seen[key]))
    return [canonical[key] for key in ranked[:limit]]


def _term_present(term: str, text: str, text_lower: str) -> bool:
    if term and term[0].isdigit():
        # 数字按边界匹配，避免「2000」被「12000」误判为已保留
        pattern = r"(?<![\d.])" + re.escape(term) + r"(?![\d])"
        return re.search(pattern, text) is not None
    return term.lower() in text_lower


def compute_term_coverage(
    source_text: str,
    output_text: str,
    terms: Optional[Sequence[str]] = None,
    limit: int = DEFAULT_MAX_TERMS,
) -> Tuple[float, List[str]]:
    key_terms = list(terms) if terms is not None else extract_key_terms(source_text, limit)
    if not key_terms:
        return 1.0, []
    output = output_text or ""
    output_lower = output.lower()
    missing = [term for term in key_terms if not _term_present(term, output, output_lower)]
    return (len(key_terms) - len(missing)) / len(key_terms), missing


def _segment_text(segments: Iterable) -> str:
    parts = []
    for segment in segments or []:
        if isinstance(segment, dict):
            parts.append(str(segment.get("text") or ""))
        else:
            parts.append(str(getattr(segment, "text", "") or ""))
    return "\n".join(parts)


def segment_span(segments: Sequence) -> Optional[Tuple[float, float]]:
    starts: List[float] = []
    ends: List[float] = []
    for segment in segments or []:
        start = segment.get("start") if isinstance(segment, dict) else getattr(segment, "start", None)
        end = segment.get("end") if isinstance(segment, dict) else getattr(segment, "end", None)
        if start is None:
            continue
        starts.append(float(start))
        ends.append(float(end) if end is not None else float(start))
    if not starts:
        return None
    return min(starts), max(ends)


def _merge_spans(spans: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    ordered = sorted(spans, key=lambda span: span[0])
    merged: List[Tuple[float, float]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


@dataclass
class ChunkCoverage:
    span: Optional[Tuple[float, float]]
    term_coverage: float
    missing_terms: List[str] = field(default_factory=list)
    time_covered: Optional[bool] = None


@dataclass
class FinalCoverage:
    term_coverage: float
    missing_terms: List[str] = field(default_factory=list)
    missing_spans: List[Tuple[float, float]] = field(default_factory=list)


class CoverageChecker:
    def __init__(
        self,
        enabled: bool = True,
        retry_term_threshold: float = DEFAULT_RETRY_TERM_THRESHOLD,
        annotate_term_threshold: float = DEFAULT_ANNOTATE_TERM_THRESHOLD,
        max_terms: int = DEFAULT_MAX_TERMS,
        marker_tolerance_seconds: float = DEFAULT_MARKER_TOLERANCE_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ):
        self.enabled = enabled
        self.retry_term_threshold = retry_term_threshold
        self.annotate_term_threshold = annotate_term_threshold
        self.max_terms = max_terms
        self.marker_tolerance_seconds = marker_tolerance_seconds
        self.max_retries = max_retries

    @classmethod
    def from_env(cls, environ: Optional[dict] = None) -> "CoverageChecker":
        env = os.environ if environ is None else environ

        def _bool(name: str, default: bool) -> bool:
            raw = env.get(name)
            if raw is None or raw == "":
                return default
            return str(raw).strip().lower() not in {"0", "false", "no", "off"}

        def _float(name: str, default: float) -> float:
            raw = env.get(name)
            if raw is None or raw == "":
                return default
            try:
                return float(raw)
            except (TypeError, ValueError):
                return default

        def _int(name: str, default: int) -> int:
            raw = env.get(name)
            if raw is None or raw == "":
                return default
            try:
                return int(raw)
            except (TypeError, ValueError):
                return default

        return cls(
            enabled=_bool("LLM_COVERAGE_ENABLED", True),
            retry_term_threshold=_float("LLM_COVERAGE_RETRY_THRESHOLD", DEFAULT_RETRY_TERM_THRESHOLD),
            annotate_term_threshold=_float("LLM_COVERAGE_ANNOTATE_THRESHOLD", DEFAULT_ANNOTATE_TERM_THRESHOLD),
            max_terms=max(1, _int("LLM_COVERAGE_MAX_TERMS", DEFAULT_MAX_TERMS)),
            marker_tolerance_seconds=_float(
                "LLM_COVERAGE_MARKER_TOLERANCE_SECONDS", DEFAULT_MARKER_TOLERANCE_SECONDS
            ),
            max_retries=max(0, _int("LLM_COVERAGE_MAX_RETRIES", DEFAULT_MAX_RETRIES)),
        )

    def _span_is_covered(self, span: Optional[Tuple[float, float]], markers: Sequence[int]) -> bool:
        if not span or not markers:
            return False
        start, end = span
        tolerance = self.marker_tolerance_seconds
        return any(start - tolerance <= marker <= end + tolerance for marker in markers)

    def check_chunk(self, segments: Sequence, text: str, expect_timestamps: bool = False) -> ChunkCoverage:
        span = segment_span(segments)
        ratio, missing = compute_term_coverage(_segment_text(segments), text, limit=self.max_terms)
        time_covered: Optional[bool] = None
        # 纯图片块（没有转写分段）没有时间段可言，跳过时间覆盖判定
        if expect_timestamps and span:
            time_covered = self._span_is_covered(span, extract_marker_seconds(text))
        return ChunkCoverage(
            span=span,
            term_coverage=ratio,
            missing_terms=missing,
            time_covered=time_covered,
        )

    def should_retry(self, coverage: ChunkCoverage) -> bool:
        if not self.enabled or self.max_retries <= 0:
            return False
        if coverage.time_covered is False:
            return True
        return coverage.term_coverage < self.retry_term_threshold

    def needs_annotation(self, coverage: ChunkCoverage) -> bool:
        if not self.enabled:
            return False
        if coverage.time_covered is False:
            return True
        return coverage.term_coverage < self.annotate_term_threshold

    def check_final(
        self,
        segments: Sequence,
        markdown: str,
        chunk_spans: Optional[Sequence[Tuple[float, float]]] = None,
        expect_timestamps: bool = False,
    ) -> FinalCoverage:
        ratio, missing = compute_term_coverage(_segment_text(segments), markdown, limit=self.max_terms)
        missing_spans: List[Tuple[float, float]] = []
        if expect_timestamps:
            markers = extract_marker_seconds(markdown)
            spans = [span for span in (chunk_spans or []) if span]
            if not spans:
                span = segment_span(segments)
                spans = [span] if span else []
            missing_spans = _merge_spans(
                [span for span in spans if not self._span_is_covered(span, markers)]
            )
        return FinalCoverage(
            term_coverage=ratio,
            missing_terms=missing,
            missing_spans=missing_spans,
        )

    @staticmethod
    def annotate(markdown: str, problems: Sequence[str]) -> str:
        """把缺口显式写进笔记末尾，替代静默丢弃。"""
        unique = [problem for problem in dict.fromkeys(problems or []) if problem]
        if not unique or not markdown:
            return markdown
        lines = "\n".join(f"> - {problem}" for problem in unique)
        return (
            markdown.rstrip()
            + "\n\n## 覆盖率提示\n\n"
            + "> 自动校验发现以下内容可能未覆盖或被截断，请结合原视频核对：\n>\n"
            + lines
            + "\n"
        )


def describe_span(span: Optional[Tuple[float, float]]) -> str:
    if not span:
        return "未知时间段"
    return f"{format_timestamp(span[0])}–{format_timestamp(span[1])}"


def summarize_missing_terms(terms: Sequence[str], limit: int = 8) -> str:
    shown = list(terms)[:limit]
    text = "、".join(shown)
    if len(terms) > limit:
        text += f" 等 {len(terms)} 个"
    return text
