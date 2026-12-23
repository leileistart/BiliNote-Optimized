"""系统能力探测的**子进程**脚本：只输出一段 JSON，绝不改动主进程状态。

为什么放在子进程（2.5.0 P0 延续）：
    预检本身要 import ctranslate2、用 ctypes 加载 cuDNN / cuBLAS。这些动作都可能
    在原生层 fail-fast（0xC0000409），一旦发生在 FastAPI 主进程里，整个后端直接退出，
    用户看到的还是「生成笔记时后端闪退」。所以所有「可能碰显卡库」的动作都收敛到
    这个脚本里跑：崩了只是子进程退出码非 0，主进程把结论翻译成「本次用 CPU + 原因」。

调用方：
    app/utils/system_capabilities.py（`probe()` 用 subprocess 拉起本文件）
    被拉起的方式：
      - 源码运行：[python, backend/main.py, --probe-cuda]
      - 打包运行：[PageboyBackend.exe, --probe-cuda]（PyInstaller 打包后 sys.executable 即入口）

本模块只做「采集原始事实」：驱动、显存、DLL 是否加载成功、ctranslate2 能看到几个 GPU。
「这次该不该用 GPU」「对应哪个错误码」由父进程 system_capabilities._evaluate 决定，
这样判定逻辑可以脱离显卡环境做单测。
"""
import json
import os
import subprocess
import sys
import time
from typing import Dict, List, Optional

# 父进程只认这一行：库自身的日志（ctranslate2 / CUDA）走 stderr，不会污染解析
MARKER = "##PAGEBOY_CAPABILITY_PROBE##"
# 旧标记仍认：升级瞬间可能有旧版 sidecar 还没退干净
MARKER_LEGACY = "##BILINOTE_CAPABILITY_PROBE##"

NVIDIA_SMI_TIMEOUT_SECONDS = 8


def _run_nvidia_smi() -> Dict[str, object]:
    """用 nvidia-smi 拿 GPU 名称 / 驱动版本 / 显存。

    没装驱动、没有 nvidia-smi、命令超时都按「查不到」处理，不抛异常。
    """
    info: Dict[str, object] = {
        "query_ok": False,
        "gpu_name": None,
        "driver_version": None,
        "vram_mb": None,
        "error": None,
    }
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=NVIDIA_SMI_TIMEOUT_SECONDS,
        )
    except FileNotFoundError:
        info["error"] = "未找到 nvidia-smi（通常意味着未安装 NVIDIA 驱动）"
        return info
    except subprocess.TimeoutExpired:
        info["error"] = f"nvidia-smi 超过 {NVIDIA_SMI_TIMEOUT_SECONDS}s 未返回（驱动可能无响应）"
        return info
    except Exception as e:  # 权限 / 编码等异常都不该让探测整体失败
        info["error"] = f"nvidia-smi 执行失败：{e}"
        return info

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        info["error"] = (
            f"nvidia-smi 返回 {proc.returncode}"
            + (f"：{detail[0][:200]}" if detail else "")
        )
        return info

    first = ""
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        if line:
            first = line
            break
    if not first:
        info["error"] = "nvidia-smi 没有返回任何 GPU 信息"
        return info

    parts = [p.strip() for p in first.split(",")]
    info["query_ok"] = True
    info["gpu_name"] = parts[0] or None
    if len(parts) >= 2:
        info["driver_version"] = parts[1] or None
    if len(parts) >= 3:
        try:
            # 部分驱动会返回 "8192 MiB" 之类，取第一段数字即可
            info["vram_mb"] = int(float(parts[2].split()[0]))
        except (ValueError, IndexError):
            info["vram_mb"] = None
    return info


def _dll_facts() -> Dict[str, object]:
    """cuDNN 9 / cuBLAS 12 / CUDA 12 运行库的加载结果（复用 cuda_runtime 的搜索目录）。"""
    try:
        from app.utils.cuda_runtime import precheck as cuda_precheck

        # include_ctranslate2=False：ctranslate2 的探测在下面单独做，避免重复 import
        result = cuda_precheck(use_cache=False, include_ctranslate2=False)
    except Exception as e:
        return {
            "supported": os.name == "nt",
            "missing": [],
            "optional_missing": [],
            "loaded": [],
            "checked_paths": [],
            "error": f"运行库探测失败：{e}",
        }

    return {
        "supported": bool(result.get("dll_check_supported")),
        "missing": list(result.get("missing") or []),
        "optional_missing": list(result.get("optional_missing") or []),
        "loaded": list(result.get("loaded") or []),
        "checked_paths": list(result.get("search_dirs") or []),
        "load_errors": dict(result.get("load_errors") or {}),
        "error": None,
    }


def _ctranslate2_facts() -> Dict[str, object]:
    """ctranslate2 是否可用、能列出几个 CUDA 设备。

    这是 faster-whisper 真正的推理引擎；它看不到 GPU 时用 GPU 只会得到 CPU 结果或报错。
    """
    info: Dict[str, object] = {
        "installed": False,
        "version": None,
        "cuda_device_count": 0,
        "error": None,
    }
    try:
        import ctranslate2
    except Exception as e:
        info["error"] = f"未安装 ctranslate2（faster-whisper 不可用）：{e}"
        return info

    info["installed"] = True
    info["version"] = getattr(ctranslate2, "__version__", None)
    try:
        info["cuda_device_count"] = int(ctranslate2.get_cuda_device_count())
    except Exception as e:
        info["error"] = f"ctranslate2.get_cuda_device_count() 失败：{e}"
    return info


def collect() -> Dict[str, object]:
    """采集全部原始事实；任何子项失败只记录到对应字段，不中断整体。"""
    started = time.time()
    smi = _run_nvidia_smi()
    dlls = _dll_facts()
    ct2 = _ctranslate2_facts()

    return {
        "schema": 1,
        "platform": "windows" if os.name == "nt" else sys.platform,
        "probed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration_ms": int((time.time() - started) * 1000),
        "nvidia_smi": smi,
        "dlls": dlls,
        "ctranslate2": ct2,
        "python": sys.version.split()[0],
        "frozen": bool(getattr(sys, "frozen", False)),
    }


def main() -> int:
    """子进程入口：把 JSON 打到 stdout；无论成功失败都返回 0（父进程看有无 payload）。"""
    try:
        payload = collect()
    except Exception as e:  # 兜底：任何异常也要让父进程拿到可读结论
        payload = {
            "schema": 1,
            "platform": "windows" if os.name == "nt" else sys.platform,
            "probed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "error": f"探测脚本异常：{e}",
        }
    sys.stdout.write(MARKER + json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
