"""Whisper 运行设备解析：WHISPER_DEVICE = auto | cpu | cuda（默认 auto）。

背景（2.5.0 P0）：
    Windows 安装版正常生成笔记时后端进程直接退出（0xC0000409），根因是 GPU 转写
    缺少 cuDNN 9 的 DLL，ctranslate2 在原生层 fail-fast。任何 Python 层 try/except
    都救不回来，所以「用哪个设备」必须在这里一次性决定好：
      - auto：仅当 cuda_runtime 预检通过（DLL 齐全 + ctranslate2 能看到 GPU）才用 GPU，
              否则自动回退 CPU，并把中文原因写进日志与接口返回值；
      - cpu ：始终 CPU（老机器 / 显存不足 / 用户排障）；
      - cuda：强制 GPU；预检不过时抛 WhisperDeviceError（中文可读），任务失败但
              后端进程存活 —— 绝不再把进程交给 ctranslate2 去原生崩溃。

被谁使用：
    app/transcriber/whisper.py（WhisperTranscriber.__init__）
    app/routers/config.py（/transcriber_config、/deploy_status 的设备状态）
"""
import os
from typing import Dict, Optional

from app.utils.cuda_runtime import precheck as cuda_precheck
from app.utils.logger import get_logger

logger = get_logger(__name__)

MODE_ENV = "WHISPER_DEVICE"
DEFAULT_MODE = "auto"
VALID_MODES = ("auto", "cpu", "cuda")


class WhisperDeviceError(RuntimeError):
    """强制 GPU 但运行库预检不通过：任务级失败（中文提示），而不是进程崩溃。"""


def get_mode(requested: Optional[str] = None) -> str:
    """归一化设备模式：显式参数 > WHISPER_DEVICE > auto。非法值按 auto 处理并告警。"""
    raw = requested if requested is not None else os.getenv(MODE_ENV, DEFAULT_MODE)
    mode = (raw or "").strip().lower()
    if mode in VALID_MODES:
        return mode
    if mode:
        logger.warning(f"{MODE_ENV}={raw!r} 不是 auto/cpu/cuda，按 auto 处理")
    return DEFAULT_MODE


def _forced_cuda_message(precheck: Dict[str, object]) -> str:
    missing = precheck.get("missing") or []
    detail = "、".join(str(m) for m in missing) if missing else "未找到可用的 cuDNN / cuBLAS DLL"
    dirs = [str(d.get("path")) for d in (precheck.get("search_dirs") or []) if d.get("exists")][:6]
    return (
        f"已通过 {MODE_ENV}=cuda 强制使用 GPU，但 CUDA 运行库预检未通过：缺少 {detail}。\n"
        "为避免 ctranslate2 在原生层崩溃（0xC0000409，会让整个后端退出），本次转写已中止。\n"
        "修复任选其一：\n"
        "1) 把 cuDNN 9 与 cuBLAS 12 的 bin 目录（含 cudnn_ops64_9.dll / cublas64_12.dll）"
        "复制到安装目录的 _internal\\cudnn\\bin 与 _internal\\cublas\\bin，或加入系统 PATH，然后重启后端；\n"
        f"2) 删除 {MODE_ENV}=cuda（或改成 auto），让程序自动回退 CPU 转写；\n"
        "3) 在「设置 → 音频转写配置」查看 GPU 运行库的缺失项与检查路径。"
        + (f"\n已检查目录：{'；'.join(dirs)}" if dirs else "")
    )


def resolve_device(
    requested: Optional[str] = None,
    precheck: Optional[Dict[str, object]] = None,
    strict: bool = True,
) -> Dict[str, object]:
    """决定本次转写用哪个设备。

    返回 {requested, device, reason, forced_cuda_failed, precheck}；
    strict=True 且 mode=cuda 而预检不过时抛 WhisperDeviceError（错误信息即中文提示）。
    状态接口用 strict=False，拿回「实际设备 + 失败原因」而不是 500。
    """
    mode = get_mode(requested)
    probe = precheck if precheck is not None else cuda_precheck()
    ok = bool(probe.get("ok"))

    result: Dict[str, object] = {
        "requested": mode,
        "device": "cpu",
        "reason": "",
        "forced_cuda_failed": False,
        "precheck": probe,
    }

    if mode == "cpu":
        result["reason"] = f"{MODE_ENV}=cpu：按配置强制使用 CPU"
        return result

    if mode == "cuda":
        if ok:
            result["device"] = "cuda"
            result["reason"] = f"{MODE_ENV}=cuda 且预检通过：{probe.get('reason') or ''}".strip()
            return result
        message = _forced_cuda_message(probe)
        result["reason"] = message
        result["forced_cuda_failed"] = True
        if strict:
            raise WhisperDeviceError(message)
        return result

    # auto：只有预检通过才用 GPU
    if ok:
        result["device"] = "cuda"
        result["reason"] = f"自动选择 GPU：{probe.get('reason') or ''}".strip()
    else:
        result["reason"] = f"自动回退 CPU：{probe.get('reason') or 'CUDA 运行库预检未通过'}"
    return result


def device_status(requested: Optional[str] = None) -> Dict[str, object]:
    """给 /transcriber_config、/deploy_status 用的设备状态片段（永不抛异常）。"""
    try:
        resolved = resolve_device(requested, strict=False)
        probe = resolved.get("precheck") or {}
    except Exception as e:  # 兜底：状态接口不能被设备探测打死
        logger.warning(f"设备状态探测失败，按 CPU 返回：{e}")
        return {
            "mode": get_mode(requested),
            "device": "cpu",
            "reason": f"设备状态探测失败，按 CPU 处理：{e}",
            "forced_cuda_failed": False,
            # 结构与正常返回保持一致，前端可以无条件读 missing / search_dirs
            "precheck": {
                "supported": False,
                "cuda_available": False,
                "ok": False,
                "missing": [],
                "optional_missing": [],
                "loaded": [],
                "search_dirs": [],
                "reason": f"设备状态探测失败：{e}",
            },
        }

    return {
        "mode": resolved["requested"],
        "device": resolved["device"],
        "reason": resolved["reason"],
        "forced_cuda_failed": resolved["forced_cuda_failed"],
        "precheck": {
            "supported": probe.get("dll_check_supported", False),
            "cuda_available": probe.get("cuda_available", False),
            "ok": probe.get("ok", False),
            "missing": probe.get("missing", []),
            "optional_missing": probe.get("optional_missing", []),
            "loaded": probe.get("loaded", []),
            "search_dirs": probe.get("search_dirs", []),
            "reason": probe.get("reason", ""),
        },
    }


# ── 边界：为什么这次不做子进程隔离 ────────────────────────────────────────────
# 预检已经把「缺 DLL」拦在 Python 层，但 DLL 版本不匹配 / 驱动异常 / 显存 OOM 仍
# 可能在 ctranslate2 原生层 abort，把整个 FastAPI 进程带走（用户看到的就是「后端退出」）。
# 彻底方案是把转写放进独立子进程（multiprocessing spawn + 队列回传进度），父进程只
# 负责超时、重启和错误上报。工作量集中在三处：
#   1) 进度回调跨进程：现在 on_progress 是闭包，需要改成队列消息（note.py 的进度写库）；
#   2) 模型单例：transcriber_provider._transcribers 要挪进子进程，避免重复加载权重；
#   3) 打包：PyInstaller onedir 下要保证子进程能重新拉起解释器（sys.executable 分支）。
# 2.5.x 先不做：预检 + 自动 CPU 回退已覆盖用户实际遇到的崩溃路径，子进程化作为 2.6
# 的独立改造，避免这次同时动转写主链路与打包流程。
