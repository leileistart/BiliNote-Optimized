"""ffmpeg_helper 的离线单测：探测顺序、随包目录、真实路径返回。

2.5.0 用户反馈「升级后部署监控显示 FFmpeg 未安装」，三个可能的原因都在这里覆盖：
  1) 只认系统 PATH，不看安装目录里的随包 ffmpeg；
  2) FFMPEG_BIN_PATH 只当目录处理，用户填完整 exe 路径就当没配；
  3) 状态接口只回 available，没有真实路径，用户无法自查到底用了哪个 exe。
"""
import importlib.util
import logging
import os
import pathlib
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = pathlib.Path(__file__).resolve().parents[1]
HELPER_PATH = ROOT / "ffmpeg_helper.py"


def _load_helper():
    """按文件路径加载，避免整套测试里其它用例替换 sys.modules["app"] 造成串味。"""
    # dotenv 不是单测必需品：真实项目依赖它，但这里 stub 掉避免引入额外依赖
    if "dotenv" not in sys.modules:
        dotenv = types.ModuleType("dotenv")
        dotenv.load_dotenv = lambda *args, **kwargs: None
        sys.modules["dotenv"] = dotenv

    if not hasattr(sys.modules.get("app.utils.logger"), "get_logger"):
        app_pkg = sys.modules.get("app") or types.ModuleType("app")
        if not getattr(app_pkg, "__path__", None):
            app_pkg.__path__ = []
        sys.modules.setdefault("app", app_pkg)
        utils_pkg = sys.modules.get("app.utils") or types.ModuleType("app.utils")
        if not getattr(utils_pkg, "__path__", None):
            utils_pkg.__path__ = []
        sys.modules.setdefault("app.utils", utils_pkg)
        logger_mod = types.ModuleType("app.utils.logger")
        logger_mod.get_logger = lambda name=None: logging.getLogger(name or "test")
        sys.modules["app.utils.logger"] = logger_mod

    spec = importlib.util.spec_from_file_location("ffmpeg_helper_under_test", HELPER_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_fake_ffmpeg(path: Path, exit_code: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "#!/bin/sh\n"
        f"exit {exit_code}\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


class FfmpegHelperTest(unittest.TestCase):
    def setUp(self):
        self.helper = _load_helper()
        self.tmp = Path(tempfile.mkdtemp(prefix="pageboy-ffmpeg-"))
        self._old_env = os.environ.get("FFMPEG_BIN_PATH")
        self._old_path = os.environ.get("PATH", "")
        # 把 PATH 清空，确保「找到」只能来自被测的候选目录
        os.environ["PATH"] = str(self.tmp / "empty-path")
        os.environ.pop("FFMPEG_BIN_PATH", None)
        self.helper._exe_base_dir = lambda: str(self.tmp / "install")
        self.helper._common_install_dirs = lambda: []
        # Windows 下写出的 #!/bin/sh 脚本无法被 CreateProcess 执行，
        # 这里按假脚本里的 exit code 替身 _probe，保留「坏文件不算可用」的断言。
        self._real_probe = self.helper._probe
        self.helper._probe = self._probe_fake_binary

    def _probe_fake_binary(self, path: str) -> bool:
        try:
            content = Path(path).read_text(encoding="utf-8")
        except OSError:
            return False
        return "exit 0" in content

    def tearDown(self):
        self.helper._probe = self._real_probe
        if self._old_env is None:
            os.environ.pop("FFMPEG_BIN_PATH", None)
        else:
            os.environ["FFMPEG_BIN_PATH"] = self._old_env
        os.environ["PATH"] = self._old_path

    def test_bundled_ffmpeg_in_install_dir_is_detected(self):
        """随包目录 <安装目录>/ffmpeg/ffmpeg 要被识别，并回报 bundled 来源。"""
        exe = self.tmp / "install" / "ffmpeg" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(exe)

        status = self.helper.get_ffmpeg_status()
        self.assertTrue(status["available"])
        self.assertEqual(status["source"], "bundled")
        self.assertEqual(Path(status["path"]).resolve(), exe.resolve())

    def test_bundled_ffmpeg_in_internal_dir_is_detected(self):
        """CI 把 ffmpeg 放在 _internal/ffmpeg，不能被漏掉。"""
        exe = self.tmp / "install" / "_internal" / "ffmpeg" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(exe)

        status = self.helper.get_ffmpeg_status()
        self.assertTrue(status["available"])
        self.assertEqual(Path(status["path"]).resolve(), exe.resolve())

    def test_env_var_accepts_full_exe_path(self):
        """FFMPEG_BIN_PATH 允许直接写 ffmpeg 可执行文件全路径（不只是目录）。"""
        exe = self.tmp / "custom" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(exe)
        os.environ["FFMPEG_BIN_PATH"] = str(exe)

        status = self.helper.get_ffmpeg_status()
        self.assertTrue(status["available"])
        self.assertEqual(status["source"], "env")
        self.assertEqual(Path(status["path"]).resolve(), exe.resolve())

    def test_env_var_takes_priority_over_bundled(self):
        """显式配置优先于随包目录（保留用户自定义能力）。"""
        env_exe = self.tmp / "custom" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(env_exe)
        bundled_exe = self.tmp / "install" / "ffmpeg" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(bundled_exe)
        os.environ["FFMPEG_BIN_PATH"] = str(env_exe.parent)

        status = self.helper.get_ffmpeg_status()
        self.assertEqual(Path(status["path"]).resolve(), env_exe.resolve())

    def test_broken_binary_is_not_reported_available(self):
        """文件存在但跑不起来（缺依赖/半截下载）不能算可用。"""
        exe = self.tmp / "install" / "ffmpeg" / self.helper.ffmpeg_bin_name()
        _write_fake_ffmpeg(exe, exit_code=1)

        status = self.helper.get_ffmpeg_status()
        self.assertFalse(status["available"])
        self.assertIsNone(status["path"])
        self.assertIn(str(exe), status["checked_paths"])

    def test_ensure_raises_with_actionable_chinese_message(self):
        with self.assertRaises(EnvironmentError) as ctx:
            self.helper.ensure_ffmpeg_or_raise()
        self.assertIn("未检测到 ffmpeg", str(ctx.exception))
        self.assertIn("安装目录", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
