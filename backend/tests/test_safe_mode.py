"""safe_mode（崩溃会话标记 / 安全模式 / GPU 7 天冷却）的离线单测。

对应「客户端配置检测 P0」第 3 条：上次原生崩溃或被强杀后，下次启动自动 CPU + tiny，
显示横幅，用户可手动重新启用 GPU。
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
MODULE_PATH = ROOT / "app" / "utils" / "safe_mode.py"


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

    # path_helper 只在 state_dir() 里用；这里给个临时目录即可
    path_mod = types.ModuleType("app.utils.path_helper")
    path_mod.get_data_dir = lambda: tempfile.mkdtemp(prefix="bilinote-data-")
    sys.modules["app.utils.path_helper"] = path_mod


def _load_module():
    _ensure_stubs()
    spec = importlib.util.spec_from_file_location("safe_mode_under_test", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["safe_mode_under_test"] = module
    spec.loader.exec_module(module)
    return module


class SafeModeTest(unittest.TestCase):
    def setUp(self):
        self.mod = _load_module()
        self.tmp = tempfile.mkdtemp(prefix="bilinote-safe-mode-")
        self._old_state = os.environ.get("BILINOTE_STATE_DIR")
        self._old_disable = os.environ.get("BILINOTE_DISABLE_SAFE_MODE")
        os.environ["BILINOTE_STATE_DIR"] = self.tmp
        os.environ.pop("BILINOTE_DISABLE_SAFE_MODE", None)

    def tearDown(self):
        for key, value in (
            ("BILINOTE_STATE_DIR", self._old_state),
            ("BILINOTE_DISABLE_SAFE_MODE", self._old_disable),
        ):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_first_start_has_no_safe_mode(self):
        status = self.mod.begin_session()
        self.assertFalse(status["active"])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, self.mod.SESSION_FILE)))

    def test_normal_exit_does_not_trigger_safe_mode(self):
        self.mod.begin_session()
        self.mod.end_session("test")
        self.assertFalse(os.path.isfile(os.path.join(self.tmp, self.mod.SESSION_FILE)))

        status = self.mod.begin_session()
        self.assertFalse(status["active"])
        self.assertFalse(status["crash_detected"])

    def test_leftover_session_marker_activates_safe_mode(self):
        # 模拟上次原生崩溃：留下未 graceful 的会话标记
        self.mod._write_json(
            self.mod.SESSION_FILE,
            {"pid": 999999, "started_at": "2026-12-01 10:00:00", "graceful": False, "exit_code": -1073740791},
        )

        status = self.mod.begin_session()
        self.assertTrue(status["active"])
        self.assertTrue(status["crash_detected"])
        self.assertEqual(status["model_size"], "tiny")
        self.assertEqual(status["device"], "cpu")
        self.assertIn("未正常退出", status["reason"])
        self.assertIn("-1073740791", status["reason"])
        self.assertEqual(status["crash_count"], 1)

    def test_mark_graceful_before_kill_prevents_false_positive(self):
        # 桌面端退出流程：先 POST session_end，再 taskkill
        self.mod.begin_session()
        self.mod.mark_graceful("desktop shutdown hook")
        status = self.mod.begin_session()
        self.assertFalse(status["active"])

    def test_disable_env_skips_auto_safe_mode(self):
        self.mod._write_json(self.mod.SESSION_FILE, {"pid": 1, "graceful": False})
        os.environ["BILINOTE_DISABLE_SAFE_MODE"] = "1"

        status = self.mod.begin_session()
        self.assertFalse(status["active"])
        self.assertTrue(status["disabled_by_env"])

    def test_deactivate_clears_safe_mode_and_cooldown(self):
        self.mod.activate("手动测试")
        self.mod.record_gpu_failure("GPU 加载失败")
        self.assertTrue(self.mod.is_active())
        self.assertTrue(self.mod.gpu_cooldown()["active"])

        self.mod.deactivate()
        self.assertFalse(self.mod.is_active())
        self.assertFalse(self.mod.gpu_cooldown()["active"])

    def test_gpu_cooldown_lasts_seven_days(self):
        self.mod.record_gpu_failure("cuDNN 崩溃", duration_days=7)
        cooldown = self.mod.gpu_cooldown()
        self.assertTrue(cooldown["active"])
        self.assertEqual(cooldown["remaining_days"] > 6.9, True)
        self.assertIn("cuDNN", cooldown["reason"])

    def test_expired_cooldown_is_inactive(self):
        self.mod.record_gpu_failure("旧失败", duration_days=0)
        self.assertFalse(self.mod.gpu_cooldown()["active"])

    def test_corrupted_state_file_is_tolerated(self):
        with open(os.path.join(self.tmp, self.mod.SAFE_FILE), "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertFalse(self.mod.is_active())
        status = self.mod.begin_session()
        self.assertIn("active", status)


if __name__ == "__main__":
    unittest.main()
