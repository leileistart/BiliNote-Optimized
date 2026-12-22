"""模型图片输入能力的前置判断。

项目里的模型来自「模型供应商」页自由填写，数据库没有 modality 字段，
因此用「已知非视觉模型 + 已知视觉模型关键字」做保守判断：

- 先认已知视觉模型（gpt-4o / gemini / *-vl / vision 等）；
- 再认已知纯文本模型（deepseek-chat / qwen-turbo / moonshot-v1 等）；
- 都不命中时按「支持图片」处理，避免误伤自建的多模态模型。

判断结果只用于「截图选项降级提示」，不用于拦截任务：不支持图片时
跳过截图并把原因写进产物，任务继续完成。
"""

from __future__ import annotations

import os
from typing import Optional

# 命中这些关键字的模型按「支持图片」处理（先于非视觉列表判断）
_VISION_MARKERS = (
    "gpt-4o",
    "gpt-4.1",
    "gpt-4-turbo",
    "gpt-4-vision",
    "gpt-5",
    "o1",
    "o3",
    "o4",
    "claude",
    "gemini",
    "vision",
    "-vl",
    "qwen-vl",
    "qwen2-vl",
    "qwen2.5-vl",
    "qwen-omni",
    "glm-4v",
    "glm-4.5v",
    "llava",
    "internvl",
    "minicpm-v",
    "pixtral",
    "molmo",
    "omni",
    "doubao-vision",
)

# 已知只接受文本输入的模型（按前缀匹配）
_NON_VISION_PREFIXES = (
    "deepseek-chat",
    "deepseek-reasoner",
    "deepseek-coder",
    "gpt-3.5",
    "gpt-4-0613",
    "gpt-4-32k",
    "qwen-turbo",
    "qwen-plus",
    "qwen-max",
    "qwen-long",
    "qwen2.5-",
    "qwen2-",
    "moonshot-v1-",
    "glm-4-flash",
    "glm-4-plus",
    "glm-4-air",
    "glm-4-long",
    "llama-3.1",
    "llama-3.3",
    "mixtral",
    "mistral-7b",
    "baichuan",
    "internlm",
)


def _env_overrides() -> tuple[set[str], set[str]]:
    vision = {
        item.strip().lower()
        for item in os.getenv("LLM_VISION_MODELS", "").split(",")
        if item.strip()
    }
    non_vision = {
        item.strip().lower()
        for item in os.getenv("LLM_NON_VISION_MODELS", "").split(",")
        if item.strip()
    }
    return vision, non_vision


def supports_image_input(model_name: Optional[str]) -> bool:
    """当前模型是否支持图片输入。空模型名按不支持处理（无法确认能力）。"""
    name = str(model_name or "").strip().lower()
    if not name:
        return False

    env_vision, env_non_vision = _env_overrides()
    if name in env_vision:
        return True
    if name in env_non_vision:
        return False

    if any(marker in name for marker in _VISION_MARKERS):
        return True
    if any(name.startswith(prefix) for prefix in _NON_VISION_PREFIXES):
        return False
    return True
