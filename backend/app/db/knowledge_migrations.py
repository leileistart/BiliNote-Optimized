"""documents 表的轻量兼容迁移。

项目没有 Alembic，`create_all()` 只会补新表、不会给已有表加列。
服务端笔记库地基先上线时，documents 表没有知识库导出需要的
key_points / quotes / status / updated_at，这里在启动时按需 ALTER TABLE 补列。

幂等：每次启动都检查实际列，存在则跳过。
"""

import json
from typing import List, Optional

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.engine import get_engine
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 列名 -> (DDL 类型, 默认值表达式)；默认值必须是常量，SQLite 的 ADD COLUMN 才允许
_DOCUMENT_COLUMNS = {
    "key_points": ("TEXT", "'[]'"),
    "quotes": ("TEXT", "'[]'"),
    "status": ("VARCHAR(32)", "'processed'"),
    "updated_at": ("DATETIME", None),
    # 笔记类型 / 深度：老行先留 NULL，再由 backfill_document_note_style 从任务参数回填
    "note_style_type": ("VARCHAR(32)", None),
    "note_depth": ("VARCHAR(32)", None),
    # 书面原文（第二份产物）
    "verbatim_content": ("TEXT", None),
    "verbatim_status": ("VARCHAR(16)", None),
}


def ensure_documents_compat_columns(engine: Optional[Engine] = None) -> List[str]:
    """给已存在的 documents 表补齐知识库所需列，返回本次新增的列名。"""
    target_engine = engine or get_engine()
    inspector = inspect(target_engine)
    if "documents" not in inspector.get_table_names():
        return []

    existing = {column["name"] for column in inspector.get_columns("documents")}
    added: List[str] = []

    with target_engine.begin() as conn:
        for name, (ddl_type, default) in _DOCUMENT_COLUMNS.items():
            if name in existing:
                continue
            ddl = f"ALTER TABLE documents ADD COLUMN {name} {ddl_type}"
            # updated_at 不能带 NOT NULL（老行没有值），先加列再回填
            if default is not None:
                ddl += f" NOT NULL DEFAULT {default}"
            conn.execute(text(ddl))
            added.append(name)

        if "updated_at" in added:
            conn.execute(
                text(
                    "UPDATE documents SET updated_at = created_at "
                    "WHERE updated_at IS NULL AND created_at IS NOT NULL"
                )
            )

    if added:
        logger.info(f"documents 表已补列：{', '.join(added)}")
    return added


def ensure_knowledge_export_columns(engine: Optional[Engine] = None) -> List[str]:
    """给已存在的 knowledge_exports 表补 verbatim_file_path 列。"""
    target_engine = engine or get_engine()
    inspector = inspect(target_engine)
    if "knowledge_exports" not in inspector.get_table_names():
        return []
    existing = {column["name"] for column in inspector.get_columns("knowledge_exports")}
    if "verbatim_file_path" in existing:
        return []
    with target_engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE knowledge_exports ADD COLUMN verbatim_file_path "
                "VARCHAR(512) NOT NULL DEFAULT ''"
            )
        )
    logger.info("knowledge_exports 表已补列：verbatim_file_path")
    return ["verbatim_file_path"]


def backfill_document_note_style(engine: Optional[Engine] = None) -> int:
    """用关联任务的参数快照回填老文档的笔记类型 / 深度。

    - 只处理至少一列为 NULL 的文档；回填失败（无任务、参数损坏、无类型信息）保留 NULL
    - 任务参数里可能只有旧 style，交给 resolve_note_style 统一折算
    """
    target_engine = engine or get_engine()
    inspector = inspect(target_engine)
    tables = set(inspector.get_table_names())
    if "documents" not in tables or "tasks" not in tables:
        return 0

    existing = {column["name"] for column in inspector.get_columns("documents")}
    if not {"note_style_type", "note_depth"} <= existing:
        return 0

    from app.gpt.note_style import resolve_note_style

    updated = 0
    with target_engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT d.id, d.task_id, d.note_style_type, d.note_depth, t.params_json "
                "FROM documents d JOIN tasks t "
                "ON t.task_id = COALESCE(d.task_id, d.document_id) "
                "WHERE d.note_style_type IS NULL OR d.note_depth IS NULL"
            )
        ).mappings().all()

        for row in rows:
            try:
                params = json.loads(row["params_json"] or "{}")
            except (TypeError, ValueError):
                continue
            if not isinstance(params, dict):
                continue

            raw_type = params.get("note_style_type")
            raw_depth = params.get("note_depth")
            legacy_style = params.get("style")
            if not any((raw_type, raw_depth, legacy_style)):
                continue

            try:
                note_style_type, note_depth = resolve_note_style(
                    note_type=raw_type,
                    note_depth=raw_depth,
                    style=legacy_style,
                )
            except Exception as e:
                logger.warning(f"回填文档 {row['id']} 的笔记类型失败：{e}")
                continue

            conn.execute(
                text(
                    "UPDATE documents SET note_style_type = :note_style_type, "
                    "note_depth = :note_depth WHERE id = :id"
                ),
                {
                    "note_style_type": note_style_type,
                    "note_depth": note_depth,
                    "id": row["id"],
                },
            )
            updated += 1

    if updated:
        logger.info(f"documents 表已回填笔记类型/深度：{updated} 条")
    return updated
