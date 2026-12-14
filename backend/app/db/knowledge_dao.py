"""知识库配置 / 文档 / 导出记录的 DAO。

所有函数都接受可选 `db`：路由层通过 FastAPI 依赖注入传入会话，
测试可以传临时 SQLite 会话；不传时使用全局 SessionLocal，与项目其他 DAO 保持一致。
"""

import json
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.db.engine import SessionLocal
from app.db.models.knowledge import (
    KNOWLEDGE_CONFIG_ROW_ID,
    Document,
    KnowledgeConfig,
    KnowledgeExport,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)


@contextmanager
def _session_scope(db: Optional[Session] = None):
    if db is not None:
        yield db
        return
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _load_list(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(value, list):
        return []
    return [str(item) for item in value if str(item).strip()]


def _dump_list(values: Optional[List[Any]]) -> str:
    cleaned = [str(v).strip() for v in (values or []) if str(v).strip()]
    return json.dumps(cleaned, ensure_ascii=False)


# ---------------- 配置 ----------------


def get_config_row(db: Optional[Session] = None) -> KnowledgeConfig:
    """读取单行配置；不存在时按默认值创建一行。"""
    with _session_scope(db) as session:
        row = session.get(KnowledgeConfig, KNOWLEDGE_CONFIG_ROW_ID)
        if row is None:
            row = KnowledgeConfig(id=KNOWLEDGE_CONFIG_ROW_ID)
            session.add(row)
            session.commit()
            session.refresh(row)
        return row


def update_config_row(values: Dict[str, Any], db: Optional[Session] = None) -> KnowledgeConfig:
    with _session_scope(db) as session:
        row = session.get(KnowledgeConfig, KNOWLEDGE_CONFIG_ROW_ID)
        if row is None:
            row = KnowledgeConfig(id=KNOWLEDGE_CONFIG_ROW_ID)
            session.add(row)
        for key, value in values.items():
            if hasattr(row, key):
                setattr(row, key, value)
        session.commit()
        session.refresh(row)
        return row


def config_to_dict(row: KnowledgeConfig) -> Dict[str, Any]:
    return {
        "vault_path": row.vault_path or "",
        "target_folder": row.target_folder or "",
        "auto_export": bool(row.auto_export),
        "webhook_enabled": bool(row.webhook_enabled),
        "webhook_url": row.webhook_url or "",
        "daily_brief_time": row.daily_brief_time,
        "weekly_review_time": row.weekly_review_time,
        "weekly_review_day": int(row.weekly_review_day),
        "enabled": bool(row.enabled),
        "updated_at": row.updated_at.isoformat(sep=" ", timespec="seconds") if row.updated_at else None,
    }


# ---------------- 文档 ----------------


def get_document(document_id: str, db: Optional[Session] = None) -> Optional[Document]:
    with _session_scope(db) as session:
        row = session.get(Document, document_id)
        if row is None:
            row = session.query(Document).filter_by(bili_task_id=document_id).first()
        return row


def get_document_by_task_id(task_id: str, db: Optional[Session] = None) -> Optional[Document]:
    with _session_scope(db) as session:
        return session.query(Document).filter_by(bili_task_id=task_id).first()


def save_document(document: Document, db: Optional[Session] = None) -> Document:
    with _session_scope(db) as session:
        merged = session.merge(document)
        session.commit()
        session.refresh(merged)
        return merged


def document_to_dict(row: Document) -> Dict[str, Any]:
    return {
        "id": row.id,
        "bili_task_id": row.bili_task_id,
        "title": row.title or "",
        "platform": row.platform or "",
        "url": row.url or "",
        "duration": row.duration or 0,
        "tags": _load_list(row.tags),
        "collections": _load_list(row.collections),
        "summary": row.summary or "",
        "key_points": _load_list(row.key_points),
        "quotes": _load_list(row.quotes),
        "status": row.status or "processed",
        "created_at": row.created_at.isoformat(sep=" ", timespec="seconds") if row.created_at else None,
        "updated_at": row.updated_at.isoformat(sep=" ", timespec="seconds") if row.updated_at else None,
    }


def set_document_lists(
    document: Document,
    tags: Optional[List[str]] = None,
    collections: Optional[List[str]] = None,
) -> None:
    if tags is not None:
        document.tags = _dump_list(tags)
    if collections is not None:
        document.collections = _dump_list(collections)


# ---------------- 导出记录 ----------------


def add_export_record(
    document_id: str,
    file_path: str,
    status: str,
    content_hash: str = "",
    error: str = "",
    db: Optional[Session] = None,
) -> KnowledgeExport:
    with _session_scope(db) as session:
        record = KnowledgeExport(
            document_id=document_id,
            file_path=file_path,
            status=status,
            content_hash=content_hash,
            error=error,
        )
        session.add(record)
        session.commit()
        session.refresh(record)
        return record


def get_last_export(
    document_id: str,
    db: Optional[Session] = None,
    statuses: tuple = ("success", "conflict"),
) -> Optional[KnowledgeExport]:
    """最近一次真正落盘的导出记录（失败记录没有文件，跳过）。"""
    with _session_scope(db) as session:
        query = session.query(KnowledgeExport).filter(
            KnowledgeExport.document_id == document_id
        )
        if statuses:
            query = query.filter(KnowledgeExport.status.in_(statuses))
        return query.order_by(KnowledgeExport.id.desc()).first()


def list_export_records(
    document_id: Optional[str] = None,
    limit: int = 50,
    db: Optional[Session] = None,
) -> List[Dict[str, Any]]:
    with _session_scope(db) as session:
        query = session.query(KnowledgeExport)
        if document_id:
            query = query.filter(KnowledgeExport.document_id == document_id)
        rows = query.order_by(KnowledgeExport.id.desc()).limit(limit).all()
        return [
            {
                "id": row.id,
                "document_id": row.document_id,
                "file_path": row.file_path,
                "exported_at": row.exported_at.isoformat(sep=" ", timespec="seconds")
                if row.exported_at
                else None,
                "status": row.status,
                "error": row.error or "",
                "content_hash": row.content_hash or "",
            }
            for row in rows
        ]
