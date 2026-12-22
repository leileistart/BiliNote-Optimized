"""知识库配置 / 笔记文档 / 导出记录的 DAO。

documents / tags / collections 复用「服务端笔记库地基」的表结构：
  - document_id 与 task_id 一一对应（地基里两者相等）
  - 标签、合集优先读关系表；关系表不可用或为空时，回退旧库里的 JSON 列
  - 所有函数都支持可选 db 会话，便于路由层注入与单测
"""

import json
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import inspect, or_, text
from sqlalchemy.orm import Session

from app.db.engine import SessionLocal
from app.db.models.documents import (
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
from app.db.models.knowledge import (
    KNOWLEDGE_CONFIG_ROW_ID,
    KnowledgeConfig,
    KnowledgeExport,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

STATUS_DOCUMENT_DEFAULT = "processed"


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


def _now() -> datetime:
    return datetime.now()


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


# ---------------- 文档（笔记库地基） ----------------


def _relation_names(db: Session, row_id: int) -> Tuple[List[str], List[str]]:
    """从关系表读取标签 / 合集名称；表不存在时安全返回空。"""
    tags: List[str] = []
    collections: List[str] = []
    try:
        tag_rows = (
            db.query(Tag.name)
            .join(DocumentTag, DocumentTag.tag_id == Tag.id)
            .filter(DocumentTag.document_id == row_id)
            .order_by(Tag.name.asc())
            .all()
        )
        tags = [name for (name,) in tag_rows if name]
    except Exception as e:
        logger.debug(f"读取文档标签关系失败（回退 JSON）：{e}")
    try:
        collection_rows = (
            db.query(Collection.name)
            .join(
                DocumentCollection,
                DocumentCollection.collection_id == Collection.id,
            )
            .filter(DocumentCollection.document_id == row_id)
            .order_by(Collection.name.asc())
            .all()
        )
        collections = [name for (name,) in collection_rows if name]
    except Exception as e:
        logger.debug(f"读取文档合集关系失败（回退 JSON）：{e}")
    return tags, collections


def _parse_name_list(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            # 兼容逗号分隔的旧格式
            return [item.strip() for item in raw.split(",") if item.strip()]
    else:
        value = raw
    if not isinstance(value, list):
        return []
    names: List[str] = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("name") or item.get("tag_name") or item.get("title")
        item = str(item or "").strip()
        if item and item not in names:
            names.append(item)
    return names


def _legacy_json_lists(db: Session, document_id: str) -> Tuple[List[str], List[str]]:
    """旧库兼容：documents 仍带 tags / collections JSON 列时读出来。"""
    try:
        columns = {c["name"] for c in inspect(db.get_bind()).get_columns("documents")}
    except Exception:
        return [], []
    wanted = [name for name in ("tags", "collections") if name in columns]
    if not wanted:
        return [], []
    try:
        row = db.execute(
            text(
                f"SELECT {', '.join(wanted)} FROM documents "
                "WHERE document_id = :document_id LIMIT 1"
            ),
            {"document_id": document_id},
        ).mappings().first()
    except Exception as e:
        logger.debug(f"读取 documents JSON 回退列失败：{e}")
        return [], []
    if not row:
        return [], []
    return (
        _parse_name_list(row.get("tags")) if "tags" in columns else [],
        _parse_name_list(row.get("collections")) if "collections" in columns else [],
    )


def _doc_to_dict(row: Document, db: Session) -> Dict[str, Any]:
    tags, collections = _relation_names(db, row.id)
    if not tags or not collections:
        json_tags, json_collections = _legacy_json_lists(db, row.document_id)
        if not tags:
            tags = json_tags
        if not collections:
            collections = json_collections
    return {
        "id": row.id,
        "document_id": row.document_id,
        "task_id": row.task_id,
        "video_id": row.video_id,
        "platform": row.platform or "",
        "title": row.title or "",
        "duration": row.duration or 0,
        "cover_url": row.cover_url or "",
        "source_url": row.source_url or "",
        "language": row.language or "",
        "summary": row.summary or "",
        "content": row.content or "",
        "verbatim_content": getattr(row, "verbatim_content", None) or "",
        "verbatim_status": getattr(row, "verbatim_status", None) or "",
        "favorite": bool(row.favorite),
        "tags": tags,
        "collections": collections,
        "key_points": _load_list(getattr(row, "key_points", None)),
        "quotes": _load_list(getattr(row, "quotes", None)),
        "status": getattr(row, "status", None) or STATUS_DOCUMENT_DEFAULT,
        "created_at": row.created_at.isoformat(sep=" ", timespec="seconds") if row.created_at else None,
        "updated_at": row.updated_at.isoformat(sep=" ", timespec="seconds") if row.updated_at else None,
    }


def get_document(document_id: str, db: Optional[Session] = None) -> Optional[Dict[str, Any]]:
    """按 document_id 读取；兼容只传 task_id 的调用。"""
    if not document_id:
        return None
    with _session_scope(db) as session:
        row = (
            session.query(Document)
            .filter(or_(Document.document_id == document_id, Document.task_id == document_id))
            .first()
        )
        if row is None:
            return None
        return _doc_to_dict(row, session)


def list_documents_between(
    start: datetime,
    end: datetime,
    limit: int = 500,
    db: Optional[Session] = None,
) -> List[Dict[str, Any]]:
    """按 created_at 半开区间 [start, end) 读取文档，供简报 / 周报使用。"""
    with _session_scope(db) as session:
        rows = (
            session.query(Document)
            .filter(Document.created_at >= start, Document.created_at < end)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .all()
        )
        return [_doc_to_dict(row, session) for row in rows]


def upsert_document(
    document_id: str,
    task_id: Optional[str] = None,
    video_id: Optional[str] = None,
    platform: Optional[str] = None,
    title: Optional[str] = None,
    duration: Optional[float] = None,
    cover_url: Optional[str] = None,
    source_url: Optional[str] = None,
    language: Optional[str] = None,
    summary: Optional[str] = None,
    content: Optional[str] = None,
    verbatim_content: Optional[str] = None,
    verbatim_status: Optional[str] = None,
    key_points: Optional[List[str]] = None,
    quotes: Optional[List[str]] = None,
    status: Optional[str] = None,
    created_at: Optional[datetime] = None,
    db: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """按 document_id 幂等写入；保留用户维护的 favorite / 标签 / 合集。"""
    if not document_id:
        return None
    now = _now()
    with _session_scope(db) as session:
        row = (
            session.query(Document)
            .filter(or_(Document.document_id == document_id, Document.task_id == document_id))
            .first()
        )
        if row is None:
            row = Document(
                document_id=document_id,
                task_id=task_id or document_id,
                created_at=created_at or now,
                updated_at=now,
                favorite=False,
                key_points="[]",
                quotes="[]",
                status=status or STATUS_DOCUMENT_DEFAULT,
            )
            session.add(row)
        elif not row.document_id:
            row.document_id = document_id

        if task_id:
            row.task_id = task_id
        if video_id:
            row.video_id = video_id
        if platform:
            row.platform = platform
        if title:
            row.title = title
        if duration is not None:
            row.duration = float(duration)
        if cover_url:
            row.cover_url = cover_url
        if source_url:
            row.source_url = source_url
        if language:
            row.language = language
        if summary is not None:
            row.summary = summary
        if content is not None:
            row.content = content
        if verbatim_content is not None:
            row.verbatim_content = verbatim_content
        if verbatim_status is not None:
            row.verbatim_status = verbatim_status
        if key_points is not None:
            row.key_points = _dump_list(key_points)
        if quotes is not None:
            row.quotes = _dump_list(quotes)
        if status:
            row.status = status
        row.updated_at = now

        session.commit()
        session.refresh(row)
        return _doc_to_dict(row, session)


def update_document_meta(
    document_id: str,
    summary: Optional[str] = None,
    key_points: Optional[List[str]] = None,
    quotes: Optional[List[str]] = None,
    db: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """只更新知识库扩展元信息，不动正文与用户维护字段。"""
    with _session_scope(db) as session:
        row = (
            session.query(Document)
            .filter(or_(Document.document_id == document_id, Document.task_id == document_id))
            .first()
        )
        if row is None:
            return None
        if summary is not None:
            row.summary = summary
        if key_points is not None:
            row.key_points = _dump_list(key_points)
        if quotes is not None:
            row.quotes = _dump_list(quotes)
        row.updated_at = _now()
        session.commit()
        session.refresh(row)
        return _doc_to_dict(row, session)


def set_document_lists(
    document_id: str,
    tags: Optional[List[str]] = None,
    collections: Optional[List[str]] = None,
    db: Optional[Session] = None,
) -> bool:
    """维护标签 / 合集关系（整表替换语义），供测试与后续 Agent 复用。"""
    with _session_scope(db) as session:
        row = (
            session.query(Document)
            .filter(or_(Document.document_id == document_id, Document.task_id == document_id))
            .first()
        )
        if row is None:
            return False

        if tags is not None:
            session.query(DocumentTag).filter(DocumentTag.document_id == row.id).delete()
            session.flush()
            for name in dict.fromkeys([t.strip() for t in tags if t and t.strip()]):
                tag = session.query(Tag).filter(Tag.name == name).first()
                if tag is None:
                    tag = Tag(name=name, created_at=_now())
                    session.add(tag)
                    session.flush()
                session.add(DocumentTag(document_id=row.id, tag_id=tag.id))
            session.flush()

        if collections is not None:
            session.query(DocumentCollection).filter(
                DocumentCollection.document_id == row.id
            ).delete()
            session.flush()
            for name in dict.fromkeys([c.strip() for c in collections if c and c.strip()]):
                collection = session.query(Collection).filter(Collection.name == name).first()
                if collection is None:
                    collection = Collection(
                        name=name,
                        created_at=_now(),
                        updated_at=_now(),
                    )
                    session.add(collection)
                    session.flush()
                session.add(
                    DocumentCollection(document_id=row.id, collection_id=collection.id)
                )
            session.flush()

        row.updated_at = _now()
        session.commit()
        return True


# ---------------- 导出记录 ----------------


def add_export_record(
    document_id: str,
    file_path: str,
    status: str,
    content_hash: str = "",
    error: str = "",
    verbatim_file_path: str = "",
    db: Optional[Session] = None,
) -> KnowledgeExport:
    with _session_scope(db) as session:
        record = KnowledgeExport(
            document_id=document_id,
            file_path=file_path,
            verbatim_file_path=verbatim_file_path,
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
    statuses: tuple = ("success", "partial_update", "conflict"),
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
                "verbatim_file_path": getattr(row, "verbatim_file_path", "") or "",
                "exported_at": row.exported_at.isoformat(sep=" ", timespec="seconds")
                if row.exported_at
                else None,
                "status": row.status,
                "error": row.error or "",
                "content_hash": row.content_hash or "",
            }
            for row in rows
        ]
