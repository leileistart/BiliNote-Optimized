"""cuda_runtime（cuDNN 9 / cuBLAS 12 预检）的离线单测。

覆盖 2.5.0 P0 的根因：Windows 缺 cudnn_ops64_9.dll 时 ctranslate2 在原生层
fail-fast（0xC0000409），整个后端退出。这里验证预检本身：
  1) 必需 DLL 清单确实包含 cuDNN 9 / cuBLAS 12 的名字；
  2) 候选目录覆盖随包 _internal（含 cudnn/bin、cublas/bin）；
  3) 缺 DLL / 无 GPU 时如实判负，齐全时判正；
  4) 预检自身出任何异常都只返回「不可用」，不会把异常抛给设备选择逻辑。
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

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "utils" / "cuda_runtime.py"


def _ensure_stub_packages():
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


def _load_module():
    _ensure_stub_packages()
    spec = importlib.util.spec_from_file_location("cuda_runtime_under_test", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CudaRuntimeTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_module()
        self.mod.clear_cache()
        self.tmp = Path(tempfile.mkdtemp(prefix="bilinote-cuda-"))
        # 保存真实实现，供需要验证目录枚举的用例恢复
        self._real_search_dirs = self.mod.search_dirs
        # 预检里 os.add_dll_directory / WinDLL 都只能在 Windows 上跑，
        # 这里把「Windows 判定」与「真实加载」都替换成可控的假实现。
        self.mod._is_windows = lambda: True
        self.mod.register_dll_dirs = lambda dirs=None: []
        self.mod.search_dirs = lambda: [
            {"path": str(self.tmp), "source": "bundled", "exists": True}
        ]
        # ctranslate2 设备探测：默认「有 GPU」，需要时在用例里改成 False
        self._saved_env_checker = sys.modules.get("app.utils.env_checker")
        self._set_cuda_available(True)

    def tearDown(self):
        if self._saved_env_checker is None:
            sys.modules.pop("app.utils.env_checker", None)
        else:
            sys.modules["app.utils.env_checker"] = self._saved_env_checker

    def _set_cuda_available(self, value: bool):
        checker = types.ModuleType("app.utils.env_checker")
        checker.is_cuda_available = lambda: value
        checker.is_torch_installed = lambda: False
        sys.modules["app.utils.env_checker"] = checker

    def _fake_loader(self, failing=(), error="DLL load failed"):
        def _load(dll_name, dirs=None):
            ok = dll_name not in failing
            return {
                "name": dll_name,
                "ok": ok,
                "path": os.path.join(str(self.tmp), dll_name) if ok else None,
                "error": None if ok else error,
            }
        return _load

    def test_required_dlls_cover_cudnn9_and_cublas12(self):
        required = set(self.mod.REQUIRED_DLLS)
        self.assertIn("cudnn_ops64_9.dll", required)
        self.assertIn("cudnn_cnn64_9.dll", required)
        self.assertIn("cublas64_12.dll", required)

    def test_search_dirs_include_bundled_internal_cudnn_dirs(self):
        """随包目录 _internal/cudnn/bin、_internal/cublas/bin 必须出现在检查列表里。"""
        install = self.tmp / "install"
        (install / "_internal" / "cudnn" / "bin").mkdir(parents=True)
        (install / "_internal" / "cublas" / "bin").mkdir(parents=True)
        self.mod._install_base = lambda: str(install)
        # 恢复真实实现：本用例要验证候选目录枚举（module 属性即 globals，直接指回原函数）
        self.mod.search_dirs = self._real_search_dirs

        dirs = self.mod.search_dirs()
        bundled = {d["path"]: d for d in dirs if d["source"] == "bundled"}
        cudnn_bin = os.path.abspath(str(install / "_internal" / "cudnn" / "bin"))
        cublas_bin = os.path.abspath(str(install / "_internal" / "cublas" / "bin"))
        self.assertIn(cudnn_bin, bundled)
        self.assertIn(cublas_bin, bundled)
        self.assertTrue(bundled[cudnn_bin]["exists"])
        self.assertTrue(bundled[cublas_bin]["exists"])

    def test_precheck_ok_when_required_dlls_present(self):
        self.mod._try_load = self._fake_loader()
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["missing"], [])
        self.assertIn("GPU", result["reason"])

    def test_precheck_reports_missing_dll_and_refuses_gpu(self):
        self.mod._try_load = self._fake_loader(failing=("cudnn_ops64_9.dll",))
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertFalse(result["ok"])
        self.assertIn("cudnn_ops64_9.dll", result["missing"])
        self.assertIn("缺少 CUDA 运行库", result["reason"])
        # 缺失项要带上加载错误，便于用户排查（不是只有名字）
        self.assertIn("cudnn_ops64_9.dll", result["load_errors"])

    def test_precheck_refuses_gpu_without_cuda_device(self):
        self._set_cuda_available(False)
        self.mod._try_load = self._fake_loader()
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertFalse(result["ok"])
        self.assertIn("未检测到 NVIDIA GPU", result["reason"])

    def test_optional_dlls_do_not_block_gpu(self):
        self.mod._try_load = self._fake_loader(
            failing=("cudnn64_9.dll", "cublasLt64_12.dll", "cudart64_12.dll")
        )
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertTrue(result["ok"])
        self.assertIn("cudnn64_9.dll", result["optional_missing"])
        self.assertEqual(result["missing"], [])

    def test_non_windows_skips_dll_check(self):
        self.mod._is_windows = lambda: False
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertTrue(result["ok"])
        self.assertFalse(result["dll_check_supported"])
        self.assertIn("非 Windows", result["reason"])

    def test_dll_only_mode_never_imports_ctranslate2(self):
        """默认（include_ctranslate2=False）主进程只查 DLL，不碰 ctranslate2 / torch。

        这是「探测必须在子进程里跑」的前提：主进程加载显卡库正是 0xC0000409 的来源。
        """
        calls = {"n": 0}
        checker = types.ModuleType("app.utils.env_checker")

        def _count():
            calls["n"] += 1
            return True

        checker.is_cuda_available = _count
        checker.is_torch_installed = lambda: False
        sys.modules["app.utils.env_checker"] = checker

        self.mod._try_load = self._fake_loader()
        result = self.mod.precheck(use_cache=False)

        self.assertEqual(calls["n"], 0)
        self.assertFalse(result["ok"])
        self.assertFalse(result["cuda_available"])
        self.assertEqual(result["missing"], [])
        self.assertIn("CPU", result["reason"])

    def test_precheck_swallows_unexpected_errors(self):
        """预检自身异常必须收敛成「不可用」，不能冒泡成新的崩溃源。"""
        def boom(dll_name, dirs=None):
            raise RuntimeError("ctypes 炸了")

        self.mod._try_load = boom
        result = self.mod.precheck(use_cache=False, include_ctranslate2=True)
        self.assertFalse(result["ok"])
        self.assertIn("CPU", result["reason"])


if __name__ == "__main__":
    unittest.main()
