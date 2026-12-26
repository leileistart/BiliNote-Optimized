"""GPU 加速包：随包检测 + manifest 元数据（Windows 安装包已默认内置运行库）。

    1.0.4 起 CI（windows-installer.yml 的 09b）默认把 cuDNN 9 + cuBLAS 12 +
    CUDA 12 运行时打进安装包，用户装完 exe 即打开即用，无需手动补库。
    本模块负责：核对随包 DLL 是否齐全、给设置页/监控页提供 manifest 元数据；
    不提供在线下载（download 字段保持 null），仅源码部署用户需要自行准备运行库。

manifest 位置（按优先级）：
    <安装目录>/gpu_pack/manifest.json
    <安装目录>/_internal/gpu_pack/manifest.json
    <backend>/gpu_pack/manifest.json        # 源码运行

安装检测：按 manifest 声明的文件清单逐个在目标目录里找；manifest 还没有文件清单时
退化成「cuDNN 9 / cuBLAS 12 必需 DLL 是否出现在随包目录」。
"""
import json
import os
import sys
from typing import Dict, List, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 与 cuda_runtime.REQUIRED_DLLS 保持一致的兜底清单（避免 manifest 为空时无法判断）
_FALLBACK_DLLS = ("cudnn_ops64_9.dll", "cudnn_cnn64_9.dll", "cublas64_12.dll")

NOTE_NO_PACK = (
    "本期 Windows 安装包已随包内置 NVIDIA GPU 运行库，安装后无需手动补库；"
    "无 NVIDIA 显卡或驱动过旧时自动使用 CPU 转写，不会崩溃，也不影响生成笔记。"
    "仅源码部署用户需按「设置 → 设备与性能」的指引自行安装对应运行库。"
)


def install_base() -> str:
    """安装目录：打包后是 exe 所在目录，源码运行是 backend/。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return BACKEND_DIR


def manifest_candidates() -> List[str]:
    base = install_base()
    return [
        os.path.join(base, "gpu_pack", "manifest.json"),
        os.path.join(base, "_internal", "gpu_pack", "manifest.json"),
        os.path.join(BACKEND_DIR, "gpu_pack", "manifest.json"),
    ]


def load_manifest() -> Dict[str, object]:
    """读取 manifest；读不到就返回空 dict（前端按「占位/未安装」展示）。"""
    for path in manifest_candidates():
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data["_path"] = path
                return data
        except Exception as e:
            logger.warning(f"读取 GPU 加速包 manifest 失败（忽略）{path}：{e}")
    return {}


def _bundled_dll_paths() -> List[str]:
    """随包目录里能直接看到的 DLL 路径（只列存在的）。"""
    base = install_base()
    dirs = [
        os.path.join(base, "_internal", "cudnn", "bin"),
        os.path.join(base, "_internal", "cublas", "bin"),
        os.path.join(base, "_internal", "cuda", "bin"),
        os.path.join(base, "cudnn", "bin"),
        os.path.join(base, "cublas", "bin"),
    ]
    paths: List[str] = []
    for directory in dirs:
        if not os.path.isdir(directory):
            continue
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        paths.extend(os.path.join(directory, name) for name in names)
    return paths


def status() -> Dict[str, object]:
    """加速包状态：{manifest_found, version, installed, present, missing, targets, download_url, note}。

    永不抛异常：设置页每打开一次都会调用，不能因为读文件失败把整页打挂。
    """
    manifest = {}
    try:
        manifest = load_manifest()
    except Exception as e:
        logger.debug(f"读取 GPU 加速包 manifest 异常（按无 manifest 处理）：{e}")

    present_paths = _bundled_dll_paths()
    present_names = {os.path.basename(p).lower() for p in present_paths}

    declared: List[str] = []
    files = manifest.get("files")
    if isinstance(files, list):
        for item in files:
            if isinstance(item, dict) and item.get("name"):
                declared.append(str(item["name"]))
            elif isinstance(item, str):
                declared.append(item)
    required = declared or list(_FALLBACK_DLLS)

    present = [name for name in required if name.lower() in present_names]
    missing = [name for name in required if name.lower() not in present_names]

    install = manifest.get("install") if isinstance(manifest.get("install"), dict) else {}
    targets = install.get("targets") if isinstance(install.get("targets"), dict) else {
        "cudnn": "_internal/cudnn/bin",
        "cublas": "_internal/cublas/bin",
        "cuda": "_internal/cuda/bin",
    }

    return {
        "manifest_found": bool(manifest),
        "manifest_path": manifest.get("_path"),
        "id": manifest.get("id") or "pageboy-gpu-runtime",
        "version": manifest.get("version") or None,
        "status": manifest.get("status") or "placeholder",
        "installed": bool(required) and not missing,
        "present": present,
        "missing": missing,
        "targets": targets,
        # 本期不提供下载：字段留着，前端据此显示「暂无离线包」而不是死链
        "download_url": manifest.get("download") or None,
        "size_hint_mb": manifest.get("size_hint_mb"),
        "requires": manifest.get("requires") or {},
        "install_base": install_base(),
        "note": manifest.get("note") or NOTE_NO_PACK,
    }
