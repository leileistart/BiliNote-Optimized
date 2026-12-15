import os
import subprocess
import sys
from typing import Dict, List, Optional

from dotenv import load_dotenv

from app.utils.logger import get_logger
logger = get_logger(__name__)


def _load_dotenv_from_multiple_paths():
    """尝试多个位置加载 .env，适配源码运行和 PyInstaller 打包场景。

    PyInstaller 打包后当前工作目录是 EXE 所在目录，而源码运行时 .env
    通常在项目根目录或 backend/ 同级。遍历常见候选路径确保能命中。
    """
    candidates = []
    # 1. 当前工作目录（EXE 所在目录）
    candidates.append(os.path.join(os.getcwd(), '.env'))
    # 2. 本脚本所在目录（backend/）
    script_dir = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(script_dir, '.env'))
    # 3. 项目根目录（backend/../.env）
    candidates.append(os.path.join(script_dir, '..', '.env'))
    # 4. PyInstaller 打包后的 _internal/ 子目录
    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        candidates.append(os.path.join(exe_dir, '_internal', '.env'))

    for path in candidates:
        normalized = os.path.normpath(path)
        if os.path.isfile(normalized):
            load_dotenv(normalized)
            return
    # 都没找到，fallback 到默认行为（从 CWD 找）
    load_dotenv()


_load_dotenv_from_multiple_paths()


def ffmpeg_bin_name() -> str:
    """Windows 下真实文件名是 ffmpeg.exe，其它平台是 ffmpeg。"""
    return "ffmpeg.exe" if os.name == "nt" else "ffmpeg"


def _exe_base_dir() -> Optional[str]:
    """安装目录：打包后是 exe 所在目录，源码运行是 backend/ 的上级仓库根。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def bundled_ffmpeg_dirs() -> List[str]:
    """随包 / 用户手动放置 FFmpeg 的目录。

    与 Rust 侧 `bundled_ffmpeg_dirs()` 保持一致（src-tauri/src/lib.rs）：
    安装包的 resources 把 sidecar 的 `_internal` 映射到安装目录，CI 会把
    ffmpeg.exe 放进 `_internal/ffmpeg`；用户按引导手动放到 `<安装目录>\\ffmpeg`
    也要能识别。少列一个目录，2.5.0 就会出现「升级后显示未安装」。
    """
    base = _exe_base_dir()
    if not base:
        return []
    return [
        os.path.join(base, "ffmpeg"),
        os.path.join(base, "bin"),
        os.path.join(base, "_internal", "ffmpeg"),
        os.path.join(base, "_internal"),
        os.path.join(base, "resources", "ffmpeg"),
    ]


def _common_install_dirs() -> List[str]:
    """系统里常见的 FFmpeg 安装目录（绿色版没进 PATH 时兜底）。"""
    if os.name == "nt":
        return [
            r"C:\ffmpeg\bin",
            r"C:\Program Files\ffmpeg\bin",
            r"C:\Program Files (x86)\ffmpeg\bin",
            r"C:\tools\ffmpeg\bin",
            r"C:\ProgramData\chocolatey\bin",
        ]
    if sys.platform == "darwin":
        return ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/opt/local/bin"]
    return ["/usr/local/bin", "/usr/bin", "/bin", "/snap/bin", "/opt/bin", "/usr/local/sbin"]


def _env_candidates() -> List[str]:
    """FFMPEG_BIN_PATH：既允许传「目录」，也允许传「ffmpeg 可执行文件全路径」。"""
    raw = (os.getenv("FFMPEG_BIN_PATH") or "").strip().strip('"').strip("'")
    if not raw:
        return []
    out = [raw]
    if os.path.isdir(raw):
        out.insert(0, os.path.join(raw, ffmpeg_bin_name()))
    return out


def candidate_paths() -> List[str]:
    """按优先级列出所有会被尝试的 ffmpeg 位置（去重、保序）。

    顺序即 `ensure_ffmpeg_or_raise` 的检查顺序：
      1) FFMPEG_BIN_PATH（显式配置优先，桌面端 sidecar 会注入随包目录）
      2) 随包 / 安装目录下的 ffmpeg 目录
      3) 系统 PATH
      4) 常见安装目录
    """
    out: List[str] = []

    def _add(path: str) -> None:
        if not path:
            return
        normalized = os.path.normpath(os.path.expanduser(os.path.expandvars(path)))
        if normalized not in out:
            out.append(normalized)

    for path in _env_candidates():
        _add(path)
    for directory in bundled_ffmpeg_dirs():
        _add(os.path.join(directory, ffmpeg_bin_name()))

    which = None
    try:
        from shutil import which as _which
        which = _which(ffmpeg_bin_name())
    except Exception:  # pragma: no cover - shutil 不会失败，兜底而已
        which = None
    if which:
        _add(which)

    for directory in _common_install_dirs():
        _add(os.path.join(directory, ffmpeg_bin_name()))
    return out


def _probe(path: str) -> bool:
    """实际执行 `ffmpeg -version`，避免「文件在但跑不起来」被误报为可用。"""
    try:
        subprocess.run(
            [path, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=15,
        )
        return True
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return False


def get_ffmpeg_status() -> Dict[str, object]:
    """给部署监控用：是否可用 + 真实路径 + 来源 + 检查过的候选路径。

    不再写死「请添加 PATH」：用户能直接看到 backend 实际用的是哪个 exe，
    排查「随包装了但没生效」时一眼能看出差异。
    """
    checked = candidate_paths()

    def _normalized_set(paths: List[str]) -> set:
        return {
            os.path.normpath(os.path.expanduser(os.path.expandvars(p)))
            for p in paths
            if p
        }

    env_paths = _normalized_set(_env_candidates())
    bundled_paths = _normalized_set(
        [os.path.join(d, ffmpeg_bin_name()) for d in bundled_ffmpeg_dirs()]
    )

    for path in checked:
        if not os.path.isfile(path):
            continue
        if not _probe(path):
            continue
        # 找到就把所在目录前置到 PATH，yt-dlp / 截图等子进程都能直接用
        directory = os.path.dirname(path)
        if directory:
            current = os.environ.get("PATH", "")
            if directory not in current.split(os.pathsep):
                os.environ["PATH"] = directory + os.pathsep + current
        source = "env" if path in env_paths else ("bundled" if path in bundled_paths else "path")
        return {"available": True, "path": path, "source": source, "checked_paths": checked}

    # 最后兜底：PATH 里就叫 ffmpeg（某些 shim / 别名场景 which 拿不到）
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=15,
        )
        return {"available": True, "path": "ffmpeg", "source": "path", "checked_paths": checked}
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        pass

    return {"available": False, "path": None, "source": None, "checked_paths": checked}


def check_ffmpeg_exists() -> bool:
    """检查 ffmpeg 是否可用（配置项 > 随包目录 > PATH > 常见目录）。"""
    status = get_ffmpeg_status()
    if status["available"]:
        logger.info(f"ffmpeg 已安装：{status['path']}（来源 {status['source']}）")
        return True
    logger.info("ffmpeg 未安装，已检查：" + ", ".join(candidate_paths()))
    return False


def ensure_ffmpeg_or_raise():
    """校验 ffmpeg 是否可用，否则抛出异常并提示安装方式。"""
    if not check_ffmpeg_exists():
        logger.error("未检测到 ffmpeg，请先安装后再使用本功能。")
        raise EnvironmentError(
            " 未检测到 ffmpeg，请先安装后再使用本功能。\n"
            "👉 下载地址：https://ffmpeg.org/download.html\n"
            "🪟 Windows 推荐：https://www.gyan.dev/ffmpeg/builds/\n"
            "💡 如果你已安装，请将其路径写入 `.env` 文件，例如：\n"
            "FFMPEG_BIN_PATH=/your/custom/ffmpeg/bin\n"
            "💡 也可以把 ffmpeg.exe 放到「BiliNote 安装目录\\ffmpeg\\」，然后重启后端。"
        )
