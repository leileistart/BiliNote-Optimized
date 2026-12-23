"""system_capabilities（子进程能力探测 v1）的离线单测。

要求（客户端配置检测 P0 第 1 条）：
  - 探测在子进程里跑，主进程只读结构化结论；
  - 结论含 ok/device/reason_code/missing/checked_paths/gpu_name/vram_mb/driver_version；
  - 子进程超时 / 崩溃 / 无输出都要收敛成「CPU + 中文原因」，绝不抛异常；
  - 结果带缓存，force=True 可强制刷新；
  - 诊断信息脱敏（路径里的用户名替换为 ***）。
"""
import importlib.util
import logging
import os
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "utils" / "system_capabilities.py"
MARKER = "##PAGEBOY_CAPABILITY_PROBE##"


def _ensure_stubs():
    app_pkg = sys.modules.get("app") or types.ModuleType("app")
    if not getattr(app_pkg, "__path__", None):
        app_pkg.__path__ = [str(ROOT / "app")]
    sys.modules.setdefault("app", app_pkg)

    utils_pkg = sys.modules.get("app.utils") or types.ModuleType("app.utils")
    if not getattr(utils_pkg, "__path__", None):
        utils_pkg.__path__ = [str(ROOT / "app" / "utils")]
    sys.modules.setdefault("app.utils", utils_pkg)

    if not hasattr(sys.modules.get("app.utils.logger"), "get_logger"):
        logger_mod = types.ModuleType("app.utils.logger")
        logger_mod.get_logger = lambda name=None: logging.getLogger(name or "test")
        sys.modules["app.utils.logger"] = logger_mod

    # 探测脚本只用到 MARKER 常量；MARKER_LEGACY 是品牌迁移期保留的旧标记，必须一起给
    sys.modules["app.utils.cuda_probe_worker"] = types.ModuleType("app.utils.cuda_probe_worker")
    sys.modules["app.utils.cuda_probe_worker"].MARKER = MARKER
    sys.modules["app.utils.cuda_probe_worker"].MARKER_LEGACY = "##BILINOTE_CAPABILITY_PROBE##"

    # safe_mode 只被 recommendation / 状态叠加用到
    safe = types.ModuleType("app.utils.safe_mode")
    safe.state_dir = lambda: tempfile.mkdtemp(prefix="pageboy-caps-state-")
    safe.status = lambda: {"active": False}
    safe.gpu_cooldown = lambda: {"active": False}
    safe.SAFE_MODE_MODEL_SIZE = "tiny"
    sys.modules["app.utils.safe_mode"] = safe
    utils_pkg.safe_mode = safe


def _load_module():
    _ensure_stubs()
    spec = importlib.util.spec_from_file_location("system_capabilities_under_test", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["system_capabilities_under_test"] = module
    spec.loader.exec_module(module)
    return module


def _payload(**overrides):
    """构造一份「理想情况」的探测原始事实，再按用例覆盖个别字段。"""
    data = {
        "schema": 1,
        "platform": "windows",
        "probed_at": "2026-12-16 10:00:00",
        "nvidia_smi": {
            "query_ok": True,
            "gpu_name": "NVIDIA GeForce RTX 4060 Laptop GPU",
            "driver_version": "551.23",
            "vram_mb": 8188,
            "error": None,
        },
        "dlls": {
            "supported": True,
            "missing": [],
            "optional_missing": [],
            "loaded": [],
            "checked_paths": [
                {"path": r"C:\Pageboy\_internal\cudnn\bin", "source": "bundled", "exists": True},
            ],
            "error": None,
        },
        "ctranslate2": {
            "installed": True,
            "version": "4.4.0",
            "cuda_device_count": 1,
            "error": None,
        },
    }
    data.update(overrides)
    return data


class SystemCapabilitiesTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_module()
        self.mod.clear_cache()
        self._old_child = os.environ.get(self.mod.CHILD_ENV)
        os.environ.pop(self.mod.CHILD_ENV, None)
        self._meta = {
            "mode": "subprocess",
            "returncode": 0,
            "duration_ms": 12,
            "timed_out": False,
            "crashed": False,
            "stderr_tail": "",
        }

    def tearDown(self):
        if self._old_child is None:
            os.environ.pop(self.mod.CHILD_ENV, None)
        else:
            os.environ[self.mod.CHILD_ENV] = self._old_child

    def _use_child(self, payload, meta=None):
        merged = dict(self._meta)
        merged.update(meta or {})
        self.mod._run_child = lambda: {"payload": payload, "meta": merged}

    # ---------------------------------------------------------------- 判定

    def test_ok_when_everything_present(self):
        result = self.mod._evaluate(_payload(), self._meta)
        self.assertTrue(result["ok"])
        self.assertEqual(result["device"], "cuda")
        self.assertEqual(result["reason_code"], "")
        self.assertEqual(result["driver_version"], "551.23")
        self.assertEqual(result["vram_mb"], 8188)
        self.assertIn("RTX 4060", result["gpu_name"])
        self.assertTrue(result["components"]["cudnn9"]["ok"])

    def test_missing_cudnn_blocks_gpu(self):
        raw = _payload()
        raw["dlls"] = {**raw["dlls"], "missing": ["cudnn_ops64_9.dll", "cudnn_cnn64_9.dll"]}
        result = self.mod._evaluate(raw, self._meta)
        self.assertFalse(result["ok"])
        self.assertEqual(result["device"], "cpu")
        self.assertEqual(result["reason_code"], "gpu_cudnn_missing")
        self.assertIn("cudnn_ops64_9.dll", result["missing"])
        self.assertIn("cuDNN 9", result["reason"])

    def test_missing_cublas_blocks_gpu(self):
        raw = _payload()
        raw["dlls"] = {**raw["dlls"], "missing": ["cublas64_12.dll"]}
        result = self.mod._evaluate(raw, self._meta)
        self.assertEqual(result["reason_code"], "gpu_cublas_missing")
        self.assertFalse(result["ok"])

    def test_missing_cuda_runtime_blocks_gpu(self):
        raw = _payload()
        raw["dlls"] = {**raw["dlls"], "missing": ["cudart64_12.dll"]}
        result = self.mod._evaluate(raw, self._meta)
        self.assertEqual(result["reason_code"], "gpu_cuda_runtime_missing")

    def test_no_driver_means_driver_missing(self):
        raw = _payload()
        raw["nvidia_smi"] = {
            "query_ok": False, "gpu_name": None, "driver_version": None,
            "vram_mb": None, "error": "未找到 nvidia-smi（通常意味着未安装 NVIDIA 驱动）",
        }
        raw["ctranslate2"] = {"installed": True, "version": "4.4.0", "cuda_device_count": 0, "error": None}
        result = self.mod._evaluate(raw, self._meta)
        self.assertEqual(result["reason_code"], "gpu_driver_missing")
        self.assertIn("NVIDIA 驱动", result["reason"])

    def test_small_vram_is_flagged(self):
        raw = _payload()
        raw["nvidia_smi"] = {**raw["nvidia_smi"], "vram_mb": 1024}
        result = self.mod._evaluate(raw, self._meta)
        self.assertEqual(result["reason_code"], "gpu_vram_insufficient")
        self.assertFalse(result["components"]["vram"]["ok"])

    def test_ctranslate2_without_cuda_device_is_flagged(self):
        raw = _payload()
        raw["ctranslate2"] = {"installed": True, "version": "4.4.0", "cuda_device_count": 0, "error": None}
        result = self.mod._evaluate(raw, self._meta)
        self.assertEqual(result["reason_code"], "gpu_cuda_runtime_missing")
        self.assertFalse(result["ok"])

    # ---------------------------------------------------------------- 子进程兜底

    def test_child_crash_falls_back_to_cpu(self):
        self._use_child(None, {"returncode": -1073740791, "crashed": True,
                               "stderr_tail": "Could not locate cudnn_ops64_9.dll"})
        result = self.mod.probe(force=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["device"], "cpu")
        self.assertEqual(result["reason_code"], "gpu_probe_crashed")
        self.assertIn("CPU", result["reason"])
        self.assertTrue(result["probe"]["crashed"])

    def test_child_timeout_falls_back_to_cpu(self):
        self._use_child(None, {"timed_out": True, "returncode": None})
        result = self.mod.probe(force=True)
        self.assertEqual(result["reason_code"], "gpu_probe_failed")
        self.assertTrue(result["probe"]["timed_out"])

    def test_probe_never_raises_when_subprocess_missing(self):
        def boom():
            raise RuntimeError("子进程拉不起来")

        self.mod._run_child = boom
        result = self.mod.probe(force=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["device"], "cpu")
        self.assertEqual(result["reason_code"], "gpu_probe_crashed")

    def test_child_process_guard_prevents_recursion(self):
        os.environ[self.mod.CHILD_ENV] = "1"
        called = {"n": 0}

        def fake():
            called["n"] += 1
            return {"payload": _payload(), "meta": self._meta}

        self.mod._run_child = fake
        result = self.mod.probe(force=True)
        self.assertEqual(called["n"], 0)
        self.assertEqual(result["reason_code"], "gpu_probe_failed")

    # ---------------------------------------------------------------- 缓存 / 脱敏 / 推荐

    def test_result_is_cached_until_force(self):
        calls = {"n": 0}

        def fake():
            calls["n"] += 1
            return {"payload": _payload(), "meta": self._meta}

        self.mod._run_child = fake
        first = self.mod.probe()
        second = self.mod.probe()
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(calls["n"], 1)

        self.mod.probe(force=True)
        self.assertEqual(calls["n"], 2)

    def test_checked_paths_are_masked(self):
        raw = _payload()
        raw["dlls"] = {
            **raw["dlls"],
            "checked_paths": [
                {"path": r"C:\Users\alice\AppData\Roaming\Pageboy\_internal", "source": "bundled", "exists": True},
                {"path": "/home/alice/pageboy/_internal", "source": "system", "exists": False},
            ],
        }
        result = self.mod._evaluate(raw, self._meta)
        paths = [item["path"] for item in result["checked_paths"]]
        self.assertIn(r"C:\Users\***\AppData\Roaming\Pageboy\_internal", paths)
        self.assertIn("/home/***/pageboy/_internal", paths)

    def test_recommendation_scales_with_vram(self):
        cases = [
            (16384, "large-v3-turbo"),
            (8188, "medium"),
            (6144, "small"),
            (4096, "base"),
            (2048, "tiny"),
        ]
        for vram, expected in cases:
            raw = _payload()
            raw["nvidia_smi"] = {**raw["nvidia_smi"], "vram_mb": vram}
            caps = self.mod._evaluate(raw, self._meta)
            rec = self.mod.recommendation(caps)
            self.assertEqual(rec["model_size"], expected, f"vram={vram}")

    def test_recommendation_on_cpu(self):
        raw = _payload()
        raw["dlls"] = {**raw["dlls"], "missing": ["cudnn_ops64_9.dll"]}
        caps = self.mod._evaluate(raw, self._meta)
        rec = self.mod.recommendation(caps)
        self.assertEqual(rec["device"], "cpu")
        self.assertEqual(rec["model_size"], "base")
        self.assertFalse(rec["confirmed"])


if __name__ == "__main__":
    unittest.main()
