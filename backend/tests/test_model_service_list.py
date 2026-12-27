"""GET /model_list/{provider_id} 的模型列表解析回归测试。

覆盖 OpenAI SDK SyncPage(.data)、普通 list、dict 包装，以及上游异常时的降级：
历史上 get_model_list() 异常时返回 []，调用方却取 models.data，
导致真实错误被 "'list' object has no attribute 'data'" 盖掉。
"""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.model import ModelService


class _SdkModel:
    def __init__(self, model_id: str):
        self.id = model_id

    def dict(self):
        return {"id": self.id, "object": "model", "owned_by": "deepseek"}


class TestModelServiceList(unittest.TestCase):
    provider = {
        "id": 1,
        "name": "DeepSeek",
        "api_key": "sk-test",
        "base_url": "https://api.deepseek.com/v1",
    }

    def _patch_provider(self):
        return patch(
            "app.services.model.ProviderService.get_provider_by_id",
            return_value=self.provider,
        )

    def test_sync_page_with_data(self):
        page = SimpleNamespace(data=[_SdkModel("deepseek-chat"), _SdkModel("deepseek-reasoner")])
        with self._patch_provider(), patch(
            "app.services.model.GPTFactory.from_config",
            return_value=SimpleNamespace(list_models=lambda: page),
        ):
            result = ModelService.get_all_models_by_id("1")
            self.assertEqual(
                result["models"],
                [
                    {"id": "deepseek-chat", "object": "model", "owned_by": "deepseek"},
                    {"id": "deepseek-reasoner", "object": "model", "owned_by": "deepseek"},
                ],
            )

    def test_plain_list_without_data(self):
        with self._patch_provider(), patch(
            "app.services.model.GPTFactory.from_config",
            return_value=SimpleNamespace(list_models=lambda: [_SdkModel("deepseek-chat")]),
        ):
            result = ModelService.get_all_models_by_id("1")
            self.assertEqual(result["models"][0]["id"], "deepseek-chat")

    def test_dict_response(self):
        with self._patch_provider(), patch(
            "app.services.model.GPTFactory.from_config",
            return_value=SimpleNamespace(
                list_models=lambda: {"data": [{"id": "deepseek-chat"}]}
            ),
        ):
            result = ModelService.get_all_models_by_id("1")
            self.assertEqual(result, {"models": [{"id": "deepseek-chat"}]})

    def test_upstream_failure_returns_empty_models_not_crash(self):
        with self._patch_provider(), patch(
            "app.services.model.GPTFactory.from_config",
            side_effect=RuntimeError("获取模型失败: 401 Unauthorized"),
        ):
            result = ModelService.get_all_models_by_id("1")
            self.assertEqual(result, {"models": []})
            self.assertEqual(ModelService.get_model_list(1), [])

    def test_unknown_provider(self):
        with patch("app.services.model.ProviderService.get_provider_by_id", return_value=None):
            self.assertEqual(ModelService.get_all_models_by_id("999"), {"models": []})
            self.assertEqual(ModelService.get_model_list(999), [])


if __name__ == "__main__":
    unittest.main()
