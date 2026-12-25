"""gpu_profile 的离线单测：画像与引导必须由探测事实动态生成，不绑定型号/盘符/固定版本。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils import gpu_profile  # noqa: E402


def _caps(
    *,
    ok=False,
    platform="windows",
    reason_code="gpu_cudnn_missing",
    gpu_name="Some Unlisted Model XYZ",
    driver_version="610.88",
    vram_mb=16376,
    missing=None,
    checked_paths=None,
    probe_failed=False,
):
    return {
        "version": 1,
        "ok": ok,
        "device": "cuda" if ok else "cpu",
        "reason_code": reason_code,
        "reason": "test",
        "platform": platform,
        "gpu_name": gpu_name,
        "driver_version": driver_version,
        "vram_mb": vram_mb,
        "missing": missing or [],
        "optional_missing": [],
        "loaded": [],
        "checked_paths": checked_paths or [],
        "probe": {"crashed": probe_failed},
    }


def test_detect_families_reads_major_from_filename():
    got = gpu_profile.detect_families([
        "cudnn_ops64_9.dll", "cudnn_cnn64_9.dll", "cublas64_12.dll", "cudart64_11.dll",
    ])
    assert got == {"CUDA 运行时": ["11"], "cuBLAS": ["12"], "cuDNN": ["9"]}


def test_missing_cudnn_9_generates_version_specific_but_model_agnostic_guidance():
    caps = _caps(
        missing=["cudnn_ops64_9.dll", "cudnn_cnn64_9.dll", "cublas64_12.dll"],
        checked_paths=[
            {"path": r"D:\Users\***\AppData\Local\Pageboy\_internal\cudnn\bin", "source": "bundled", "exists": True},
            {"path": r"D:\Users\***\AppData\Local\Pageboy\_internal\cublas\bin", "source": "bundled", "exists": True},
        ],
    )
    guide = gpu_profile.build_guidance(caps)
    assert guide["scenario"] == "runtime_missing"
    assert "cuDNN 9" in guide["prerequisites"][1]
    assert "cuBLAS 12" in guide["prerequisites"][1]
    assert len(guide["steps"]) >= 2
    assert all(step["action"] and step["expected"] for step in guide["steps"])
    assert guide["pitfalls"]
    # 不出现具体显卡型号 / 写死的用户名
    blob = str(guide)
    assert "Some Unlisted Model XYZ" not in blob
    assert "Administrator" not in blob
    # 目标目录来自真实存在的检查路径（脱敏后的实际目录，而非写死的盘符）
    assert any("_internal\\cudnn\\bin" in step["action"] for step in guide["steps"])


def test_no_checked_paths_never_invents_a_drive_letter():
    guide = gpu_profile.build_guidance(_caps(missing=["cudnn_ops64_9.dll"]))
    blob = str(guide)
    assert "C:\\" not in blob and "D:\\" not in blob
    assert "_internal/cudnn/bin" in blob


def test_missing_cudnn_8_uses_8_instead_of_hardcoded_9():
    caps = _caps(missing=["cudnn_ops64_8.dll"])
    guide = gpu_profile.build_guidance(caps)
    assert "cuDNN 8" in guide["prerequisites"][1]
    assert "cuDNN 9" not in str(guide)


def test_non_windows_runtime_missing_gives_os_agnostic_steps():
    caps = _caps(platform="linux", missing=["cudnn_ops64_9.dll"])
    guide = gpu_profile.build_guidance(caps)
    assert guide["scenario"] == "runtime_missing"
    assert "bin\\bin" not in str(guide)
    assert "动态链接器" in guide["steps"][0]["action"]


def test_no_gpu_reports_cpu_without_pretending_driver_broken():
    caps = _caps(ok=False, reason_code="gpu_driver_missing", gpu_name=None, driver_version=None, vram_mb=None)
    profile = gpu_profile.build_profile(caps)
    guide = gpu_profile.build_guidance(caps)
    assert profile["scenario"] == "driver_missing"
    assert profile["nvidia_gpu_detected"] is False
    assert "不影响生成笔记" in str(guide)
    assert "没有 NVIDIA 显卡" in str(guide["pitfalls"])


def test_ready_and_probe_failed_scenarios():
    ready = gpu_profile.build_guidance(_caps(ok=True, reason_code=""))
    assert ready["scenario"] == "gpu_ready"
    assert ready["steps"] == []
    failed = gpu_profile.build_guidance(_caps(reason_code="gpu_probe_crashed", probe_failed=True))
    assert failed["scenario"] == "probe_failed"
    assert "安全模式" in str(failed["steps"])


def test_attach_is_safe_and_adds_profile_and_guidance():
    caps = _caps(missing=["cudnn_ops64_9.dll"])
    out = gpu_profile.attach(caps)
    assert out["profile"]["scenario"] == "runtime_missing"
    assert out["guidance"]["scenario"] == "runtime_missing"
    assert out["ok"] is False
