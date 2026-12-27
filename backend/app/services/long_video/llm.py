"""GPT 实例到纯文本补全的适配器。

流水线只依赖 `complete(messages, model, temperature) -> str` 这一最小接口，
测试时可直接注入假实现，不触发任何真实 LLM 调用。
"""

from __future__ import annotations

import inspect
from typing import Any, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)


class UniversalGPTTextAdapter:
    """优先复用 UniversalGPT.complete_text（带重试 / temperature 兼容），
    否则回落到底层 OpenAI 兼容客户端的 chat.completions.create。
    """

    def __init__(self, gpt: Any):
        self.gpt = gpt
        self.model_name: Optional[str] = getattr(gpt, "model", None)

    @staticmethod
    def _supported_kwargs(func, **candidates: Any) -> dict[str, Any]:
        try:
            parameters = inspect.signature(func).parameters
        except (TypeError, ValueError):
            return {}
        return {key: value for key, value in candidates.items() if key in parameters}

    def complete(
        self,
        messages: list[dict[str, Any]],
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> str:
        complete_text = getattr(self.gpt, "complete_text", None)
        if callable(complete_text):
            kwargs = self._supported_kwargs(
                complete_text, model=model, temperature=temperature
            )
            original_retries = getattr(self.gpt, "_max_retry_attempts", None)
            if max_retries is not None and original_retries is not None:
                self.gpt._max_retry_attempts = max(1, int(max_retries))
            try:
                return str(complete_text(messages, **kwargs)).strip()
            finally:
                if max_retries is not None and original_retries is not None:
                    self.gpt._max_retry_attempts = original_retries

        client = getattr(self.gpt, "client", None)
        completions = getattr(getattr(client, "chat", None), "completions", None)
        if completions is not None and hasattr(completions, "create"):
            kwargs: dict[str, Any] = {
                "model": model or self.model_name,
                "messages": messages,
            }
            if temperature is not None:
                kwargs["temperature"] = temperature
            response = completions.create(**kwargs)
            content = response.choices[0].message.content
            return str(content or "").strip()

        raise TypeError(
            f"{type(self.gpt).__name__} 既没有 complete_text，也没有可用的 chat.completions 客户端，"
            "无法用于长视频分层摘要"
        )
