"""按模型上下文窗口计算 token 预算。

历史实现按「请求字节数」（OPENAI_MAX_REQUEST_BYTES，默认 45MB）切分转写文本。
长视频转写通常远小于 45MB，于是一整段塞给模型、超出上下文后被静默截断。
这里改成：先确定模型的上下文窗口，再按比例分配给「输入 / 输出 / 余量」，
切块与 max_tokens 都基于 token 数。

可通过环境变量覆盖（按优先级从高到低）：

- ``LLM_MODEL_CONTEXT_WINDOWS``：JSON，键支持 ``provider:model``、``model``、
  ``provider:*``、``*``，值为上下文窗口 token 数；
- ``LLM_CONTEXT_WINDOW``：全局上下文窗口；
- 内置模型上下文表 ``MODEL_CONTEXT_WINDOWS``（按前缀匹配）；
- ``DEFAULT_CONTEXT_WINDOW``：兜底（保守值）。

- ``LLM_INPUT_RATIO`` / ``LLM_OUTPUT_RATIO`` / ``LLM_RESERVE_RATIO``：预算比例；
- ``LLM_MAX_OUTPUT_TOKENS``：显式覆盖输出上限（不设则由输出比例算出）。
"""

import json
import os
import re
from dataclasses import dataclass
from typing import Mapping, Optional

# 未登记的模型按保守值处理：宁可多切几块，也不要超出上下文被截断
DEFAULT_CONTEXT_WINDOW = 32768
DEFAULT_INPUT_RATIO = 0.72
DEFAULT_OUTPUT_RATIO = 0.20
DEFAULT_RESERVE_RATIO = 0.08
MIN_INPUT_TOKENS = 1024
MIN_OUTPUT_TOKENS = 256
DEFAULT_IMAGE_TOKENS = 1024
MESSAGE_OVERHEAD_TOKENS = 8

# 常见模型的上下文窗口（token）。键按前缀匹配，例如 gpt-4o-mini-2024-07-18 命中 gpt-4o-mini。
MODEL_CONTEXT_WINDOWS = {
    # OpenAI
    "gpt-4.1": 1_047_576,
    "gpt-4.1-mini": 1_047_576,
    "gpt-4.1-nano": 1_047_576,
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
    "o1": 200_000,
    "o1-mini": 128_000,
    "o3": 200_000,
    "o3-mini": 200_000,
    "o4-mini": 200_000,
    # DeepSeek
    "deepseek-chat": 65_536,
    "deepseek-reasoner": 65_536,
    "deepseek-flash": 65_536,
    # 通义千问
    "qwen-long": 1_000_000,
    "qwen-plus": 131_072,
    "qwen-turbo": 131_072,
    "qwen-max": 32_768,
    # Moonshot / 智谱
    "moonshot-v1-8k": 8_192,
    "moonshot-v1-32k": 32_768,
    "moonshot-v1-128k": 131_072,
    "glm-4-plus": 128_000,
    "glm-4-flash": 128_000,
    "glm-4": 128_000,
    # Anthropic / Gemini（经 OpenAI 兼容网关）
    "claude-3-5-sonnet": 200_000,
    "claude-3-7-sonnet": 200_000,
    "claude-sonnet-4": 200_000,
    "gemini-1.5-pro": 2_000_000,
    "gemini-1.5-flash": 1_000_000,
    "gemini-2.0-flash": 1_000_000,
    "gemini-2.5-pro": 1_000_000,
}

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

# 按长度倒序，保证 gpt-4o-mini 先于 gpt-4o 命中
_SORTED_MODEL_KEYS = sorted(MODEL_CONTEXT_WINDOWS, key=len, reverse=True)


def estimate_tokens(text: str) -> int:
    """轻量 token 估算（不引入 tokenizer 依赖）。

    中日韩字符按 4/3 token/字（BPE 对中文常见 1~1.5 token/字，取上限偏保守）；
    其余字符（英文、标点、空白）按 3 字符/token，比常见的 4 字符/token 更保守。
    估算偏大只会让切块更碎，估算偏小则会直接撑爆上下文。
    """
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    latin = len(text) - cjk
    return (cjk * 4 + 2) // 3 + (latin + 2) // 3


def _estimate_content_tokens(content, image_tokens: int) -> int:
    if isinstance(content, str):
        return estimate_tokens(content)
    if isinstance(content, list):
        total = 0
        for part in content:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "text":
                total += estimate_tokens(part.get("text") or "")
            elif part.get("type") == "image_url":
                total += image_tokens
        return total
    return 0


def estimate_messages_tokens(messages, image_tokens: int = DEFAULT_IMAGE_TOKENS) -> int:
    """估算一组 chat messages 的输入 token 数（含每条消息的固定开销）。"""
    total = 0
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        total += MESSAGE_OVERHEAD_TOKENS
        total += _estimate_content_tokens(message.get("content"), image_tokens)
    return total


def _load_overrides(environ: Mapping[str, str]) -> dict:
    raw = environ.get("LLM_MODEL_CONTEXT_WINDOWS")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    overrides = {}
    for key, value in data.items():
        try:
            overrides[str(key).strip().lower()] = int(value)
        except (TypeError, ValueError):
            continue
    return overrides


def _override_context(overrides: dict, model: str, provider: Optional[str]) -> Optional[int]:
    providers = []
    if provider:
        providers.append(str(provider).strip().lower())
    model_key = (model or "").strip().lower()
    candidates = []
    for prov in providers:
        if model_key:
            candidates.append(f"{prov}:{model_key}")
        candidates.append(f"{prov}:*")
    if model_key:
        candidates.append(model_key)
    candidates.append("*")
    for key in candidates:
        if key in overrides and overrides[key] > 0:
            return overrides[key]
    return None


def _registry_context(model: str) -> Optional[int]:
    model_key = (model or "").strip().lower()
    if not model_key:
        return None
    for key in _SORTED_MODEL_KEYS:
        if model_key == key or model_key.startswith(key + "-") or model_key.startswith(key + ":"):
            return MODEL_CONTEXT_WINDOWS[key]
    return None


def resolve_context_window(
    model: str,
    provider: Optional[str] = None,
    environ: Optional[Mapping[str, str]] = None,
) -> int:
    env = os.environ if environ is None else environ
    override = _override_context(_load_overrides(env), model, provider)
    if override:
        return override
    global_window = env.get("LLM_CONTEXT_WINDOW")
    if global_window:
        try:
            value = int(global_window)
            if value > 0:
                return value
        except (TypeError, ValueError):
            pass
    registry = _registry_context(model)
    if registry:
        return registry
    return DEFAULT_CONTEXT_WINDOW


def _read_ratio(env: Mapping[str, str], name: str, default: float, low: float, high: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value <= 0 or value > 1:
        return default
    return min(max(value, low), high)


@dataclass(frozen=True)
class TokenBudget:
    """一次生成可用的 token 预算拆分。"""

    model: str
    provider: Optional[str]
    context_window: int
    input_tokens: int
    max_output_tokens: int
    reserve_tokens: int
    input_ratio: float
    output_ratio: float
    reserve_ratio: float

    @classmethod
    def resolve(
        cls,
        model: str,
        provider: Optional[str] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> "TokenBudget":
        env = os.environ if environ is None else environ
        context_window = resolve_context_window(model, provider, env)

        output_ratio = _read_ratio(env, "LLM_OUTPUT_RATIO", DEFAULT_OUTPUT_RATIO, 0.02, 0.6)
        reserve_ratio = _read_ratio(env, "LLM_RESERVE_RATIO", DEFAULT_RESERVE_RATIO, 0.0, 0.4)
        max_input_ratio = max(0.05, 1.0 - output_ratio - reserve_ratio)
        input_ratio = _read_ratio(env, "LLM_INPUT_RATIO", DEFAULT_INPUT_RATIO, 0.05, 1.0)
        # 输入不能挤占输出与余量
        input_ratio = min(input_ratio, max_input_ratio)

        input_tokens = max(MIN_INPUT_TOKENS, int(context_window * input_ratio))
        max_output_tokens = max(MIN_OUTPUT_TOKENS, int(context_window * output_ratio))
        override_output = env.get("LLM_MAX_OUTPUT_TOKENS")
        if override_output:
            try:
                value = int(override_output)
                if value > 0:
                    max_output_tokens = value
            except (TypeError, ValueError):
                pass
        reserve_tokens = int(context_window * reserve_ratio)

        return cls(
            model=model or "",
            provider=provider,
            context_window=context_window,
            input_tokens=input_tokens,
            max_output_tokens=max_output_tokens,
            reserve_tokens=reserve_tokens,
            input_ratio=input_ratio,
            output_ratio=output_ratio,
            reserve_ratio=reserve_ratio,
        )

    def describe(self) -> dict:
        """写入断点签名：预算变了说明切块会变，旧断点必须失效。"""
        return {
            "model": self.model,
            "provider": self.provider,
            "context_window": self.context_window,
            "input_tokens": self.input_tokens,
            "max_output_tokens": self.max_output_tokens,
            "reserve_tokens": self.reserve_tokens,
            "input_ratio": round(self.input_ratio, 4),
            "output_ratio": round(self.output_ratio, 4),
            "reserve_ratio": round(self.reserve_ratio, 4),
        }
