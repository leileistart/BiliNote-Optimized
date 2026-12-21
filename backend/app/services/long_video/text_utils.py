"""长视频流水线使用的纯文本工具。"""

from __future__ import annotations

import re
from typing import Callable, Iterable, Optional


def format_timestamp(seconds: float) -> str:
    """秒 -> mm:ss；超过 1 小时用 h:mm:ss。"""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, sec = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes:02d}:{sec:02d}"


def format_range(start: float, end: float) -> str:
    """章节时间区间，统一用 en dash，便于程序校验与前端展示。"""
    return f"{format_timestamp(start)}–{format_timestamp(end)}"


def format_duration(seconds: float) -> str:
    """秒 -> 「1小时02分」/「12分30秒」中文时长，用于笔记头部。"""
    try:
        total = max(0, int(round(float(seconds))))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, sec = divmod(remainder, 60)
    if hours:
        return f"{hours}小时{minutes:02d}分"
    if minutes:
        return f"{minutes}分{sec:02d}秒"
    return f"{sec}秒"


def clean_inline(text: Optional[str]) -> str:
    """压缩空白并去掉首尾标点空白，用于标题 / 单行文本。"""
    if not text:
        return ""
    value = re.sub(r"\s+", " ", str(text)).strip()
    value = value.strip(" \t\r\n-—–·,，;；:：")
    return value


def truncate(text: Optional[str], limit: int, suffix: str = "…") -> str:
    """按字符截断，避免把中文词语从中间切得太难看（尽力而为）。"""
    value = clean_inline(text)
    if limit <= 0 or len(value) <= limit:
        return value
    return value[: max(1, limit - len(suffix))].rstrip() + suffix


# 模型输出中可能出现的各类时间戳 / 截图标记，全部清除后由程序回填。
_TIMESTAMP_RANGE_RE = re.compile(
    r"[\[\(（【]?\s*\d{1,2}:\d{2}(?::\d{2})?\s*(?:-|–|—|~|～|至|到)\s*"
    r"\d{1,2}:\d{2}(?::\d{2})?\s*[\]\)）】]?"
)
_TIMESTAMP_SINGLE_RE = re.compile(r"(?<![\d.])\d{1,2}:\d{2}(?::\d{2})?(?![\d])")
_MARKER_RE = re.compile(r"(?:\*?)(?:Content|Screenshot)\s*-\s*\[?\d{1,2}:\d{2}\]?")
_EMPTY_BRACKET_RE = re.compile(r"[\[\(（【]\s*[\]\)）】]")


def sanitize_model_timestamps(text: Optional[str]) -> str:
    """删除模型自带的 mm:ss 时间戳与截图/跳转标记。

    流水线要求所有时间戳都来自章节提纲，模型只负责内容。这里统一清洗，
    防止模型编造的时间与真实章节区间冲突。
    """
    if not text:
        return ""
    value = str(text)
    value = _MARKER_RE.sub(" ", value)
    value = _TIMESTAMP_RANGE_RE.sub(" ", value)
    value = _TIMESTAMP_SINGLE_RE.sub(" ", value)
    value = _EMPTY_BRACKET_RE.sub(" ", value)
    value = re.sub(r"\s{2,}", " ", value)
    value = re.sub(r"([，,、；;])\s*([，,、；;])", r"\1", value)
    value = value.strip(" \t\r\n，,、；;：:")
    return value


def split_sentences(text: Optional[str]) -> list[str]:
    """按中英文句末/分句符切分，保留可读的句子单元。"""
    if not text:
        return []
    normalized = re.sub(r"[ \t]+", " ", str(text))
    parts = re.split(r"(?<=[。！？!?；;，,\n])", normalized)
    result: list[str] = []
    for part in parts:
        value = part.strip()
        if value:
            result.append(value)
    return result


def dedupe_preserve(items: Iterable[str], key: Optional[Callable[[str], str]] = None) -> list[str]:
    """按原顺序去重（默认忽略大小写与首尾空白）。"""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if not text:
            continue
        marker = key(text) if key else text.casefold()
        if marker in seen:
            continue
        seen.add(marker)
        result.append(text)
    return result


def match_norm(text: Optional[str]) -> str:
    """逐字比对用的归一化：去掉全部空白并统一大小写，保留标点。"""
    return re.sub(r"\s+", "", str(text or "")).casefold()


def repeated_span(text: Optional[str], existing: Iterable[str], window: int = 20) -> str:
    """返回 text 与既有文本重复的第一处连续片段（≥window 字）；没有返回空串。

    prompt-v3 的去重判据：任意两段连续 20 个字相同即视为重复，必须重写。
    """
    candidate = match_norm(text)
    if len(candidate) < window:
        return ""
    others = [match_norm(item) for item in existing if str(item or "").strip()]
    for start in range(0, len(candidate) - window + 1):
        chunk = candidate[start : start + window]
        if any(chunk in other for other in others):
            return chunk
    return ""


_EN_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "these", "those", "from", "into",
    "you", "your", "are", "was", "were", "will", "would", "can", "could", "should",
    "have", "has", "had", "but", "not", "all", "any", "our", "their", "they", "them",
    "what", "when", "where", "which", "who", "how", "why", "about", "there", "here",
}

_QUOTED_TERM_RE = re.compile(r"[「“《]([^」”》]{2,24})[」”》]")
_EN_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.+#\-]{1,}")


def extract_terms(text: Optional[str], limit: int = 8) -> list[str]:
    """轻量专有名词抽取：英文术语 / 缩写 + 中文引号书名号内的词。

    这不是 NLP，只用于提纲的 terms 提示；真正的术语表由章节要点卡提供。
    """
    if not text:
        return []
    terms: list[str] = []
    for match in _EN_TERM_RE.finditer(str(text)):
        word = match.group(0)
        lowered = word.lower()
        if lowered in _EN_STOPWORDS:
            continue
        if len(word) < 2:
            continue
        if not (word[0].isupper() or word.isupper() or len(word) >= 4):
            continue
        terms.append(word)
    for match in _QUOTED_TERM_RE.finditer(str(text)):
        terms.append(match.group(1).strip())
    return dedupe_preserve(terms, key=lambda item: item.casefold())[:limit]


_NUMBER_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|千|百|小时|分钟|秒钟|秒|天|年|个月|"
    r"GB|MB|TB|KB|ms|元|美元|人|次|条|页|集|个)"
)


def extract_number_facts(text: Optional[str], limit: int = 6) -> list[dict[str, str]]:
    """从原文抽取带单位的数据，作为要点卡失败时的兜底。"""
    if not text:
        return []
    facts: list[dict[str, str]] = []
    seen: set[str] = set()
    for sentence in split_sentences(text):
        for match in _NUMBER_RE.finditer(sentence):
            value = re.sub(r"\s+", "", match.group(0))
            if value in seen:
                continue
            seen.add(value)
            facts.append({"value": value, "context": truncate(sentence, 80)})
            if len(facts) >= limit:
                return facts
    return facts
