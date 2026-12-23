"""Windows 下 CUDA 运行库（cuDNN 9 / cuBLAS 12）预检与 DLL 搜索路径注册。

为什么需要（2.5.0 P0，用户实机）：
    正常生成笔记时后端进程直接退出，日志只有三行：
        Could not locate cudnn_ops64_9.dll. Please make sure it is in your library path!
        Invalid handle. Cannot load symbol cudnnCreateTensorDescriptor
        [Backend terminated] code=-1073740791   # 0xC0000409
    顺序是：faster-whisper 创建成功 → 日志「CUDA 启用，使用 GPU」→ 第一次
    transcribe 时 ctranslate2 在原生层动态加载 cuDNN，缺 DLL 直接 abort。
    0xC0000409 是 fail-fast 类型的进程级终止，Python 的 try/except 拦不住，
    faulthandler 也恢复不了 —— 只能**在决定用 GPU 之前**先做一次纯 ctypes 探测。

本模块只依赖标准库，做三件事：
  1) 汇总所有可能放着 cuDNN / cuBLAS 的目录（随包 _internal、site-packages、
     系统安装目录、环境变量、PATH），并把存在的目录注册进 DLL 搜索路径
     （os.add_dll_directory + PATH，两种方式都要：前者是 Python 3.8+ 推荐做法，
     后者是 ctranslate2 的 C 扩展按传统方式找依赖时用的）；
  2) 用 ctypes.WinDLL 逐个尝试真实加载必需 DLL，缺哪个如实报告；
  3) 给出「能不能安全用 GPU」的结论 + 中文原因，交由 whisper_device 决定回退 CPU。

边界：本模块只能消除「缺库」这一类原生崩溃。DLL 版本不匹配、驱动异常、显存 OOM
仍可能在原生层崩；彻底隔离需要把转写放进子进程，说明见 whisper_device.py 末尾。
"""
import ctypes
import glob
import importlib.util
import os
import sys
import time
from typing import Dict, List, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

# ctranslate2 的 CUDA 12 推理路径必需（缺任何一个都会在首次推理时原生崩溃）：
#   cudnn_ops64_9 / cudnn_cnn64_9 —— cuDNN 9 拆分后的算子与卷积库
#   cublas64_12                   —— 矩阵乘（其依赖 cublasLt64_12 由系统解析）
REQUIRED_DLLS = (
    "cudnn_ops64_9.dll",
    "cudnn_cnn64_9.dll",
    "cublas64_12.dll",
)

# 有则更好，缺失只提示不判负：避免「明明能跑却被预检拦成 CPU」
OPTIONAL_DLLS = (
    "cudnn64_9.dll",
    "cudnn_heuristic64_9.dll",
    "cudnn_graph64_9.dll",
    "cublasLt64_12.dll",
    "cudart64_12.dll",
)

_ENV_LIB_DIR = "PAGEBOY_CUDA_LIB_DIR"
# 旧名仍读：升级用户的排障脚本可能还在用
_ENV_LIB_DIR_LEGACY = "BILINOTE_CUDA_LIB_DIR"

_CACHE_TTL_SECONDS = 10.0
_cache: Dict[str, object] = {"at": 0.0, "result": None}
# add_dll_directory 返回的句柄必须保活：一旦被 GC，注册的搜索路径就失效了
_dll_dir_handles: List[object] = []
_loaded_handles: List[object] = []


def _is_windows() -> bool:
    """抽成函数便于单测在 Linux 上模拟 Windows 分支。"""
    return os.name == "nt"


def _install_base() -> Optional[str]:
    """安装目录：打包后是 exe 所在目录，源码运行是 backend/ 的上级仓库根。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # 本文件在 backend/app/utils/，上三级即 backend/
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _site_packages_nvidia_dirs() -> List[str]:
    """pip 安装的 nvidia-cudnn-cu12 / nvidia-cublas-cu12 的 bin 目录。"""
    out: List[str] = []
    try:
        spec = importlib.util.find_spec("nvidia")
        for root in list(getattr(spec, "submodule_search_locations", None) or []):
            for pkg in ("cudnn", "cublas", "cuda_runtime"):
                out.append(os.path.join(root, pkg, "bin"))
    except Exception as e:  # namespace 包查找失败不应影响主流程
        logger.debug(f"查找 nvidia site-packages 目录失败：{e}")
    return out


def _system_dirs() -> List[str]:
    """系统级 CUDA / cuDNN 安装目录（绿色版没进 PATH 时兜底）。"""
    if not _is_windows():
        return []
    out: List[str] = []
    patterns = [
        r"C:\Program Files\NVIDIA\CUDNN\v9*\bin",
        r"C:\Program Files\NVIDIA\CUDNN\v9*\bin\x64",
        r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v12*\bin",
    ]
    for pattern in patterns:
        try:
            out.extend(glob.glob(pattern))
        except OSError:
            continue
    return out


def _candidate_dirs() -> List[tuple]:
    """(目录, 来源) 候选列表；来源用于前端展示「到底查了哪里」。"""
    out: List[tuple] = []

    def add(path: str, source: str) -> None:
        if path:
            out.append((path, source))

    # 1) 随包 / 安装目录：解压即用的位置，优先级最高
    base = _install_base()
    if base:
        add(os.path.join(base, "_internal", "cudnn", "bin"), "bundled")
        add(os.path.join(base, "_internal", "cublas", "bin"), "bundled")
        add(os.path.join(base, "_internal", "cuda", "bin"), "bundled")
        add(os.path.join(base, "_internal", "nvidia", "cudnn", "bin"), "bundled")
        add(os.path.join(base, "_internal", "nvidia", "cublas", "bin"), "bundled")
        add(os.path.join(base, "_internal", "nvidia", "cuda_runtime", "bin"), "bundled")
        add(os.path.join(base, "_internal"), "bundled")
        add(os.path.join(base, "cudnn", "bin"), "bundled")
        add(os.path.join(base, "cuda", "bin"), "bundled")
        add(base, "bundled")

    # 2) 显式环境变量（用户自定义目录：可以是 bin 目录，也可以是它的父目录）
    for env_name in (_ENV_LIB_DIR, _ENV_LIB_DIR_LEGACY, "CUDNN_PATH", "CUDNN_BIN_PATH"):
        raw = (os.getenv(env_name) or "").strip().strip('"')
        if not raw:
            continue
        add(raw, "env")
        add(os.path.join(raw, "bin"), "env")
        add(os.path.join(raw, "bin", "x64"), "env")

    # 3) pip 包 / conda 环境
    for path in _site_packages_nvidia_dirs():
        add(path, "site-packages")
    conda_prefix = (os.getenv("CONDA_PREFIX") or "").strip()
    if conda_prefix:
        add(os.path.join(conda_prefix, "Library", "bin"), "site-packages")
        add(os.path.join(conda_prefix, "lib"), "site-packages")

    # 4) 系统安装目录 + CUDA_PATH
    cuda_path = (os.getenv("CUDA_PATH") or "").strip()
    if cuda_path:
        add(os.path.join(cuda_path, "bin"), "system")
    for path in _system_dirs():
        add(path, "system")

    # 5) PATH 本身（DLL 会被系统按 PATH 找到）
    for path in (os.getenv("PATH") or "").split(os.pathsep):
        add(path, "path")

    return out


def search_dirs() -> List[Dict[str, object]]:
    """所有会被检查的目录（去重、保序、绝对路径），带来源与是否存在标记。"""
    seen = set()
    out: List[Dict[str, object]] = []
    for raw, source in _candidate_dirs():
        try:
            path = os.path.abspath(raw)
        except OSError:
            continue
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "path": path,
            "source": source,
            "exists": os.path.isdir(path),
        })
    return out


def register_dll_dirs(dirs: Optional[List[Dict[str, object]]] = None) -> List[str]:
    """把存在的候选目录注册进 DLL 搜索路径，返回实际注册的目录。

    必须在 import ctranslate2 / faster_whisper 之前调用（模块顶层 import 时即可）。
    """
    if not _is_windows():
        return []
    registered: List[str] = []
    for item in (dirs if dirs is not None else search_dirs()):
        if not item.get("exists"):
            continue
        path = str(item["path"])
        try:
            handle = os.add_dll_directory(path)
            _dll_dir_handles.append(handle)
        except (AttributeError, OSError) as e:
            logger.debug(f"add_dll_directory 失败（继续用 PATH 兜底）{path}: {e}")
        current = os.environ.get("PATH", "")
        normalized = {os.path.normcase(p) for p in current.split(os.pathsep) if p}
        if os.path.normcase(path) not in normalized:
            os.environ["PATH"] = path + os.pathsep + current
        registered.append(path)
    return registered


def _find_dll_path(dll_name: str, dirs: List[Dict[str, object]]) -> Optional[str]:
    for item in dirs:
        if not item.get("exists"):
            continue
        candidate = os.path.join(str(item["path"]), dll_name)
        try:
            if os.path.isfile(candidate):
                return candidate
        except OSError:
            continue
    return None


def _try_load(dll_name: str, dirs: Optional[List[Dict[str, object]]] = None) -> Dict[str, object]:
    """真实加载一个 DLL：先按候选目录的绝对路径，再退回系统搜索路径。

    返回 {name, ok, path, error}；绝不抛异常（预检本身不能成为新的崩溃源）。
    """
    result: Dict[str, object] = {"name": dll_name, "ok": False, "path": None, "error": None}
    if not _is_windows():
        result["error"] = "非 Windows 平台，跳过 DLL 加载"
        return result

    candidates = dirs if dirs is not None else search_dirs()
    errors: List[str] = []
    for item in candidates:
        if not item.get("exists"):
            continue
        candidate = os.path.join(str(item["path"]), dll_name)
        try:
            if not os.path.isfile(candidate):
                continue
        except OSError:
            continue
        try:
            handle = ctypes.WinDLL(candidate)  # type: ignore[attr-defined]
            _loaded_handles.append(handle)
            result.update(ok=True, path=candidate)
            return result
        except OSError as e:
            errors.append(f"{candidate}: {e}")

    try:
        handle = ctypes.WinDLL(dll_name)  # type: ignore[attr-defined]
        _loaded_handles.append(handle)
        result.update(ok=True, path=_find_dll_path(dll_name, candidates))
        return result
    except OSError as e:
        errors.append(str(e))

    result["error"] = "；".join(errors[:3]) or None
    return result


def _run_precheck(include_ctranslate2: bool = False) -> Dict[str, object]:
    dirs = search_dirs()

    cuda_available = False
    if include_ctranslate2:
        try:
            from app.utils.env_checker import is_cuda_available
            cuda_available = bool(is_cuda_available())
        except Exception as e:
            logger.debug(f"CUDA 设备探测失败（按不可用处理）：{e}")
    else:
        # 只做 DLL 级检查：不 import ctranslate2 / torch。
        # 供子进程探测脚本（cuda_probe_worker）使用，避免父进程碰显卡库。
        logger.debug("CUDA 预检：跳过 ctranslate2 设备探测（DLL-only 模式）")

    result: Dict[str, object] = {
        "platform": "windows" if _is_windows() else os.name,
        "dll_check_supported": _is_windows(),
        "cuda_available": cuda_available,
        "ok": False,
        "missing": [],
        "optional_missing": [],
        "loaded": [],
        "load_errors": {},
        "search_dirs": dirs,
        "reason": "",
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    if not _is_windows():
        # Linux/macOS 上 CUDA 库一般由系统 ld.so 正确解析，ctranslate2 能列出设备即可用，
        # 强行按 Windows 的方式找 .dll 只会误判。
        result["ok"] = cuda_available
        result["reason"] = (
            "非 Windows 平台，跳过 DLL 预检；已检测到 CUDA 设备"
            if cuda_available
            else "未检测到可用的 CUDA 设备（ctranslate2 报告 0 个 GPU），使用 CPU 转写"
        )
        return result

    # 先注册搜索路径再加载：cudnn_ops64_9.dll 自身依赖其它 cuDNN DLL，
    # 只按绝对路径 LoadLibrary 而不注册目录会连带失败。
    register_dll_dirs(dirs)

    loaded: List[Dict[str, object]] = []
    missing: List[str] = []
    errors: Dict[str, str] = {}

    for name in REQUIRED_DLLS:
        info = _try_load(name, dirs)
        if info["ok"]:
            loaded.append({"name": name, "path": info["path"]})
        else:
            missing.append(name)
            if info.get("error"):
                errors[name] = str(info["error"])

    optional_missing: List[str] = []
    for name in OPTIONAL_DLLS:
        info = _try_load(name, dirs)
        if info["ok"]:
            loaded.append({"name": name, "path": info["path"]})
        else:
            optional_missing.append(name)

    result["loaded"] = loaded
    result["missing"] = missing
    result["optional_missing"] = optional_missing
    result["load_errors"] = errors
    result["ok"] = bool(cuda_available and not missing)

    if not cuda_available:
        result["reason"] = "未检测到 NVIDIA GPU（ctranslate2 CUDA 设备数为 0），使用 CPU 转写"
    elif missing:
        result["reason"] = (
            f"缺少 CUDA 运行库：{'、'.join(missing)}；"
            "为避免 ctranslate2 在原生层崩溃（0xC0000409），本次改用 CPU 转写"
        )
    else:
        result["reason"] = "cuDNN 9 / cuBLAS 12 运行库齐全，使用 GPU 加速"
    return result


def precheck(use_cache: bool = True, include_ctranslate2: bool = False) -> Dict[str, object]:
    """CUDA 运行库预检（结果缓存 10 秒，避免监控页轮询反复枚举目录）。

    include_ctranslate2 默认 **False**：默认既不 import ctranslate2 / torch，也不加载
    显卡驱动 —— 主进程直接调用本函数是安全的。只有探测子进程（cuda_probe_worker）
    或单测需要设备数时才显式传 True。
    """
    now = time.time()
    if (
        use_cache
        and include_ctranslate2
        and _cache.get("result") is not None
        and now - float(_cache["at"] or 0.0) < _CACHE_TTL_SECONDS
    ):        return dict(_cache["result"])  # type: ignore[arg-type]
    try:
        result = _run_precheck(include_ctranslate2=include_ctranslate2)
    except Exception as e:
        # 预检自身出错时保守判负：宁可回退 CPU，也不能让异常冒到设备选择逻辑里
        logger.warning(f"CUDA 运行库预检异常，按不可用处理：{e}")
        result = {
            "platform": "windows" if _is_windows() else os.name,
            "dll_check_supported": _is_windows(),
            "cuda_available": False,
            "ok": False,
            "missing": [],
            "optional_missing": [],
            "loaded": [],
            "load_errors": {},
            "search_dirs": search_dirs(),
            "reason": f"CUDA 运行库预检异常，使用 CPU 转写：{e}",
            "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
    if include_ctranslate2:
        # DLL-only 模式（子进程探测用）不回写缓存，避免污染父进程的完整预检结果
        _cache.update(at=now, result=result)
    return dict(result)


def clear_cache() -> None:
    _cache.update(at=0.0, result=None)
