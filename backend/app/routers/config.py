import os
import platform
from pathlib import Path

from fastapi import APIRouter, HTTPException, BackgroundTasks
from pydantic import BaseModel
from typing import Optional
from app.utils.response import ResponseWrapper as R
from app.utils.logger import get_logger
from app.utils.env_checker import is_cuda_available
from app.utils.path_helper import get_model_dir

from app.services.cookie_manager import CookieConfigManager
from app.services.transcriber_config_manager import TranscriberConfigManager
from app.transcriber import model_download_state as dl_state
from ffmpeg_helper import ensure_ffmpeg_or_raise, get_ffmpeg_status

logger = get_logger(__name__)

router = APIRouter()
cookie_manager = CookieConfigManager()
transcriber_config_manager = TranscriberConfigManager()


class CookieUpdateRequest(BaseModel):
    platform: str
    cookie: str


@router.get("/get_downloader_cookie/{platform}")
def get_cookie(platform: str):
    cookie = cookie_manager.get(platform)
    if not cookie:
        return R.success(msg='未找到Cookies')
    return R.success(
        data={"platform": platform, "cookie": cookie}
    )


@router.post("/update_downloader_cookie")
def update_cookie(data: CookieUpdateRequest):
    cookie_manager.set(data.platform, data.cookie)
    return R.success(

    )

class TranscriberConfigRequest(BaseModel):
    transcriber_type: str
    whisper_model_size: Optional[str] = None


AVAILABLE_TRANSCRIBER_TYPES = [
    {"value": "fast-whisper", "label": "Faster Whisper（本地）"},
    {"value": "bcut", "label": "必剪（在线）"},
    {"value": "kuaishou", "label": "快手（在线）"},
    {"value": "groq", "label": "Groq（在线）"},
    {"value": "mlx-whisper", "label": "MLX Whisper（仅macOS）"},
]

WHISPER_MODEL_SIZES = ["tiny", "base", "small", "medium", "large-v3", "large-v3-turbo"]


@router.get("/transcriber_config")
def get_transcriber_config():
    from app.transcriber.transcriber_provider import MLX_WHISPER_AVAILABLE
    from app.transcriber.whisper_models import get_registry, BUILTIN_WHISPER_MODELS
    from app.transcriber.whisper_device import device_status

    registry = get_registry()
    config = transcriber_config_manager.get_config()
    return R.success(data={
        **config,
        "available_types": AVAILABLE_TRANSCRIBER_TYPES,
        # 内置可见档位 + 用户自定义模型，供前端下拉
        "whisper_model_sizes": registry.visible_model_names(),
        "whisper_builtin_models": BUILTIN_WHISPER_MODELS,
        "whisper_custom_models": registry.get_custom_models(),
        "mlx_whisper_available": MLX_WHISPER_AVAILABLE,
        # 实际设备（GPU/CPU）+ cuDNN/cuBLAS 预检结果：设置页据此显示「当前用 GPU 还是 CPU」
        # 以及回退原因。WHISPER_DEVICE=auto|cpu|cuda，默认 auto。
        "device": device_status(),
    })


@router.get("/gpu_runtime")
def get_gpu_runtime(refresh: bool = False):
    """GPU 转写运行库（cuDNN 9 / cuBLAS 12）检测 + 安装指引。

    场景：Windows 用户缺 cudnn_ops64_9.dll，一用 GPU 就整个后端退出。安装包默认不随包
    这两套运行库（约 1.2GB），所以设置页需要一个「检测 + 去哪儿装」的入口；装好后
    （复制到 _internal\\cudnn\\bin 或加进 PATH）点重新检测即可，缺库时始终自动回退 CPU。
    """
    from app.transcriber.whisper_device import device_status
    from app.utils.cuda_runtime import REQUIRED_DLLS, clear_cache

    if refresh:
        clear_cache()  # 用户刚放好 DLL：绕过 10 秒缓存，按最新状态检测
        # 之前因缺库回退 CPU 的 WhisperTranscriber 还在单例缓存里，必须丢掉，
        # 否则界面显示「GPU 加速」但实际仍用 CPU 到下次重启。
        try:
            from app.transcriber.transcriber_provider import reset_transcriber_cache
            reset_transcriber_cache("fast-whisper")
        except Exception as e:
            logger.debug(f"清理转录器缓存失败（不影响检测结果）：{e}")
    return R.success(data={
        "device": device_status(),
        "required_dlls": list(REQUIRED_DLLS),
        "hint": (
            "GPU 转写需要 cuDNN 9（cudnn_ops64_9.dll、cudnn_cnn64_9.dll）与 cuBLAS 12"
            "（cublas64_12.dll、cublasLt64_12.dll）。把它们的 bin 目录复制到安装目录的 "
            "_internal\\cudnn\\bin 与 _internal\\cublas\\bin，或加入系统 PATH 后点「重新检测」；"
            "缺库时程序会自动回退 CPU 转写，不会崩溃。"
        ),
    })


class WhisperCustomModelRequest(BaseModel):
    name: str
    target: str  # HF repo_id（如 Systran/faster-whisper-large-v3）或本地模型目录路径


@router.get("/whisper_models")
def list_whisper_models():
    """列出内置 + 用户自定义的 whisper 模型映射。"""
    from app.transcriber.whisper_models import get_registry, BUILTIN_WHISPER_MODELS
    reg = get_registry()
    return R.success(data={"builtin": BUILTIN_WHISPER_MODELS, "custom": reg.get_custom_models()})


@router.post("/whisper_models")
def add_whisper_model(data: WhisperCustomModelRequest):
    """新增自定义 whisper 模型映射（名称 → HF repo_id 或本地路径）。"""
    from app.transcriber.whisper_models import get_registry
    try:
        custom = get_registry().add_custom_model(data.name, data.target)
    except ValueError as e:
        return R.error(msg=str(e))
    return R.success(data={"custom": custom}, msg="已添加自定义模型")


@router.delete("/whisper_models/{name}")
def delete_whisper_model(name: str):
    """删除自定义 whisper 模型映射（不会删除已下载的模型文件）。"""
    from app.transcriber.whisper_models import get_registry
    custom = get_registry().remove_custom_model(name)
    return R.success(data={"custom": custom}, msg="已删除自定义模型")


class WhisperLocalModelDirRequest(BaseModel):
    # 空字符串 = 恢复默认目录
    model_dir: str = ""


@router.get("/whisper_local_models")
def get_whisper_local_models():
    """「本地模型目录」快照：实际检查路径 + 检测到的模型 + 归一化后的可用映射。

    前端设置页 / 部署监控用它展示「到底在哪些目录找模型、找到了什么」，
    避免用户把模型放好了却只看到「未下载」而无从判断。
    """
    from app.transcriber.whisper_local_models import snapshot
    return R.success(data=snapshot())


@router.post("/whisper_local_models")
def update_whisper_local_models(data: WhisperLocalModelDirRequest):
    """保存「本地模型目录」（可指向已有模型所在的任意目录），保存即重新扫描。"""
    from app.transcriber.whisper_local_models import set_configured_dir
    try:
        snap = set_configured_dir(data.model_dir)
    except ValueError as e:
        return R.error(msg=str(e))
    return R.success(data=snap, msg="本地模型目录已保存")


@router.post("/transcriber_config")
def update_transcriber_config(data: TranscriberConfigRequest):
    config = transcriber_config_manager.update_config(
        transcriber_type=data.transcriber_type,
        whisper_model_size=data.whisper_model_size,
    )
    return R.success(data=config)


# ---- 全局代理配置（作用于 LLM API + 转写 API + yt-dlp 下载）----

class ProxyConfigRequest(BaseModel):
    enabled: bool
    url: Optional[str] = None


@router.get("/proxy_config")
def get_proxy_config():
    from app.services.proxy_config_manager import ProxyConfigManager
    mgr = ProxyConfigManager()
    cfg = mgr.get_config()
    # effective 给前端展示「当前实际生效的代理」——可能来自配置，也可能来自 env 兜底
    return R.success(data={
        **cfg,
        "effective": mgr.get_proxy_url() or "",
    })


@router.post("/proxy_config")
def update_proxy_config(data: ProxyConfigRequest):
    from app.services.proxy_config_manager import ProxyConfigManager
    mgr = ProxyConfigManager()
    cfg = mgr.update_config(enabled=data.enabled, url=data.url)
    return R.success(data={
        **cfg,
        "effective": mgr.get_proxy_url() or "",
    })


# ---- Whisper 模型下载状态 & 下载触发 ----
# 下载状态（downloading / done / failed + 失败原因）统一交给 model_download_state 维护，
# 「触发下载」与「查询状态」共享同一份进程内内存态。失败原因会随状态接口透传给前端，
# 修复 issue #402 衍生问题：原先只回传 downloading/downloaded，下载失败时前端无任何提示。


def _check_whisper_model_exists(model_size: str, subdir: str = "whisper") -> bool:
    """检查指定 whisper 模型是否已下载完整到本地。

    先把模型名 resolve 成可加载标识，再按类型判定：
      - 本地路径模型 → 直接看该目录下有没有 model.bin
        （含「本地模型目录」里 `whisper-base` 这类命名归一化后命中的情况，
        resolve 会优先返回该本地目录）
      - HF repo_id → 看 HF cache 布局
        <model_dir>/models--{org}--{name}/snapshots/<hash>/model.bin
        （历史 modelscope 布局 <model_dir>/whisper-{size}/model.bin 也兼容识别）
    """
    from app.transcriber.whisper_models import (
        resolve_whisper_model,
        is_local_target,
        hf_cache_dirname,
    )
    from app.transcriber.whisper_local_models import get_effective_dir

    try:
        target = resolve_whisper_model(model_size)
    except Exception:
        return False
    if is_local_target(target):
        return (Path(target) / "model.bin").exists()

    model_dir = Path(get_effective_dir())
    # HF cache 布局（适配任意 org/repo，不再写死 Systran）
    hf_repo_dir = model_dir / hf_cache_dirname(target) / "snapshots"
    if hf_repo_dir.exists():
        for snapshot in hf_repo_dir.iterdir():
            if (snapshot / "model.bin").exists():
                return True
    # 历史 modelscope 布局（向后兼容老用户）
    legacy = model_dir / f"whisper-{model_size}" / "model.bin"
    return legacy.exists()


def _check_mlx_whisper_model_exists(model_size: str) -> bool:
    """检查 mlx-whisper 模型是否已下载完整到本地。

    与 fast-whisper 的目录布局不同：mlx 模型按 HuggingFace repo_id
    （如 mlx-community/whisper-tiny-mlx）落盘，且没有 model.bin，
    用 config.json 作为「下载完成」的判据，和 mlx_whisper_transcriber.py 保持一致。
    """
    try:
        from app.transcriber.mlx_whisper_transcriber import MLX_MODEL_MAP
    except Exception:
        return False
    repo_id = MLX_MODEL_MAP.get(model_size)
    if not repo_id:
        return False
    model_dir = get_model_dir("mlx-whisper")
    model_path = os.path.join(model_dir, repo_id)
    return (Path(model_path) / "config.json").exists()


@router.get("/transcriber_models_status")
def get_transcriber_models_status():
    """返回所有 whisper 模型的下载状态（含用户自定义模型）。"""
    from app.transcriber.whisper_models import get_registry
    statuses = []
    for size in get_registry().visible_model_names():
        downloaded = _check_whisper_model_exists(size, "whisper")
        statuses.append(dl_state.status_row(size, downloaded))

    # 也检查 mlx-whisper（仅 macOS）
    mlx_available = platform.system() == "Darwin"
    mlx_statuses = []
    if mlx_available:
        from app.transcriber.mlx_whisper_transcriber import MLX_MODEL_MAP
        for size in WHISPER_MODEL_SIZES:
            repo_id = MLX_MODEL_MAP.get(size)
            # 用 config.json 判定，和 _check_mlx_whisper_model_exists / 加载逻辑保持一致
            downloaded = _check_mlx_whisper_model_exists(size)
            row = dl_state.status_row(size, downloaded, key=f"mlx-{size}")
            row["available"] = repo_id is not None
            mlx_statuses.append(row)

    return R.success(data={
        "whisper": statuses,
        "mlx_whisper": mlx_statuses,
        "mlx_available": mlx_available,
    })


class ModelDownloadRequest(BaseModel):
    model_size: str
    transcriber_type: str = "fast-whisper"  # "fast-whisper" 或 "mlx-whisper"


def _do_download_whisper(model_size: str):
    """后台下载 faster-whisper 模型（支持内置 size / 自定义 repo_id / 本地路径）。

    模型名先 resolve：
      - 本地路径模型：无需下载，目录里有 model.bin 即 done，否则 failed；
      - HF repo_id：snapshot_download 到 HF cache 布局（cache_dir=model_dir），
        与加载逻辑 WhisperModel(download_root=model_dir) 完全对齐。
    """
    from huggingface_hub import snapshot_download
    from app.transcriber.whisper_models import resolve_whisper_model, is_local_target
    from app.transcriber.whisper_local_models import get_effective_dir

    try:
        dl_state.mark_downloading(model_size)
        model_dir = get_effective_dir()

        # 已经下好 / 本地模型目录里已有有效模型 → 不再下载
        if _check_whisper_model_exists(model_size, "whisper"):
            dl_state.mark_done(model_size)
            return

        target = resolve_whisper_model(model_size)
        if is_local_target(target):
            # 本地模型不下载，只校验 model.bin 是否就位
            ok = (Path(target) / "model.bin").exists()
            if ok:
                dl_state.mark_done(model_size)
            else:
                msg = f"本地模型路径 {target} 下没有 model.bin，无法使用"
                logger.warning(f"本地模型 {model_size}：{msg}")
                dl_state.mark_failed(model_size, msg)
            return

        logger.info(f"开始下载 whisper 模型: {model_size} ← {target}")
        # 跟 faster-whisper utils.py 用同样的 allow_patterns，避免多下无关文件；
        # 不传 local_dir 让它走 HF 默认 cache 布局（与加载逻辑对齐）
        snapshot_download(
            target,
            cache_dir=model_dir,
            allow_patterns=[
                "config.json",
                "preprocessor_config.json",
                "model.bin",
                "tokenizer.json",
                "vocabulary.*",
            ],
        )
        logger.info(f"whisper 模型下载完成: {model_size}")
        dl_state.mark_done(model_size)
    except Exception as e:
        logger.error(f"whisper 模型下载失败: {model_size}, {e}")
        dl_state.mark_failed(model_size, str(e))


def _do_download_mlx_whisper(model_size: str):
    """后台下载 mlx-whisper 模型。"""
    key = f"mlx-{model_size}"
    try:
        dl_state.mark_downloading(key)
        from huggingface_hub import snapshot_download as hf_download
        from app.transcriber.mlx_whisper_transcriber import resolve_mlx_repo_id

        try:
            repo_id = resolve_mlx_repo_id(model_size)
        except ValueError as e:
            logger.error(str(e))
            dl_state.mark_failed(key, str(e))
            return

        model_dir = get_model_dir("mlx-whisper")
        model_path = os.path.join(model_dir, repo_id)
        # 用 config.json 判定而非目录存在：半成品目录不能算「已下载」
        if (Path(model_path) / "config.json").exists():
            dl_state.mark_done(key)
            return
        logger.info(f"开始下载 mlx-whisper 模型: {model_size} ← {repo_id}")
        hf_download(repo_id, local_dir=model_path, local_dir_use_symlinks=False)
        logger.info(f"mlx-whisper 模型下载完成: {model_size}")
        dl_state.mark_done(key)
    except Exception as e:
        logger.error(f"mlx-whisper 模型下载失败: {model_size}, {e}")
        dl_state.mark_failed(key, str(e))


@router.post("/transcriber_download")
def download_transcriber_model(data: ModelDownloadRequest, background_tasks: BackgroundTasks):
    """触发后台下载指定的 whisper 模型（fast-whisper 支持内置档位 + 自定义模型）。"""
    if data.transcriber_type == "mlx-whisper":
        # mlx 只认内置档位（mlx-community 的固定映射）
        if data.model_size not in WHISPER_MODEL_SIZES:
            return R.error(msg=f"MLX 不支持的模型大小: {data.model_size}")
        if platform.system() != "Darwin":
            return R.error(msg="MLX Whisper 仅支持 macOS")
        key = f"mlx-{data.model_size}"
        if dl_state.is_downloading(key):
            return R.success(msg="模型正在下载中")
        background_tasks.add_task(_do_download_mlx_whisper, data.model_size)
    else:
        # fast-whisper：内置档位 / 自定义 repo_id / 本地路径都允许
        from app.transcriber.whisper_models import get_registry
        if not get_registry().is_known(data.model_size):
            return R.error(msg=f"不支持的模型: {data.model_size}（请先在自定义模型中登记）")
        if dl_state.is_downloading(data.model_size):
            return R.success(msg="模型正在下载中")
        background_tasks.add_task(_do_download_whisper, data.model_size)

    return R.success(msg="模型下载已开始")


@router.get("/sys_health")
async def sys_health():
    """结构化健康状态——任何子项异常都不应让整个 endpoint 5xx。

    每个字段：'ok' | 'missing' | 'error'。
    前端 useCheckBackend 用 /sys_check 做存活判定（不依赖外部依赖），
    /sys_health 用来在设置页区分「后端没起」vs「后端起了但 ffmpeg 缺」vs「DB 写不进去」等更细的状态。
    """
    ffmpeg_status = "ok"
    try:
        ensure_ffmpeg_or_raise()
    except Exception:
        ffmpeg_status = "missing"

    db_status = "ok"
    try:
        from app.db.engine import engine
        from sqlalchemy import text
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    # 当前转写器配置 + 模型是否已下载（用 model.bin 落盘判定，与 transcriber 加载逻辑一致）
    whisper_info: dict = {"size": None, "type": None, "downloaded": False, "checked": False}
    try:
        cfg = transcriber_config_manager.get_config()
        size = cfg["whisper_model_size"]
        ttype = cfg["transcriber_type"]
        whisper_info["size"] = size
        whisper_info["type"] = ttype
        # 只有本地引擎才有「下载」概念；groq / bcut / kuaishou 在线引擎跳过
        if ttype == "fast-whisper":
            whisper_info["downloaded"] = _check_whisper_model_exists(size, "whisper")
            whisper_info["checked"] = True
        elif ttype == "mlx-whisper":
            whisper_info["downloaded"] = _check_mlx_whisper_model_exists(size)
            whisper_info["checked"] = True
    except Exception as e:
        logger.warning(f"读取 whisper 模型信息失败，使用默认值: {e}")

    return R.success(data={
        "backend": "ok",
        "ffmpeg": ffmpeg_status,
        "db": db_status,
        "whisper_model": whisper_info,
    })


@router.get("/sys_check")
async def sys_check():
    """轻量存活判定：后端进程能响应这个 endpoint 就算「起来了」，不查外部依赖。

    给桌面端 useCheckBackend / Tauri ready-probe 用。
    """
    return R.success()


@router.get("/deploy_status")
async def deploy_status():
    """返回部署监控所需的所有状态信息。

    所有子项都用 try 包起来——监控页本身不应该被任何一个子项打死。
    特别是 torch：它只在 fast-whisper 路径用得到，用 Groq / 必剪 / 快手在线
    引擎的轻量部署完全可以不装，那种情况这个 endpoint 不应该 500。
    """
    import os

    # CUDA 状态
    cuda_available = False
    torch_installed = False
    cuda_version = None
    gpu_name = None

    try:
        import torch
        torch_installed = True
        if torch.cuda.is_available():
            cuda_available = True
            cuda_version = torch.version.cuda
            gpu_name = torch.cuda.get_device_name(0)
    except Exception as e:
        logger.debug(f"torch CUDA 探测失败（可能未安装 torch 或仅 CPU 版）: {e}")

    # faster-whisper 真正的推理引擎是 ctranslate2。如果 torch 是 CPU 版
    # （torch.cuda.is_available 返回 False），但 ctranslate2 能探测到 GPU，
    # 仍应把 CUDA 标记为可用，避免监控页显示"未启用"。
    if not cuda_available and torch_installed:
        if is_cuda_available():
            cuda_available = True
            # 从 nvidia-smi 获取 GPU 名称/驱动版本
            try:
                import subprocess
                smi = subprocess.run(
                    ["nvidia-smi", "--query-gpu=gpu_name,driver_version", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, check=True, timeout=5
                )
                parts = smi.stdout.strip().split(", ")
                if parts:
                    gpu_name = parts[0]
                if len(parts) >= 2:
                    cuda_version = f"Driver {parts[1]}"
            except Exception as e:
                logger.debug(f"nvidia-smi 探测失败（可能无 GPU 或无 nvidia-smi）: {e}")
            if not gpu_name:
                gpu_name = "NVIDIA GPU"

    cuda_info = {
        "available": cuda_available,
        "torch_installed": torch_installed,
        "version": cuda_version,
        "gpu_name": gpu_name,
    }

    # Whisper 模型 / 转写器配置 + 本地下载状态
    local_snapshot: dict = {}
    try:
        from app.transcriber.whisper_local_models import snapshot as _local_snapshot
        local_snapshot = _local_snapshot()
    except Exception as e:
        logger.debug(f"本地 whisper 模型目录扫描失败（不影响监控页）: {e}")

    try:
        transcriber_cfg = transcriber_config_manager.get_config()
        size = transcriber_cfg["whisper_model_size"]
        ttype = transcriber_cfg["transcriber_type"]
        if ttype == "fast-whisper":
            downloaded = _check_whisper_model_exists(size, "whisper")
        elif ttype == "mlx-whisper":
            downloaded = _check_mlx_whisper_model_exists(size)
        else:
            downloaded = False  # 在线引擎无下载概念
        whisper_info = {
            "model_size": size,
            "transcriber_type": ttype,
            "downloaded": downloaded,
            # 下面几项把「模型到底在哪里找、找到了什么」透明化，便于用户自助排查
            "model_dir": local_snapshot.get("effective_dir") or get_model_dir("whisper"),
            "search_dirs": local_snapshot.get("search_dirs", []),
            "local_models": local_snapshot.get("models", []),
            "resolved_path": (local_snapshot.get("resolved") or {}).get(size),
        }
    except Exception:
        whisper_info = {
            "model_size": None,
            "transcriber_type": None,
            "downloaded": False,
            "model_dir": local_snapshot.get("effective_dir"),
            "search_dirs": local_snapshot.get("search_dirs", []),
            "local_models": local_snapshot.get("models", []),
            "resolved_path": None,
        }

    # FFmpeg 状态：带上真实路径与来源，监控页据此展示「用的是哪个 exe」，
    # 缺失时前端给「打开安装目录 / 重新检测 / 下载页」三个可操作入口。
    try:
        ffmpeg_info = get_ffmpeg_status()
    except Exception as e:
        logger.warning(f"FFmpeg 探测失败，按未安装处理: {e}")
        ffmpeg_info = {"available": False, "path": None, "source": None, "checked_paths": []}

    # 实际转写设备（GPU/CPU）+ cuDNN 9 / cuBLAS 12 预检：
    # 用户实机遇到「日志显示用 GPU，第一次转写后端直接退出」，监控页必须能看出
    # 这次到底会用什么设备、缺哪些 DLL、查了哪些目录，而不是只显示「CUDA 已启用」。
    try:
        from app.transcriber.whisper_device import device_status
        device_info = device_status()
    except Exception as e:
        logger.warning(f"转写设备状态探测失败，按 CPU 处理: {e}")
        device_info = {
            "mode": "auto",
            "device": "cpu",
            "reason": f"设备状态探测失败，按 CPU 处理：{e}",
            "forced_cuda_failed": False,
            "precheck": {},
        }
    whisper_info["device"] = device_info.get("device")
    whisper_info["device_mode"] = device_info.get("mode")
    whisper_info["device_reason"] = device_info.get("reason")
    whisper_info["forced_cuda_failed"] = device_info.get("forced_cuda_failed", False)
    whisper_info["gpu_precheck"] = device_info.get("precheck", {})

    return R.success(data={
        "backend": {"status": "running", "port": int(os.getenv("BACKEND_PORT", 8483))},
        "cuda": {
            **cuda_info,
            # 「GPU 可被探测到」不等于「能安全推理」，把预检结论一并透出
            "device": device_info.get("device"),
            "device_mode": device_info.get("mode"),
            "device_reason": device_info.get("reason"),
            "precheck_ok": (device_info.get("precheck") or {}).get("ok"),
        },
        "whisper": whisper_info,
        "ffmpeg": {
            "available": bool(ffmpeg_info.get("available")),
            "path": ffmpeg_info.get("path"),
            "source": ffmpeg_info.get("source"),
            "checked_paths": ffmpeg_info.get("checked_paths", []),
        },
    })