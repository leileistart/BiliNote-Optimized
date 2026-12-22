"""任务结果 / 缓存的落盘与清理。

集中处理两类生命周期相关的磁盘操作：
- 结果文件：临时文件 + 原子 rename，保证状态写 SUCCESS 时结果一定已经完整落盘
- cleanup_task：删除任务时一次性清干净缓存、产物、截图目录与独占的上传源文件
"""
import json
import os
import re
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from sqlalchemy import or_

from app.db.engine import get_db
from app.db.models.tasks import Task
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 任务缓存 / 状态文件后缀（与生成流程中的命名保持一致）
_TASK_FILE_SUFFIXES = (
    ".json",                  # 最终结果
    ".json.tmp",              # 结果文件写入失败的临时文件
    ".status.json",           # 状态文件
    ".status.tmp",            # 状态文件临时文件
    "_transcript.json",       # 转写 / 字幕缓存
    "_audio.json",            # 音频元信息缓存
    "_markdown.md",           # Markdown 缓存
    ".verbatim.md",           # 书面原文全文
    ".stream.md",             # 流式输出
    ".gpt.checkpoint.json",   # 长文分段断点
)

UPLOAD_URL_PREFIX = "/uploads/"


def note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def image_output_dir() -> Path:
    return Path(os.getenv("OUT_DIR", "./static/screenshots"))


def upload_dir() -> Path:
    return Path(os.getenv("UPLOAD_DIR", "uploads"))


def _atomic_write(path: Path, data: str) -> Path:
    """临时文件写满 + 原子 rename，避免读到半截文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(data, encoding="utf-8")
    temp.replace(path)
    return path


def atomic_write_json(path: Path, payload) -> Path:
    return _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2))


def write_note_result(task_id: str, note) -> Path:
    """先写结果文件（原子），调用方随后才允许写 SUCCESS。"""
    target = note_output_dir() / f"{task_id}.json"
    return atomic_write_json(target, asdict(note))


def _read_json_object(path: Path) -> Optional[dict]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def artifact_summary(task_id: str, root=None) -> dict:
    """失败卡「已经保留了什么」的数据源。

    只做轻量的文件存在性 / 大小检查，不读取大文件内容：
    - audio: 音频缓存 JSON 有效且引用的媒体文件还在（仅有元信息不算）
    - transcript: 转写 / 字幕缓存存在且有内容
    - chapters: 长视频分层摘要已落盘的章节卡数量
    - draft: 已生成的 markdown 草稿
    - result: 最终结果文件
    """
    base = Path(root) if root else note_output_dir()
    audio = False
    audio_path = base / f"{task_id}_audio.json"
    if audio_path.exists():
        payload = _read_json_object(audio_path) or {}
        file_path = str(payload.get("file_path") or "").strip()
        audio = bool(file_path) and os.path.exists(file_path)

    transcript_segments = 0
    transcript_path = base / f"{task_id}_transcript.json"
    if transcript_path.exists():
        payload = _read_json_object(transcript_path) or {}
        segments = payload.get("segments")
        if isinstance(segments, list):
            transcript_segments = len(
                [s for s in segments if isinstance(s, dict) and str(s.get("text") or "").strip()]
            )
        if not transcript_segments and str(payload.get("full_text") or "").strip():
            transcript_segments = 1

    chapters = 0
    safe_task_id = re.sub(r"[^0-9A-Za-z._-]", "_", str(task_id or "task"))
    cards_dir = base / "artifacts" / safe_task_id / "cards"
    if cards_dir.is_dir():
        chapters = len(list(cards_dir.glob("chapter_*.json")))

    draft = False
    markdown_path = base / f"{task_id}_markdown.md"
    try:
        draft = markdown_path.is_file() and markdown_path.stat().st_size > 0
    except OSError:
        draft = False

    verbatim = False
    verbatim_path = base / f"{task_id}.verbatim.md"
    try:
        verbatim = verbatim_path.is_file() and verbatim_path.stat().st_size > 0
    except OSError:
        verbatim = False

    return {
        "audio": audio,
        "transcript": transcript_segments > 0,
        "transcript_segments": transcript_segments,
        "chapters": chapters,
        "draft": draft,
        "verbatim": verbatim,
        "result": (base / f"{task_id}.json").is_file(),
    }


def _safe_unlink(path: Path, removed: list, errors: list) -> None:
    try:
        if path.is_file() or path.is_symlink():
            path.unlink()
            removed.append(str(path))
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")
        logger.warning(f"删除文件失败 {path}: {exc}")


def _safe_rmtree(path: Path, removed: list, errors: list) -> None:
    try:
        if path.is_dir():
            shutil.rmtree(path)
            removed.append(str(path))
    except FileNotFoundError:
        return
    except OSError as exc:
        errors.append(f"{path}: {exc}")
        logger.warning(f"删除目录失败 {path}: {exc}")


def _upload_urls_from_task(record: Optional[dict]) -> list[str]:
    if not record:
        return []
    urls = []
    for value in (record.get("video_url"), (record.get("params") or {}).get("video_url")):
        value = str(value or "").strip()
        if value.startswith(UPLOAD_URL_PREFIX) and value not in urls:
            urls.append(value)
    return urls


class _DbSession:
    """轻量 session 上下文，避免依赖 DAO 的私有实现。"""

    def __enter__(self):
        self._db = next(get_db())
        return self._db

    def __exit__(self, exc_type, exc, tb):
        self._db.close()
        return False


def _is_upload_referenced_elsewhere(url: str, exclude_task_id: str) -> bool:
    """是否还有别的任务引用同一个上传文件（包括参数快照里的 URL）。"""
    with _DbSession() as db:
        rows = (
            db.query(Task.task_id)
            .filter(Task.task_id != exclude_task_id)
            .filter(
                or_(
                    Task.video_url == url,
                    Task.params_json.like(f"%{url}%"),
                )
            )
            .limit(1)
            .all()
        )
        return bool(rows)


def _task_upload_path(url: str) -> Optional[Path]:
    """把 /uploads/xxx 解析成磁盘路径，并保证不越出上传目录。"""
    try:
        name = unquote(Path(urlparse(url).path).name)
    except ValueError:
        return None
    if not name:
        return None
    root = upload_dir().resolve()
    candidate = (root / name).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def cleanup_task(task_id: str) -> dict:
    """删除任务产生的全部缓存 / 产物 / 截图 / 独占上传源文件。

    调用方负责先拒绝或先取消「进行中」的任务，确保没有后台线程继续写。
    返回 {"task_id", "removed", "errors", "skipped_uploads"}。
    """
    record = None
    try:
        from app.db import task_dao

        record = task_dao.get_task(task_id, include_params=True)
    except Exception as exc:
        logger.warning(f"读取任务信息失败，上传源文件将保留 (task_id={task_id}): {exc}")

    removed: list[str] = []
    errors: list[str] = []
    skipped_uploads: list[str] = []

    root = note_output_dir()
    for suffix in _TASK_FILE_SUFFIXES:
        _safe_unlink(root / f"{task_id}{suffix}", removed, errors)

    # ArtifactStore / UniversalGPT 的 checkpoint 会先把 task_id 里的特殊字符替换成 _
    safe_task_id = re.sub(r"[^0-9A-Za-z._-]", "_", str(task_id or "task"))
    _safe_unlink(root / f"{safe_task_id}.gpt.checkpoint.json", removed, errors)

    _safe_rmtree(root / "artifacts" / safe_task_id, removed, errors)
    _safe_rmtree(image_output_dir() / task_id, removed, errors)

    for url in _upload_urls_from_task(record):
        path = _task_upload_path(url)
        if path is None:
            continue
        try:
            referenced = _is_upload_referenced_elsewhere(url, task_id)
        except Exception as exc:
            # 查询失败时保守处理：保留上传文件，绝不误删其他任务可能还在用的源文件
            logger.warning(f"检查上传文件引用失败，保留 {url}: {exc}")
            skipped_uploads.append(url)
            continue
        if referenced:
            skipped_uploads.append(url)
            continue
        _safe_unlink(path, removed, errors)

    return {
        "task_id": task_id,
        "removed": removed,
        "errors": errors,
        "skipped_uploads": skipped_uploads,
    }
