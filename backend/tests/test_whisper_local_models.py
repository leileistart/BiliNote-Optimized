"""Unit tests for app.transcriber.whisper_local_models（本地 whisper 模型目录扫描）。

覆盖三件真实用户会踩的事：
  1) 目录名不规范（`whisper-base` / `faster-whisper-large-v3-turbo-ct2` / HF cache 布局）
     也要能识别成 `base` / `large-v3-turbo`；
  2) 没有 model.bin 的目录不能算「已就绪」，但要在列表里报出来便于排查；
  3) 检测到有效本地模型时，模型名解析必须指向本地目录（从而彻底不触发下载），
     本地目录被删掉后要能退回原来的 HF repo_id。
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
from pathlib import Path

ROOT = pathlib.Path(__file__).resolve().parents[1]
TRANS_DIR = ROOT / "app" / "transcriber"


def _load_by_path(mod_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def _load_isolated():
    """兜底加载：整套测试一起跑时，其它用例会把 sys.modules["app"] 换成非 package 的 stub
    （test_universal_gpt_budget._install_real_modules），此时按文件路径加载本模块，
    避免被别人的 stub 连坐。只做「补充注册」，不改动别人已放进去的模块。"""
    app_pkg = sys.modules.get("app") or types.ModuleType("app")
    if not getattr(app_pkg, "__path__", None):
        app_pkg.__path__ = []
    sys.modules.setdefault("app", app_pkg)

    utils_pkg = sys.modules.get("app.utils") or types.ModuleType("app.utils")
    if not getattr(utils_pkg, "__path__", None):
        utils_pkg.__path__ = []
    sys.modules.setdefault("app.utils", utils_pkg)

    if not hasattr(sys.modules.get("app.utils.logger"), "get_logger"):
        logger_mod = types.ModuleType("app.utils.logger")
        logger_mod.get_logger = lambda name=None: logging.getLogger(name or "test")
        sys.modules["app.utils.logger"] = logger_mod

    if not hasattr(sys.modules.get("app.utils.path_helper"), "get_model_dir"):
        path_helper = types.ModuleType("app.utils.path_helper")
        path_helper.get_model_dir = lambda subdir="whisper": os.path.join(
            tempfile.gettempdir(), "bilinote-models", subdir
        )
        sys.modules["app.utils.path_helper"] = path_helper

    trans_pkg = types.ModuleType("app.transcriber")
    trans_pkg.__path__ = [str(TRANS_DIR)]
    sys.modules["app.transcriber"] = trans_pkg
    setattr(app_pkg, "transcriber", trans_pkg)

    whisper_models = _load_by_path(
        "app.transcriber.whisper_models", TRANS_DIR / "whisper_models.py"
    )
    setattr(trans_pkg, "whisper_models", whisper_models)
    local_models = _load_by_path(
        "app.transcriber.whisper_local_models", TRANS_DIR / "whisper_local_models.py"
    )
    setattr(trans_pkg, "whisper_local_models", local_models)
    return local_models, whisper_models.WhisperModelRegistry


try:  # 正常情况（单独跑本文件 / 依赖齐全）：走真实包
    from app.transcriber import whisper_local_models as lm
    from app.transcriber.whisper_models import WhisperModelRegistry
except Exception:  # pragma: no cover - 仅整套跑且被 stub 污染时走到
    lm, WhisperModelRegistry = _load_isolated()


def _write(path: Path, content: bytes = b"\0" * 16) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


class TestNormalizeModelName(unittest.TestCase):
    def test_common_folder_names(self):
        cases = {
            "whisper-base": "base",
            "whisper-large-v3-turbo": "large-v3-turbo",
            "whisper-large-v3": "large-v3",
            "faster-whisper-large-v3-turbo-ct2": "large-v3-turbo",
            "models--Systran--faster-whisper-base": "base",
            "models--deepdml--faster-whisper-large-v3-turbo-ct2": "large-v3-turbo",
            "whisper_tiny": "tiny",
            "Whisper-Base": "base",
            # 认不出来的名字原样保留（当作自定义模型名，仍然可用）
            "whisper-tiny.en": "tiny.en",
            "my-finetune": "my-finetune",
        }
        for raw, expected in cases.items():
            self.assertEqual(lm.normalize_model_name(raw), expected, f"raw={raw}")

    def test_known_sizes(self):
        self.assertTrue(lm.is_known_size("whisper-base"))
        self.assertTrue(lm.is_known_size("large-v3-turbo"))
        self.assertFalse(lm.is_known_size("my-finetune"))

    def test_path_like_input_uses_basename(self):
        self.assertEqual(lm.normalize_model_name(r"D:\BiliNote\backend\models\whisper\whisper-base"), "base")
        self.assertEqual(lm.normalize_model_name("models/whisper/whisper-large-v3-turbo/"), "large-v3-turbo")


class _LocalModelsCase(unittest.TestCase):
    """把默认目录 / 配置 / 环境变量全部隔离到临时目录。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.default_root = self.base / "default-whisper"
        self.default_root.mkdir()

        self._orig_default = lm.get_default_dir
        lm.get_default_dir = lambda: str(self.default_root)

        self._orig_cfg_env = os.environ.get("WHISPER_LOCAL_MODELS_CONFIG")
        os.environ["WHISPER_LOCAL_MODELS_CONFIG"] = str(self.base / "whisper_local_models.json")

        self._orig_dir_env = os.environ.get(lm.ENV_VAR)
        os.environ.pop(lm.ENV_VAR, None)

        lm.clear_cache()

    def tearDown(self):
        lm.get_default_dir = self._orig_default
        if self._orig_cfg_env is None:
            os.environ.pop("WHISPER_LOCAL_MODELS_CONFIG", None)
        else:
            os.environ["WHISPER_LOCAL_MODELS_CONFIG"] = self._orig_cfg_env
        if self._orig_dir_env is None:
            os.environ.pop(lm.ENV_VAR, None)
        else:
            os.environ[lm.ENV_VAR] = self._orig_dir_env
        lm.clear_cache()
        self.tmp.cleanup()


class TestScan(_LocalModelsCase):
    def test_detects_prefixed_folder_names(self):
        # 用户真实目录结构：<root>/whisper-base/model.bin、<root>/whisper-large-v3-turbo/model.bin
        _write(self.default_root / "whisper-base" / "model.bin", b"\0" * (2 * 1024 * 1024))
        _write(self.default_root / "whisper-base" / "config.json", b"{}")
        _write(self.default_root / "whisper-large-v3-turbo" / "model.bin")

        snap = lm.snapshot()
        by_name = {m["name"]: m for m in snap["models"]}
        self.assertIn("base", by_name)
        self.assertIn("large-v3-turbo", by_name)
        self.assertTrue(by_name["base"]["complete"])
        self.assertEqual(Path(by_name["base"]["path"]).name, "whisper-base")
        self.assertEqual(by_name["base"]["source"], "local")
        self.assertGreater(by_name["base"]["size_mb"], 0)
        # 解析出来的就是本地目录本身 → faster-whisper 走 os.path.isdir 分支，不会下载
        self.assertEqual(snap["resolved"]["base"], str(self.default_root / "whisper-base"))

    def test_incomplete_folder_reported_but_not_resolved(self):
        _write(self.default_root / "whisper-small" / "config.json", b"{}")

        snap = lm.snapshot()
        by_name = {m["name"]: m for m in snap["models"]}
        self.assertIn("small", by_name)
        self.assertFalse(by_name["small"]["complete"])
        self.assertNotIn("small", snap["resolved"])
        self.assertIsNone(lm.resolve_local_model("small"))

    def test_hf_cache_layout(self):
        _write(
            self.default_root
            / "models--Systran--faster-whisper-tiny"
            / "snapshots"
            / "abc123"
            / "model.bin",
        )
        snap = lm.snapshot()
        by_name = {m["name"]: m for m in snap["models"]}
        self.assertEqual(by_name["tiny"]["source"], "hf_cache")
        self.assertTrue(by_name["tiny"]["complete"])
        self.assertTrue(by_name["tiny"]["path"].endswith(os.path.join("snapshots", "abc123")))

    def test_root_itself_can_be_a_model_dir(self):
        # 用户把「本地模型目录」直接指到某个模型文件夹
        model_dir = self.base / "whisper-base"
        _write(model_dir / "model.bin")

        snap = lm.set_configured_dir(str(model_dir))
        self.assertEqual(snap["configured_dir"], str(model_dir))
        self.assertIn("base", snap["resolved"])

    def test_env_dir_is_scanned(self):
        env_root = self.base / "env-whisper"
        _write(env_root / "whisper-tiny" / "model.bin")
        os.environ[lm.ENV_VAR] = str(env_root)
        lm.clear_cache()

        self.assertIn(str(env_root), lm.search_dirs())
        self.assertEqual(lm.resolve_local_model("tiny"), str(env_root / "whisper-tiny"))


class TestConfiguredDir(_LocalModelsCase):
    def test_save_persists_and_resolves(self):
        custom_root = self.base / "my-models"
        _write(custom_root / "my-finetune" / "model.bin")

        snap = lm.set_configured_dir(str(custom_root))
        self.assertEqual(snap["configured_dir"], str(custom_root))
        self.assertEqual(snap["effective_dir"], str(custom_root))
        self.assertIn(str(custom_root), [d["path"] for d in snap["search_dirs"]])
        self.assertTrue(all(d["exists"] for d in snap["search_dirs"] if d["path"] == str(custom_root)))

        saved = json.loads((self.base / "whisper_local_models.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["model_dir"], str(custom_root))

        # 非标准命名也能被解析到本地目录
        self.assertEqual(lm.resolve_local_model("my-finetune"), str(custom_root / "my-finetune"))

    def test_empty_clears_override(self):
        custom_root = self.base / "my-models"
        custom_root.mkdir()
        lm.set_configured_dir(str(custom_root))
        snap = lm.set_configured_dir("  ")
        self.assertEqual(snap["configured_dir"], "")
        self.assertEqual(snap["effective_dir"], str(self.default_root))

    def test_missing_dir_rejected(self):
        with self.assertRaises(ValueError):
            lm.set_configured_dir(str(self.base / "does-not-exist"))


class TestRegistryPrefersLocal(_LocalModelsCase):
    def setUp(self):
        super().setUp()
        self.reg = WhisperModelRegistry(filepath=str(self.base / "whisper_models.json"))

    def test_local_dir_wins_over_builtin_repo(self):
        self.assertEqual(self.reg.resolve("base"), "Systran/faster-whisper-base")

        local = self.default_root / "whisper-base"
        _write(local / "model.bin")
        lm.clear_cache()

        # 命中本地有效模型 → 返回目录（不再下载）
        self.assertEqual(self.reg.resolve("base"), str(local))
        # 用「未归一化」的名字问也能命中
        self.assertEqual(self.reg.resolve("whisper-base"), str(local))

    def test_deleted_local_dir_falls_back_to_repo(self):
        local = self.default_root / "whisper-base"
        _write(local / "model.bin")
        lm.clear_cache()
        self.assertEqual(self.reg.resolve("base"), str(local))

        (local / "model.bin").unlink()
        lm.clear_cache()
        self.assertEqual(self.reg.resolve("base"), "Systran/faster-whisper-base")

    def test_custom_named_local_model_is_visible_and_known(self):
        _write(self.default_root / "my-finetune" / "model.bin")
        lm.clear_cache()

        self.assertIn("my-finetune", self.reg.visible_model_names())
        self.assertTrue(self.reg.is_known("my-finetune"))


class TestDownloadSkippedWhenLocalModelReady(_LocalModelsCase):
    """回归：本地已有有效模型时，触发下载不应再联网。"""

    def setUp(self):
        super().setUp()
        try:
            from app.routers import config as config_router
            from app.transcriber import model_download_state as dl_state
        except Exception as e:  # 缺 fastapi 等依赖时跳过
            self.skipTest(f"app.routers.config 不可导入: {e}")
        self.config_router = config_router
        self.dl_state = dl_state
        dl_state._status.clear()
        dl_state._errors.clear()

    def tearDown(self):
        self.dl_state._status.clear()
        self.dl_state._errors.clear()
        super().tearDown()

    def test_download_marks_done_without_network(self):
        import sys
        import types

        called = {"snapshot_download": 0}

        def _boom(*args, **kwargs):
            called["snapshot_download"] += 1
            raise AssertionError("本地模型已就绪，不应触发 HuggingFace 下载")

        fake = types.ModuleType("huggingface_hub")
        fake.snapshot_download = _boom
        orig = sys.modules.get("huggingface_hub")
        sys.modules["huggingface_hub"] = fake
        try:
            _write(self.default_root / "whisper-base" / "model.bin")
            lm.clear_cache()

            self.config_router._do_download_whisper("base")

            self.assertEqual(called["snapshot_download"], 0)
            self.assertTrue(self.config_router._check_whisper_model_exists("base"))
            self.assertEqual(self.dl_state.get_status("base"), self.dl_state.DONE)
        finally:
            if orig is None:
                sys.modules.pop("huggingface_hub", None)
            else:
                sys.modules["huggingface_hub"] = orig


class TestExtraSearchDirs(_LocalModelsCase):
    """回归：2.5.0 用户把模型放在安装目录的 backend/models/whisper 却显示「未下载」。

    默认扫描目录必须覆盖：安装目录下 models/whisper、backend/models/whisper，
    以及 %APPDATA% / %LOCALAPPDATA% 下的 BiliNote/models/whisper。
    """

    def setUp(self):
        super().setUp()
        self.install = self.base / "install"
        self.install.mkdir()
        self._orig_install = lm._install_dir
        lm._install_dir = lambda: str(self.install)
        self._orig_appdata = os.environ.get("APPDATA")
        self._orig_localappdata = os.environ.get("LOCALAPPDATA")
        os.environ["APPDATA"] = str(self.base / "appdata")
        os.environ["LOCALAPPDATA"] = str(self.base / "localappdata")
        lm.clear_cache()

    def tearDown(self):
        lm._install_dir = self._orig_install
        for key, value in (("APPDATA", self._orig_appdata), ("LOCALAPPDATA", self._orig_localappdata)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        super().tearDown()

    def test_install_and_appdata_dirs_are_scanned(self):
        dirs = lm.extra_search_dirs()
        self.assertIn(os.path.join(str(self.install), "models", "whisper"), dirs)
        self.assertIn(os.path.join(str(self.install), "backend", "models", "whisper"), dirs)
        self.assertIn(os.path.join(str(self.base / "appdata"), "BiliNote", "models", "whisper"), dirs)
        self.assertIn(os.path.join(str(self.base / "localappdata"), "BiliNote", "models", "whisper"), dirs)

    def test_model_in_install_backend_dir_is_resolved(self):
        # 用户真实布局：<安装目录>/backend/models/whisper/whisper-large-v3-turbo/model.bin
        _write(self.install / "backend" / "models" / "whisper" / "whisper-large-v3-turbo" / "model.bin")
        _write(self.install / "models" / "whisper" / "whisper-base" / "model.bin")
        lm.clear_cache()

        self.assertEqual(
            lm.resolve_local_model("base"),
            str(self.install / "models" / "whisper" / "whisper-base"),
        )
        self.assertEqual(
            lm.resolve_local_model("large-v3-turbo"),
            str(self.install / "backend" / "models" / "whisper" / "whisper-large-v3-turbo"),
        )


if __name__ == "__main__":
    unittest.main()
