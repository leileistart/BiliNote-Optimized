"""崩溃会话标记 / 安全模式 / GPU 失败冷却（客户端配置检测 P0）。

要解决的两类实机问题：
  1) 上次后端是被**原生崩溃**带走的（0xC0000409，或用户直接点退出导致进程被强杀），
     下次启动如果还按原配置上 GPU，很可能再次崩在同一个地方 —— 用户看到的就是
     「每次生成笔记后端都退出，完全没法用」。
  2) GPU 转写失败过一次后，不应该在同一个驱动/运行库状态下反复重试：每次重试都可能
     把整个进程带走。记录 7 天冷却，期间 auto 模式直接走 CPU。

状态文件放在「可写的应用数据目录」（打包后是 exe 目录下的 data/，源码运行是 backend/data/）：
  session.lock     本次运行标记；正常退出时删除，残留即代表上次异常退出
  safe_mode.json   安全模式（强制 CPU + tiny），用户可手动关闭
  gpu_failure.json GPU 失败记录，7 天后自动过期

边界：状态文件读写失败只记日志、不抛异常 —— 这些能力是「防崩」的辅助，不能自己变成崩溃源。
"""
import json
import os
import time
from typing import Dict, Optional

from app.utils.logger import get_logger
from app.utils.path_helper import get_data_dir

logger = get_logger(__name__)

SESSION_FILE = "session.lock"
SAFE_FILE = "safe_mode.json"
COOLDOWN_FILE = "gpu_failure.json"

# GPU 失败后 7 天内 auto 模式不再尝试 GPU（用户仍可用 WHISPER_DEVICE=cuda 手动强制）
GPU_COOLDOWN_DAYS = 7
# 排障开关：置 1 时不做「崩溃→安全模式」的自动切换（其它能力不受影响）
DISABLE_ENV = "PAGEBOY_DISABLE_SAFE_MODE"
# 旧名仍读：升级用户可能还在用 BILINOTE_* 配过排障开关
DISABLE_ENV_LEGACY = "BILINOTE_DISABLE_SAFE_MODE"
# 测试 / 多实例隔离用：覆盖状态目录
STATE_DIR_ENV = "PAGEBOY_STATE_DIR"
STATE_DIR_ENV_LEGACY = "BILINOTE_STATE_DIR"

# 安全模式下强制的最小档位：先把「能不能跑通」放在「转写精度」之前
SAFE_MODE_MODEL_SIZE = "tiny"


def state_dir() -> str:
    """状态目录（可用 PAGEBOY_STATE_DIR 覆盖，便于单测与多实例隔离）。"""
    override = (os.getenv(STATE_DIR_ENV) or os.getenv(STATE_DIR_ENV_LEGACY) or "").strip()
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    try:
        return get_data_dir()
    except Exception:  # 极端情况下（只读目录）退回临时目录
        fallback = os.path.join(os.path.expanduser("~"), ".pageboy", "state")
        os.makedirs(fallback, exist_ok=True)
        return fallback


def _path(name: str) -> str:
    return os.path.join(state_dir(), name)


def _now_iso(ts: Optional[float] = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts if ts is not None else time.time()))


def _read_json(name: str) -> Dict[str, object]:
    path = _path(name)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning(f"读取状态文件失败（按空处理）{path}：{e}")
        return {}


def _write_json(name: str, data: Dict[str, object]) -> bool:
    path = _path(name)
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception as e:
        logger.warning(f"写入状态文件失败 {path}：{e}")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return False


def _remove(name: str) -> None:
    try:
        path = _path(name)
        if os.path.isfile(path):
            os.remove(path)
    except Exception as e:
        logger.warning(f"删除状态文件失败 {name}：{e}")


def _disabled_by_env() -> bool:
    raw = os.getenv(DISABLE_ENV) or os.getenv(DISABLE_ENV_LEGACY) or ""
    return raw.strip() in ("1", "true", "True", "yes", "on")


# ---------------------------------------------------------------- 安全模式


def is_active() -> bool:
    """安全模式是否生效（读文件，永远不抛异常）。"""
    return bool(_read_json(SAFE_FILE).get("active"))


def activate(reason: str, *, crash: bool = False) -> Dict[str, object]:
    """进入安全模式：强制 CPU + tiny 档位，并把原因写清楚给前端横幅展示。"""
    previous = _read_json(SAFE_FILE)
    now = time.time()
    data = {
        "active": True,
        "reason": reason,
        "activated_at": _now_iso(now),
        "activated_ts": now,
        "crash_detected": bool(crash) or bool(previous.get("crash_detected")),
        "crash_count": int(previous.get("crash_count") or 0) + (1 if crash else 0),
        "model_size": SAFE_MODE_MODEL_SIZE,
        "device": "cpu",
    }
    _write_json(SAFE_FILE, data)
    logger.warning(f"已进入安全模式（CPU + {SAFE_MODE_MODEL_SIZE}）：{reason}")
    return data


def deactivate(reason: str = "用户手动重新启用 GPU") -> Dict[str, object]:
    """退出安全模式：下次转写会重新按 WHISPER_DEVICE 与探测结果选择设备。"""
    data = {
        "active": False,
        "reason": reason,
        "deactivated_at": _now_iso(),
        "deactivated_ts": time.time(),
        "crash_count": int(_read_json(SAFE_FILE).get("crash_count") or 0),
    }
    _write_json(SAFE_FILE, data)
    # 用户既然明确要重新启用 GPU，配套把失败冷却一起清掉，否则 auto 仍然会被拦回 CPU
    clear_gpu_failure()
    logger.info(f"已退出安全模式：{reason}")
    return data


def status() -> Dict[str, object]:
    """安全模式 + 会话状态快照（供 /system_capabilities 与启动日志使用）。"""
    safe = _read_json(SAFE_FILE)
    session = _read_json(SESSION_FILE)
    return {
        "active": bool(safe.get("active")),
        "reason": safe.get("reason") or "",
        "activated_at": safe.get("activated_at"),
        "deactivated_at": safe.get("deactivated_at"),
        "crash_detected": bool(safe.get("crash_detected")),
        "crash_count": int(safe.get("crash_count") or 0),
        "model_size": SAFE_MODE_MODEL_SIZE if safe.get("active") else None,
        "device": "cpu" if safe.get("active") else None,
        "session_started_at": session.get("started_at"),
        "session_pid": session.get("pid"),
        "disabled_by_env": _disabled_by_env(),
        "state_dir": state_dir(),
    }


# ---------------------------------------------------------------- 会话标记


def begin_session() -> Dict[str, object]:
    """启动时调用：判断上次是否异常退出，必要时自动进入安全模式，然后写下本次标记。"""
    previous = _read_json(SESSION_FILE)
    crashed = bool(previous) and not bool(previous.get("graceful"))

    if crashed and not _disabled_by_env():
        code = previous.get("exit_code")
        activate(
            "检测到上次运行未正常退出（可能是 GPU 转写时的原生崩溃或进程被强制结束）"
            + (f"，退出码 {code}" if code is not None else "")
            + "。为避免再次崩溃，本次自动使用 CPU + tiny 模型；确认要恢复 GPU 可在「设置 → 设备与性能」重新启用。",
            crash=True,
        )
    elif crashed:
        logger.warning(f"上次运行未正常退出，但 {DISABLE_ENV}=1，跳过安全模式")

    data = {
        "pid": os.getpid(),
        "started_at": _now_iso(),
        "started_ts": time.time(),
        "graceful": False,
    }
    _write_json(SESSION_FILE, data)
    if crashed:
        logger.warning(
            f"上次会话标记残留（crashed=True，上次退出码={previous.get('exit_code')}），"
            f"本次安全模式={is_active()}"
        )
    return status()


def mark_graceful(reason: str = "shutdown") -> None:
    """标记「本次是正常退出」。

    谁调用：
      - FastAPI lifespan 结束（Ctrl+C / 容器停止）；
      - 桌面端 Tauri 在 taskkill 掉 sidecar 之前发一次 POST（否则强杀会留下标记，
        下次启动被误判成崩溃）。
    只写标记不删文件：真正的清理在 end_session()，这样可以区分「标记了但没跑完清理」。
    """
    data = _read_json(SESSION_FILE)
    if not data:
        return
    data.update({"graceful": True, "ended_at": _now_iso(), "end_reason": reason, "exit_code": 0})
    _write_json(SESSION_FILE, data)


def end_session(reason: str = "shutdown") -> None:
    """正常退出：标记 + 删除会话文件，下次启动就不会误判成崩溃。"""
    mark_graceful(reason)
    _remove(SESSION_FILE)


# ---------------------------------------------------------------- GPU 失败冷却


def record_gpu_failure(reason: str, *, duration_days: int = GPU_COOLDOWN_DAYS) -> Dict[str, object]:
    """记录一次 GPU 失败（加载失败 / 原生崩溃前的最后一步）。

    冷却期内 auto 模式不再尝试 GPU；WHISPER_DEVICE=cuda 的强制请求仍会尝试，
    但会带上「处于冷却期」的提示 —— 用户明确要试就让他试，但别再自动重试。
    """
    now = time.time()
    data = {
        "reason": str(reason)[:1000],
        "recorded_at": _now_iso(now),
        "recorded_ts": now,
        "until_ts": now + duration_days * 86400,
        "until": _now_iso(now + duration_days * 86400),
        "duration_days": duration_days,
    }
    _write_json(COOLDOWN_FILE, data)
    logger.warning(f"已记录 GPU 失败，{duration_days} 天内 auto 模式使用 CPU：{reason}")
    return data


def clear_gpu_failure() -> None:
    _remove(COOLDOWN_FILE)


def gpu_cooldown() -> Dict[str, object]:
    """当前 GPU 冷却状态：{active, until, remaining_days, reason, recorded_at}。"""
    data = _read_json(COOLDOWN_FILE)
    if not data:
        return {"active": False, "until": None, "remaining_days": 0, "reason": "", "recorded_at": None}
    until_ts = float(data.get("until_ts") or 0.0)
    now = time.time()
    active = until_ts > now
    remaining = max(0.0, (until_ts - now) / 86400.0) if active else 0.0
    return {
        "active": active,
        "until": data.get("until"),
        "remaining_days": round(remaining, 1),
        "reason": data.get("reason") or "",
        "recorded_at": data.get("recorded_at"),
    }
