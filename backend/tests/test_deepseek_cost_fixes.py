"""DeepSeek _token 成本与章节完整性的 P0/P1 回归测试。

覆盖：
  1. deepseek-flash 登记上下文窗口，避免落回 32768 导致切块翻倍
  2. DeepSeek 请求显式关闭 thinking，并兼容不认该参数的网关
  3. complete_text 检测 finish_reason=length，不把截断当成功
  4. 逐字直引允许模型留空（由程序从真实转写补齐），给出则仍严格校验
  5. 卡片阶段单次 HTTP 重试次数可压到 1，避免多层重试连乘
  6. 任务失败原因透出到 message
"""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

try:
    import app  # noqa: F401
except Exception:
    sys.modules.pop("app", None)
    for name in list(sys.modules):
        if name.startswith("app."):
            sys.modules.pop(name, None)
    stub = types.ModuleType("app")
    stub.__path__ = [str(ROOT / "app")]
    sys.modules["app"] = stub
sys.path.insert(0, str(ROOT))

from app.gpt.token_budget import TokenBudget  # noqa: E402
from app.gpt.universal_gpt import (  # noqa: E402
    CompletionTruncatedError,
    UniversalGPT,
)
from app.services.long_video.llm import UniversalGPTTextAdapter  # noqa: E402
from app.services.long_video.types import ChapterCard, ChapterOutline  # noqa: E402
from app.services.long_video.validation import (  # noqa: E402
    suggest_chapter_quote,
    validate_chapter_card,
)
from app.services.note import first_failure_reason  # noqa: E402


def _response(text: str = "ok", finish_reason: str = "stop"):
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=text),
            )
        ]
    )


class _Completions:
    def __init__(self, handler):
        self.handler = handler
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.handler(kwargs)


def _make_gpt(model: str, handler, env: dict | None = None) -> tuple[UniversalGPT, _Completions]:
    completions = _Completions(handler)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    with tempfile.TemporaryDirectory() as tmp:
        with patch.dict(os.environ, {"NOTE_OUTPUT_DIR": tmp, **(env or {})}):
            gpt = UniversalGPT(client, model, provider="DeepSeek")
    return gpt, completions


class TestDeepSeekCostFixes(unittest.TestCase):
    def test_flash_context_window_registered(self):
        flash = TokenBudget.resolve(model="deepseek-flash")
        chat = TokenBudget.resolve(model="deepseek-chat")
        self.assertEqual(flash.context_window, 65536)
        self.assertEqual(flash.input_tokens, chat.input_tokens)
        self.assertGreater(flash.input_tokens, 20000)

    def test_thinking_disabled_for_deepseek_only(self):
        gpt, completions = _make_gpt(
            "deepseek-flash", lambda kwargs: _response()
        )
        gpt.complete_text([{"role": "user", "content": "hi"}])
        self.assertEqual(
            completions.calls[0].get("extra_body"),
            {"thinking": {"type": "disabled"}},
        )

        other, other_calls = _make_gpt(
            "gpt-4o-mini", lambda kwargs: _response()
        )
        other.complete_text([{"role": "user", "content": "hi"}])
        self.assertNotIn("extra_body", other_calls.calls[0])

    def test_thinking_disabled_can_be_turned_off_by_env(self):
        gpt, completions = _make_gpt(
            "deepseek-flash", lambda kwargs: _response(),
            env={"DEEPSEEK_THINKING_DISABLED": "0"},
        )
        gpt.complete_text([{"role": "user", "content": "hi"}])
        self.assertNotIn("extra_body", completions.calls[0])

    def test_unsupported_thinking_param_falls_back(self):
        def handler(kwargs):
            if "extra_body" in kwargs:
                raise RuntimeError("400 unrecognized parameter: thinking")
            return _response("ok")

        gpt, completions = _make_gpt("deepseek-flash", handler)
        result = gpt.complete_text([{"role": "user", "content": "hi"}])
        self.assertEqual(result, "ok")
        self.assertEqual(len(completions.calls), 2)
        self.assertNotIn("extra_body", completions.calls[1])

    def test_complete_text_raises_on_length_truncation(self):
        gpt, _ = _make_gpt(
            "deepseek-flash", lambda kwargs: _response("半截内容", finish_reason="length")
        )
        with self.assertRaises(CompletionTruncatedError):
            gpt.complete_text([{"role": "user", "content": "hi"}])

    def test_adapter_can_limit_http_retries_and_restores(self):
        gpt, _ = _make_gpt("deepseek-flash", lambda kwargs: _response("ok"))
        adapter = UniversalGPTTextAdapter(gpt)
        original = gpt._max_retry_attempts
        result = adapter.complete(
            [{"role": "user", "content": "hi"}], max_retries=1
        )
        self.assertEqual(result, "ok")
        self.assertEqual(gpt._max_retry_attempts, original)
        self.assertGreater(original, 1)


class TestVerbatimQuoteRelaxation(unittest.TestCase):
    segments = [
        {"start": 0.0, "end": 30.0, "text": "今天我们先聊构建缓存的问题，顺序决定缓存能否命中。"},
        {
            "start": 42.0,
            "end": 90.0,
            "text": "核心做法是先把依赖文件单独复制进来，再安装依赖，最后才复制业务代码，"
                    "这样每次改代码都不会让依赖层缓存失效。",
        },
    ]
    chapter = ChapterOutline(index=1, title="构建缓存", start=0, end=120)
    chapter_text = "\n".join(segment["text"] for segment in segments)
    points = [
        "先复制依赖文件、再安装依赖、最后复制业务代码，是缓存命中率的决定因素。"
    ]

    def _card(self, quotes):
        return ChapterCard(
            index=1,
            title="构建缓存与依赖分层",
            start=0,
            end=120,
            points=self.points,
            quotes=quotes,
        )

    def test_empty_quotes_not_fatal(self):
        issues = validate_chapter_card(
            self._card([]), self.chapter, self.chapter_text, segments=self.segments
        )
        self.assertFalse(any("直引" in issue for issue in issues), issues)

    def test_fabricated_quote_still_rejected(self):
        card = self._card([{"ts": "00:42", "text": "模型自己编的一句话"}])
        issues = validate_chapter_card(
            card, self.chapter, self.chapter_text, segments=self.segments
        )
        self.assertTrue(any("直引无法在转写中逐字定位" in issue for issue in issues), issues)

    def test_suggest_quote_uses_real_segment_start(self):
        quote = suggest_chapter_quote(self.chapter_text, self.segments, self.chapter)
        self.assertIsNotNone(quote)
        self.assertIn(quote["text"], self.chapter_text)
        issues = validate_chapter_card(
            self._card([quote]), self.chapter, self.chapter_text, segments=self.segments
        )
        self.assertFalse(any("直引" in issue for issue in issues), issues)

    def test_first_failure_reason_exposed(self):
        warnings = [
            "主线生成失败，已用确定性兜底（内容会偏简）",
            "第 2 章 [00:42 - 01:30] 摘要生成失败：输出达到 max_tokens 上限",
        ]
        reason = first_failure_reason(warnings)
        self.assertIn("第 2 章", reason)
        self.assertIn("max_tokens", reason)


if __name__ == "__main__":
    unittest.main()
