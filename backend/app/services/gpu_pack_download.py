"""GPU 加速包的在线下载与安装。

背景：`gpu_pack.py` 只做「检测 + 入口」，manifest 里的 `download` 字段留空时前端显示
「暂无下载源」。本模块把在线下载这条链路打通：

    下载（临时文件）→ SHA256 校验 → 解压到临时目录 → 按 manifest 拷进目标目录 → 清理

设计约束：
  - **失败不落地半成品**：全部在临时目录里完成，校验或解压失败时目标目录一个字节都不动，
    临时目录在 finally 里删除。
  - **只从 HTTPS 下载**，且 manifest 给了 `sha256` 就必须校验通过才安装。
  - **只装 manifest 声明的文件**（files + optional_files），压缩包里其它内容一律忽略，
    避免把无关可执行文件塞进安装目录。
  - 单任务：同一时间只允许一个下载在进行，重复 start 直接返回当前状态。
  - 状态只存在内存里（重启即回到 idle），不写盘。
"""

import hashlib
import os
import shutil
import tempfile
import threading
import time
import zipfile
from typing import Any, Dict, List, Optional, Tuple

from app.services.gpu_pack import install_base, load_manifest, status as pack_status
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 下载状态机
STATE_IDLE = "idle"
STATE_DOWNLOADING = "downloading"
STATE_VERIFYING = "verifying"
STATE_INSTALLING = "installing"
STATE_DONE = "done"
STATE_FAILED = "failed"
STATE_CANCELLED = "cancelled"

# 失败原因码（前端据此给不同文案与出口）
ERR_NO_SOURCE = "no_source"
ERR_UNSUPPORTED_URL = "unsupported_url"
ERR_NETWORK = "network"
ERR_CHECKSUM = "checksum"
ERR_ARCHIVE = "archive"
ERR_PERMISSION = "permission"
ERR_DISK = "disk"
ERR_CANCELLED = "cancelled"
ERR_UNEXPECTED = "unexpected"

_CHUNK = 1024 * 256
_CONNECT_TIMEOUT = 15
_READ_TIMEOUT = 60


class _Job:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.reset()

    def reset(self) -> None:
        self.state = STATE_IDLE
        self.downloaded = 0
        self.total = 0
        self.percent = 0
        self.error_code = ""
        self.error = ""
        self.installed: List[str] = []
        self.started_at: Optional[float] = None
        self.finished_at: Optional[float] = None

    def snapshot(self) -> Dict[str, Any]:
        with self.lock:
            return {
                "state": self.state,
                "downloaded_bytes": self.downloaded,
                "total_bytes": self.total,
                "percent": self.percent,
                "error_code": self.error_code,
                "error": self.error,
                "installed": list(self.installed),
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "active": self.state in (STATE_DOWNLOADING, STATE_VERIFYING, STATE_INSTALLING),
            }

    def set(self, **kwargs: Any) -> None:
        with self.lock:
            for key, value in kwargs.items():
                setattr(self, key, value)


_job = _Job()


def _fail(code: str, message: str) -> None:
    _job.set(state=STATE_FAILED, error_code=code, error=message, finished_at=time.time())
    logger.warning(f"GPU 加速包下载失败（{code}）：{message}")


def _resolve_targets(manifest: Dict[str, Any]) -> Dict[str, str]:
    install = manifest.get("install")
    targets = install.get("targets") if isinstance(install, dict) else None
    if not isinstance(targets, dict) or not targets:
        targets = {
            "cudnn": "_internal/cudnn/bin",
            "cublas": "_internal/cublas/bin",
            "cuda": "_internal/cuda/bin",
        }
    base = install_base()
    return {key: os.path.join(base, str(rel).replace("/", os.sep)) for key, rel in targets.items()}


def _declared_files(manifest: Dict[str, Any]) -> Dict[str, str]:
    """manifest 声明的「文件名 → target 键」。只装这些，别的一律忽略。"""
    declared: Dict[str, str] = {}
    for group in ("files", "optional_files"):
        items = manifest.get(group)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("name"):
                declared[str(item["name"]).lower()] = str(item.get("target") or "cudnn")
            elif isinstance(item, str):
                declared[item.lower()] = "cudnn"
    return declared


def _sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download(url: str, dest: str) -> None:
    import requests

    headers = {"User-Agent": "Pageboy-GpuPack/1.0"}
    with requests.get(
        url, stream=True, timeout=(_CONNECT_TIMEOUT, _READ_TIMEOUT), headers=headers
    ) as resp:
        resp.raise_for_status()
        total = int(resp.headers.get("Content-Length") or 0)
        _job.set(total=total)
        written = 0
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=_CHUNK):
                if _job.cancel.is_set():
                    raise _Cancelled()
                if not chunk:
                    continue
                f.write(chunk)
                written += len(chunk)
                percent = int(written * 100 / total) if total else 0
                _job.set(downloaded=written, percent=min(percent, 99))


class _Cancelled(Exception):
    pass


def _install(manifest: Dict[str, Any], archive: str, workdir: str) -> List[str]:
    declared = _declared_files(manifest)
    if not declared:
        raise _ArchiveError("manifest 没有声明任何要安装的文件")

    extract_dir = os.path.join(workdir, "extract")
    os.makedirs(extract_dir, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as zf:
            # 只解 manifest 声明的文件，避免把压缩包里其它内容落进安装目录
            wanted = {
                os.path.basename(name).lower(): name
                for name in zf.namelist()
                if not name.endswith("/")
            }
            picked = {base: wanted[base] for base in declared if base in wanted}
            missing = [name for name in declared if name not in picked]
            if missing:
                raise _ArchiveError(f"压缩包里缺少：{'、'.join(sorted(missing))}")
            for base, member in picked.items():
                target_path = os.path.join(extract_dir, base)
                with zf.open(member) as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK)
    except zipfile.BadZipFile as e:
        raise _ArchiveError(f"压缩包无法解压：{e}")

    targets = _resolve_targets(manifest)
    installed: List[str] = []
    for base, target_key in declared.items():
        src_path = os.path.join(extract_dir, base)
        if not os.path.isfile(src_path):
            continue
        target_dir = targets.get(target_key) or targets.get("cudnn")
        if not target_dir:
            raise _ArchiveError(f"manifest 的 target={target_key} 没有对应目录")
        os.makedirs(target_dir, exist_ok=True)
        shutil.copy2(src_path, os.path.join(target_dir, base))
        installed.append(base)
    return installed


class _ArchiveError(Exception):
    pass


def _run(url: str, expected_sha256: str) -> None:
    workdir = tempfile.mkdtemp(prefix="pageboy-gpu-pack-")
    archive = os.path.join(workdir, "pack.zip")
    try:
        _job.set(state=STATE_DOWNLOADING, percent=0, downloaded=0)
        try:
            _download(url, archive)
        except _Cancelled:
            _job.set(state=STATE_CANCELLED, error_code=ERR_CANCELLED,
                     error="已取消，未安装任何文件", finished_at=time.time())
            return
        except PermissionError as e:
            _fail(ERR_PERMISSION, f"没有写入临时目录的权限：{e}")
            return
        except OSError as e:
            _fail(ERR_DISK, f"磁盘空间不足或写入失败：{e}")
            return
        except Exception as e:
            _fail(ERR_NETWORK, f"下载失败：{e}")
            return

        if _job.cancel.is_set():
            _job.set(state=STATE_CANCELLED, error_code=ERR_CANCELLED,
                     error="已取消，未安装任何文件", finished_at=time.time())
            return

        _job.set(state=STATE_VERIFYING, percent=99)
        if expected_sha256:
            try:
                actual = _sha256_of(archive)
            except OSError as e:
                _fail(ERR_DISK, f"读取下载文件失败：{e}")
                return
            if actual.lower() != expected_sha256.lower():
                _fail(
                    ERR_CHECKSUM,
                    f"校验和不一致（期望 {expected_sha256[:12]}…，实际 {actual[:12]}…），已丢弃本次下载",
                )
                return

        _job.set(state=STATE_INSTALLING)
        try:
            installed = _install(load_manifest(), archive, workdir)
        except _ArchiveError as e:
            _fail(ERR_ARCHIVE, str(e))
            return
        except PermissionError as e:
            _fail(
                ERR_PERMISSION,
                f"没有写入安装目录的权限：{e}。请以管理员身份重试，或按手动步骤自行复制",
            )
            return
        except OSError as e:
            _fail(ERR_DISK, f"写入安装目录失败：{e}")
            return
        except Exception as e:
            _fail(ERR_UNEXPECTED, f"安装失败：{e}")
            return

        _job.set(
            state=STATE_DONE,
            percent=100,
            installed=installed,
            error="",
            error_code="",
            finished_at=time.time(),
        )
        logger.info("GPU 加速包安装完成：%s", "、".join(installed) or "（无文件）")
    finally:
        # 临时目录里可能留着下载了一半的包与解压结果，一律清掉
        shutil.rmtree(workdir, ignore_errors=True)


def source_info() -> Dict[str, Any]:
    """manifest 里与下载有关的字段（前端据此决定给不给「自动下载」按钮）。"""
    manifest = load_manifest()
    url = manifest.get("download")
    url = str(url).strip() if isinstance(url, str) else ""
    return {
        "url": url or None,
        "sha256": (str(manifest.get("sha256")).strip() if manifest.get("sha256") else None),
        "size_hint_mb": manifest.get("size_hint_mb"),
        "version": manifest.get("version") or None,
        "available": bool(url) and url.lower().startswith("https://"),
    }


def status() -> Dict[str, Any]:
    payload = _job.snapshot()
    payload["source"] = source_info()
    return payload


def start() -> Dict[str, Any]:
    """开始下载。已有任务在进行时直接返回当前状态，不重复启动。"""
    snapshot = _job.snapshot()
    if snapshot["active"]:
        return snapshot

    manifest = load_manifest()
    info = source_info()
    if not info["url"]:
        _job.reset()
        _fail(ERR_NO_SOURCE, "manifest 没有配置下载地址（download 为空），请按手动步骤安装")
        return status()
    if not info["available"]:
        _job.reset()
        _fail(ERR_UNSUPPORTED_URL, "下载地址必须是 https，已拒绝本次下载")
        return status()

    _job.reset()
    _job.cancel.clear()
    _job.set(state=STATE_DOWNLOADING, started_at=time.time())
    thread = threading.Thread(
        target=_run, args=(info["url"], info["sha256"] or ""), daemon=True, name="gpu-pack-download"
    )
    _job.thread = thread
    thread.start()
    return status()


def cancel() -> Dict[str, Any]:
    """取消进行中的下载；已安装的文件不动。"""
    if _job.snapshot()["active"]:
        _job.cancel.set()
    return status()


def reset() -> Dict[str, Any]:
    """把终态（成功 / 失败 / 取消）清回 idle，方便界面重新发起。"""
    if not _job.snapshot()["active"]:
        _job.reset()
    return status()


def pack_status_with_source() -> Dict[str, Any]:
    """给设置页用：检测结果 + 下载源信息。"""
    payload = dict(pack_status())
    payload["source"] = source_info()
    return payload
