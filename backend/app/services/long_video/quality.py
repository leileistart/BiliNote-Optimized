"""质量档位配置。

三档的差异体现在「章节数量、卡片密度、是否额外调用模型、正文生成方式」，
从而在成本与可读性之间做取舍。模型可用环境变量单独覆盖，例如：

    LONG_VIDEO_ECONOMY_MODEL=deepseek-chat
    LONG_VIDEO_STANDARD_MODEL=qwen-plus
    LONG_VIDEO_FINE_MODEL=gpt-4o

未配置时沿用用户当前选择的模型。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from app.services.long_video.types import QualityTier


@dataclass(frozen=True)
class QualityProfile:
    tier: QualityTier
    label: str  # 中文展示名
    min_chapters: int
    max_chapters: int
    card_detail: str  # compact / standard / rich，控制提示词要求
    compose_mode: str  # none / llm
    body_mode: str  # card / llm
    model_env: str

    def resolve_model(self, default_model: Optional[str]) -> Optional[str]:
        """档位专属模型优先，否则回落到用户选择的模型。"""
        override = os.getenv(self.model_env, "").strip()
        return override or default_model

    def chapter_bounds(self, available_segments: int) -> tuple[int, int]:
        """按可用 segment 数量收敛上下界，避免章节数超过可切分单元。"""
        if available_segments <= 0:
            return 1, 1
        low = min(self.min_chapters, available_segments)
        high = min(self.max_chapters, available_segments)
        if high < low:
            high = low
        return max(1, low), max(1, high)


_PROFILES: dict[QualityTier, QualityProfile] = {
    QualityTier.ECONOMY: QualityProfile(
        tier=QualityTier.ECONOMY,
        label="省钱",
        min_chapters=5,
        max_chapters=7,
        card_detail="compact",
        compose_mode="none",
        body_mode="card",
        model_env="LONG_VIDEO_ECONOMY_MODEL",
    ),
    QualityTier.STANDARD: QualityProfile(
        tier=QualityTier.STANDARD,
        label="标准",
        min_chapters=6,
        max_chapters=10,
        card_detail="standard",
        compose_mode="llm",
        body_mode="card",
        model_env="LONG_VIDEO_STANDARD_MODEL",
    ),
    QualityTier.FINE: QualityProfile(
        tier=QualityTier.FINE,
        label="精细",
        min_chapters=8,
        max_chapters=15,
        card_detail="rich",
        compose_mode="llm",
        body_mode="llm",
        model_env="LONG_VIDEO_FINE_MODEL",
    ),
}

_TIER_ALIASES = {
    "economy": QualityTier.ECONOMY,
    "cheap": QualityTier.ECONOMY,
    "省钱": QualityTier.ECONOMY,
    "省錢": QualityTier.ECONOMY,
    "standard": QualityTier.STANDARD,
    "normal": QualityTier.STANDARD,
    "标准": QualityTier.STANDARD,
    "標準": QualityTier.STANDARD,
    "fine": QualityTier.FINE,
    "detailed": QualityTier.FINE,
    "精细": QualityTier.FINE,
    "精細": QualityTier.FINE,
}


def normalize_quality_tier(value: object | None) -> QualityTier:
    """把字符串 / 枚举 / 中文别名统一成 QualityTier，非法值回落到标准。"""
    if isinstance(value, QualityTier):
        return value
    if value is None:
        return QualityTier.STANDARD
    key = str(value).strip().lower()
    if not key:
        return QualityTier.STANDARD
    return _TIER_ALIASES.get(key, QualityTier.STANDARD)


def get_quality_profile(value: object | None = None) -> QualityProfile:
    return _PROFILES[normalize_quality_tier(value)]
