"""书面原文的质量校验。

核心硬指标（用户拍板，默认值可通过环境变量微调）：
- 保留率 >= 78%（输出实义字符 / 原文实义字符）
- 与转写的 8-gram 重合度 >= 0.70（输出 8-gram 中能在原文找到的比例）
- 禁止第三人称改写
- 禁止删除整段（每个有实义内容的原始分段都要在输出中留下痕迹）
"""

from __future__ import annotations

import os
import re
from typing import Iterable, Sequence

from app.models.transcriber_model import TranscriptSegment
from app.services.long_video.text_utils import match_norm, sanitize_model_timestamps

_FILLER_RE = re.compile(
    r"(?:嗯+|啊+|呃+|额+|哦+|唉+|诶+|呀+|吧|呢|嘛|哈+|嘿+|那个|这个|就是说|然后呢|"
    r"怎么说呢|你知道吗|对吧|对不对|兄弟们|家人们)"
)
_PUNCT_RE = re.compile(
    r"[\s\u3000,，.。!！?？;；:：、…·\-—_~～\"'“”‘’（）()\[\]【】《》<>/\\|*#`]+"
)
_THIRD_PERSON_RE = re.compile(
    r"(?:讲者|作者|视频作者|博主|up\s*主|UP\s*主|该视频|本期视频|视频中)"
    r"(?:表示|认为|提到|指出|介绍|说|强调|分享|建议|觉得|解释)"
    r"|(?:他|她)(?:表示|认为|提到|指出|强调|解释|建议)"
)
# 行首话轮标签：[主持人] / 【嘉宾】 / [说话人1]；时间码与 Content 标记不算标签
_SPEAKER_LABEL_RE = re.compile(
    r"^[ \t]*(?:\[(?!(?:\d{1,3}:\d{2})|Content-)[^\]\n]{1,24}\]"
    r"|【(?!(?:\d{1,3}:\d{2})|Content-)[^】\n]{1,24}】)[ \t]*",
    re.MULTILINE,
)


def analyze_speaker_labels(text: str) -> tuple[str, int, float]:
    """剥离行首话轮标签，返回 (无标签文本, 标签数, 覆盖话轮比例)。"""
    value = str(text or "")
    label_count = len(_SPEAKER_LABEL_RE.findall(value))
    clean = _SPEAKER_LABEL_RE.sub("", value)
    turns = [
        line
        for line in clean.splitlines()
        if line.strip()
        and not line.lstrip().startswith("#")
        and not line.lstrip().startswith("*Content-")
    ]
    coverage = round(label_count / len(turns), 4) if turns else 0.0
    return clean, label_count, min(coverage, 1.0)


def strip_speaker_labels(text: str) -> str:
    """质量比对前去掉行首话轮标签，避免标签本身拉低保留率与 8-gram。"""
    return analyze_speaker_labels(text)[0]


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def min_retention() -> float:
    return _env_float("VERBATIM_MIN_RATIO", 0.78)


def min_eight_gram() -> float:
    return _env_float("VERBATIM_MIN_EIGHT_GRAM", 0.70)


def normalize_text(text: str) -> str:
    """逐字比对归一化：去时间戳 / 标记 / 标点 / 空白，保留中英文与数字。"""
    value = sanitize_model_timestamps(str(text or ""))
    return _PUNCT_RE.sub("", value).casefold()


def substantive_text(text: str) -> str:
    """去掉行首话轮标签与语气词后的实义文本，用于保留率分母。"""
    value = normalize_text(strip_speaker_labels(text))
    return _FILLER_RE.sub("", value)


def substantive_chars(text: str) -> int:
    return len(substantive_text(text))


def retention_ratio(source: str, output: str) -> float:
    base = substantive_chars(source)
    if base <= 0:
        return 1.0
    return round(substantive_chars(output) / base, 4)


def _ngrams(text: str, size: int) -> list[str]:
    if len(text) < size:
        return [text] if text else []
    return [text[i : i + size] for i in range(0, len(text) - size + 1)]


def eight_gram_overlap(source: str, output: str, size: int = 8) -> float:
    """输出中能被原文覆盖的 8-gram 占比（查准率）。"""
    source_norm = normalize_text(strip_speaker_labels(source))
    output_norm = normalize_text(strip_speaker_labels(output))
    grams = _ngrams(output_norm, size)
    if not grams:
        return 1.0
    source_grams = set(_ngrams(source_norm, size))
    hit = sum(1 for gram in grams if gram in source_grams)
    return round(hit / len(grams), 4)


def segment_coverage(
    segments: Sequence[TranscriptSegment],
    output: str,
    *,
    min_segment_chars: int = 20,
    min_hit_ratio: float = 0.15,
    gram: int = 4,
) -> list[str]:
    """返回被整段删除的原始分段文本（空列表代表没有整段缺失）。

    判据：对每个实义字符 >= min_segment_chars 的分段，取 4-gram，若输出里一个都没有
    命中（命中率 < min_hit_ratio），视为整段被删。
    """
    output_norm = normalize_text(strip_speaker_labels(output))
    output_grams = set(_ngrams(output_norm, gram))
    missing: list[str] = []
    for seg in segments or []:
        raw = str(getattr(seg, "text", "") or "").strip()
        norm = substantive_text(raw)
        if len(norm) < min_segment_chars:
            continue
        grams = _ngrams(norm, gram)
        if not grams:
            continue
        hit = sum(1 for item in grams if item in output_grams) / len(grams)
        if hit < min_hit_ratio:
            missing.append(raw)
    return missing


def detect_third_person(source: str, output: str) -> list[str]:
    """检测原文没有、却被改写成第三人称叙述的片段。"""
    source_norm = normalize_text(source)
    hits: list[str] = []
    for match in _THIRD_PERSON_RE.finditer(strip_speaker_labels(output)):
        fragment = match.group(0)
        if normalize_text(fragment) in source_norm:
            continue
        hits.append(fragment)
    return list(dict.fromkeys(hits))


def filler_rate(text: str) -> float:
    """每 1000 字中的填充词数量（话轮标签不计入）。"""
    norm = normalize_text(strip_speaker_labels(text))
    if not norm:
        return 0.0
    return round(len(_FILLER_RE.findall(norm)) * 1000 / len(norm), 2)


def evaluate_paragraphs(
    *,
    source_text: str,
    paragraphs: Iterable[str],
    segments: Sequence[TranscriptSegment],
) -> dict:
    """对单个块的输出做硬指标校验，返回 {passed, warnings, metrics}。"""
    joined = "\n".join(str(p or "").strip() for p in paragraphs if str(p or "").strip())
    _, label_count, label_ratio = analyze_speaker_labels(joined)
    ratio = retention_ratio(source_text, joined)
    overlap = eight_gram_overlap(source_text, joined)
    warnings: list[str] = []

    if ratio < min_retention():
        warnings.append(
            f"保留率 {ratio:.2f} 低于下限 {min_retention():.2f}（疑似写成总结或删了内容）"
        )
    if overlap < min_eight_gram():
        warnings.append(
            f"8-gram 重合度 {overlap:.2f} 低于下限 {min_eight_gram():.2f}（疑似改写过度）"
        )
    third_person = detect_third_person(source_text, joined)
    if third_person:
        sample = "、".join(third_person[:3])
        warnings.append(f"出现第三人称改写：{sample}")
    dropped_segments = segment_coverage(segments, joined)
    if dropped_segments:
        sample = " / ".join(text[:24] for text in dropped_segments[:2])
        warnings.append(f"有 {len(dropped_segments)} 段被整段删除：{sample}")

    return {
        "passed": not warnings,
        "warnings": warnings,
        "metrics": {
            "source_chars": substantive_chars(source_text),
            "output_chars": substantive_chars(joined),
            "ratio": ratio,
            "eight_gram": overlap,
            "filler_rate": filler_rate(joined),
            "third_person": third_person,
            "dropped_segments": dropped_segments,
            "speaker_labels": label_count,
            "speaker_label_ratio": label_ratio,
        },
    }
