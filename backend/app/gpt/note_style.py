"""笔记类型 / 深度 P0：枚举、默认值、旧 style 映射与解析。

设计目标：
- 新客户端只传 note_type + note_depth（7 种类型 × 3 档深度）。
- 旧客户端继续只传 style，这里统一映射到 (note_type, note_depth)。
- 未识别的旧 style 回退 general/standard 并记 warning，不打断生成；
  显式传入的未知 note_type / note_depth 由接口层转成 HTTP 400。
"""
import logging
import os
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

NOTE_TYPES: Tuple[str, ...] = (
    "general",   # 通用笔记（默认）
    "article",   # 干货文章
    "decision",  # 决策简报
    "tutorial",  # 教程指南
    "academic",  # 学术笔记
    "minutes",   # 会议纪要
    "journal",   # 生活记录
)

NOTE_DEPTHS: Tuple[str, ...] = (
    "brief",     # 精简 300~600 字
    "standard",  # 标准 800~1800 字
    "deep",      # 详细 2000~4000 字
)

DEFAULT_NOTE_TYPE = "general"
DEFAULT_NOTE_DEPTH = "standard"

# 只有教程默认深挖，其余类型默认标准深度
DEFAULT_DEPTH_BY_TYPE = {
    "tutorial": "deep",
}

# 旧 9 个 style → (note_type, note_depth)
LEGACY_STYLE_MAP = {
    "minimal": ("general", "brief"),
    "detailed": ("general", "deep"),
    "tutorial": ("tutorial", "deep"),
    "academic": ("academic", "standard"),
    "xiaohongshu": ("article", "brief"),
    "life_journal": ("journal", "standard"),
    "task_oriented": ("decision", "brief"),
    "business": ("decision", "standard"),
    "meeting_minutes": ("minutes", "standard"),
}


def note_style_v2_enabled() -> bool:
    """是否启用类型 / 深度 V2 拼装，默认开启；关闭后走旧 style 路径。"""
    raw = os.getenv("NOTE_STYLE_V2_ENABLED", "true")
    return str(raw).strip().lower() not in ("0", "false", "no", "off")


def default_depth_for(note_type: str) -> str:
    """返回某类型的默认深度：tutorial=deep，其余=standard。"""
    return DEFAULT_DEPTH_BY_TYPE.get(note_type, DEFAULT_NOTE_DEPTH)


def _normalize(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip().lower()
    return text or None


def _unknown_type_message(value: str) -> str:
    return f"不支持的笔记类型：{value}，可选值：{'、'.join(NOTE_TYPES)}"


def _unknown_depth_message(value: str) -> str:
    return f"不支持的笔记深度：{value}，可选值：{'、'.join(NOTE_DEPTHS)}"


def validate_note_type(note_type: Optional[str]) -> Optional[str]:
    """校验显式传入的类型；未知值抛 ValueError（由接口层转 400）。"""
    value = _normalize(note_type)
    if value is not None and value not in NOTE_TYPES:
        raise ValueError(_unknown_type_message(value))
    return value


def validate_note_depth(note_depth: Optional[str]) -> Optional[str]:
    """校验显式传入的深度；未知值抛 ValueError（由接口层转 400）。"""
    value = _normalize(note_depth)
    if value is not None and value not in NOTE_DEPTHS:
        raise ValueError(_unknown_depth_message(value))
    return value


def resolve_note_style(
    note_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    style: Optional[str] = None,
) -> Tuple[str, str]:
    """把新参数与旧 style 统一解析为 (note_type, note_depth)。

    规则：
    - 显式 note_type / note_depth 优先；
    - 都未传时按旧 style 映射；
    - style 也未传 / 未识别时回退 general/standard（未识别记 warning）；
    - 只传 note_type 时，深度取该类型默认值（tutorial=deep，其余=standard）。
    """
    explicit_type = validate_note_type(note_type)
    explicit_depth = validate_note_depth(note_depth)

    raw_style = _normalize(style)
    mapped = None
    if raw_style is not None:
        mapped = LEGACY_STYLE_MAP.get(raw_style)
        if mapped is None:
            logger.warning(
                "未识别的旧笔记风格 style=%r，已回退 general/standard", style
            )

    resolved_type = explicit_type or (mapped[0] if mapped else DEFAULT_NOTE_TYPE)
    if explicit_depth is not None:
        resolved_depth = explicit_depth
    elif explicit_type is not None:
        resolved_depth = default_depth_for(resolved_type)
    elif mapped is not None:
        resolved_depth = mapped[1]
    else:
        resolved_depth = default_depth_for(resolved_type)

    return resolved_type, resolved_depth
