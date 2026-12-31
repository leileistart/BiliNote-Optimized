"""轻量迁移：建表之后执行的 schema 版本登记与历史笔记回填。

项目没有引入 Alembic，迁移策略是：
1. `Base.metadata.create_all()` 负责新增表（老库只会多表，不改旧表结构）
2. app_meta 记录 schema 版本
3. 首次启动把 note_results/*.json 回填进 tasks / documents（幂等，有标记位）
"""
import json
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.engine import get_db, get_engine
from app.db.models.app_meta import AppMeta
from app.db.models.tasks import Task
from app.enmus.task_status_enums import TaskStatus
from app.utils.logger import get_logger

logger = get_logger(__name__)

SCHEMA_VERSION = "3"
SCHEMA_VERSION_KEY = "schema_version"
BACKFILL_KEY = "note_results_backfill_v1"

# note_results 目录下这些后缀不是笔记结果文件
_SKIP_SUFFIXES = (".status.json", "_transcript.json", "_audio.json")


def _now() -> datetime:
    return datetime.now()


def get_meta(key: str) -> Optional[str]:
    db = next(get_db())
    try:
        row = db.query(AppMeta).filter(AppMeta.key == key).first()
        return row.value if row else None
    finally:
        db.close()


def set_meta(key: str, value: str) -> None:
    db = next(get_db())
    try:
        row = db.query(AppMeta).filter(AppMeta.key == key).first()
        if row is None:
            row = AppMeta(key=key, value=value, updated_at=_now())
            db.add(row)
        else:
            row.value = value
            row.updated_at = _now()
        db.commit()
    finally:
        db.close()


def _note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def run_migrations(note_dir: Optional[str] = None, force_backfill: bool = False) -> dict:
    """启动时调用：登记 schema 版本并执行一次性回填。"""
    set_meta(SCHEMA_VERSION_KEY, SCHEMA_VERSION)
    ensure_task_compat_columns()
    result = backfill_note_results(note_dir=note_dir, force=force_backfill)
    # 2.0 升级：给 1.x 时代已有正文的文档补记 v1，让版本下拉能看到起点
    from app.db.version_dao import backfill_v1_for_existing_documents

    result["backfill_v1_documents"] = backfill_v1_for_existing_documents()
    logger.info(f"数据迁移检查完成：schema={SCHEMA_VERSION}, 回填={result}")
    return result


# 任务生命周期 P0 新增列；SQLite 的 ADD COLUMN 只允许常量默认值
_TASK_COLUMNS = {
    "run_id": ("VARCHAR(64)", None),
    "last_progress_at": ("DATETIME", None),
    # FR-34：批次归属
    "batch_id": ("INTEGER", None),
    "batch_seq": ("INTEGER", None),
}


def ensure_task_compat_columns(engine: Optional[Engine] = None) -> List[str]:
    """给已存在的 tasks 表补齐执行租约 / 心跳列（幂等）。"""
    target_engine = engine or get_engine()
    inspector = inspect(target_engine)
    if "tasks" not in inspector.get_table_names():
        return []
    existing = {column["name"] for column in inspector.get_columns("tasks")}
    added: List[str] = []
    with target_engine.begin() as conn:
        for name, (ddl_type, default) in _TASK_COLUMNS.items():
            if name in existing:
                continue
            ddl = f"ALTER TABLE tasks ADD COLUMN {name} {ddl_type}"
            if default is not None:
                ddl += f" NOT NULL DEFAULT {default}"
            conn.execute(text(ddl))
            added.append(name)
    if added:
        logger.info(f"tasks 表已补列：{', '.join(added)}")
    # 批次筛选走 batch_id 等值查询，老库补列后补一个索引（新库 create_all 已带）
    with target_engine.begin() as conn:
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tasks_batch_id ON tasks (batch_id)"))
    return added


def backfill_note_results(note_dir: Optional[str] = None, force: bool = False) -> dict:
    """把历史 note_results/*.json 回填成 tasks + documents 记录。

    - 已有标记位时直接跳过（一次启动只扫描一次）
    - 每个文件独立容错，坏文件只计数不阻断
    - 回填出的任务状态为 SUCCESS，参数快照为空（不可重试，重试接口会明确报错）
    """
    if not force and get_meta(BACKFILL_KEY):
        return {"skipped": True, "reason": "already_done"}

    directory = Path(note_dir) if note_dir else _note_output_dir()
    if not directory.exists():
        # 目录还没生成（全新安装），不写标记，下次启动还能再试
        return {"skipped": True, "reason": "note_dir_not_found"}

    from app.db.document_dao import upsert_document

    imported = 0
    created_documents = 0
    skipped = 0
    failed = 0

    for path in sorted(directory.glob("*.json")):
        if path.name.endswith(_SKIP_SUFFIXES):
            continue
        task_id = path.stem
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            failed += 1
            logger.warning(f"回填跳过无法解析的笔记文件 {path.name}: {e}")
            continue
        if not isinstance(payload, dict) or not payload.get("markdown"):
            skipped += 1
            continue

        audio_meta = payload.get("audio_meta") or {}
        raw_info = audio_meta.get("raw_info") or {}
        if not isinstance(raw_info, dict):
            raw_info = {}
        mtime = datetime.fromtimestamp(path.stat().st_mtime)
        source_url = raw_info.get("webpage_url") or raw_info.get("original_url")
        title = audio_meta.get("title")
        video_id = audio_meta.get("video_id")
        platform = audio_meta.get("platform")

        try:
            _ensure_task_row(
                task_id=task_id,
                video_id=video_id,
                platform=platform,
                title=title,
                video_url=source_url,
                when=mtime,
            )
            document = upsert_document(
                document_id=task_id,
                task_id=task_id,
                video_id=video_id,
                platform=platform,
                title=title,
                duration=audio_meta.get("duration"),
                cover_url=audio_meta.get("cover_url"),
                source_url=source_url,
                language=(payload.get("transcript") or {}).get("language"),
                content=payload.get("markdown"),
                created_at=mtime,
            )
            imported += 1
            if document and document.get("created"):
                created_documents += 1
        except Exception as e:
            failed += 1
            logger.warning(f"回填笔记失败 {path.name}: {e}")

    summary = {
        "skipped": False,
        "scanned": imported + skipped + failed,
        "imported": imported,
        "created_documents": created_documents,
        "skipped_files": skipped,
        "failed": failed,
    }
    set_meta(BACKFILL_KEY, json.dumps(summary, ensure_ascii=False))
    logger.info(f"笔记回填完成：{summary}")
    return summary


def _ensure_task_row(
    task_id: str,
    video_id: Optional[str],
    platform: Optional[str],
    title: Optional[str],
    video_url: Optional[str],
    when: datetime,
) -> None:
    db = next(get_db())
    try:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if row is None:
            db.add(
                Task(
                    task_id=task_id,
                    video_id=video_id,
                    platform=platform,
                    title=title,
                    video_url=video_url,
                    status=TaskStatus.SUCCESS.value,
                    progress=100,
                    retry_count=0,
                    queue_position=0,
                    params_json="{}",
                    created_at=when,
                    updated_at=when,
                    started_at=when,
                    finished_at=when,
                )
            )
            db.commit()
            return
        # 已存在（例如正在跑的任务）只补空字段，不动状态
        changed = False
        if not row.video_id and video_id:
            row.video_id = video_id
            changed = True
        if not row.platform and platform:
            row.platform = platform
            changed = True
        if not row.title and title:
            row.title = title
            changed = True
        if not row.video_url and video_url:
            row.video_url = video_url
            changed = True
        if changed:
            row.updated_at = _now()
            db.commit()
    finally:
        db.close()
