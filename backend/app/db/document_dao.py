"""笔记库 DAO：documents / tags / collections。

- document_id 复用 task_id，note_results/*.json 回填与生成流程写入都走 upsert，天然幂等
- 所有对外返回都是 dict，避免 ORM 对象离开 Session 后失效
"""
import re
from contextlib import contextmanager
from datetime import datetime
from typing import Iterable, Optional

from sqlalchemy import case, func, or_, select

from app.db.engine import get_db
from app.db.models.documents import (
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
from app.db.models.tasks import Task
from app.gpt.note_style import LEGACY_STYLE_MAP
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
        "has_verbatim": bool((row.verbatim_content or "").strip())
        or row.verbatim_status in ("ok", "partial"),
        "verbatim_status": row.verbatim_status,
        # 列表页不下发整篇正文，但要给卡片「时长 → 字数」与统计行一个真实字数
        "char_count": len(re.sub(r"\s+", "", row.content or "")),
        "created_at": _dt_iso(row.created_at),
        "updated_at": _dt_iso(row.updated_at),
    }
    if include_content:
        data["content"] = row.content or ""
        data["verbatim_content"] = row.verbatim_content or ""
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
    verbatim_content: Optional[str] = None,
    verbatim_status: Optional[str] = None,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    created_at: Optional[datetime] = None,
    version_meta: Optional[dict] = None,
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
        if verbatim_content is not None:
            row.verbatim_content = verbatim_content
        if verbatim_status is not None:
            row.verbatim_status = verbatim_status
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

        # FR-29：正文变化时记录版本历史（生成 / 重新生成 / 编辑都经由 content 写入）。
        # 失败不影响主流程；与最新版内容相同则不刷版本号。
        if content is not None:
            try:
                from app.db.version_dao import record_version

                record_version(document_id, content, version_meta or {"source": "generate"})
            except Exception as e:
                logger.warning(f"记录版本历史失败（不影响主流程）: {e}")
        return data


def upsert_document_from_note(
    task_id: str,
    note,
    video_url: Optional[str] = None,
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    version_meta: Optional[dict] = None,
) -> Optional[dict]:
    """把 NoteGenerator 产出的 NoteResult 写入笔记库。"""
    meta = getattr(note, "audio_meta", None)
    transcript = getattr(note, "transcript", None)
    raw_info = getattr(meta, "raw_info", None) or {}
    verbatim = getattr(note, "verbatim", None) or {}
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
        verbatim_content=verbatim.get("markdown") if isinstance(verbatim, dict) else None,
        verbatim_status=verbatim.get("status") if isinstance(verbatim, dict) else None,
        note_style_type=note_style_type,
        note_depth=note_depth,
        version_meta=version_meta,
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
    note_style_type: Optional[str] = None,
    note_depth: Optional[str] = None,
    sort: Optional[str] = None,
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
    # sort 是新的显式排序参数；未知值直接报错，避免静默回退到默认排序让调用方以为生效了
    resolved_sort = _resolve_sort(sort)

    with _session() as db:
        query = db.query(Document)
        # 类型 / 深度筛选要联任务表：老数据的两列可能为 NULL，需要用任务参数里的旧 style 兜底
        if note_style_type or note_depth:
            query = query.outerjoin(
                Task, Task.task_id == func.coalesce(Document.task_id, Document.document_id)
            )
            effective_type, effective_depth = _effective_style_expressions()
            if note_style_type:
                query = query.filter(effective_type == note_style_type)
            if note_depth:
                query = query.filter(effective_depth == note_depth)

        if platform:
            query = query.filter(Document.platform == platform)
        if favorite is not None:
            query = query.filter(Document.favorite == bool(favorite))
        if keyword:
            like = f"%{keyword.strip()}%"
            # 关键词覆盖标题 / 来源（平台、原始链接）/ 标签；摘要、视频 ID、文档 ID 保留
            # 是为了兼容历史调用方按 ID 搜索的行为
            tagged_ids = (
                select(DocumentTag.document_id)
                .join(Tag, Tag.id == DocumentTag.tag_id)
                .where(Tag.name.like(like))
            )
            query = query.filter(
                or_(
                    Document.title.like(like),
                    Document.summary.like(like),
                    Document.video_id.like(like),
                    Document.document_id.like(like),
                    Document.platform.like(like),
                    Document.source_url.like(like),
                    Document.id.in_(tagged_ids),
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
        if resolved_sort:
            order_column, descending, nulls_last = resolved_sort
            order_clauses = []
            if nulls_last:
                # 没有时长的笔记在两个方向下都排在最后，和原来的前端排序保持一致
                order_clauses.append(
                    case(
                        (
                            or_(Document.duration.is_(None), Document.duration <= 0),
                            1,
                        ),
                        else_=0,
                    ).asc()
                )
            order_clauses.append(order_column.desc() if descending else order_column.asc())
            order_clauses.append(Document.id.desc() if descending else Document.id.asc())
        else:
            order_column, descending = _resolve_order(order_by)
            order_clauses = [
                order_column.desc() if descending else order_column.asc(),
                Document.id.desc(),
            ]

        rows = (
            query.order_by(*order_clauses)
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


def _legacy_style_expr():
    """任务参数快照里的旧 style；params_json 不是合法 JSON 时按 NULL 处理。"""
    return case(
        (
            func.json_valid(Task.params_json) == 1,
            func.json_extract(Task.params_json, "$.style"),
        ),
        else_=None,
    )


def _effective_style_expressions():
    """类型 / 深度的「有效值」表达式，用于筛选老数据。

    老库升级后 documents.note_style_type / note_depth 可能仍是 NULL（没有关联任务、
    任务参数里没有类型信息或回填失败），这里按任务参数里的旧 style 用
    LEGACY_STYLE_MAP 映射兜底；映射不到的（含未知 style、参数损坏）统一按
    general / standard 处理 —— 否则这些老笔记在「全部类型」里看得见，按类型筛选
    却永远查不到。
    """
    raw_style = _legacy_style_expr()
    legacy_type = case(
        {style: mapped[0] for style, mapped in LEGACY_STYLE_MAP.items()},
        value=raw_style,
        else_="general",
    )
    legacy_depth = case(
        {style: mapped[1] for style, mapped in LEGACY_STYLE_MAP.items()},
        value=raw_style,
        else_="standard",
    )
    # 空字符串同样视为「没有值」，避免脏数据把兜底短路掉
    effective_type = func.coalesce(func.nullif(Document.note_style_type, ""), legacy_type)
    effective_depth = func.coalesce(func.nullif(Document.note_depth, ""), legacy_depth)
    return effective_type, effective_depth


_SORT_OPTIONS = {
    "created_desc": (Document.created_at, True, False),
    "created_asc": (Document.created_at, False, False),
    "duration_desc": (Document.duration, True, True),
    "duration_asc": (Document.duration, False, True),
}


def _resolve_sort(sort: Optional[str]):
    """把 sort 参数解析成 (列, 是否倒序, 是否空时长排最后)；未传返回 None。"""
    raw = (sort or "").strip().lower()
    if not raw:
        return None
    if raw not in _SORT_OPTIONS:
        raise ValueError(
            f"不支持的排序方式：{sort}，可选值：{'、'.join(_SORT_OPTIONS)}"
        )
    return _SORT_OPTIONS[raw]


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


def set_document_content(document_id: str, content: str) -> bool:
    """FR-29 回滚用：只写正文，不触发版本记录（activate_version 自己记）。"""
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        if not row:
            return False
        row.content = content
        row.updated_at = _now()
        db.commit()
        return True


def delete_document(document_id: str) -> bool:
    with _session() as db:
        row = db.query(Document).filter(Document.document_id == document_id).first()
        if not row:
            return False
        db.query(DocumentTag).filter(DocumentTag.document_id == row.id).delete()
        db.query(DocumentCollection).filter(DocumentCollection.document_id == row.id).delete()
        db.delete(row)
        db.commit()
        # FR-29：级联删版本历史（失败不影响删除本身）
        try:
            from app.db.version_dao import delete_versions_of_document

            delete_versions_of_document(document_id)
        except Exception as e:
            logger.warning(f"级联删除版本历史失败 document_id={document_id}: {e}")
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
