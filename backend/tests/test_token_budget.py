import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "gpt" / "token_budget.py"


def _load():
    spec = importlib.util.spec_from_file_location("token_budget_under_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


token_budget = _load()
TokenBudget = token_budget.TokenBudget
resolve_context_window = token_budget.resolve_context_window
estimate_tokens = token_budget.estimate_tokens
estimate_messages_tokens = token_budget.estimate_messages_tokens


class TestResolveContextWindow(unittest.TestCase):
    def test_registry_exact(self):
        self.assertEqual(resolve_context_window("deepseek-chat", environ={}), 65_536)

    def test_registry_prefix_prefers_longest_match(self):
        # gpt-4 是 8k，gpt-4-turbo 是 128k：带日期的 turbo 必须命中 turbo
        self.assertEqual(resolve_context_window("gpt-4-turbo-2024-04-09", environ={}), 128_000)

    def test_unknown_model_uses_conservative_default(self):
        self.assertEqual(
            resolve_context_window("some-unlisted-model", environ={}),
            token_budget.DEFAULT_CONTEXT_WINDOW,
        )

    def test_global_env_override(self):
        env = {"LLM_CONTEXT_WINDOW": "16000"}
        self.assertEqual(resolve_context_window("gpt-4o", environ=env), 16_000)

    def test_per_model_override_beats_global(self):
        env = {
            "LLM_CONTEXT_WINDOW": "16000",
            "LLM_MODEL_CONTEXT_WINDOWS": '{"deepseek-chat": 32768}',
        }
        self.assertEqual(resolve_context_window("deepseek-chat", environ=env), 32_768)

    def test_per_provider_model_override_beats_model_only(self):
        env = {
            "LLM_MODEL_CONTEXT_WINDOWS": '{"DeepSeek:deepseek-chat": 200000, "deepseek-chat": 32768}',
        }
        self.assertEqual(resolve_context_window("deepseek-chat", "DeepSeek", environ=env), 200_000)
        self.assertEqual(resolve_context_window("deepseek-chat", "Other", environ=env), 32_768)

    def test_provider_wildcard_override(self):
        env = {"LLM_MODEL_CONTEXT_WINDOWS": '{"qwen:*": 65536}'}
        self.assertEqual(resolve_context_window("qwen-max", "Qwen", environ=env), 65_536)

    def test_invalid_override_json_ignored(self):
        env = {"LLM_MODEL_CONTEXT_WINDOWS": "not-json"}
        self.assertEqual(resolve_context_window("deepseek-chat", environ=env), 65_536)


class TestTokenBudget(unittest.TestCase):
    def test_budget_splits_context_by_ratio(self):
        budget = TokenBudget.resolve("deepseek-chat", environ={})
        self.assertEqual(budget.context_window, 65_536)
        self.assertLessEqual(budget.input_tokens, budget.context_window)
        self.assertLess(budget.input_tokens + budget.max_output_tokens + budget.reserve_tokens, budget.context_window)

    def test_input_ratio_cannot_squeeze_output_or_reserve(self):
        env = {"LLM_INPUT_RATIO": "0.99", "LLM_OUTPUT_RATIO": "0.2", "LLM_RESERVE_RATIO": "0.1"}
        budget = TokenBudget.resolve("deepseek-chat", environ=env)
        self.assertAlmostEqual(budget.input_ratio, 0.7, places=4)
        self.assertGreater(budget.max_output_tokens, 0)

    def test_max_output_tokens_env_override(self):
        env = {"LLM_MAX_OUTPUT_TOKENS": "1234"}
        budget = TokenBudget.resolve("gpt-4o", environ=env)
        self.assertEqual(budget.max_output_tokens, 1_234)

    def test_small_context_has_floor_for_input(self):
        env = {"LLM_CONTEXT_WINDOW": "1000"}
        budget = TokenBudget.resolve("tiny", environ=env)
        self.assertGreaterEqual(budget.input_tokens, token_budget.MIN_INPUT_TOKENS)

    def test_describe_is_stable_for_checkpoint_signature(self):
        budget = TokenBudget.resolve("deepseek-chat", "DeepSeek", environ={})
        described = budget.describe()
        self.assertEqual(described["context_window"], 65_536)
        self.assertEqual(described["input_tokens"], budget.input_tokens)
        self.assertEqual(described["provider"], "DeepSeek")

    def test_invalid_ratios_fall_back_to_defaults(self):
        env = {"LLM_OUTPUT_RATIO": "abc", "LLM_RESERVE_RATIO": "2"}
        budget = TokenBudget.resolve("deepseek-chat", environ=env)
        self.assertAlmostEqual(budget.output_ratio, token_budget.DEFAULT_OUTPUT_RATIO, places=4)
        self.assertAlmostEqual(budget.reserve_ratio, token_budget.DEFAULT_RESERVE_RATIO, places=4)


class TestTokenEstimation(unittest.TestCase):
    def test_empty_text(self):
        self.assertEqual(estimate_tokens(""), 0)

    def test_cjk_is_estimated_conservatively(self):
        # 中文按 4/3 token/字向上取整，宁可比实际偏大也不撑爆上下文
        self.assertEqual(estimate_tokens("你好世界"), (4 * 4 + 2) // 3)

    def test_latin_is_cheaper_than_cjk_per_char(self):
        self.assertLess(estimate_tokens("a" * 30), 30)

    def test_messages_estimate_includes_overhead_and_images(self):
        messages = [{"role": "user", "content": [{"type": "text", "text": "你好"}]}]
        text_only = estimate_messages_tokens(messages, image_tokens=0)
        with_image = estimate_messages_tokens(
            [{"role": "user", "content": [{"type": "text", "text": "你好"}, {"type": "image_url", "image_url": {"url": "u"}}]}],
            image_tokens=1000,
        )
        self.assertEqual(text_only, estimate_tokens("你好") + token_budget.MESSAGE_OVERHEAD_TOKENS)
        self.assertEqual(with_image, text_only + 1000)

    def test_string_content_supported(self):
        self.assertEqual(
            estimate_messages_tokens([{"role": "user", "content": "abcd"}]),
            token_budget.MESSAGE_OVERHEAD_TOKENS + 2,
        )


if __name__ == "__main__":
    unittest.main()
