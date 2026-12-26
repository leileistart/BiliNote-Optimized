"""gpu_pack（GPU 加速包检测 + manifest 占位）的离线单测。

本期只做检测与入口，不构建安装包、不随主包分发；这里验证：
  1) 能读到占位 manifest；
  2) 随包目录里 DLL 齐全 → installed=True；
  3) 缺 DLL → installed=False 且列出缺失项；
  4) 无论读文件出什么问题都不抛异常（设置页每次打开都会调用）。
"""
import importlib.util
import json
import logging
import os
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "app" / "services" / "gpu_pack.py"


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


def _load_module():
    _ensure_stubs()
    spec = importlib.util.spec_from_file_location("gpu_pack_under_test", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["gpu_pack_under_test"] = module
    spec.loader.exec_module(module)
    return module


class GpuPackTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_module()
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="pageboy-gpu-pack-"))
        self.mod.install_base = lambda: str(self.tmp)
        self.mod.BACKEND_DIR = str(self.tmp)

    def _write_manifest(self, data):
        pack_dir = self.tmp / "gpu_pack"
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / "manifest.json").write_text(json.dumps(data), encoding="utf-8")

    def _touch_dll(self, subdir, name):
        path = self.tmp / subdir
        path.mkdir(parents=True, exist_ok=True)
        (path / name).write_bytes(b"stub")

    def test_status_without_manifest_is_placeholder(self):
        status = self.mod.status()
        self.assertFalse(status["manifest_found"])
        self.assertFalse(status["installed"])
        self.assertIsNone(status["download_url"])
        self.assertIn("本期", status["note"])

    def test_manifest_is_loaded(self):
        self._write_manifest({
            "id": "pageboy-gpu-runtime",
            "version": "0.0.0-placeholder",
            "status": "placeholder",
            "files": [{"name": "cudnn_ops64_9.dll", "target": "cudnn"}],
            "download": None,
        })
        status = self.mod.status()
        self.assertTrue(status["manifest_found"])
        self.assertEqual(status["version"], "0.0.0-placeholder")
        self.assertEqual(status["missing"], ["cudnn_ops64_9.dll"])

    def test_installed_when_declared_dlls_present(self):
        self._write_manifest({
            "files": [
                {"name": "cudnn_ops64_9.dll", "target": "cudnn"},
                {"name": "cudnn_cnn64_9.dll", "target": "cudnn"},
                {"name": "cublas64_12.dll", "target": "cublas"},
            ],
            "install": {"targets": {"cudnn": "_internal/cudnn/bin", "cublas": "_internal/cublas/bin"}},
        })
        self._touch_dll(os.path.join("_internal", "cudnn", "bin"), "cudnn_ops64_9.dll")
        self._touch_dll(os.path.join("_internal", "cudnn", "bin"), "cudnn_cnn64_9.dll")
        self._touch_dll(os.path.join("_internal", "cublas", "bin"), "cublas64_12.dll")

        status = self.mod.status()
        self.assertTrue(status["installed"])
        self.assertEqual(status["missing"], [])
        self.assertEqual(len(status["present"]), 3)

    def test_partially_installed_reports_missing(self):
        self._write_manifest({
            "files": [
                {"name": "cudnn_ops64_9.dll", "target": "cudnn"},
                {"name": "cublas64_12.dll", "target": "cublas"},
            ],
        })
        self._touch_dll(os.path.join("_internal", "cudnn", "bin"), "cudnn_ops64_9.dll")

        status = self.mod.status()
        self.assertFalse(status["installed"])
        self.assertEqual(status["missing"], ["cublas64_12.dll"])

    def test_corrupted_manifest_does_not_raise(self):
        pack_dir = self.tmp / "gpu_pack"
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / "manifest.json").write_text("{oops", encoding="utf-8")

        status = self.mod.status()
        self.assertFalse(status["manifest_found"])
        self.assertIn("missing", status)

    def test_default_manifest_ships_with_backend(self):
        """仓库里的随包 manifest 必须能被真实路径读到（/system_capabilities 会展示它）。"""
        self.mod.BACKEND_DIR = str(ROOT)
        self.mod.install_base = lambda: str(ROOT)
        # install_base 指向 backend/ 时优先读 backend/gpu_pack/manifest.json
        status = self.mod.status()
        self.assertTrue(status["manifest_found"])
        self.assertEqual(status["status"], "bundled")
        self.assertEqual(status["id"], "pageboy-gpu-runtime")
        self.assertIn("cudart64_12.dll", status["missing"])
        self.assertIn("cudnn_ops64_9.dll", status["missing"])


if __name__ == "__main__":
    unittest.main()
