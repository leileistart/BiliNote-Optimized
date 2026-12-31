"""FR-21：「自定义要求（extras）」红线检测器。

三层约束（见开发需求文档 §4.3）：
- A 硬禁（block）：试图改变输出形态 / 破坏可信 / 越出笔记范围 / 超限 → 拦截提交；
- B 冲突（conflict）：文字要求与输出项开关相反 → 放行但引导改开关，留痕 extras_conflicts；
- C 中性：放行。

关键取舍（为什么 A 档故意做窄）：
- 误伤代价 > 漏放代价。A 档只收最明确、最无歧义的短语，且限定「分句后整句匹配」；
  正则命中但所在句过长（> 40 字）或含让步词（如果/但/除了/不过）→ 降级 warn 不阻断；
- 漏放的部分由 L0「末尾不变式复述 + 开关注入」在运行时兜住，不会静默破坏结构。

规则源：extras_guard_rules.json（可扩展，不改代码加词）。
"""

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

MAX_EXTRAS_LEN = 500
_WARN_LEN_THRESHOLD = 480
# 整句匹配的上限长度与让步词（防误伤）
_MAX_SENTENCE_LEN = 40
_CONCESSION_WORDS = ("如果", "但", "除了", "不过", "除非", "要是", "假如")

@dataclass
class ExtrasCheckResult:
    level: str = "ok"  # ok | warn | block
    normalized: str = ""
    violations: List[dict] = field(default_factory=list)  # [{id, hint}]
    conflicts: List[dict] = field(default_factory=list)   # [{id, label, switch, current, expect}]
    warnings: List[dict] = field(default_factory=list)    # 降级后的提示（不阻断）


def _rules_path() -> Path:
    """规则文件路径：源码运行用模块同目录；PyInstaller 冻结环境显式回退 _MEIPASS
    （2026-12-31 installer-v2.0.0 冒烟发现：build.bat 未收数据文件时规则静默
    退化为空 → block 级红线全部失效，冒烟 extras 检查抓出）。"""
    p = Path(__file__).with_name("extras_guard_rules.json")
    if p.exists():
        return p
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", "")) / "app" / "gpt" / "extras_guard_rules.json"
    return p


def _load_rules() -> dict:
    try:
        return json.loads(_rules_path().read_text(encoding="utf-8"))
    except Exception as e:
        logger.error(f"加载 extras_guard_rules.json 失败，红线退化为仅长度校验：{e}")
        return {"block": [], "conflict": []}


_RULES = _load_rules()
_BLOCK_RULES = [(r["id"], re.compile(r["pattern"]), r.get("hint", "")) for r in _RULES.get("block", [])]
_CONFLICT_RULES = [
    (r["id"], re.compile(r["pattern"]), r.get("switch", ""), r.get("expect", True), r.get("label", r.get("switch", "")))
    for r in _RULES.get("conflict", [])
]

# 开关现状由调用方传 fmt（开启中的输出项集合）；__structure__ 永远视为已开
_STRUCTURE_SWITCHES = {"__structure__"}


def normalize_extras(text: Optional[str]) -> str:
    """清洗：控制字符剥离；换行压成单个空格；trim。"""
    if not text:
        return ""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(text))
    cleaned = re.sub(r"\s*\n\s*", " ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip()


def _split_sentences(text: str) -> List[str]:
    """按中文标点/分号分句，供「整句匹配」判断。"""
    parts = re.split(r"[。！？；;,.!?]+", text)
    return [p.strip() for p in parts if p.strip()]


def _is_directive_sentence(sentence: str) -> bool:
    """整句是否像一条指令（主谓祈使/否定指令），用于 block 降级判断。"""
    return len(sentence) <= _MAX_SENTENCE_LEN and not any(w in sentence for w in _CONCESSION_WORDS)


def check_extras(
    text: Optional[str],
    *,
    fmt: Optional[List[str]] = None,
    note_style_type: str = "general",
    note_depth: str = "standard",
) -> ExtrasCheckResult:
    """检测 extras 文本。fmt 为当前开启的输出项集合（如 ["toc","link"]）。"""
    normalized = normalize_extras(text)
    fmt_set = set(fmt or [])
    result = ExtrasCheckResult(normalized=normalized)

    if not normalized:
        return result

    # 长度校验
    if len(normalized) > MAX_EXTRAS_LEN:
        result.level = "block"
        result.violations.append({
            "id": "too_long",
            "hint": f"自定义要求最长 {MAX_EXTRAS_LEN} 字，当前 {len(normalized)} 字；请精简或拆成多条小要求",
        })
        return result
    if len(normalized) > _WARN_LEN_THRESHOLD:
        result.warnings.append({
            "id": "near_limit",
            "hint": f"已接近 {MAX_EXTRAS_LEN} 字上限（剩 {MAX_EXTRAS_LEN - len(normalized)} 字）",
        })

    sentences = _split_sentences(normalized)

    # B 档冲突：与开关现状相反 → 放行但提示（指路不吵架）
    for rule_id, pattern, switch, expect, label in _CONFLICT_RULES:
        if not pattern.search(normalized):
            continue
        if switch in _STRUCTURE_SWITCHES:
            current = True
        else:
            current = switch in fmt_set
        if current == expect:
            result.conflicts.append({
                "id": rule_id,
                "switch": switch,
                "label": label,
                "current": current,
                "expect": expect,
            })

    # A 档硬禁：仅「分句后整句匹配」时生效；长句/让步句降级为 warn
    for rule_id, pattern, hint in _BLOCK_RULES:
        for sentence in sentences:
            if pattern.search(sentence):
                if _is_directive_sentence(sentence):
                    result.violations.append({"id": rule_id, "hint": hint})
                else:
                    result.warnings.append({"id": rule_id, "hint": f"（未阻断，但可能被忽略）{hint}"})
                break

    if result.violations:
        result.level = "block"
    elif result.conflicts:
        result.level = "warn"
    return result
