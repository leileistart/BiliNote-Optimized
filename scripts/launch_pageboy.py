#!/usr/bin/env python3
"""书童 Pageboy 本地启动器（Windows / macOS / Linux 通用）。

职责：
1. 以本文件位置推导项目根目录，不依赖盘符或当前工作目录；
2. 启动前检查 Python/虚拟环境、Node/包管理器、FFmpeg、端口占用；
3. 将启动日志写入 logs/ 下按日期命名的文件；
4. 等待后端/前端就绪，超时或进程退出时给出中文原因并返回非零退出码。

本脚本不修改业务逻辑，也不读取或写入模型 API Key。
"""

from __future__ import annotations

import argparse
import datetime
import http.client
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple, Union

# 项目根目录 = scripts/ 的上一级。使用 resolve() 后，无论从哪个目录双击/调用，
# 都不会再依赖 D:\... 之类的写死路径。
ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "BillNote_frontend"
LOG_DIR = ROOT / "logs"

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
_PROXY_KEYS = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "http_proxy",
    "https_proxy",
    "ALL_PROXY",
    "all_proxy",
)

Command = Union[List[str], str]


class StartupError(RuntimeError):
    """带中文修复建议的启动错误。"""

    def __init__(self, message: str, hints: Optional[Sequence[str]] = None) -> None:
        super().__init__(message)
        self.hints = list(hints or [])


@dataclass
class PythonRuntime:
    executable: str
    prefix_args: List[str]
    source: str
    is_virtualenv: bool


@dataclass
class NodeRuntime:
    node_executable: str
    node_version: Tuple[int, int, int]
    package_manager: str
    package_manager_name: str


@dataclass
class ManagedProcess:
    name: str
    popen: subprocess.Popen
    log_path: Path


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------


def configure_output_encoding() -> None:
    """尽量把控制台切到 UTF-8，避免 Windows 默认代码页导致中文乱码。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def launcher_log_path() -> Path:
    return LOG_DIR / "Pageboy-{}.log".format(datetime.datetime.now().strftime("%Y%m%d"))


def service_log_path(name: str) -> Path:
    return LOG_DIR / "{}-{}.log".format(name, datetime.datetime.now().strftime("%Y%m%d"))


def log(message: str, level: str = "INFO") -> None:
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = "{} [{}] {}".format(timestamp, level, message)
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        # 极少数控制台仍未切到 UTF-8 时，至少不要让日志本身把启动流程打断。
        encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(line.encode(encoding, "replace").decode(encoding, "replace"), flush=True)

    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with launcher_log_path().open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError as exc:
        print("[警告] 无法写入启动日志 {}：{}".format(launcher_log_path(), exc), flush=True)


def ensure_log_dir() -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise StartupError(
            "无法创建日志目录：{}".format(LOG_DIR),
            [
                "请检查项目目录是否有写入权限。",
                "错误详情：{}".format(exc),
            ],
        )


# ---------------------------------------------------------------------------
# 项目结构 / .env
# ---------------------------------------------------------------------------


def validate_layout() -> None:
    required = [
        (BACKEND_DIR / "main.py", "backend/main.py"),
        (BACKEND_DIR / "requirements.txt", "backend/requirements.txt"),
        (FRONTEND_DIR / "package.json", "BillNote_frontend/package.json"),
    ]
    missing = [label for path, label in required if not path.is_file()]
    if missing:
        raise StartupError(
            "项目目录不完整，启动脚本可能不在仓库根目录。",
            [
                "缺少：{}".format("、".join(missing)),
                "当前推导的项目根目录：{}".format(ROOT),
                "请把启动脚本保留在仓库根目录，或从仓库根目录运行。",
            ],
        )


def _unquote_env_value(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value[0] in ("'", '"'):
        quote = value[0]
        end = value.find(quote, 1)
        if end != -1:
            return value[1:end]
        return value[1:]
    for marker in (" #", "\t#"):
        index = value.find(marker)
        if index != -1:
            value = value[:index]
    return value.strip()


def read_env_from_files(key: str, files: Sequence[Path]) -> Optional[str]:
    for env_file in files:
        try:
            if not env_file.is_file():
                continue
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("export "):
                    stripped = stripped[len("export "):].lstrip()
                if "=" not in stripped:
                    continue
                name, _, raw_value = stripped.partition("=")
                if name.strip() == key:
                    return _unquote_env_value(raw_value)
        except OSError:
            continue
    return None


def read_backend_env(key: str) -> Optional[str]:
    # 后端 load_dotenv 的查找顺序：进程环境变量 > backend/.env > 项目根 .env。
    if key in os.environ:
        return os.environ[key]
    return read_env_from_files(key, (BACKEND_DIR / ".env", ROOT / ".env"))


def read_frontend_env(key: str) -> Optional[str]:
    # vite.config.ts 的 envDir 是项目根目录，因此前端端口只看根 .env。
    return read_env_from_files(key, (ROOT / ".env",))


def parse_port(raw: Optional[str], default: int, label: str) -> int:
    if raw is None or str(raw).strip() == "":
        return default
    value = str(raw).strip()
    try:
        port = int(value)
    except ValueError:
        log("{} 不是有效端口：{!r}，已回退到 {}。".format(label, raw, default), "WARN")
        return default
    if not 1 <= port <= 65535:
        log("{} 超出 1-65535：{}，已回退到 {}。".format(label, port, default), "WARN")
        return default
    return port


def backend_port() -> int:
    return parse_port(read_backend_env("BACKEND_PORT"), 8483, "BACKEND_PORT")


def frontend_port() -> int:
    raw = read_frontend_env("VITE_FRONTEND_PORT")
    if raw is None or str(raw).strip() == "":
        raw = read_frontend_env("FRONTEND_PORT")
    return parse_port(raw, 3015, "VITE_FRONTEND_PORT")


# ---------------------------------------------------------------------------
# 子进程命令
# ---------------------------------------------------------------------------


def command_for(executable: str, args: Sequence[str]) -> Command:
    """构造命令；Windows 下 .cmd/.bat 需要交给 cmd.exe 执行。"""
    if os.name == "nt" and Path(executable).suffix.lower() in (".cmd", ".bat"):
        inner = subprocess.list2cmdline([executable] + list(args))
        return 'cmd.exe /d /s /c "{}"'.format(inner)
    return [executable] + list(args)


def format_command(command: Command) -> str:
    if isinstance(command, str):
        return command
    if os.name == "nt":
        return subprocess.list2cmdline(command)
    return " ".join(shlex.quote(part) for part in command)


def run_capture(
    command: Command,
    cwd: Optional[Path] = None,
    timeout: int = 30,
    env: Optional[dict] = None,
) -> subprocess.CompletedProcess:
    kwargs = dict(
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if os.name == "nt":
        kwargs["creationflags"] = _CREATE_NO_WINDOW
    return subprocess.run(command, **kwargs)


def build_child_env(ffmpeg_path: Optional[Path] = None) -> dict:
    env = os.environ.copy()
    # 与旧启动脚本保持一致：清掉失效代理，避免 127.0.0.1 的本地请求被代理截走。
    for key in _PROXY_KEYS:
        env.pop(key, None)
    env["NO_PROXY"] = "localhost,127.0.0.1,::1"
    env["no_proxy"] = env["NO_PROXY"]
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if ffmpeg_path is not None:
        ffmpeg_dir = str(ffmpeg_path.parent)
        path_parts = env.get("PATH", "").split(os.pathsep)
        if ffmpeg_dir not in path_parts:
            env["PATH"] = ffmpeg_dir + os.pathsep + env.get("PATH", "")
    return env


# ---------------------------------------------------------------------------
# Python / 虚拟环境
# ---------------------------------------------------------------------------


def _venv_python_candidates() -> Iterable[Tuple[Path, str]]:
    if os.name == "nt":
        subdir, exe = "Scripts", "python.exe"
    else:
        subdir, exe = "bin", "python"
    for venv_name in ("venv", ".venv"):
        yield BACKEND_DIR / venv_name / subdir / exe, "backend/{}".format(venv_name)


def _resolve_explicit_python(value: str) -> Optional[str]:
    candidate = Path(value).expanduser()
    if candidate.is_file():
        return str(candidate)
    return shutil.which(value)


def resolve_python(explicit: Optional[str] = None) -> PythonRuntime:
    if explicit:
        resolved = _resolve_explicit_python(explicit)
        if not resolved:
            raise StartupError(
                "--python 指定的解释器不存在或不可执行：{}".format(explicit),
                [
                    '请传入 python.exe 的完整路径，例如：--python "C:\\...\\backend\\venv\\Scripts\\python.exe"',
                    "或不传 --python，让启动器自动查找 backend\\venv。",
                ],
            )
        return PythonRuntime(resolved, [], "命令行 --python", False)

    for candidate, label in _venv_python_candidates():
        if candidate.is_file():
            return PythonRuntime(str(candidate), [], label, True)

    conda_prefix = os.environ.get("CONDA_PREFIX")
    if conda_prefix:
        conda_python = Path(conda_prefix) / ("python.exe" if os.name == "nt" else "bin/python")
        if conda_python.is_file():
            return PythonRuntime(str(conda_python), [], "当前 conda 环境", True)

    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            return PythonRuntime(found, [], "PATH 中的 {}".format(name), False)

    py_launcher = shutil.which("py")
    if py_launcher:
        return PythonRuntime(py_launcher, ["-3"], "Windows py 启动器", False)

    raise StartupError(
        "未检测到 Python 解释器。",
        [
            "请安装 Python 3.11 或更高版本：https://www.python.org/downloads/",
            "安装时勾选 “Add Python to PATH”，然后重新双击启动脚本。",
            "如果已经创建虚拟环境，请确认 backend\\venv\\Scripts\\python.exe 存在。",
        ],
    )


def _parse_version(text: str) -> Optional[Tuple[int, int, int]]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def check_python(runtime: PythonRuntime) -> Tuple[int, int, int]:
    if not runtime.is_virtualenv:
        log(
            "未发现 backend\\venv 或 backend\\.venv，将使用系统 Python。"
            "建议在 backend 目录创建虚拟环境，避免污染全局依赖。",
            "WARN",
        )

    version_command = command_for(
        runtime.executable,
        runtime.prefix_args + ["-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
    )
    try:
        result = run_capture(version_command, timeout=20, env=build_child_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartupError(
            "无法运行 Python 解释器：{}".format(runtime.executable),
            [
                "错误详情：{}".format(exc),
                "请确认该文件是有效的 Python，而不是 Windows 应用商店占位程序。",
            ],
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise StartupError(
            "Python 解释器不可用：{}".format(runtime.executable),
            [
                "退出码：{}".format(result.returncode)
                + ("，输出：{}".format(detail) if detail else ""),
                "请重新安装 Python 3.11+，或在 backend 目录重建虚拟环境。",
            ],
        )

    version = _parse_version(result.stdout)
    if version is None:
        raise StartupError(
            "无法识别 Python 版本：{!r}".format(result.stdout.strip()),
            ["请确认 python --version 能正常输出版本号。"],
        )
    version_text = ".".join(str(part) for part in version)
    if version < (3, 11, 0):
        raise StartupError(
            "Python 版本过低：当前 {}，需要 3.11 或更高版本。".format(version_text),
            [
                "请安装 Python 3.11+：https://www.python.org/downloads/",
                "然后在 {} 目录重建虚拟环境：python -m venv venv".format(BACKEND_DIR),
                '再安装依赖："{}" -m pip install -r "{}"'.format(
                    runtime.executable, BACKEND_DIR / "requirements.txt"
                ),
            ],
        )
    log("Python {} 可用（{}）".format(version_text, runtime.source))

    dependency_command = command_for(
        runtime.executable,
        runtime.prefix_args + ["-c", "import fastapi, uvicorn, sqlalchemy, dotenv"],
    )
    try:
        result = run_capture(dependency_command, cwd=BACKEND_DIR, timeout=60, env=build_child_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartupError(
            "检查后端 Python 依赖时失败。",
            [
                "错误详情：{}".format(exc),
                '请手动运行："{}" -c "import fastapi, uvicorn, sqlalchemy, dotenv"'.format(
                    runtime.executable
                ),
            ],
        )
    if result.returncode != 0:
        detail_lines = (result.stderr or result.stdout or "").strip().splitlines()
        last_line = detail_lines[-1] if detail_lines else ""
        raise StartupError(
            "后端 Python 依赖不完整（缺少 fastapi / uvicorn / sqlalchemy / python-dotenv 等）。",
            [
                "请在 {} 目录执行：".format(BACKEND_DIR),
                '"{}" -m pip install -r "{}"'.format(
                    runtime.executable, BACKEND_DIR / "requirements.txt"
                ),
                "原始错误：{}".format(last_line) if last_line else "原始错误见上方日志。",
            ],
        )
    return version


# ---------------------------------------------------------------------------
# Node / 包管理器 / 前端依赖
# ---------------------------------------------------------------------------


def resolve_node() -> NodeRuntime:
    node_executable = shutil.which("node")
    if not node_executable:
        raise StartupError(
            "未检测到 Node.js。",
            [
                "请安装 Node.js 20 或更高版本：https://nodejs.org/",
                "安装后重新打开命令行/双击启动脚本，确保 node 在 PATH 中。",
            ],
        )

    try:
        result = run_capture(
            command_for(node_executable, ["--version"]), timeout=20, env=build_child_env()
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StartupError(
            "无法运行 Node.js：{}".format(node_executable),
            ["错误详情：{}".format(exc), "请确认 Node.js 安装完整，并重新打开终端。"],
        )
    if result.returncode != 0:
        raise StartupError(
            "Node.js 无法正常执行：{}".format(node_executable),
            [
                "输出：{}".format((result.stderr or result.stdout).strip()),
                "请重新安装 Node.js 20+。",
            ],
        )

    node_version = _parse_version(result.stdout)
    if node_version is None:
        raise StartupError(
            "无法识别 Node.js 版本：{!r}".format(result.stdout.strip()),
            ["请确认 node --version 能正常输出，例如 v20.11.0。"],
        )
    version_text = ".".join(str(part) for part in node_version)
    if node_version[0] < 20:
        raise StartupError(
            "Node.js 版本过低：当前 {}，需要 20 或更高版本。".format(version_text),
            [
                "请升级 Node.js：https://nodejs.org/",
                "升级后删除并重新安装前端依赖：cd BillNote_frontend && pnpm install",
            ],
        )
    log("Node.js {} 可用（{}）".format(version_text, node_executable))

    for name in ("pnpm", "npm"):
        found = shutil.which(name)
        if not found:
            continue
        try:
            result = run_capture(
                command_for(found, ["--version"]), timeout=20, env=build_child_env()
            )
        except (OSError, subprocess.TimeoutExpired):
            log("检测到 {}，但无法执行：{}，尝试下一个包管理器。".format(name, found), "WARN")
            continue
        if result.returncode != 0:
            log("检测到 {}，但 --version 执行失败，尝试下一个包管理器。".format(name), "WARN")
            continue
        version = (result.stdout or result.stderr).strip()
        log("包管理器 {} 可用（{}，版本 {}）".format(name, found, version))
        return NodeRuntime(node_executable, node_version, found, name)

    raise StartupError(
        "未检测到可用的包管理器（pnpm 或 npm）。",
        [
            "安装 pnpm（推荐）：npm install -g pnpm",
            "或确认 npm 已随 Node.js 安装，并在 PATH 中可用。",
            "安装后重新打开命令行/双击启动脚本。",
        ],
    )


def check_frontend_deps(node: NodeRuntime) -> None:
    node_modules = FRONTEND_DIR / "node_modules"
    vite_package = node_modules / "vite"
    if not node_modules.is_dir() or not vite_package.is_dir():
        raise StartupError(
            "前端依赖未安装（缺少 BillNote_frontend/node_modules 或 vite）。",
            [
                "请在 {} 目录执行：{} install".format(
                    FRONTEND_DIR, node.package_manager_name
                ),
                "如果下载慢，可先配置 npm/pnpm 国内镜像再重试。",
                "检测到的包管理器：{}（{}）".format(
                    node.package_manager_name, node.package_manager
                ),
            ],
        )
    log("前端依赖目录检查通过（node_modules/vite 已存在）")


# ---------------------------------------------------------------------------
# FFmpeg
# ---------------------------------------------------------------------------


def _command_works(command: Command, timeout: int = 15) -> bool:
    try:
        result = run_capture(command, timeout=timeout, env=build_child_env())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def resolve_ffmpeg() -> Optional[Path]:
    configured = (read_backend_env("FFMPEG_BIN_PATH") or "").strip().strip('"').strip("'")
    candidates: List[Path] = []
    if configured:
        configured_path = Path(configured).expanduser()
        if configured_path.is_dir():
            candidates.extend([configured_path / "ffmpeg.exe", configured_path / "ffmpeg"])
        elif configured_path.is_file():
            candidates.append(configured_path)
        else:
            log("FFMPEG_BIN_PATH 指向的路径不存在：{}".format(configured_path), "WARN")

    found = shutil.which("ffmpeg")
    if found:
        candidates.append(Path(found))

    seen = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file() and _command_works(command_for(str(candidate), ["-version"])):
            return candidate
    return None


def check_ffmpeg() -> Path:
    ffmpeg_path = resolve_ffmpeg()
    if ffmpeg_path is None:
        raise StartupError(
            "未检测到可用的 FFmpeg。",
            [
                "Windows 下载地址：https://www.gyan.dev/ffmpeg/builds/",
                "解压后把 bin 目录写入项目根目录 .env，例如：FFMPEG_BIN_PATH=C:\\ffmpeg\\bin",
                "或把 ffmpeg.exe 所在目录加入系统 PATH，然后重新启动。",
                "安装完成后可在命令行执行 ffmpeg -version 验证。",
            ],
        )
    log("FFmpeg 可用：{}".format(ffmpeg_path))
    return ffmpeg_path


# ---------------------------------------------------------------------------
# 端口 / HTTP 就绪探测
# ---------------------------------------------------------------------------


_HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _http_get(url: str, timeout: float = 2.0, max_bytes: int = 8192) -> Optional[Tuple[int, bytes]]:
    try:
        with _HTTP_OPENER.open(url, timeout=timeout) as response:
            status = getattr(response, "status", response.getcode())
            return status, response.read(max_bytes)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return None


def probe_backend(url: str, timeout: float = 2.0) -> bool:
    result = _http_get(url, timeout=timeout)
    if not result:
        return False
    status, body = result
    if status != 200:
        return False
    try:
        payload = json.loads(body.decode("utf-8", errors="replace"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(payload, dict) and payload.get("code") == 0


def probe_frontend(url: str, timeout: float = 2.0) -> bool:
    result = _http_get(url, timeout=timeout)
    if not result:
        return False
    status, body = result
    if status != 200:
        return False
    # 正常情况标题里有 Pageboy；用户自定义标题时再用 Vite 的 #root 兜底。
    lowered = body.lower()
    return b"Pageboy" in body or b'id="root"' in lowered


def probe_with_retry(probe, url: str, seconds: int) -> bool:
    deadline = time.monotonic() + max(0, seconds)
    while time.monotonic() < deadline:
        if probe(url):
            return True
        time.sleep(0.5)
    return probe(url)


def port_owner_hint(port: int) -> str:
    if os.name == "nt":
        return "查看占用进程：netstat -ano | findstr :{}，然后执行 taskkill /PID <PID> /F".format(port)
    return "查看占用进程：lsof -i :{} 或 ss -ltnp | grep :{}".format(port, port)


# ---------------------------------------------------------------------------
# 进程启动 / 停止 / 等待
# ---------------------------------------------------------------------------


def spawn_logged(
    name: str, command: Command, cwd: Path, log_path: Path, env: dict
) -> ManagedProcess:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handle = log_path.open("a", encoding="utf-8", errors="replace")
    except OSError as exc:
        raise StartupError(
            "无法创建{}日志文件：{}".format(name, log_path),
            ["错误详情：{}".format(exc), "请检查 logs 目录权限后重试。"],
        )

    try:
        handle.write(
            "\n===== {} 启动 {} =====\n".format(
                datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), name
            )
        )
        handle.write("目录：{}\n".format(cwd))
        handle.write("命令：{}\n".format(format_command(command)))
        handle.flush()

        kwargs = dict(
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=env,
        )
        if os.name == "nt":
            kwargs["creationflags"] = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        popen = subprocess.Popen(command, **kwargs)
        log("{}已启动（PID {}），日志：{}".format(name, popen.pid, log_path))
        return ManagedProcess(name=name, popen=popen, log_path=log_path)
    except OSError as exc:
        raise StartupError(
            "无法启动{}进程。".format(name),
            [
                "命令：{}".format(format_command(command)),
                "错误详情：{}".format(exc),
                "日志：{}".format(log_path),
            ],
        )
    finally:
        handle.close()


def terminate_process_tree(process: ManagedProcess) -> None:
    popen = process.popen
    if popen.poll() is not None:
        return
    log("正在停止{}进程（PID {}）...".format(process.name, popen.pid), "WARN")
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(popen.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                timeout=15,
            )
        else:
            try:
                child_pgid = os.getpgid(popen.pid)
                # spawn_logged 用 start_new_session=True 启动子进程；这里再判断一次，
                # 避免误把启动器自身所在的进程组一起杀掉。
                if child_pgid != os.getpgid(0):
                    os.killpg(child_pgid, signal.SIGTERM)
                else:
                    popen.terminate()
            except OSError:
                popen.terminate()
    except (OSError, subprocess.TimeoutExpired) as exc:
        log("停止{}进程失败：{}".format(process.name, exc), "WARN")

    try:
        popen.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            popen.kill()
        except OSError:
            pass


def wait_for_service(
    name: str,
    url: str,
    timeout: int,
    process: ManagedProcess,
    probe,
    port: int,
) -> None:
    log("等待{}就绪（最多 {} 秒）：{}".format(name, timeout, url))
    started_at = time.monotonic()
    deadline = started_at + timeout
    next_report = 15

    while time.monotonic() < deadline:
        if process.popen.poll() is not None:
            raise StartupError(
                "{}进程已退出（退出码 {}），未能就绪。".format(
                    name, process.popen.returncode
                ),
                [
                    "查看{}日志：{}".format(name, process.log_path),
                    "常见原因：依赖缺失、配置错误、端口被占用。",
                ],
            )
        if probe(url):
            elapsed = int(time.monotonic() - started_at)
            log("{}已就绪（耗时 {} 秒）".format(name, elapsed))
            return
        elapsed = int(time.monotonic() - started_at)
        if elapsed >= next_report:
            log("仍在等待{}... 已等待 {} 秒 / {} 秒".format(name, elapsed, timeout))
            next_report += 15
        time.sleep(1)

    hints = [
        "查看{}日志：{}".format(name, process.log_path),
        "请检查日志中的报错；若首次启动较慢，可加大 --backend-timeout / --frontend-timeout。",
    ]
    if is_port_open(port):
        hints.append("端口 {} 当前仍被占用，可能上次进程未退出。".format(port))
    hints.append(port_owner_hint(port))
    raise StartupError(
        "{}在 {} 秒内未就绪（超时）。".format(name, timeout),
        hints,
    )


def open_browser(url: str) -> None:
    try:
        opened = webbrowser.open(url, new=2)
    except Exception as exc:
        log("自动打开浏览器失败（{}），请手动访问：{}".format(exc, url), "WARN")
        return
    if opened:
        log("已在默认浏览器打开：{}".format(url))
    else:
        log("未自动打开浏览器，请手动访问：{}".format(url), "WARN")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="书童 Pageboy 本地启动器：检查依赖并启动后端 + 前端。",
    )
    parser.add_argument(
        "--python",
        help="指定后端 Python 解释器路径（默认自动查找 backend/venv）",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="启动完成后不自动打开浏览器",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="只做前置检查，不启动服务",
    )
    parser.add_argument(
        "--backend-timeout",
        type=int,
        default=180,
        help="等待后端就绪的超时秒数（默认 180）",
    )
    parser.add_argument(
        "--frontend-timeout",
        type=int,
        default=120,
        help="等待前端就绪的超时秒数（默认 120）",
    )
    args = parser.parse_args(argv)
    if args.backend_timeout <= 0:
        parser.error("--backend-timeout 必须大于 0")
    if args.frontend_timeout <= 0:
        parser.error("--frontend-timeout 必须大于 0")
    return args


def run(args: argparse.Namespace) -> int:
    ensure_log_dir()
    log("=" * 64)
    log("书童 Pageboy 本地启动器")
    log("项目根目录：{}".format(ROOT))
    log("启动日志：{}".format(launcher_log_path()))
    validate_layout()

    backend_port_number = backend_port()
    frontend_port_number = frontend_port()
    backend_url = "http://127.0.0.1:{}/api/sys_check".format(backend_port_number)
    frontend_url = "http://127.0.0.1:{}/".format(frontend_port_number)
    log("后端端口：{}，前端端口：{}".format(backend_port_number, frontend_port_number))

    backend_ready = False
    if is_port_open(backend_port_number):
        if probe_with_retry(probe_backend, backend_url, 5):
            backend_ready = True
            log("检测到已有 Pageboy 后端在端口 {} 运行，复用该实例。".format(backend_port_number))
        else:
            raise StartupError(
                "端口 {} 已被占用，但不是可用的 Pageboy 后端。".format(backend_port_number),
                [
                    port_owner_hint(backend_port_number),
                    "请关闭占用该端口的程序，或在 .env 中修改 BACKEND_PORT 后重试。",
                ],
            )

    frontend_ready = False
    if is_port_open(frontend_port_number):
        if probe_with_retry(probe_frontend, frontend_url, 5):
            frontend_ready = True
            log("检测到已有 Pageboy 前端在端口 {} 运行，复用该实例。".format(frontend_port_number))
        else:
            raise StartupError(
                "端口 {} 已被占用，但不是可用的 Pageboy 前端。".format(frontend_port_number),
                [
                    port_owner_hint(frontend_port_number),
                    "请关闭占用该端口的程序，或在 .env 中修改 VITE_FRONTEND_PORT 后重试。",
                ],
            )

    backend_log = service_log_path("backend")
    frontend_log = service_log_path("frontend")
    started: List[ManagedProcess] = []

    try:
        if not backend_ready or args.check:
            python_runtime = resolve_python(args.python)
            check_python(python_runtime)
            ffmpeg_path = check_ffmpeg()
            if args.check:
                log("后端前置检查通过（--check 模式，不启动后端）。")
            else:
                env = build_child_env(ffmpeg_path)
                command = command_for(
                    python_runtime.executable, python_runtime.prefix_args + ["main.py"]
                )
                backend_process = spawn_logged("后端", command, BACKEND_DIR, backend_log, env)
                started.append(backend_process)
                wait_for_service(
                    "后端",
                    backend_url,
                    args.backend_timeout,
                    backend_process,
                    probe_backend,
                    backend_port_number,
                )
        else:
            log("后端已运行，跳过 Python / FFmpeg 检查。")

        if not frontend_ready or args.check:
            node_runtime = resolve_node()
            check_frontend_deps(node_runtime)
            if args.check:
                log("前端前置检查通过（--check 模式，不启动前端）。")
            else:
                env = build_child_env()
                command = command_for(node_runtime.package_manager, ["run", "dev"])
                frontend_process = spawn_logged(
                    "前端", command, FRONTEND_DIR, frontend_log, env
                )
                started.append(frontend_process)
                wait_for_service(
                    "前端",
                    frontend_url,
                    args.frontend_timeout,
                    frontend_process,
                    probe_frontend,
                    frontend_port_number,
                )
        else:
            log("前端已运行，跳过 Node / 包管理器检查。")

        if args.check:
            log("前置检查全部通过。")
            return 0

        if not args.no_browser:
            open_browser("http://localhost:{}/".format(frontend_port_number))

        log("=" * 64)
        log("书童 Pageboy 启动完成")
        log("前端页面：http://localhost:{}/".format(frontend_port_number))
        log("后端健康检查：{}".format(backend_url))
        log("启动日志：{}".format(launcher_log_path()))
        if not backend_ready:
            log("后端日志：{}".format(backend_log))
        if not frontend_ready:
            log("前端日志：{}".format(frontend_log))
        log("后台服务会继续运行，关闭启动窗口不会停止它们。")
        log("=" * 64)
        return 0
    except BaseException:
        for process in reversed(started):
            try:
                terminate_process_tree(process)
            except Exception as exc:
                log("清理{}进程时出错：{}".format(process.name, exc), "WARN")
        raise


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_output_encoding()
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    try:
        return run(args)
    except StartupError as exc:
        log("启动失败：{}".format(exc), "ERROR")
        for hint in exc.hints:
            log("怎么办：{}".format(hint), "HINT")
        log("完整日志：{}".format(launcher_log_path()), "HINT")
        return 1
    except KeyboardInterrupt:
        log("启动已取消（Ctrl+C）。", "WARN")
        log("完整日志：{}".format(launcher_log_path()), "HINT")
        return 130
    except Exception as exc:
        log("未预期的错误：{}".format(exc), "ERROR")
        log(traceback.format_exc(), "ERROR")
        log("完整日志：{}".format(launcher_log_path()), "HINT")
        return 1


if __name__ == "__main__":
    sys.exit(main())
