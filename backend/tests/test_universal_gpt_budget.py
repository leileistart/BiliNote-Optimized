"""UniversalGPT 长视频管线的止血回归测试（全部使用 mock client，不访问真实 LLM）。

覆盖：
1. 切块按 token 预算走（小上下文模型必须切多块）；
2. 每次调用显式设置 max_tokens；
3. 输出被 max_tokens 截断时显式标注；
4. 覆盖率不足时重跑该块；重跑仍不足时显式标注；
5. 合并提示词要求保留时间戳/数字/人名/术语/因果链；
6. 断点续跑仍然生效。
"""
import importlib.util
import logging
import os
import pathlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_module(name, relative_path):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{name} module spec not found")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _install_real_modules():
    sys.modules["app"] = types.ModuleType("app")
    sys.modules["app.gpt"] = types.ModuleType("app.gpt")
    sys.modules["app.models"] = types.ModuleType("app.models")
    sys.modules["app.utils"] = types.ModuleType("app.utils")
    logger_mod = types.ModuleType("app.utils.logger")
    logger_mod.get_logger = logging.getLogger
    sys.modules["app.utils.logger"] = logger_mod

    _load_module("app.models.transcriber_model", "app/models/transcriber_model.py")
    _load_module("app.models.gpt_model", "app/models/gpt_model.py")
    _load_module("app.gpt.base", "app/gpt/base.py")
    _load_module("app.gpt.prompt", "app/gpt/prompt.py")
    _load_module("app.gpt.token_budget", "app/gpt/token_budget.py")
    _load_module("app.gpt.request_chunker", "app/gpt/request_chunker.py")
    _load_module("app.gpt.coverage", "app/gpt/coverage.py")
    _load_module("app.gpt.prompt_builder", "app/gpt/prompt_builder.py")
    _load_module("app.gpt.utils", "app/gpt/utils.py")
    return _load_module("app.gpt.universal_gpt", "app/gpt/universal_gpt.py")


universal_gpt_mod = _install_real_modules()
UniversalGPT = universal_gpt_mod.UniversalGPT
GPTSource = sys.modules["app.models.gpt_model"].GPTSource
TranscriptSegment = sys.modules["app.models.transcriber_model"].TranscriptSegment
MERGE_PROMPT = sys.modules["app.gpt.prompt"].MERGE_PROMPT
estimate_messages_tokens = sys.modules["app.gpt.token_budget"].estimate_messages_tokens


def _completion(text, finish_reason="stop"):
    return types.SimpleNamespace(
        choices=[types.SimpleNamespace(
            message=types.SimpleNamespace(content=text),
            finish_reason=finish_reason,
        )]
    )


def _prompt_text(messages):
    parts = []
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            parts.extend(part.get("text", "") for part in content if part.get("type") == "text")
    return "\n".join(parts)


def _is_merge_call(kwargs):
    return MERGE_PROMPT[:30] in _prompt_text(kwargs["messages"])


class FakeCompletions:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        index = len(self.calls) - 1
        return self.responder(kwargs, index)


class FakeClient:
    def __init__(self, responder):
        self.chat = types.SimpleNamespace(completions=FakeCompletions(responder))


def _make_segments(count=20, repeat=150):
    return [
        TranscriptSegment(start=i * 30, end=(i + 1) * 30, text=f"第{i}段内容：" + "讲解" * repeat)
        for i in range(count)
    ]


def _make_source(segments, checkpoint_key=None, link=False, screenshot=False, _format=None):
    return GPTSource(
        title="长视频测试",
        segment=list(segments),
        tags=[],
        link=link,
        screenshot=screenshot,
        _format=_format or [],
        checkpoint_key=checkpoint_key,
    )


BASE_ENV = {
    "LLM_CONTEXT_WINDOW": "4096",
    "LLM_COVERAGE_ENABLED": "0",
    "OPENAI_RETRY_ATTEMPTS": "1",
}

MERGE_MARKER = "## 合并结果"


def _default_responder(kwargs, _index):
    if _is_merge_call(kwargs):
        return _completion(MERGE_MARKER)
    return _completion("## 分块笔记")


class TestTokenBudgetPipeline(unittest.TestCase):
    def test_small_context_splits_chunks_and_sets_max_tokens(self):
        client = FakeClient(_default_responder)
        with mock.patch.dict(os.environ, BASE_ENV, clear=False):
            gpt = UniversalGPT(client, model="unlisted-model", provider="TestVendor")
            result = gpt.summarize(_make_source(_make_segments()))

        chunk_calls = [call for call in client.chat.completions.calls if not _is_merge_call(call)]
        self.assertGreater(len(chunk_calls), 1, "小上下文模型必须切成多块，而不是整段塞给模型")
        for call in client.chat.completions.calls:
            self.assertEqual(call["max_tokens"], gpt.max_output_tokens)
            self.assertEqual(call["max_tokens"], gpt.budget.max_output_tokens)
        for call in chunk_calls:
            self.assertLessEqual(estimate_messages_tokens(call["messages"]), gpt.budget.input_tokens)
        self.assertIn(MERGE_MARKER, result)
        self.assertNotIn("覆盖率提示", result)

    def test_merge_prompt_requires_timestamps_entities_and_causality(self):
        gpt = UniversalGPT(FakeClient(_default_responder), model="mock-model")
        content = gpt._build_merge_messages(["片段 A"])[0]["content"]
        for keyword in (
            "时间线完整",
            "*Content-[mm:ss]",
            "数字",
            "人名",
            "技术术语",
            "因果",
            "不遗漏片段",
            "不要发明",
        ):
            self.assertIn(keyword, content)

    def test_truncated_output_is_annotated(self):
        def responder(kwargs, _index):
            return _completion("## 分块笔记", finish_reason="length")

        client = FakeClient(responder)
        env = dict(BASE_ENV)
        env["LLM_MAX_OUTPUT_TOKENS"] = "4096"
        with mock.patch.dict(os.environ, env, clear=False):
            gpt = UniversalGPT(client, model="mock-model")
            result = gpt.summarize(_make_source(_make_segments(count=3)))

        self.assertEqual(gpt.max_output_tokens, 4096)
        self.assertIn("## 覆盖率提示", result)
        self.assertIn("max_tokens=4096", result)

    def test_reasoning_model_falls_back_to_max_completion_tokens(self):
        """o1/o3 等模型拒绝 max_tokens 时改用 max_completion_tokens，而不是直接失败。"""
        def responder(_kwargs, index):
            if index == 0:
                raise RuntimeError(
                    "Unsupported parameter: 'max_tokens' is not supported with this model. "
                    "Use 'max_completion_tokens' instead."
                )
            return _completion("## 分块笔记")

        client = FakeClient(responder)
        with mock.patch.dict(os.environ, BASE_ENV, clear=False):
            gpt = UniversalGPT(client, model="o1-test")
            gpt.summarize(_make_source(_make_segments(count=3)))

        calls = client.chat.completions.calls
        self.assertEqual(len(calls), 2)
        self.assertIn("max_tokens", calls[0])
        self.assertNotIn("max_tokens", calls[1])
        self.assertEqual(calls[1]["max_completion_tokens"], gpt.max_output_tokens)


class TestCoverageRepair(unittest.TestCase):
    TRANSCRIPT = "Transformer 模型在 2023 年发布，准确率 95%，GPT-4 也参考了它。"

    def _segments(self):
        return [TranscriptSegment(start=0, end=60, text=self.TRANSCRIPT)]

    def test_insufficient_coverage_triggers_retry_and_uses_repaired_text(self):
        repaired = "## 笔记\nTransformer 于 2023 年发布，准确率 95%，GPT-4 参考了它。"

        def responder(kwargs, index):
            return _completion("## 笔记\n一段很短的总结。") if index == 0 else _completion(repaired)

        client = FakeClient(responder)
        env = {"LLM_CONTEXT_WINDOW": "8192", "OPENAI_RETRY_ATTEMPTS": "1"}
        with mock.patch.dict(os.environ, env, clear=False):
            gpt = UniversalGPT(client, model="mock-model")
            result = gpt.summarize(_make_source(self._segments()))

        self.assertEqual(len(client.chat.completions.calls), 2)
        retry_messages = client.chat.completions.calls[1]["messages"]
        self.assertEqual(retry_messages[-2]["role"], "assistant")
        self.assertEqual(retry_messages[-1]["role"], "user")
        self.assertIn("Transformer", retry_messages[-1]["content"])
        self.assertIn("2023", retry_messages[-1]["content"])
        self.assertIn("Transformer", result)
        self.assertNotIn("覆盖率提示", result)

    def test_still_missing_after_retry_is_explicitly_annotated(self):
        def responder(_kwargs, _index):
            return _completion("## 笔记\n仍然没有关键信息。")

        client = FakeClient(responder)
        env = {"LLM_CONTEXT_WINDOW": "8192", "OPENAI_RETRY_ATTEMPTS": "1"}
        with mock.patch.dict(os.environ, env, clear=False):
            gpt = UniversalGPT(client, model="mock-model")
            result = gpt.summarize(_make_source(self._segments()))

        self.assertEqual(len(client.chat.completions.calls), 2, "只重跑一次，避免成本失控")
        self.assertIn("## 覆盖率提示", result)
        self.assertIn("可能遗漏关键实体/术语", result)
        self.assertIn("Transformer", result)

    def test_timestamp_covered_output_not_flagged(self):
        def responder(_kwargs, _index):
            return _completion(f"## 笔记 *Content-[00:00]\n{self.TRANSCRIPT}")

        client = FakeClient(responder)
        env = {"LLM_CONTEXT_WINDOW": "8192", "OPENAI_RETRY_ATTEMPTS": "1"}
        with mock.patch.dict(os.environ, env, clear=False):
            gpt = UniversalGPT(client, model="mock-model")
            result = gpt.summarize(_make_source(self._segments(), link=True, _format=["link"]))

        self.assertEqual(len(client.chat.completions.calls), 1)
        self.assertNotIn("覆盖率提示", result)


class TestCheckpointResume(unittest.TestCase):
    def _count_chunks(self, client):
        return len([call for call in client.chat.completions.calls if not _is_merge_call(call)])

    def test_resume_skips_completed_chunks(self):
        baseline_client = FakeClient(_default_responder)
        with mock.patch.dict(os.environ, BASE_ENV, clear=False):
            baseline = UniversalGPT(baseline_client, model="mock-model")
            with tempfile.TemporaryDirectory() as tmp_dir:
                baseline.checkpoint_dir = Path(tmp_dir)
                self.assertIn(MERGE_MARKER, baseline.summarize(_make_source(_make_segments())))
        total_chunks = self._count_chunks(baseline_client)
        self.assertGreaterEqual(total_chunks, 2)

        def failing_responder(kwargs, index):
            if index == 1:
                raise RuntimeError("mock 网络中断")
            return _default_responder(kwargs, index)

        with tempfile.TemporaryDirectory() as tmp_dir:
            with mock.patch.dict(os.environ, BASE_ENV, clear=False):
                fail_client = FakeClient(failing_responder)
                failing = UniversalGPT(fail_client, model="mock-model")
                failing.checkpoint_dir = Path(tmp_dir)
                with self.assertRaises(RuntimeError):
                    failing.summarize(_make_source(_make_segments(), checkpoint_key="task-resume"))
                checkpoint_path = failing._checkpoint_path("task-resume")
                self.assertTrue(checkpoint_path.exists())

                resume_client = FakeClient(_default_responder)
                resumed = UniversalGPT(resume_client, model="mock-model")
                resumed.checkpoint_dir = Path(tmp_dir)
                result = resumed.summarize(_make_source(_make_segments(), checkpoint_key="task-resume"))

            resumed_chunk_calls = self._count_chunks(resume_client)
            self.assertEqual(resumed_chunk_calls, total_chunks - 1)
            self.assertIn(MERGE_MARKER, result)
            self.assertFalse(resumed._checkpoint_path("task-resume").exists())


if __name__ == "__main__":
    unittest.main()
