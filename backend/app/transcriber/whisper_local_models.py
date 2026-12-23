"""本地 Whisper 模型目录：扫描、命名归一化、有效性判定。

为什么需要这个模块（真实用户案例）：
  用户把 `whisper-base` / `whisper-large-v3-turbo` 两个文件夹放进了
  `D:\\Pageboy\\backend\\models\\whisper`，安装版的「部署监控」却一直显示「未下载」，
  首次转写还要重新下载。原因有三层，缺一层都对不上：
    1) 目录层：打包后（PyInstaller onedir）`get_model_dir("whisper")` 返回的是
       `%APPDATA%\\Pageboy\\models\\whisper`（旧版为 BiliNote），而 `backend/models/whisper` 只是
       源码 / Docker 部署的默认目录，安装版根本不会去看它；
    2) 命名层：faster-whisper 的 HF cache 布局是
       `models--Systran--faster-whisper-base/snapshots/<hash>/model.bin`，
       用户手里的目录名通常是 `whisper-base`、`faster-whisper-large-v3-turbo-ct2`；
    3) 加载层：即便状态检查认出了旧布局，`WhisperModel(model_size_or_path="Systran/...")`
       仍然会走 HF 下载——只有把**本地目录**作为 model_size_or_path 传进去才会跳过下载。

本模块负责 1) 2) 两层，并给 3) 提供「本地目录优先」的解析入口：
  - 可配置「本地模型目录」（`config/whisper_local_models.json`，环境变量 `WHISPER_MODEL_DIR`
    优先级更高），另自动追加安装目录下 `models/whisper`、`backend/models/whisper` 两个候选；
  - 目录名归一化：`whisper-base` → `base`、`faster-whisper-large-v3-turbo-ct2` →
    `large-v3-turbo`、`models--Systran--faster-whisper-base` → `base`；
    认不出来的名字原样保留（当作自定义模型名，如 `my-finetune`）；
  - 有效性判定：目录内（或 `snapshots/<hash>/` 下）有 `model.bin` 才算有效；
  - `resolve_local_model(name)` 会被 `whisper_models.WhisperModelRegistry.resolve()` 调用，
    命中本地有效模型时直接返回目录路径，**不再触发任何下载**。

本模块只依赖标准库 + path_helper + logger，可被单测隔离加载（不拉 faster-whisper）。
"""
import json
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from app.transcriber.whisper_models import BUILTIN_WHISPER_MODELS
from app.utils.logger import get_logger
from app.utils.path_helper import get_model_dir

logger = get_logger(__name__)

# 显式覆盖项：`{"model_dir": "D:\\Pageboy\\backend\\models\\whisper"}`
CONFIG_FILE = "config/whisper_local_models.json"
ENV_VAR = "WHISPER_MODEL_DIR"

_KNOWN_SIZES = set(BUILTIN_WHISPER_MODELS)

# 命名归一化用的前后缀（按「先剥后缀、再剥前缀」反复进行，直到不再变化）
_PREFIXES = ("faster-whisper-", "fast-whisper-", "whisper-")
_SUFFIXES = ("-fast-whisper", "-faster-whisper", "-ct2", "-mlx")

# 判断「像不像一个模型目录」的标记文件（用于把不完整的目录也报给前端排查）
_MODEL_MARKERS = (
    "model.bin",
    "config.json",
    "tokenizer.json",
    "preprocessor_config.json",
    "vocabulary.txt",
)

_CACHE_TTL_SECONDS = 5.0
_cache: Dict[str, object] = {"at": 0.0, "dirs": (), "models": []}


# ---------------------------------------------------------------- 命名归一化

def normalize_model_name(folder_name: str) -> str:
    """把常见目录名归一化成 faster-whisper 的档位名。

    例：
      whisper-base                                     -> base
      whisper-large-v3-turbo                           -> large-v3-turbo
      faster-whisper-large-v3-turbo-ct2                -> large-v3-turbo
      models--Systran--faster-whisper-base             -> base
      models--deepdml--faster-whisper-large-v3-turbo-ct2 -> large-v3-turbo
      my-finetune                                      -> my-finetune（认不出就原样保留）
    """
    name = (folder_name or "").strip().replace("\\", "/").rstrip("/")
    if not name:
        return ""
    name = name.split("/")[-1]
    # HF cache 目录：models--Org--Name → 取最后一段
    if name.startswith("models--"):
        name = name.split("--")[-1]
    name = name.lower().replace("_", "-")

    changed = True
    while changed:
        changed = False
        for suffix in _SUFFIXES:
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                changed = True
        for prefix in _PREFIXES:
            if name.startswith(prefix) and len(name) > len(prefix):
                name = name[len(prefix):]
                changed = True
    return name


def is_known_size(name: str) -> bool:
    return normalize_model_name(name) in _KNOWN_SIZES


# ---------------------------------------------------------------- 配置读写

def _config_path() -> Path:
    # 测试可用 WHISPER_LOCAL_MODELS_CONFIG 指到临时文件，避免污染 config/
    return Path(os.getenv("WHISPER_LOCAL_MODELS_CONFIG", CONFIG_FILE))


def _read_config() -> Dict[str, object]:
    path = _config_path()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        logger.warning(f"读取本地 whisper 模型目录配置失败，按空处理: {e}")
        return {}


def _write_config(data: Dict[str, object]) -> None:
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_configured_dir() -> Optional[str]:
    raw = _read_config().get("model_dir")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def get_env_dir() -> Optional[str]:
    raw = (os.getenv(ENV_VAR) or "").strip()
    return raw or None


def get_default_dir() -> str:
    """历史默认目录：打包后是 %APPDATA%\\Pageboy\\models\\whisper（旧版为 BiliNote），源码是 backend/models/whisper。"""
    return get_model_dir("whisper")


def get_effective_dir() -> str:
    """下载 / HF cache 判定使用的目录：设置项 > 环境变量 > 默认目录。

    设置项指向的目录如果后来被删了（拔掉移动硬盘、手动删文件夹），回落到默认目录，
    避免下载直接失败。
    """
    for candidate in (get_configured_dir(), get_env_dir()):
        if candidate and os.path.isdir(candidate):
            return candidate
    return get_default_dir()


def _install_dir() -> Optional[str]:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return None


def extra_search_dirs() -> List[str]:
    """额外候选目录：用户常见的「按源码 / 安装目录结构放模型」的位置。

    安装版默认目录是 `%APPDATA%\\Pageboy\\models\\whisper`（旧版为 BiliNote），但用户实际更常把模型
    放在安装目录旁边的 `backend\\models\\whisper` / `models\\whisper`（照着源码结构），
    默认不扫这些位置就永远显示「未下载」（2.5.0 实机反馈）。所以这里把三类位置都补上：
      1) exe 所在安装目录：models/whisper、backend/models/whisper、resources/models/whisper
      2) 源码 / 绿色版：backend/models/whisper（按本文件位置推）、仓库根 models/whisper
      3) 当前工作目录：models/whisper、backend/models/whisper
      4) Windows 数据目录：%APPDATA% / %LOCALAPPDATA% / %PROGRAMDATA% 下的 Pageboy/models/whisper（旧版 BiliNote 仍扫）
    """
    out: List[str] = []

    def _add(path: str) -> None:
        if path:
            out.append(path)

    base = _install_dir()
    if base:
        _add(os.path.join(base, "models", "whisper"))
        _add(os.path.join(base, "backend", "models", "whisper"))
        _add(os.path.join(base, "resources", "models", "whisper"))

    # 源码运行：本文件在 backend/app/transcriber/，parents[2] 就是 backend/
    try:
        backend_dir = Path(__file__).resolve().parents[2]
        _add(str(backend_dir / "models" / "whisper"))
        _add(str(backend_dir.parent / "models" / "whisper"))
    except (IndexError, OSError):
        pass

    cwd = os.getcwd()
    _add(os.path.join(cwd, "models", "whisper"))
    _add(os.path.join(cwd, "backend", "models", "whisper"))

    # Windows：Roaming / Local / ProgramData 三个数据目录都看一眼，
    # 覆盖「安装包放 Local、模型下载器放 Roaming」这类不一致的旧版本布局
    for env_var in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
        root = (os.getenv(env_var) or "").strip()
        if root:
            # 新旧两个品牌目录都扫：老版本把模型下在 BiliNote 下
            for app_dir in ("Pageboy", "BiliNote"):
                _add(os.path.join(root, app_dir, "models", "whisper"))

    return out


def search_dirs() -> List[str]:
    """所有会被检查的目录（去重、保序、绝对路径）。"""
    out: List[str] = []
    for raw in [get_configured_dir(), get_env_dir(), get_default_dir(), *extra_search_dirs()]:
        if not raw:
            continue
        path = os.path.abspath(os.path.expanduser(os.path.expandvars(raw)))
        if path not in out:
            out.append(path)
    return out


def set_configured_dir(raw: str) -> dict:
    """保存「本地模型目录」（空字符串表示恢复默认），返回最新扫描快照。"""
    value = (raw or "").strip().strip('"').strip("'")
    if value:
        expanded = os.path.expanduser(os.path.expandvars(value))
        if not os.path.isdir(expanded):
            raise ValueError(f"目录不存在或不是文件夹：{expanded}")
        value = os.path.abspath(expanded)

    data = _read_config()
    data["model_dir"] = value
    _write_config(data)
    clear_cache()
    logger.info(f"本地 whisper 模型目录已更新: {value or '(恢复默认)'}")
    return snapshot()


# ---------------------------------------------------------------- 扫描

def clear_cache() -> None:
    _cache.update(at=0.0, dirs=(), models=[])


def _weights_path(folder: Path) -> Optional[Path]:
    """返回真正能被 faster-whisper 加载的目录（含 HF cache 的 snapshots/<hash> 内层）。"""
    try:
        if (folder / "model.bin").is_file():
            return folder
        snapshots = folder / "snapshots"
        if snapshots.is_dir():
            for snap in sorted((p for p in snapshots.iterdir() if p.is_dir()), reverse=True):
                if (snap / "model.bin").is_file():
                    return snap
    except OSError:
        return None
    return None


def _looks_like_model(folder: Path) -> bool:
    try:
        return any((folder / marker).exists() for marker in _MODEL_MARKERS)
    except OSError:
        return False


def _make_entry(name: str, path: Path, folder: Path, complete: bool) -> dict:
    size_mb = 0.0
    if complete:
        try:
            size_mb = round((path / "model.bin").stat().st_size / (1024 * 1024), 1)
        except OSError:
            size_mb = 0.0
    source = "hf_cache" if folder.name.startswith("models--") else "local"
    return {
        "name": name,
        "path": str(path),
        "root": str(folder.parent),
        "source": source,
        "complete": complete,
        "size_mb": size_mb,
    }


def _put(found: Dict[str, dict], entry: dict) -> None:
    old = found.get(entry["name"])
    # 同名冲突时：完整的优先；都是完整的保留先扫到的（目录顺序即优先级）
    if old is None or (not old["complete"] and entry["complete"]):
        found[entry["name"]] = entry


def scan_local_models(dirs: Optional[List[str]] = None, use_cache: bool = True) -> List[dict]:
    """扫描目录，返回检测到的模型列表（含不完整的，便于前端排查）。

    每个元素：{name, path, root, source, complete, size_mb}
      - name：归一化后的档位名 / 自定义模型名
      - path：传给 faster-whisper 的目录（HF cache 是 snapshots/<hash> 内层）
      - complete：目录里有 model.bin，可直接加载
    """
    roots = [str(d) for d in (dirs if dirs is not None else search_dirs()) if d]
    now = time.time()
    if (
        use_cache
        and _cache["models"]
        and _cache["dirs"] == tuple(roots)
        and now - float(_cache["at"] or 0.0) < _CACHE_TTL_SECONDS
    ):
        return list(_cache["models"])  # type: ignore[arg-type]

    found: Dict[str, dict] = {}
    for root in roots:
        root_path = Path(root)
        if not root_path.is_dir():
            continue

        # 情况 A：用户把设置直接指到了某个模型文件夹（里面就是 model.bin）
        hit = _weights_path(root_path)
        if hit is not None:
            _put(found, _make_entry(normalize_model_name(root_path.name), hit, root_path, True))

        # 情况 B：根目录下每个子目录是一个模型（whisper-base / models--Org--Name / my-finetune）
        try:
            children = sorted(p for p in root_path.iterdir() if p.is_dir())
        except OSError:
            children = []
        for child in children:
            name = normalize_model_name(child.name)
            path = _weights_path(child)
            if path is not None:
                _put(found, _make_entry(name, path, child, True))
            elif name in _KNOWN_SIZES or _looks_like_model(child):
                _put(found, _make_entry(name, child, child, False))

    models = list(found.values())
    models.sort(key=lambda m: (not m["complete"], m["name"]))
    _cache.update(at=now, dirs=tuple(roots), models=models)
    return list(models)


def get_local_models_map() -> Dict[str, str]:
    """{归一化名称: 目录路径}，只含有效（有 model.bin）的模型。"""
    return {m["name"]: m["path"] for m in scan_local_models() if m["complete"]}


def resolve_local_model(name: str) -> Optional[str]:
    """模型名 → 本地模型目录；没有可用本地模型时返回 None。"""
    key = normalize_model_name(name)
    if not key:
        return None
    return get_local_models_map().get(key)


def snapshot() -> dict:
    """给设置页 / 部署监控用的完整快照（不走缓存，保证点刷新即为最新）。"""
    dirs = search_dirs()
    models = scan_local_models(dirs, use_cache=False)
    return {
        "configured_dir": get_configured_dir() or "",
        "env_dir": get_env_dir() or "",
        "default_dir": get_default_dir(),
        "effective_dir": get_effective_dir(),
        "search_dirs": [{"path": d, "exists": os.path.isdir(d)} for d in dirs],
        "models": models,
        "resolved": {m["name"]: m["path"] for m in models if m["complete"]},
    }


def refresh_and_log() -> dict:
    """启动时调用：清缓存、重扫、把结果写进日志（不抛异常）。"""
    snap = snapshot()
    ready = [m["name"] for m in snap["models"] if m["complete"]]
    logger.info(
        "本地 whisper 模型扫描：检查目录 "
        f"{[d['path'] for d in snap['search_dirs']]};"
        f" 检测到可用模型 {ready or '（无）'}"
    )
    return snap
