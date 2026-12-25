"""系统能力探测 v1：在**子进程**里检查显卡/运行库，主进程只读结论。

背景（客户端配置检测 P0）：
    用户实机「正常生成笔记时后端直接退出」，根因是 ctranslate2 在原生层加载 cuDNN 失败
    （0xC0000409 fail-fast，Python 拦不住）。所以探测本身也不能在主进程里做：
      - 所有可能碰显卡库的动作（nvidia-smi、ctypes 加载 cuDNN/cuBLAS、import ctranslate2）
        都放进 cuda_probe_worker.py，用 subprocess 拉起；
      - 子进程崩了只是 returncode 非 0，父进程得到 reason_code=gpu_probe_crashed，
        后端继续活着，界面显示「本次用 CPU + 为什么」。

返回结构（v1，均已脱敏：路径里的用户名用 *** 代替，绝不回传环境变量值）：
    {
      "version": 1,
      "ok": bool,                 # 硬件是否可安全用 GPU（DLL 齐全 + ctranslate2 看得到 GPU）
      "device": "cuda"|"cpu",     # 硬件能力对应的设备（不是本次实际设备）
      "reason_code": "gpu_cudnn_missing" 等,  # 空字符串表示 ok
      "reason": "中文原因",
      "gpu_name": str|null,
      "driver_version": str|null,
      "vram_mb": int|null,
      "cuda_runtime_version": str|null,
      "missing": [str],           # 缺失的必需 DLL
      "optional_missing": [str],
      "checked_paths": [{path, source, exists}],
      "components": {...},        # 分项结论：驱动 / CUDA / cuDNN / cuBLAS / 显存 / ctranslate2
      "probe": {mode, returncode, duration_ms, timed_out, crashed, stderr_tail},
      "probed_at": "YYYY-mm-dd HH:MM:SS",
      "cached": bool,
      "cache": {ttl_seconds, age_seconds, refresh_hint},
      "safe_mode": {...},         # 安全模式快照（见 app/utils/safe_mode.py）
      "cooldown": {...}           # GPU 失败冷却（7 天）
    }

缓存与刷新策略：
    - 默认缓存 600 秒（10 分钟）：一次探测要起子进程 + import ctranslate2，不适合每次轮询都跑；
    - GET /api/system_capabilities 命中缓存时 `cached=true` 并给出 age_seconds；
    - POST /api/system_capabilities/recheck 强制刷新（force=True），用户装完运行库点一下即可；
    - 用户改完硬件/驱动后也可以重启后端，效果等同强制刷新。
"""
import json
import os
import re
import subprocess
import sys
import time
from typing import Dict, List, Optional

from app.utils import safe_mode
from app.utils.cuda_probe_worker import MARKER, MARKER_LEGACY
from app.utils.logger import get_logger

logger = get_logger(__name__)

SCHEMA_VERSION = 1
# 探测结果缓存时长：监控页 / 首页状态条都会读，不能每次都起子进程
CACHE_TTL_SECONDS = 600.0
# 子进程上限：nvidia-smi 8s + ctranslate2 import/DLL 加载，30s 足够且不至于让接口卡死
PROBE_TIMEOUT_SECONDS = 30.0
# 子进程环境标记：探测脚本据此知道自己就是「被拉起的那个子进程」
CHILD_ENV = "PAGEBOY_CAPABILITY_PROBE_CHILD"
CHILD_ENV_LEGACY = "BILINOTE_CAPABILITY_PROBE_CHILD"

PREFS_FILE = "device_prefs.json"

# 显存低于这个值时不建议上 GPU（2.5.0 先按 2GB 兜底，避免小显存直接 OOM）
MIN_VRAM_MB = 2048

_cache: Dict[str, object] = {"at": 0.0, "result": None}


# ---------------------------------------------------------------- 子进程


def is_child_process() -> bool:
    """当前进程是否就是探测子进程（子进程里绝不能再次拉起子进程，否则递归）。"""
    return (os.getenv(CHILD_ENV) or os.getenv(CHILD_ENV_LEGACY) or "").strip() == "1"


def _backend_dir() -> str:
    # 本文件在 backend/app/utils/，上三级即 backend/
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def child_command() -> List[str]:
    """拉起探测子进程的命令。

    - 源码运行：[python, backend/main.py, --probe-cuda]
    - 打包运行：[PageboyBackend.exe, --probe-cuda]（PyInstaller 下 sys.executable 就是入口）
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--probe-cuda"]
    return [sys.executable, os.path.join(_backend_dir(), "main.py"), "--probe-cuda"]


def _mask_path(path: object) -> str:
    """脱敏：把用户主目录 / 用户名段替换掉，避免诊断信息泄露用户名。"""
    text = str(path or "")
    try:
        home = os.path.expanduser("~")
        if home and home != "~" and len(home) > 3:
            text = text.replace(home, "~")
    except Exception:
        pass
    text = re.sub(r"(?i)([a-z]:\\users\\)([^\\/]+)", r"\1***", text)
    text = re.sub(r"(/home/)([^/]+)", r"\1***", text)
    text = re.sub(r"(/Users/)([^/]+)", r"\1***", text)
    return text


def _stderr_tail(text: str, limit: int = 800) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return "…" + text[-limit:]


def _run_child() -> Dict[str, object]:
    """执行子进程并解析 JSON；任何异常都收敛成结构化失败，不向上抛。"""
    cmd = child_command()
    env = os.environ.copy()
    env[CHILD_ENV] = "1"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    cwd = _backend_dir() if os.path.isdir(_backend_dir()) else None
    started = time.time()

    def meta(**extra) -> Dict[str, object]:
        data = {
            "mode": "subprocess",
            "command": " ".join(_mask_path(part) for part in cmd),
            "returncode": None,
            "duration_ms": int((time.time() - started) * 1000),
            "timed_out": False,
            "crashed": False,
            "stderr_tail": "",
        }
        data.update(extra)
        return data

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=PROBE_TIMEOUT_SECONDS,
            env=env,
            cwd=cwd,
        )
    except subprocess.TimeoutExpired as e:
        logger.warning(f"系统能力探测子进程超时（{PROBE_TIMEOUT_SECONDS}s）")
        return {
            "payload": None,
            "meta": meta(timed_out=True, stderr_tail=_stderr_tail(str(getattr(e, "stderr", "") or ""))),
        }
    except FileNotFoundError as e:
        logger.warning(f"无法启动系统能力探测子进程：{e}")
        return {"payload": None, "meta": meta(crashed=True, stderr_tail=str(e))}

    payload = None
    for line in (proc.stdout or "").splitlines():
        line = line.strip()
        # 新旧标记都认：升级瞬间可能拉到还没退干净的旧版 sidecar
        marker = next((m for m in (MARKER, MARKER_LEGACY) if line.startswith(m)), None)
        if marker is None:
            continue
        try:
            payload = json.loads(line[len(marker):])
        except Exception as e:
            logger.warning(f"探测子进程输出无法解析：{e}")
            payload = None

    return {
        "payload": payload if isinstance(payload, dict) else None,
        "meta": meta(
            returncode=proc.returncode,
            # 有 payload 但退出码非 0：结论仍可用；没有 payload 才算「崩了」
            crashed=payload is None and proc.returncode != 0,
            stderr_tail=_stderr_tail(proc.stderr),
        ),
    }


# ---------------------------------------------------------------- 判定


def _dll_group(missing: List[str], keyword: str) -> List[str]:
    return [name for name in missing if keyword in name.lower()]


def _library_label(missing_group: List[str], fallback: str) -> str:
    """从缺失文件名里的主版本后缀推导库标签，避免写死 cuDNN 9 / cuBLAS 12。

    例：cudnn_ops64_9.dll → cuDNN 9；cublas64_12.dll → cuBLAS 12；
    文件名没有版本后缀时退回通用名称，不误导用户去装某个固定版本。
    """
    majors = sorted({
        match.group(1)
        for name in missing_group
        for match in [re.search(r"_(\d+)\.dll$", str(name), re.I)]
        if match
    })
    return f"{fallback} {' / '.join(majors)}" if majors else fallback


def _empty_result(reason_code: str, reason: str, meta: Dict[str, object]) -> Dict[str, object]:
    """探测失败时的兜底结果：硬件能力未知 → 一律按 CPU 处理。"""
    return {
        "version": SCHEMA_VERSION,
        "ok": False,
        "device": "cpu",
        "reason_code": reason_code,
        "reason": reason,
        "gpu_name": None,
        "driver_version": None,
        "vram_mb": None,
        "cuda_runtime_version": None,
        "missing": [],
        "optional_missing": [],
        "checked_paths": [],
        "components": {},
        "probe": meta,
        "probed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _evaluate(raw: Dict[str, object], meta: Dict[str, object]) -> Dict[str, object]:
    """把子进程采集的原始事实翻译成「能不能用 GPU + 为什么」。"""
    smi = raw.get("nvidia_smi") or {}
    dlls = raw.get("dlls") or {}
    ct2 = raw.get("ctranslate2") or {}

    missing = [str(name) for name in (dlls.get("missing") or [])]
    optional_missing = [str(name) for name in (dlls.get("optional_missing") or [])]
    checked_paths = [
        {
            "path": _mask_path(item.get("path")),
            "source": item.get("source"),
            "exists": bool(item.get("exists")),
        }
        for item in (dlls.get("checked_paths") or [])
        if isinstance(item, dict)
    ]

    cudnn_missing = _dll_group(missing, "cudnn")
    cublas_missing = _dll_group(missing, "cublas")
    cudart_missing = _dll_group(missing, "cudart")

    gpu_name = smi.get("gpu_name")
    driver_version = smi.get("driver_version")
    vram_mb = smi.get("vram_mb")
    cuda_count = 0
    try:
        cuda_count = int(ct2.get("cuda_device_count") or 0)
    except (TypeError, ValueError):
        cuda_count = 0

    driver_ok = bool(smi.get("query_ok")) or cuda_count > 0
    ct2_ok = bool(ct2.get("installed")) and cuda_count > 0
    vram_ok = vram_mb is None or int(vram_mb) >= MIN_VRAM_MB

    reason_code = ""
    reason = ""
    if not driver_ok:
        reason_code = "gpu_driver_missing"
        reason = (
            "未检测到可用的 NVIDIA 驱动（nvidia-smi 不可用或没有返回 GPU）"
            + (f"：{smi.get('error')}" if smi.get("error") else "")
        )
    elif cudnn_missing:
        reason_code = "gpu_cudnn_missing"
        reason = f"缺少 {_library_label(cudnn_missing, 'cuDNN')} 运行库：{'、'.join(cudnn_missing)}"
    elif cublas_missing:
        reason_code = "gpu_cublas_missing"
        reason = f"缺少 {_library_label(cublas_missing, 'cuBLAS')} 运行库：{'、'.join(cublas_missing)}"
    elif cudart_missing:
        reason_code = "gpu_cuda_runtime_missing"
        reason = f"缺少 {_library_label(cudart_missing, 'CUDA')} 运行时：{'、'.join(cudart_missing)}"
    elif not vram_ok:
        reason_code = "gpu_vram_insufficient"
        reason = f"显存只有 {vram_mb}MB（低于 {MIN_VRAM_MB}MB），GPU 转写容易 OOM"
    elif not ct2.get("installed"):
        reason_code = "gpu_probe_failed"
        reason = f"ctranslate2 不可用：{ct2.get('error') or '未安装'}"
    elif cuda_count <= 0:
        reason_code = "gpu_cuda_runtime_missing"
        reason = (
            "ctranslate2 看不到任何 CUDA 设备（常见于只装了 CPU 版 ctranslate2，"
            "或 CUDA 12 运行时缺失）"
        )
    else:
        reason = "CUDA 运行库齐全，ctranslate2 能访问 GPU，可安全使用 GPU 转写"

    ok = reason_code == ""

    components = {
        "nvidia_driver": {
            "ok": driver_ok,
            "gpu_name": gpu_name,
            "driver_version": driver_version,
            "detail": smi.get("error") or "",
        },
        "cuda_runtime": {"ok": driver_ok and not cudart_missing, "missing": cudart_missing},
        "cudnn9": {"ok": not cudnn_missing, "missing": cudnn_missing},
        "cublas12": {"ok": not cublas_missing, "missing": cublas_missing},
        "vram": {"ok": vram_ok, "vram_mb": vram_mb, "min_mb": MIN_VRAM_MB},
        "ctranslate2": {
            "ok": ct2_ok,
            "installed": bool(ct2.get("installed")),
            "version": ct2.get("version"),
            "cuda_device_count": cuda_count,
            "error": ct2.get("error") or "",
        },
    }

    return {
        "version": SCHEMA_VERSION,
        "ok": ok,
        "device": "cuda" if ok else "cpu",
        "reason_code": reason_code,
        "reason": reason,
        "gpu_name": gpu_name,
        "driver_version": driver_version,
        "vram_mb": int(vram_mb) if isinstance(vram_mb, int) else vram_mb,
        "cuda_runtime_version": "12.x" if driver_ok and not cudart_missing else None,
        "missing": missing,
        "optional_missing": optional_missing,
        "checked_paths": checked_paths,
        "components": components,
        "probe": meta,
        "probed_at": raw.get("probed_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
        "platform": raw.get("platform"),
    }


def probe(force: bool = False) -> Dict[str, object]:
    """返回系统能力（带缓存）。永远不抛异常：探测失败 → ok=False + 中文原因。"""
    now = time.time()
    if not force and _cache.get("result") is not None and now - float(_cache["at"] or 0.0) < CACHE_TTL_SECONDS:
        cached = dict(_cache["result"])  # type: ignore[arg-type]
        cached["cached"] = True
        cached["cache"] = {
            "ttl_seconds": int(CACHE_TTL_SECONDS),
            "age_seconds": int(now - float(_cache["at"] or 0.0)),
            "refresh_hint": "结果来自缓存；重新检测请调用 POST /api/system_capabilities/recheck",
        }
        return cached

    if is_child_process():
        # 防御：探测子进程里不允许再次拉起子进程
        result = _empty_result(
            "gpu_probe_failed",
            "处于探测子进程内，已跳过递归探测",
            {"mode": "guard", "crashed": False, "timed_out": False},
        )
    else:
        try:
            child = _run_child()
        except Exception as e:  # 拉起子进程本身失败（权限 / 杀软拦截等）
            logger.warning(f"启动探测子进程失败，按 CPU 处理：{e}")
            child = {"payload": None, "meta": {"mode": "subprocess", "crashed": True,
                                               "timed_out": False, "returncode": None,
                                               "stderr_tail": str(e)[:800]}}
        meta = child.get("meta") or {}
        payload = child.get("payload")
        if payload is None:
            if meta.get("timed_out"):
                result = _empty_result(
                    "gpu_probe_failed",
                    f"探测子进程 {int(PROBE_TIMEOUT_SECONDS)}s 未返回，可能显卡驱动卡住；本次按 CPU 处理",
                    meta,
                )
            elif meta.get("crashed"):
                stderr_tail = str(meta.get("stderr_tail") or "").strip().splitlines()
                hint = f"；子进程最后输出：{stderr_tail[-1][:200]}" if stderr_tail else ""
                result = _empty_result(
                    "gpu_probe_crashed",
                    f"探测子进程异常退出（退出码 {meta.get('returncode')}），常见于显卡运行库在原生层崩溃；"
                    f"本次按 CPU 处理，后端不受影响{hint}",
                    meta,
                )
            else:
                result = _empty_result(
                    "gpu_probe_failed",
                    "探测子进程没有返回结果，本次按 CPU 处理",
                    meta,
                )
        else:
            try:
                result = _evaluate(payload, meta)
            except Exception as e:
                logger.warning(f"系统能力判定失败，按 CPU 处理：{e}")
                result = _empty_result("gpu_probe_failed", f"系统能力判定失败，本次按 CPU 处理：{e}", meta)

    # 普适画像与分层引导：由实际探测结果动态生成，不绑定特定显卡型号或固定环境
    try:
        from app.utils import gpu_profile
        result = gpu_profile.attach(result)
    except Exception as e:
        logger.debug(f"生成 GPU 画像/引导失败（不影响探测结论）：{e}")

    result["cached"] = False
    result["cache"] = {
        "ttl_seconds": int(CACHE_TTL_SECONDS),
        "age_seconds": 0,
        "refresh_hint": "结果已缓存；重新检测请调用 POST /api/system_capabilities/recheck",
    }
    _cache.update(at=now, result=result)
    return dict(result)


def clear_cache() -> None:
    _cache.update(at=0.0, result=None)


# ---------------------------------------------------------------- 档位推荐


def _prefs_path() -> str:
    return os.path.join(safe_mode.state_dir(), PREFS_FILE)


def _read_prefs() -> Dict[str, object]:
    path = _prefs_path()
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_prefs(data: Dict[str, object]) -> None:
    path = _prefs_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"写入设备偏好失败 {path}：{e}")


def recommendation(caps: Optional[Dict[str, object]] = None) -> Dict[str, object]:
    """按硬件推荐 Whisper 档位（首次使用时让用户确认一次）。

    规则（以显存为主，CPU 走保守档位）：
      >= 12GB → large-v3-turbo；>= 8GB → medium；>= 6GB → small；>= 4GB → base；
      GPU 可用但显存 < 4GB / 探测不通过 → base（CPU 上 base 约 150MB，速度可接受）
    """
    caps = caps if caps is not None else probe()
    vram = caps.get("vram_mb")
    ok = bool(caps.get("ok"))
    if ok and isinstance(vram, int):
        if vram >= 12000:
            size, why = "large-v3-turbo", f"显存 {vram}MB，可负担 large-v3-turbo"
        elif vram >= 8000:
            size, why = "medium", f"显存 {vram}MB，推荐 medium 平衡精度与速度"
        elif vram >= 6000:
            size, why = "small", f"显存 {vram}MB，推荐 small"
        elif vram >= 4000:
            size, why = "base", f"显存 {vram}MB，推荐 base"
        else:
            size, why = "tiny", f"显存仅 {vram}MB，推荐 tiny 以降低 OOM 风险"
    elif ok:
        size, why = "small", "已检测到 GPU 但读不到显存，保守推荐 small"
    else:
        size, why = "base", f"本次使用 CPU（{caps.get('reason_code') or '未检测到可用 GPU'}），推荐 base"

    prefs = _read_prefs()
    return {
        "model_size": size,
        "device": "cuda" if ok else "cpu",
        "reason": why,
        "confirmed": bool(prefs.get("recommendation_confirmed")),
        "confirmed_model_size": prefs.get("model_size"),
        "confirmed_at": prefs.get("confirmed_at"),
    }


def confirm_recommendation(model_size: str) -> Dict[str, object]:
    """记录「用户已确认推荐档位」，避免每次启动都弹一次确认。"""
    data = _read_prefs()
    data.update({
        "recommendation_confirmed": True,
        "model_size": model_size,
        "confirmed_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    _write_prefs(data)
    return data
