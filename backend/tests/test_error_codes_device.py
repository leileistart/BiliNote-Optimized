"""设备类错误码（9 个）+ 四段式中文文案的离线单测。

对应「客户端配置检测 P0」第 5 条：新增设备类错误码，文案是四段式
（标题 / 原因 / 影响 / 建议），前端可以直接展示而不用自己拼中文。
"""
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "enmus" / "error_code.py"

DEVICE_CODES = [
    "gpu_driver_missing",
    "gpu_driver_too_old",
    "gpu_cuda_runtime_missing",
    "gpu_cudnn_missing",
    "gpu_cublas_missing",
    "gpu_vram_insufficient",
    "gpu_probe_failed",
    "gpu_runtime_crashed",
    "gpu_safe_mode",
]


def _load_module():
    app_pkg = sys.modules.get("app") or types.ModuleType("app")
    if not getattr(app_pkg, "__path__", None):
        app_pkg.__path__ = [str(ROOT / "app")]
    sys.modules.setdefault("app", app_pkg)

    enmus_pkg = sys.modules.get("app.enmus") or types.ModuleType("app.enmus")
    if not getattr(enmus_pkg, "__path__", None):
        enmus_pkg.__path__ = [str(ROOT / "app" / "enmus")]
    sys.modules.setdefault("app.enmus", enmus_pkg)

    spec = importlib.util.spec_from_file_location("error_code_under_test", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["error_code_under_test"] = module
    spec.loader.exec_module(module)
    return module


class DeviceErrorCodeTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_module()
        self.code = self.mod.TaskErrorCode

    def test_nine_device_codes_exist(self):
        values = {item.value for item in self.code}
        for value in DEVICE_CODES:
            self.assertIn(value, values, f"缺少设备错误码 {value}")
        # value 稳定（前端按 value 做映射），不能带中文或空格
        for value in DEVICE_CODES:
            self.assertEqual(value, value.strip().lower())

    def test_device_codes_have_four_part_text(self):
        for value in DEVICE_CODES:
            code = self.code(value)
            title, detail, impact, suggestion = self.code.description4(code)
            for part_name, part in (
                ("标题", title), ("原因", detail), ("影响", impact), ("建议", suggestion)
            ):
                self.assertTrue(part.strip(), f"{value} 的{part_name}为空")
            self.assertEqual(self.code.impact_of(code), impact)

    def test_non_device_codes_have_empty_impact(self):
        self.assertEqual(self.code.impact_of(self.code.LLM_AUTH_FAILED), "")
        title, detail, impact, suggestion = self.code.description4(self.code.LLM_AUTH_FAILED)
        self.assertEqual(impact, "")
        self.assertTrue(title and detail and suggestion)

    def test_unknown_code_falls_back(self):
        title, detail, suggestion = self.code.description(self.code.UNKNOWN)
        self.assertTrue(title and detail and suggestion)

    def test_reason_code_lookup_used_by_note_classifier(self):
        """_classify_exception 用 _value2member_map_ 做 reason_code → 枚举的映射。"""
        for value in DEVICE_CODES:
            self.assertIn(value, self.code._value2member_map_)

    def test_device_text_mentions_cpu_fallback(self):
        """用户最关心的是「会不会再崩」，影响段落必须说清已回退 CPU / 不会退出。"""
        for value in ("gpu_cudnn_missing", "gpu_cublas_missing", "gpu_safe_mode"):
            impact = self.code.impact_of(self.code(value))
            self.assertIn("CPU", impact)


if __name__ == "__main__":
    unittest.main()
