"""笔记库 DAO：documents / tags / collections。

- document_id 复用 task_id，note_results/*.json 回填与生成流程写入都走 upsert，天然幂等
- 所有对外返回都是 dict，避免 ORM 对象离开 Session 后失效
"""
import re
from contextlib import contextmanager
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import func, or_

from app.db.engine import get_db
from app.db.models.documents import (
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
from app.db.models.tasks import Task
from app.utils.logger import get_logger

logger = get_logger(__name__)

_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_FENCE = re.compile(r"```.*?```", re.S)
_MD_INLINE_CODE = re.compile(r"`([^`]*)`")
_MD_HTML = re.compile(r"<[^>]+>")
_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_MD_QUOTE = re.compile(r"^\s{0,3}>\s?", re.M)
_MD_LIST = re.compile(r"^\s{0,3}([-*+]|\d+\.)\s+", re.M)
_MD_EMPHASIS = re.compile(r"(\*\*|__|\*|_|~~)")


def _now() -> datetime:
    return datetime.now()


def _dt_iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()


def derive_summary(markdown: Optional[str], limit: int = 200) -> str:
    """从 Markdown 正文离线提取摘要（不调用 LLM）。"""
    if not markdown:
        return ""
    text = str(markdown)
    text = _MD_FENCE.sub(" ", text)
    text = _MD_IMAGE.sub(" ", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_HTML.sub(" ", text)
    text = _MD_HEADING.sub("", text)
    text = _MD_QUOTE.sub("", text)
    text = _MD_LIST.sub("", text)
    text = _MD_INLINE_CODE.sub(r"\1", text)
    text = _MD_EMPHASIS.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…"


def _normalize_name(name: Optional[str]) -> str:
    value = (name or "").strip()
    if not value:
        raise ValueError("名称不能为空")
    if len(value) > 100:
        raise ValueError("名称过长（最多 100 字符）")
    return value


def _load_relations(db, doc_ids: list) -> dict:
    """一次性取出本页所有文档的标签与合集，避免 N+1 查询。"""
    result = {doc_id: {"tags": [], "collections": []} for doc_id in doc_ids}
    if not doc_ids:
        return result

    tag_rows = (
        db.query(DocumentTag.document_id, Tag.id, Tag.name)
        .join(Tag, Tag.id == DocumentTag.tag_id)
        .filter(DocumentTag.document_id.in_(doc_ids))
        .order_by(Tag.name.asc())
        .all()
    )
    for doc_id, tag_id, name in tag_rows:
        result[doc_id]["tags"].append({"id": tag_id, "name": name})

    collection_rows = (
        db.query(DocumentCollection.document_id, Collection.id, Collection.name)
        .join(Collection, Collection.id == DocumentCollection.collection_id)
        .filter(DocumentCollection.document_id.in_(doc_ids))
        .order_by(Collection.name.asc())
        .all()
    )
    for doc_id, collection_id, name in collection_rows:
        result[doc_id]["collections"].append({"id": collection_id, "name": name})
    return result


def _doc_to_dict(row: Document, relations: dict, include_content: bool = False) -> dict:
    rel = relations.get(row.id, {"tags": [], "collections": []})
    data = {
        "document_id": row.document_id,
        "task_id": row.task_id,
        "video_id": row.video_id,
        "platform": row.platform,
        "title": row.title,
        "duration": row.duration,
        "cover_url": row.cover_url,
        "source_url": row.source_url,
        "language": row.language,
        "summary": row.summary,
        "favorite": bool(row.favorite),
        "note_style_type": row.note_style_type,
        "note_depth": row.note_depth,
        "tags": rel["tags"],
        "collections": rel["collections"],
        "created_at": _dt_iso(row.created_at),
        "updated_at": _dt_iso(row.updated_at),
    }
    if include_content:
        data["content"] = row.content or ""
    return data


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
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    created_at: Optional[datetime] = None,
) -> Optional[dict]:
    """按 document_id 幂等写入笔记。已存在时更新正文与元信息，保留收藏/标签/合集。"""
    if not document_id:
        return None
    now = _now()
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        created = row is None
        if row is None:
            row = Document(
                document_id=document_id,
                task_id=task_id or document_id,
                created_at=created_at or now,
                updated_at=now,
                favorite=False,
            )
            db.add(row)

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
        if content is not None:
            row.content = content
        if summary is not None:
            row.summary = summary
        elif content is not None:
            row.summary = derive_summary(content)
        if note_style_type:
            row.note_style_type = note_style_type
        if note_depth:
            row.note_depth = note_depth
        row.updated_at = now

        # 任务表里的标题也顺手补上，任务列表不必等详情接口
        if title and task_id:
            task_row = db.query(Task).filter(Task.task_id == task_id).first()
            if task_row and not task_row.title:
                task_row.title = title
                task_row.updated_at = now

        db.commit()
        db.refresh(row)
        relations = _load_relations(db, [row.id])
        data = _doc_to_dict(row, relations, include_content=False)
        data["created"] = created
        return data


def upsert_document_from_note(
    task_id: str,
    note,
    video_url: Optional[str] = None,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
) -> Optional[dict]:
    """把 NoteGenerator 产出的 NoteResult 写入笔记库。"""
    meta = getattr(note, "audio_meta", None)
    transcript = getattr(note, "transcript", None)
    raw_info = getattr(meta, "raw_info", None) or {}
    source_url = video_url
    if not source_url and isinstance(raw_info, dict):
        source_url = raw_info.get("webpage_url") or raw_info.get("original_url")
    return upsert_document(
        document_id=task_id,
        task_id=task_id,
        video_id=getattr(meta, "video_id", None),
        platform=getattr(meta, "platform", None),
        title=getattr(meta, "title", None),
        duration=getattr(meta, "duration", None),
        cover_url=getattr(meta, "cover_url", None),
        source_url=source_url,
        language=getattr(transcript, "language", None),
        content=getattr(note, "markdown", None),
        note_style_type=note_style_type,
        note_depth=note_depth,
    )


def list_documents(
    keyword: Optional[str] = None,
    platform: Optional[str] = None,
    favorite: Optional[bool] = None,
    tag_id: Optional[int] = None,
    tag: Optional[str] = None,
    collection_id: Optional[int] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    order_by: str = "-created_at",
) -> dict:
    from app.db.task_dao import parse_time_bound

    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(page_size)
    except (TypeError, ValueError):
        page_size = 20
    page_size = max(1, min(100, page_size))

    start = parse_time_bound(start_time, is_end=False)
    end = parse_time_bound(end_time, is_end=True)

    with _session() as db:
        query = db.query(Document)
        if platform:
            query = query.filter(Document.platform == platform)
        if favorite is not None:
            query = query.filter(Document.favorite == bool(favorite))
        if keyword:
            like = f"%{keyword.strip()}%"
            query = query.filter(
                or_(
                    Document.title.like(like),
                    Document.summary.like(like),
                    Document.video_id.like(like),
                    Document.document_id.like(like),
                )
            )
        if tag_id is not None:
            query = query.join(DocumentTag, DocumentTag.document_id == Document.id).filter(
                DocumentTag.tag_id == tag_id
            )
        elif tag:
            query = (
                query.join(DocumentTag, DocumentTag.document_id == Document.id)
                .join(Tag, Tag.id == DocumentTag.tag_id)
                .filter(func.lower(Tag.name) == tag.strip().lower())
            )
        if collection_id is not None:
            query = query.join(
                DocumentCollection, DocumentCollection.document_id == Document.id
            ).filter(DocumentCollection.collection_id == collection_id)
        if start:
            query = query.filter(Document.created_at >= start)
        if end:
            query = query.filter(Document.created_at < end)
        # 标签 / 合集是 N:N 关联，同时筛选时 join 会放大行数，去重后再分页
        query = query.distinct()

        total = query.count()
        order_column, descending = _resolve_order(order_by)
        rows = (
            query.order_by(order_column.desc() if descending else order_column.asc(), Document.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        relations = _load_relations(db, [r.id for r in rows])
        items = [_doc_to_dict(r, relations, include_content=False) for r in rows]
        pages = (total + page_size - 1) // page_size if page_size else 0
        return {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
        }


def _resolve_order(order_by: str):
    raw = (order_by or "-created_at").strip()
    descending = raw.startswith("-")
    key = raw[1:] if descending else raw
    column = {
        "created_at": Document.created_at,
        "updated_at": Document.updated_at,
        "title": Document.title,
    }.get(key, Document.created_at)
    return column, descending


def get_document(document_id: str) -> Optional[dict]:
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        if not row:
            return None
        relations = _load_relations(db, [row.id])
        data = _doc_to_dict(row, relations, include_content=True)
        task_row = (
            db.query(Task).filter(Task.task_id == row.task_id).first()
            if row.task_id
            else None
        )
        if task_row:
            data["task"] = {
                "task_id": task_row.task_id,
                "status": task_row.status,
                "error_code": task_row.error_code,
                "retry_count": task_row.retry_count or 0,
            }
        return data


def update_document(
    document_id: str,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    favorite: Optional[bool] = None,
    tags: Optional[Iterable[str]] = None,
    collection_ids: Optional[Iterable[int]] = None,
) -> Optional[dict]:
    """更新文档元信息 / 标签 / 合集 / 收藏。标签与合集是整表替换语义。"""
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        if not row:
            return None

        if title is not None:
            row.title = title.strip()
        if summary is not None:
            row.summary = summary.strip()
        if favorite is not None:
            row.favorite = bool(favorite)

        if tags is not None:
            db.query(DocumentTag).filter(DocumentTag.document_id == row.id).delete()
            db.flush()
            for tag_row in _get_or_create_tags(db, tags):
                db.add(DocumentTag(document_id=row.id, tag_id=tag_row.id))
            db.flush()

        if collection_ids is not None:
            ids = []
            for cid in collection_ids:
                try:
                    ids.append(int(cid))
                except (TypeError, ValueError):
                    raise ValueError(f"合集 ID 不合法：{cid}")
            ids = list(dict.fromkeys(ids))
            if ids:
                found = {
                    c.id for c in db.query(Collection).filter(Collection.id.in_(ids)).all()
                }
                missing = [cid for cid in ids if cid not in found]
                if missing:
                    raise ValueError(f"合集不存在：{missing}")
            db.query(DocumentCollection).filter(
                DocumentCollection.document_id == row.id
            ).delete()
            for cid in ids:
                db.add(DocumentCollection(document_id=row.id, collection_id=cid))
            db.flush()

        row.updated_at = _now()
        db.commit()
        db.refresh(row)
        relations = _load_relations(db, [row.id])
        return _doc_to_dict(row, relations, include_content=True)


def delete_document(document_id: str) -> bool:
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        if not row:
            return False
        db.query(DocumentTag).filter(DocumentTag.document_id == row.id).delete()
        db.query(DocumentCollection).filter(DocumentCollection.document_id == row.id).delete()
        db.delete(row)
        db.commit()
        logger.info(f"笔记已从库中删除 (document_id={document_id})")
        return True


def _get_or_create_tags(db, names: Iterable[str]) -> list:
    result = []
    seen = set()
    for raw in names or []:
        name = _normalize_name(raw)
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        row = db.query(Tag).filter(func.lower(Tag.name) == key).first()
        if not row:
            row = Tag(name=name, created_at=_now())
            db.add(row)
            db.flush()
        result.append(row)
    return result


# ---------------- 标签 ----------------

def list_tags(keyword: Optional[str] = None) -> list:
    with _session() as db:
        query = (
            db.query(Tag, func.count(DocumentTag.document_id))
            .outerjoin(DocumentTag, DocumentTag.tag_id == Tag.id)
            .group_by(Tag.id)
        )
        if keyword:
            query = query.filter(Tag.name.like(f"%{keyword.strip()}%"))
        rows = query.order_by(Tag.name.asc()).all()
        return [
            {
                "id": tag.id,
                "name": tag.name,
                "document_count": int(count or 0),
                "created_at": _dt_iso(tag.created_at),
            }
            for tag, count in rows
        ]


def create_tag(name: str) -> dict:
    value = _normalize_name(name)
    with _session() as db:
        existing = db.query(Tag).filter(func.lower(Tag.name) == value.lower()).first()
        if existing:
            raise ValueError(f"标签已存在：{existing.name}")
        row = Tag(name=value, created_at=_now())
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "name": row.name,
            "document_count": 0,
            "created_at": _dt_iso(row.created_at),
        }


def update_tag(tag_id: int, name: Optional[str] = None) -> Optional[dict]:
    with _session() as db:
        row = db.query(Tag).filter(Tag.id == tag_id).first()
        if not row:
            return None
        if name is not None:
            value = _normalize_name(name)
            duplicated = (
                db.query(Tag)
                .filter(func.lower(Tag.name) == value.lower())
                .filter(Tag.id != tag_id)
                .first()
            )
            if duplicated:
                raise ValueError(f"标签已存在：{duplicated.name}")
            row.name = value
        db.commit()
        count = (
            db.query(func.count(DocumentTag.document_id))
            .filter(DocumentTag.tag_id == tag_id)
            .scalar()
            or 0
        )
        return {
            "id": row.id,
            "name": row.name,
            "document_count": int(count),
            "created_at": _dt_iso(row.created_at),
        }


def delete_tag(tag_id: int) -> bool:
    with _session() as db:
        row = db.query(Tag).filter(Tag.id == tag_id).first()
        if not row:
            return False
        db.query(DocumentTag).filter(DocumentTag.tag_id == tag_id).delete()
        db.delete(row)
        db.commit()
        return True


# ---------------- 合集 ----------------

def list_collections(keyword: Optional[str] = None) -> list:
    with _session() as db:
        query = (
            db.query(Collection, func.count(DocumentCollection.document_id))
            .outerjoin(
                DocumentCollection, DocumentCollection.collection_id == Collection.id
            )
            .group_by(Collection.id)
        )
        if keyword:
            query = query.filter(Collection.name.like(f"%{keyword.strip()}%"))
        rows = query.order_by(Collection.name.asc()).all()
        return [
            {
                "id": collection.id,
                "name": collection.name,
                "description": collection.description,
                "document_count": int(count or 0),
                "created_at": _dt_iso(collection.created_at),
                "updated_at": _dt_iso(collection.updated_at),
            }
            for collection, count in rows
        ]


def create_collection(name: str, description: Optional[str] = None) -> dict:
    value = _normalize_name(name)
    now = _now()
    with _session() as db:
        existing = (
            db.query(Collection).filter(func.lower(Collection.name) == value.lower()).first()
        )
        if existing:
            raise ValueError(f"合集已存在：{existing.name}")
        row = Collection(
            name=value,
            description=(description or "").strip() or None,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "document_count": 0,
            "created_at": _dt_iso(row.created_at),
            "updated_at": _dt_iso(row.updated_at),
        }


def update_collection(
    collection_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
) -> Optional[dict]:
    with _session() as db:
        row = db.query(Collection).filter(Collection.id == collection_id).first()
        if not row:
            return None
        if name is not None:
            value = _normalize_name(name)
            duplicated = (
                db.query(Collection)
                .filter(func.lower(Collection.name) == value.lower())
                .filter(Collection.id != collection_id)
                .first()
            )
            if duplicated:
                raise ValueError(f"合集已存在：{duplicated.name}")
            row.name = value
        if description is not None:
            row.description = description.strip() or None
        row.updated_at = _now()
        db.commit()
        count = (
            db.query(func.count(DocumentCollection.document_id))
            .filter(DocumentCollection.collection_id == collection_id)
            .scalar()
            or 0
        )
        return {
            "id": row.id,
            "name": row.name,
            "description": row.description,
            "document_count": int(count),
            "created_at": _dt_iso(row.created_at),
            "updated_at": _dt_iso(row.updated_at),
        }


def delete_collection(collection_id: int) -> bool:
    with _session() as db:
        row = db.query(Collection).filter(Collection.id == collection_id).first()
        if not row:
            return False
        # 只解除关联，笔记本身保留
        db.query(DocumentCollection).filter(
            DocumentCollection.collection_id == collection_id
        ).delete()
        db.delete(row)
        db.commit()
        return True
