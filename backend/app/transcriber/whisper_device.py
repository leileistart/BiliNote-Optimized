"""Whisper 运行设备解析：WHISPER_DEVICE = auto | cpu | cuda（默认 auto）。

背景（2.5.0 P0）：
    Windows 安装版正常生成笔记时后端进程直接退出（0xC0000409），根因是 GPU 转写
    缺少 cuDNN 9 的 DLL，ctranslate2 在原生层 fail-fast。任何 Python 层 try/except
    都救不回来，所以「用哪个设备」必须在这里一次性决定好：
      - auto：仅当系统能力探测通过（DLL 齐全 + 驱动正常 + ctranslate2 能看到 GPU）才用 GPU，
              否则自动回退 CPU，并把中文原因写进日志与接口返回值；
      - cpu ：始终 CPU（老机器 / 显存不足 / 用户排障）；
      - cuda：强制 GPU；预检不过时抛 WhisperDeviceError（中文可读），任务失败但
              后端进程存活 —— 绝不再把进程交给 ctranslate2 去原生崩溃。

三道防线（本模块是第一道，其余在别处）：
  1) 本模块：按子进程探测结果 + 安全模式 + 7 天 GPU 冷却决定设备；
  2) app/utils/cuda_runtime.py：DLL 级预检（探测子进程里执行，缺库如实报告）；
  3) app/transcriber/whisper.py：GPU 模型创建失败时回退 CPU，并记录 7 天冷却。

被谁使用：
    app/transcriber/whisper.py（WhisperTranscriber.__init__）
    app/routers/config.py（/transcriber_config、/deploy_status、/system_capabilities）
"""
import os
from typing import Dict, Optional

from app.utils import safe_mode, system_capabilities
from app.utils.logger import get_logger

logger = get_logger(__name__)

MODE_ENV = "WHISPER_DEVICE"
DEFAULT_MODE = "auto"
VALID_MODES = ("auto", "cpu", "cuda")

# 与 safe_mode 里记录的「上次异常退出」串起来：本次实际设备 + 原因码要给前端展示
SAFE_MODE_REASON_CODE = "gpu_safe_mode"
COOLDOWN_REASON_CODE = "gpu_runtime_crashed"

# 探测结果里的错误码 → 设备类错误码（全量见 app/enmus/error_code.py）
_DEVICE_REASON_CODES = {
    "gpu_driver_missing",
    "gpu_driver_too_old",
    "gpu_cuda_runtime_missing",
    "gpu_cudnn_missing",
    "gpu_cublas_missing",
    "gpu_vram_insufficient",
    "gpu_probe_failed",
    "gpu_probe_crashed",
    "gpu_runtime_crashed",
    "gpu_safe_mode",
}


class WhisperDeviceError(RuntimeError):
    """强制 GPU 但运行库预检不通过：任务级失败（中文提示），而不是进程崩溃。"""

    def __init__(self, message: str, reason_code: str = "gpu_probe_failed") -> None:
        super().__init__(message)
        # 供 NoteGenerator._classify_exception 直接映射错误码（四段式中文文案）
        self.reason_code = reason_code


def get_mode(requested: Optional[str] = None) -> str:
    """归一化设备模式：显式参数 > WHISPER_DEVICE > auto。非法值按 auto 处理并告警。"""
    raw = requested if requested is not None else os.getenv(MODE_ENV, DEFAULT_MODE)
    mode = (raw or "").strip().lower()
    if mode in VALID_MODES:
        return mode
    if mode:
        logger.warning(f"{MODE_ENV}={raw!r} 不是 auto/cpu/cuda，按 auto 处理")
    return DEFAULT_MODE


def _capability_precheck(use_cache: bool = True) -> Dict[str, object]:
    """把 /system_capabilities 的结论转成「预检形状」，保持对旧调用方兼容。

    真正干活的是 system_capabilities（子进程探测）；主进程不 import ctranslate2、
    不 ctypes 加载任何显卡 DLL。
    """
    caps = system_capabilities.probe(force=not use_cache)
    components = caps.get("components") or {}
    ct2 = components.get("ctranslate2") or {}
    return {
        "platform": caps.get("platform"),
        "dll_check_supported": caps.get("platform") == "windows",
        "cuda_available": bool(ct2.get("cuda_device_count") or 0) > 0,
        "ok": bool(caps.get("ok")),
        "missing": list(caps.get("missing") or []),
        "optional_missing": list(caps.get("optional_missing") or []),
        "loaded": [],
        "load_errors": {},
        "search_dirs": [
            {
                "path": item.get("path"),
                "source": item.get("source"),
                "exists": bool(item.get("exists")),
            }
            for item in (caps.get("checked_paths") or [])
            if isinstance(item, dict)
        ],
        "reason": caps.get("reason") or "",
        "checked_at": caps.get("probed_at"),
        "reason_code": caps.get("reason_code") or "",
        "capabilities": caps,
    }


# 模块级别名：单测可以替换成固定预检结果（test_whisper_device.py 依赖这个名字）
cuda_precheck = _capability_precheck


def _forced_cuda_message(precheck: Dict[str, object]) -> str:
    missing = precheck.get("missing") or []
    detail = "、".join(str(m) for m in missing) if missing else (
        precheck.get("reason") or "未找到可用的 cuDNN / cuBLAS DLL"
    )
    dirs = [str(d.get("path")) for d in (precheck.get("search_dirs") or []) if d.get("exists")][:6]
    return (
        f"已通过 {MODE_ENV}=cuda 强制使用 GPU，但系统能力探测未通过：{detail}。\n"
        "为避免 ctranslate2 在原生层崩溃（0xC0000409，会让整个后端退出），本次转写已中止。\n"
        "修复任选其一：\n"
        "1) 安装与缺失文件名主版本一致的 CUDA 运行库，把对应 bin 文件夹里的 dll 文件"
        "复制到安装目录的 _internal\\cudnn\\bin 与 _internal\\cublas\\bin（不要把整个 bin 文件夹再复制一层），"
        "或加入系统 PATH，然后重启后端；\n"
        f"2) 删除 {MODE_ENV}=cuda（或改成 auto），让程序自动回退 CPU 转写；\n"
        "3) 在「设置 → 设备与性能」查看缺失项与检查路径，并点「重新检测」。"
        + (f"\n已检查目录：{'；'.join(dirs)}" if dirs else "")
    )


def _device_reason_code(precheck: Dict[str, object]) -> str:
    """取探测给出的错误码；不认识就退化成 gpu_probe_failed（保证前端有稳定 code）。"""
    code = str(precheck.get("reason_code") or "")
    return code if code in _DEVICE_REASON_CODES else "gpu_probe_failed"


def resolve_device(
    requested: Optional[str] = None,
    precheck: Optional[Dict[str, object]] = None,
    strict: bool = True,
) -> Dict[str, object]:
    """决定本次转写用哪个设备。

    返回 {requested, device, reason, reason_code, forced_cuda_failed, precheck,
          safe_mode, cooldown}；
    strict=True 且 mode=cuda 而预检不过时抛 WhisperDeviceError（错误信息即中文提示）。
    状态接口用 strict=False，拿回「实际设备 + 失败原因」而不是 500。
    """
    mode = get_mode(requested)
    probe = precheck if precheck is not None else cuda_precheck()
    ok = bool(probe.get("ok"))
    probe_reason_code = _device_reason_code(probe)

    safe = safe_mode.status()
    cooldown = safe_mode.gpu_cooldown()

    result: Dict[str, object] = {
        "requested": mode,
        "device": "cpu",
        "reason": "",
        "reason_code": "",
        "forced_cuda_failed": False,
        "precheck": probe,
        "safe_mode": safe,
        "cooldown": cooldown,
    }

    if mode == "cpu":
        result["reason"] = f"{MODE_ENV}=cpu：按配置强制使用 CPU"
        result["reason_code"] = "gpu_disabled_by_user"
        return result

    # 安全模式：上次异常退出的保护，auto 时强制 CPU（用户仍可 WHISPER_DEVICE=cuda 手动覆盖）
    if safe.get("active") and mode == "auto":
        result["reason_code"] = SAFE_MODE_REASON_CODE
        result["reason"] = (
            "安全模式已开启：上次运行未正常退出（疑似 GPU 原生崩溃），"
            f"本次自动使用 CPU + {safe_mode.SAFE_MODE_MODEL_SIZE} 模型。"
            "确认硬件没问题后可在「设置 → 设备与性能」点「重新启用 GPU」。"
        )
        return result

    if mode == "cuda":
        if ok:
            result["device"] = "cuda"
            result["reason"] = f"{MODE_ENV}=cuda 且探测通过：{probe.get('reason') or ''}".strip()
            if cooldown.get("active"):
                result["reason"] += (
                    f"（注意：{cooldown.get('until')} 前曾记录过 GPU 失败，"
                    "本次是手动强制，仍可能失败）"
                )
            return result
        message = _forced_cuda_message(probe)
        result["reason"] = message
        result["reason_code"] = probe_reason_code
        result["forced_cuda_failed"] = True
        if strict:
            raise WhisperDeviceError(message, reason_code=probe_reason_code)
        return result

    # auto：只有探测通过、且不处于 GPU 失败冷却期时才用 GPU
    if not ok:
        result["reason_code"] = probe_reason_code
        result["reason"] = f"自动回退 CPU：{probe.get('reason') or '系统能力探测未通过'}"
        return result

    if cooldown.get("active"):
        result["reason_code"] = COOLDOWN_REASON_CODE
        result["reason"] = (
            f"自动回退 CPU：{cooldown.get('recorded_at')} 记录过 GPU 失败"
            f"（{str(cooldown.get('reason') or '')[:120]}），"
            f"冷却到 {cooldown.get('until')}（还剩 {cooldown.get('remaining_days')} 天）。"
            "可点「重新启用 GPU」清除冷却。"
        )
        return result

    result["device"] = "cuda"
    result["reason"] = f"自动选择 GPU：{probe.get('reason') or ''}".strip()
    return result


def device_status(requested: Optional[str] = None) -> Dict[str, object]:
    """给 /transcriber_config、/deploy_status、/system_capabilities 用的设备状态片段。"""
    try:
        resolved = resolve_device(requested, strict=False)
        probe = resolved.get("precheck") or {}
    except Exception as e:  # 兜底：状态接口不能被设备探测打死
        logger.warning(f"设备状态探测失败，按 CPU 返回：{e}")
        return {
            "mode": get_mode(requested),
            "device": "cpu",
            "reason": f"设备状态探测失败，按 CPU 处理：{e}",
            "reason_code": "gpu_probe_failed",
            "forced_cuda_failed": False,
            "safe_mode": safe_mode.status(),
            "cooldown": safe_mode.gpu_cooldown(),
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
        "reason_code": resolved.get("reason_code", ""),
        "forced_cuda_failed": resolved["forced_cuda_failed"],
        "safe_mode": resolved.get("safe_mode"),
        "cooldown": resolved.get("cooldown"),
        "precheck": {
            "supported": probe.get("dll_check_supported", False),
            "cuda_available": probe.get("cuda_available", False),
            "ok": probe.get("ok", False),
            "missing": probe.get("missing", []),
            "optional_missing": probe.get("optional_missing", []),
            "loaded": probe.get("loaded", []),
            "search_dirs": probe.get("search_dirs", []),
            "reason": probe.get("reason", ""),
            "reason_code": probe.get("reason_code", ""),
        },
    }


def recommended_model_size() -> Dict[str, object]:
    """按硬件推荐 Whisper 档位（首次让用户确认用，见 /system_capabilities）。"""
    return system_capabilities.recommendation(system_capabilities.probe())


# ── 边界：为什么这次不做子进程隔离 ────────────────────────────────────────────
# 设备探测已经在子进程里做了（system_capabilities），但**转写本身**仍在主进程：
# DLL 版本不匹配 / 驱动异常 / 显存 OOM 仍可能在 ctranslate2 原生层 abort，把整个
# FastAPI 进程带走（用户看到的就是「后端退出」）。彻底方案是把转写放进独立子进程
# （multiprocessing spawn + 队列回传进度），父进程只负责超时、重启和错误上报。
# 工作量集中在三处：
#   1) 进度回调跨进程：现在 on_progress 是闭包，需要改成队列消息（note.py 的进度写库）；
#   2) 模型单例：transcriber_provider._transcribers 要挪进子进程，避免重复加载权重；
#   3) 打包：PyInstaller onedir 下要保证子进程能重新拉起解释器（sys.executable 分支）。
# 2.5.x 先不做：探测隔离 + 自动 CPU 回退 + 安全模式已覆盖用户实际遇到的崩溃路径，
# 转写子进程化作为 2.6 的独立改造，避免这次同时动转写主链路与打包流程。
