"""FR-29：笔记版本历史 DAO。

- 触发：生成成功（v1）→ 重新生成（v+1）→ 手动编辑保存（v+1）→ 回滚（v+1）；
- 保留策略：默认每篇最近 10 版（可配 PAGEBOY_VERSION_KEEP），超出按时间清理；
- 回滚 = 把旧版内容写为当前并新增一个版本，可再回滚回去；
- 删除笔记时级联删版本（delete_document 调 delete_versions_of_document）。
"""
import json
import os
from datetime import datetime
from typing import Optional

from sqlalchemy import func

from app.db.engine import get_db
from app.db.models.document_versions import DocumentVersion
from app.utils.logger import get_logger

logger = get_logger(__name__)

KEEP = max(1, int(os.getenv("PAGEBOY_VERSION_KEEP", "10")))


def _now() -> datetime:
    return datetime.now()


def _parse_meta(row: DocumentVersion) -> dict:
    try:
        value = json.loads(row.meta_json or "{}")
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def _trim(db, document_id: str, keep: Optional[int] = None) -> None:
    """只保留最近 keep 个版本，多余的（最旧的）删除。None 时读模块级 KEEP。"""
    keep = max(1, int(keep if keep is not None else KEEP))
    rows = (
        db.query(DocumentVersion)
        .filter(DocumentVersion.document_id == document_id)
        .order_by(DocumentVersion.version_no.desc())
        .all()
    )
    stale = rows[keep:]
    if stale:
        for row in stale:
            db.delete(row)


def record_version(
    document_id: str,
    content_md: str,
    meta: Optional[dict] = None,
    *,
    skip_if_same_as_latest: bool = True,
) -> Optional[int]:
    """记录一个新版本；内容与最新版相同则跳过（幂等重跑不刷版本号）。

    返回新版本号；跳过或失败返回 None（不影响主流程）。
    """
    if not document_id or not (content_md or "").strip():
        return None
    try:
        with _session() as db:
            latest = (
                db.query(DocumentVersion)
                .filter(DocumentVersion.document_id == document_id)
                .order_by(DocumentVersion.version_no.desc())
                .first()
            )
            if skip_if_same_as_latest and latest is not None and (latest.content_md or "") == content_md:
                return latest.version_no
            next_no = (latest.version_no if latest else 0) + 1
            row = DocumentVersion(
                document_id=document_id,
                version_no=next_no,
                content_md=content_md,
                meta_json=json.dumps(meta or {}, ensure_ascii=False),
                created_at=_now(),
            )
            db.add(row)
            db.flush()
            _trim(db, document_id)
            db.commit()
            return next_no
    except Exception as e:
        logger.warning(f"记录版本失败（不影响主流程）document_id={document_id}: {e}")
        return None


def list_versions(document_id: str) -> list:
    """版本列表（不含正文）：version_no + 元信息 + 时间。"""
    with _session() as db:
        rows = (
            db.query(DocumentVersion)
            .filter(DocumentVersion.document_id == document_id)
            .order_by(DocumentVersion.version_no.desc())
            .all()
        )
        return [
            {
                "version_no": r.version_no,
                "meta": _parse_meta(r),
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]


def get_version(document_id: str, version_no: int) -> Optional[dict]:
    """取单个版本全文。"""
    with _session() as db:
        row = (
            db.query(DocumentVersion)
            .filter(
                DocumentVersion.document_id == document_id,
                DocumentVersion.version_no == version_no,
            )
            .first()
        )
        if not row:
            return None
        return {
            "version_no": row.version_no,
            "content_md": row.content_md,
            "meta": _parse_meta(row),
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }


def activate_version(document_id: str, version_no: int) -> Optional[dict]:
    """回滚：把旧版内容写为当前正文，并新增一个版本（source=rollback）。

    返回 {"content_md", "version_no"}；版本不存在返回 None。
    """
    from app.db.document_dao import set_document_content

    target = get_version(document_id, version_no)
    if not target:
        return None
    content = target["content_md"]
    set_document_content(document_id, content)
    new_no = record_version(
        document_id,
        content,
        {
            **(target.get("meta") or {}),
            "source": "rollback",
            "restored_from": version_no,
        },
        skip_if_same_as_latest=False,
    )
    return {"content_md": content, "version_no": new_no, "restored_from": version_no}


def delete_versions_of_document(document_id: str) -> int:
    """删除笔记时级联删版本，返回删除条数。"""
    try:
        with _session() as db:
            count = (
                db.query(DocumentVersion)
                .filter(DocumentVersion.document_id == document_id)
                .delete()
            )
            db.commit()
            return int(count or 0)
    except Exception as e:
        logger.warning(f"级联删版本失败 document_id={document_id}: {e}")
        return 0


def backfill_v1_for_existing_documents() -> int:
    """2.0 升级回填：给 1.x 时代已有正文的文档补记 v1（source=upgrade）。

    只处理「没有任何版本行」的文档，幂等：回填过的文档不会重复记。
    返回本次回填的文档数（失败返回 0，不影响启动）。
    """
    try:
        from app.db.models.documents import Document
        from sqlalchemy.orm import Session as _S

        with _session() as db:
            rows = (
                db.query(Document)
                .outerjoin(DocumentVersion, DocumentVersion.document_id == Document.document_id)
                .filter(
                    Document.content.isnot(None),
                    func.length(Document.content) > 0,
                    DocumentVersion.id.is_(None),
                )
                .all()
            )
            count = 0
            for doc in rows:
                db.add(
                    DocumentVersion(
                        document_id=doc.document_id,
                        version_no=1,
                        content_md=doc.content or "",
                        meta_json=json.dumps({"source": "upgrade"}, ensure_ascii=False),
                        created_at=doc.updated_at or _now(),
                    )
                )
                count += 1
            if count:
                db.commit()
                logger.info(f"升级回填：{count} 篇旧文档已补记 v1")
            return count
    except Exception as e:
        logger.warning(f"旧文档版本回填失败（不影响启动）: {e}")
        return 0


def latest_version_no(document_id: str) -> int:
    with _session() as db:
        value = (
            db.query(func.max(DocumentVersion.version_no))
            .filter(DocumentVersion.document_id == document_id)
            .scalar()
        )
        return int(value or 0)


# session 上下文（与 document_dao 同一引擎）
from contextlib import contextmanager

from app.db.engine import get_db as _get_db


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()
