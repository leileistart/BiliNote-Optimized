"""原片截图配额：按笔记类型与深度决定每章 / 整篇最多几张。

提示词与产物后处理共用这一份矩阵，保证「提示词里写的张数」等于
「程序实际保留的张数」，避免再次出现提示词写 0 张、界面却允许勾选的假开关。

口径：
- 精简档（brief）一律 0 张；
- 教程类（tutorial）默认带图，深度越高每章张数越多；
- 通用 / 干货 / 决策类按深度给 0~少量；
- 整篇再设总上限，长视频章节多时不会截图泛滥。
"""

from __future__ import annotations

import re
from typing import Optional

DEFAULT_NOTE_TYPE = "general"
DEFAULT_NOTE_DEPTH = "standard"

# 每章最多截图张数。brief 全为 0，符合「精简档保持 0 张」。
SCREENSHOT_PER_CHAPTER: dict[str, dict[str, int]] = {
    "tutorial": {"brief": 0, "standard": 2, "deep": 3},
    "article": {"brief": 0, "standard": 1, "deep": 2},
    "general": {"brief": 0, "standard": 1, "deep": 2},
    "decision": {"brief": 0, "standard": 1, "deep": 1},
    "academic": {"brief": 0, "standard": 0, "deep": 1},
    "minutes": {"brief": 0, "standard": 0, "deep": 0},
    "journal": {"brief": 0, "standard": 0, "deep": 1},
}

# 整篇上限：深度越高越多，但有硬上限
SCREENSHOT_TOTAL_LIMIT: dict[str, int] = {
    "brief": 0,
    "standard": 6,
    "deep": 12,
}

_SCREENSHOT_MARKER_RE = re.compile(
    r"\*?Screenshot-(?:\[(?:\d{1,2}:)?\d{2}:\d{2}\]|(?:\d{1,2}:)?\d{2}:\d{2})\*?"
)


def _normalize(value: Optional[str], default: str) -> str:
    text = str(value or "").strip().lower()
    return text or default


def screenshot_quota_per_chapter(
    note_type: Optional[str], note_depth: Optional[str]
) -> int:
    """单章截图上限；未知类型 / 深度按通用 + 标准档兜底。"""
    resolved_type = _normalize(note_type, DEFAULT_NOTE_TYPE)
    resolved_depth = _normalize(note_depth, DEFAULT_NOTE_DEPTH)
    by_depth = SCREENSHOT_PER_CHAPTER.get(resolved_type)
    if by_depth is None:
        by_depth = SCREENSHOT_PER_CHAPTER[DEFAULT_NOTE_TYPE]
    return max(0, int(by_depth.get(resolved_depth, by_depth.get(DEFAULT_NOTE_DEPTH, 0))))


def screenshot_total_limit(
    note_type: Optional[str],
    note_depth: Optional[str],
    chapter_count: int = 1,
) -> int:
    """整篇截图上限 = min(每章上限 × 章节数, 深度总上限)。"""
    per_chapter = screenshot_quota_per_chapter(note_type, note_depth)
    if per_chapter <= 0:
        return 0
    resolved_depth = _normalize(note_depth, DEFAULT_NOTE_DEPTH)
    cap = int(SCREENSHOT_TOTAL_LIMIT.get(resolved_depth, 0))
    return max(0, min(per_chapter * max(1, int(chapter_count)), cap))


def enforce_screenshot_limit(markdown: str, limit: int) -> str:
    """只保留前 ``limit`` 个截图标记，其余标记直接移除。

    与提示词共用同一个配额，模型多写也不会突破上限；``limit <= 0`` 时
    清掉全部截图标记，避免精简档或降级场景留下无法兑现的标记。
    """
    allowed = max(0, int(limit or 0))
    if allowed <= 0:
        return _SCREENSHOT_MARKER_RE.sub("", markdown or "")

    count = 0

    def _replace(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return match.group(0) if count <= allowed else ""

    return _SCREENSHOT_MARKER_RE.sub(_replace, markdown or "")


def screenshot_skip_note(model_name: str) -> str:
    """模型不支持图片时的可读标注，写进产物，任务本身继续完成。"""
    model_label = str(model_name or "").strip() or "当前模型"
    return (
        f"> **截图已跳过**：当前模型 {model_label} 不支持图片输入，"
        "本次未生成原片截图。需要正文截图请改用 Gemini、GPT-4o 等支持图片的模型。"
    )
