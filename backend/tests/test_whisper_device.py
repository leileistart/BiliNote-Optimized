"""whisper_device（WHISPER_DEVICE=auto|cpu|cuda）与 WhisperTranscriber 设备选择的单测。

对应 2.5.0 P0：Windows 缺 cuDNN 时日志显示「CUDA 启用，使用 GPU」，第一次转写
后端直接退出（0xC0000409）。要求：
  1) 缺 DLL → 自动回退 CPU（不崩）；
  2) DLL 齐全 → 用 GPU；
  3) WHISPER_DEVICE=cuda 强制但缺 DLL → 抛中文错误（任务失败但进程存活）；
  4) 状态接口拿到的是「实际设备 + 预检结果」，而不是只看 GPU 是否被探测到。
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
CUDA_PATH = ROOT / "app" / "utils" / "cuda_runtime.py"
DEVICE_PATH = ROOT / "app" / "transcriber" / "whisper_device.py"
WHISPER_PATH = ROOT / "app" / "transcriber" / "whisper.py"


class _FakeWhisperModel:
    """替身：只记录构造参数，验证设备确实被传给了 ctranslate2。"""
    last_kwargs = None

    def __init__(self, **kwargs):
        _FakeWhisperModel.last_kwargs = kwargs


def _module(name, **attrs):
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    return mod


def _load_by_path(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class WhisperDeviceTest(unittest.TestCase):
    def setUp(self):
        self._saved = {}
        self.tmp = tempfile.mkdtemp(prefix="bilinote-whisper-device-")
        self._old_mode = os.environ.get("WHISPER_DEVICE")
        os.environ.pop("WHISPER_DEVICE", None)
        _FakeWhisperModel.last_kwargs = None

        self._install_stub_packages()
        self.cuda = _load_by_path("app.utils.cuda_runtime", CUDA_PATH)
        self.device_mod = _load_by_path("app.transcriber.whisper_device", DEVICE_PATH)
        self.whisper_mod = _load_by_path("whisper_under_test", WHISPER_PATH)

    def tearDown(self):
        if self._old_mode is None:
            os.environ.pop("WHISPER_DEVICE", None)
        else:
            os.environ["WHISPER_DEVICE"] = self._old_mode
        for name, old in self._saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old

    # ---------------------------------------------------------------- stubs

    def _register(self, name, module):
        self._saved.setdefault(name, sys.modules.get(name))
        sys.modules[name] = module

    def _install_stub_packages(self):
        """whisper.py 依赖一堆重模块，单测里全部替换掉（不装 faster-whisper 也能跑）。"""
        self.safe_state = {"active": False, "reason": "", "crash_count": 0}
        self.cooldown_state = {"active": False, "until": None, "remaining_days": 0, "reason": "", "recorded_at": None}
        self.recorded_failures = []
        self._register("app", _module("app", __path__=[]))
        self._register("app.utils", _module("app.utils", __path__=[]))
        self._register(
            "app.utils.logger",
            _module("app.utils.logger", get_logger=lambda name=None: logging.getLogger(name or "test")),
        )
        # 安全模式 / 系统能力探测：设备解析会读这两处状态
        self._register(
            "app.utils.safe_mode",
            _module(
                "app.utils.safe_mode",
                SAFE_MODE_MODEL_SIZE="tiny",
                status=lambda: dict(self.safe_state),
                gpu_cooldown=lambda: dict(self.cooldown_state),
                record_gpu_failure=lambda reason, **kw: self.recorded_failures.append(reason) or {},
                clear_gpu_failure=lambda: None,
                deactivate=lambda *a, **k: {},
            ),
        )
        self._register(
            "app.utils.system_capabilities",
            _module(
                "app.utils.system_capabilities",
                SCHEMA_VERSION=1,
                probe=lambda force=False: {},
                clear_cache=lambda: None,
                recommendation=lambda caps=None: {"model_size": "base", "device": "cpu", "confirmed": False},
            ),
        )
        self._register("app.transcriber", _module("app.transcriber", __path__=[]))
        self._register(
            "app.transcriber.base",
            _module("app.transcriber.base", Transcriber=type("Transcriber", (), {})),
        )
        self._register(
            "app.transcriber.whisper_models",
            _module(
                "app.transcriber.whisper_models",
                resolve_whisper_model=lambda size: size,
                is_local_target=lambda target: False,
                hf_cache_dirname=lambda target: f"models--stub--{target}",
            ),
        )
        self._register(
            "app.transcriber.whisper_local_models",
            _module("app.transcriber.whisper_local_models", get_effective_dir=lambda: self.tmp),
        )
        self._register("app.decorators", _module("app.decorators", __path__=[]))
        self._register(
            "app.decorators.timeit",
            _module("app.decorators.timeit", timeit=lambda func: func),
        )
        self._register("app.models", _module("app.models", __path__=[]))
        self._register(
            "app.models.transcriber_model",
            _module(
                "app.models.transcriber_model",
                TranscriptSegment=type("TranscriptSegment", (), {}),
                TranscriptResult=type("TranscriptResult", (), {}),
            ),
        )
        self._register("faster_whisper", _module("faster_whisper", WhisperModel=_FakeWhisperModel))
        self._register(
            "events",
            _module("events", transcription_finished=types.SimpleNamespace(send=lambda payload: None)),
        )

    def _probe(self, ok, missing=(), cuda_available=True, reason=None):
        """构造与 cuda_runtime.precheck 同构的探测结果。"""
        missing = list(missing)
        if reason is None:
            if missing:
                reason = f"缺少 CUDA 运行库：{'、'.join(missing)}；为避免 ctranslate2 在原生层崩溃，本次改用 CPU 转写"
            elif ok:
                reason = "cuDNN 9 / cuBLAS 12 运行库齐全，使用 GPU 加速"
            else:
                reason = "未检测到 NVIDIA GPU（ctranslate2 CUDA 设备数为 0），使用 CPU 转写"
        return {
            "platform": "windows",
            "dll_check_supported": True,
            "cuda_available": cuda_available,
            "ok": ok,
            "missing": missing,
            "optional_missing": [],
            "loaded": [],
            "search_dirs": [
                {"path": r"C:\BiliNote\_internal\cudnn\bin", "source": "bundled", "exists": True},
            ],
            "reason": reason,
            "checked_at": "2026-12-16 10:00:00",
        }

    def _use_probe(self, probe):
        """让 resolve_device 的默认预检返回指定结果。"""
        self.device_mod.cuda_precheck = lambda use_cache=True: probe

    # ---------------------------------------------------------------- 设备解析

    def test_auto_falls_back_to_cpu_when_dll_missing(self):
        probe = self._probe(ok=False, missing=["cudnn_ops64_9.dll", "cublas64_12.dll"])
        self._use_probe(probe)

        resolved = self.device_mod.resolve_device("auto")
        self.assertEqual(resolved["device"], "cpu")
        self.assertFalse(resolved["forced_cuda_failed"])
        self.assertIn("cudnn_ops64_9.dll", resolved["reason"])

    def test_auto_uses_gpu_when_precheck_ok(self):
        self._use_probe(self._probe(ok=True))

        resolved = self.device_mod.resolve_device("auto")
        self.assertEqual(resolved["device"], "cuda")
        self.assertIn("GPU", resolved["reason"])

    def test_forced_cuda_raises_chinese_error_instead_of_crashing(self):
        probe = self._probe(ok=False, missing=["cudnn_ops64_9.dll"])
        self._use_probe(probe)

        with self.assertRaises(self.device_mod.WhisperDeviceError) as ctx:
            self.device_mod.resolve_device("cuda")
        message = str(ctx.exception)
        self.assertIn("WHISPER_DEVICE=cuda", message)
        self.assertIn("cudnn_ops64_9.dll", message)
        self.assertIn("CPU", message)
        # 必须告诉用户 DLL 该放哪里，否则错误信息无法自助修复
        self.assertIn("_internal", message)

    def test_env_var_drives_mode_and_invalid_value_falls_back_to_auto(self):
        os.environ["WHISPER_DEVICE"] = "cuda"
        self.assertEqual(self.device_mod.get_mode(), "cuda")

        os.environ["WHISPER_DEVICE"] = "gpu"
        self.assertEqual(self.device_mod.get_mode(), "auto")

    def test_cpu_mode_ignores_passing_precheck(self):
        self._use_probe(self._probe(ok=True))

        resolved = self.device_mod.resolve_device("cpu")
        self.assertEqual(resolved["device"], "cpu")
        self.assertIn("强制使用 CPU", resolved["reason"])

    def test_forced_cuda_via_env_still_raises(self):
        os.environ["WHISPER_DEVICE"] = "cuda"
        self._use_probe(self._probe(ok=False, missing=["cublas64_12.dll"]))

        with self.assertRaises(self.device_mod.WhisperDeviceError):
            self.device_mod.resolve_device(None)

    # ---------------------------------------------------------------- 接口状态

    def test_device_status_reports_actual_device_and_missing_dlls(self):
        self._use_probe(self._probe(ok=False, missing=["cudnn_ops64_9.dll"]))

        status = self.device_mod.device_status()
        self.assertEqual(status["mode"], "auto")
        self.assertEqual(status["device"], "cpu")
        self.assertIn("cudnn_ops64_9.dll", status["precheck"]["missing"])
        self.assertTrue(status["precheck"]["search_dirs"])

    def test_device_status_surfaces_forced_cuda_failure_without_raising(self):
        os.environ["WHISPER_DEVICE"] = "cuda"
        self._use_probe(self._probe(ok=False, missing=["cudnn_ops64_9.dll"]))

        status = self.device_mod.device_status()
        self.assertEqual(status["mode"], "cuda")
        self.assertEqual(status["device"], "cpu")
        self.assertTrue(status["forced_cuda_failed"])
        self.assertIn("WHISPER_DEVICE=cuda", status["reason"])

    def test_device_status_ok_reports_gpu(self):
        self._use_probe(self._probe(ok=True))

        status = self.device_mod.device_status()
        self.assertEqual(status["device"], "cuda")
        self.assertTrue(status["precheck"]["ok"])

    # ---------------------------------------------------------------- 转写器接线

    def test_transcriber_uses_cpu_when_dll_missing(self):
        self._use_probe(self._probe(ok=False, missing=["cudnn_ops64_9.dll"]))

        transcriber = self.whisper_mod.WhisperTranscriber(model_size="base")
        self.assertEqual(transcriber.device, "cpu")
        self.assertEqual(_FakeWhisperModel.last_kwargs["device"], "cpu")
        self.assertEqual(_FakeWhisperModel.last_kwargs["compute_type"], "int8")

    def test_transcriber_uses_gpu_when_precheck_ok(self):
        self._use_probe(self._probe(ok=True))

        transcriber = self.whisper_mod.WhisperTranscriber(model_size="base")
        self.assertEqual(transcriber.device, "cuda")
        self.assertEqual(_FakeWhisperModel.last_kwargs["device"], "cuda")
        self.assertEqual(_FakeWhisperModel.last_kwargs["compute_type"], "float16")

    def test_transcriber_forced_cuda_failure_is_exception_not_crash(self):
        self._use_probe(self._probe(ok=False, missing=["cudnn_ops64_9.dll"]))

        with self.assertRaises(self.device_mod.WhisperDeviceError):
            self.whisper_mod.WhisperTranscriber(model_size="base", device="cuda")
        # 模型压根没有创建，说明没有把进程交给 ctranslate2 去原生崩溃
        self.assertIsNone(_FakeWhisperModel.last_kwargs)

    # ---------------------------------------------------------------- 安全模式 / 冷却

    def test_safe_mode_forces_cpu_even_if_precheck_ok(self):
        self._use_probe(self._probe(ok=True))
        self.safe_state = {"active": True, "reason": "上次未正常退出", "crash_count": 1}

        resolved = self.device_mod.resolve_device("auto")
        self.assertEqual(resolved["device"], "cpu")
        self.assertEqual(resolved["reason_code"], "gpu_safe_mode")
        self.assertIn("安全模式", resolved["reason"])

    def test_safe_mode_forces_tiny_model(self):
        self._use_probe(self._probe(ok=True))
        self.safe_state = {"active": True, "reason": "上次未正常退出", "crash_count": 1}

        self.whisper_mod.WhisperTranscriber(model_size="large-v3")
        # 档位被降级到 tiny，且走 CPU（安全模式的核心目的：先跑通）
        self.assertEqual(_FakeWhisperModel.last_kwargs["device"], "cpu")
        self.assertIn("tiny", str(_FakeWhisperModel.last_kwargs["model_size_or_path"]))

    def test_gpu_cooldown_falls_back_to_cpu(self):
        self._use_probe(self._probe(ok=True))
        self.cooldown_state = {
            "active": True,
            "until": "2026-12-23 10:00:00",
            "remaining_days": 6.5,
            "reason": "GPU 加载失败",
            "recorded_at": "2026-12-16 10:00:00",
        }

        resolved = self.device_mod.resolve_device("auto")
        self.assertEqual(resolved["device"], "cpu")
        self.assertEqual(resolved["reason_code"], "gpu_runtime_crashed")
        self.assertIn("冷却", resolved["reason"])

    def test_forced_cuda_ignores_cooldown_but_warns(self):
        self._use_probe(self._probe(ok=True))
        self.cooldown_state = {
            "active": True, "until": "2026-12-23 10:00:00", "remaining_days": 6.5,
            "reason": "GPU 加载失败", "recorded_at": "2026-12-16 10:00:00",
        }

        resolved = self.device_mod.resolve_device("cuda")
        self.assertEqual(resolved["device"], "cuda")
        self.assertIn("手动强制", resolved["reason"])

    def test_gpu_build_failure_records_cooldown_and_falls_back(self):
        self._use_probe(self._probe(ok=True))

        calls = {"n": 0}

        class _FlakyWhisperModel:
            def __init__(self, **kwargs):
                calls["n"] += 1
                _FlakyWhisperModel.last_kwargs = kwargs
                if calls["n"] == 1:
                    raise RuntimeError("CUDA out of memory")

        self.whisper_mod.WhisperModel = _FlakyWhisperModel
        transcriber = self.whisper_mod.WhisperTranscriber(model_size="base")

        self.assertEqual(transcriber.device, "cpu")
        self.assertEqual(_FlakyWhisperModel.last_kwargs["device"], "cpu")
        self.assertTrue(self.recorded_failures)
        self.assertIn("out of memory", self.recorded_failures[0])


if __name__ == "__main__":
    unittest.main()
