"""FR-35：收藏夹 / 播放列表整批 API。

- POST /api/playlist/resolve  {url, limit?} → 展开清单（invalid 标注 / 已有笔记标注 / 错误人话）
- POST /api/playlist/submit   {platform, source_url, title, items:[{video_id, title, duration, mode}],
                               collection_name?, collection_id?, skip_existing?, concurrency?}
                               → 建 batch（source="playlist"）+ N 条任务，走 FR-34 执行器
"""
from typing import List, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import batch_dao, document_dao, task_dao
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(tags=["playlist"])


class ResolvePayload(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    platform: Optional[str] = None
    limit: int = 100  # 默认 100，显式最多 500


class PlaylistItem(BaseModel):
    video_id: str
    title: Optional[str] = None
    duration: float = 0
    mode: str = "full"  # full / verbatim_only / skip


class SubmitPayload(BaseModel):
    platform: str
    source_url: str
    title: Optional[str] = None
    items: List[PlaylistItem] = Field(min_length=1)
    collection_id: Optional[int] = None
    collection_name: Optional[str] = None
    skip_existing: bool = False
    concurrency: int = 1
    interval_min_ms: int = 2000
    interval_max_ms: int = 5000


def _existing_document_map(platform: str, video_ids: List[str]) -> dict:
    """video_id -> 已生成文档 id（有正文的才算「已生成」）。"""
    from app.db.models.documents import Document

    result = {}
    if not video_ids:
        return result
    try:
        from contextlib import contextmanager

        from app.db.engine import get_db

        @contextmanager
        def _session():
            db = next(get_db())
            try:
                yield db
            finally:
                db.close()

        with _session() as db:
            rows = (
                db.query(Document)
                .filter(Document.platform == platform, Document.video_id.in_(video_ids))
                .all()
            )
            for r in rows:
                if (r.content or "").strip():
                    result[r.video_id] = r.document_id
    except Exception as e:
        logger.warning(f"查询已有笔记失败（忽略，不影响展开）: {e}")
    return result


@router.post("/playlist/resolve")
def resolve_playlist(payload: ResolvePayload):
    from app.services.playlist_service import PlaylistError, resolve_playlist as _resolve

    limit = max(1, min(payload.limit or 100, 500))
    try:
        # 平台自动识别（不传时按链接特征判断）
        platform = payload.platform
        if not platform:
            lowered = payload.url.lower()
            if "bilibili.com" in lowered or "b23.tv" in lowered:
                platform = "bilibili"
            elif "youtube.com" in lowered or "youtu.be" in lowered:
                platform = "youtube"
            else:
                return R.error(msg="无法识别平台：请确认是 B站收藏夹或 YouTube 播放列表链接", code=400)
        result = _resolve(platform, payload.url, limit=limit)
        existing = _existing_document_map(platform, [i["video_id"] for i in result["items"]])
        for item in result["items"]:
            item["existing_document_id"] = existing.get(item["video_id"])
        return R.success(result)
    except PlaylistError as e:
        return R.error(msg=e.message, code=400, data=e.to_dict())
    except Exception as e:
        logger.exception("收藏夹展开失败")
        return R.error(msg=f"展开失败：{e}", code=500)


def _ensure_collection(name: str) -> int:
    """同名复用，没有则新建（create_collection 同名会抛错，这里先查）。"""
    from app.db.document_dao import _normalize_name
    from sqlalchemy import func

    from app.db.engine import get_db
    from app.db.models.documents import Collection

    value = _normalize_name(name)
    with _collection_session() as db:
        existing = db.query(Collection).filter(func.lower(Collection.name) == value.lower()).first()
        if existing:
            return existing.id
        from app.db.document_dao import create_collection

        return int(create_collection(value)["id"])


from contextlib import contextmanager


@contextmanager
def _collection_session():
    from app.db.engine import get_db

    db = next(get_db())
    try:
        yield db
    finally:
        db.close()


@router.post("/playlist/submit")
def submit_playlist(payload: SubmitPayload):
    """整批提交：建批次 + 逐条任务（verbatim_only 标记进 params）+ 归集。"""
    if len(payload.items) > 500:
        return R.error(msg="单次最多 500 条，建议分批", code=400)
    try:
        from app.utils.url_parser import extract_video_id, extract_video_url_from_text

        existing_map = _existing_document_map(
            payload.platform, [i.video_id for i in payload.items if i.video_id]
        )

        collection_id = payload.collection_id
        if collection_id is None and payload.collection_name:
            collection_id = _ensure_collection(payload.collection_name)

        title = payload.title or "收藏夹批次"
        batch = batch_dao.create_batch(
            title,
            source="playlist",
            source_url=payload.source_url,
            concurrency=payload.concurrency,
            interval_min_ms=payload.interval_min_ms,
            interval_max_ms=payload.interval_max_ms,
            collection_id=collection_id,
            total=len(payload.items),
        )

        created = []
        skipped_existing = []
        seq = 0
        for item in payload.items:
            if item.mode == "skip":
                continue  # 跳过条目不建任务（清单里已明确显示，不算批次失败）
            seq += 1
            url = f"item://{payload.platform}/{item.video_id}"
            # 有 URL 生成规则的平台给真实链接
            if payload.platform == "bilibili":
                url = f"https://www.bilibili.com/video/{item.video_id}"
            elif payload.platform == "youtube":
                url = f"https://www.youtube.com/watch?v={item.video_id}"
            else:
                url = extract_video_url_from_text(item.video_id) or url

            # 已有笔记 + 打开跳过开关 → 记 skipped_existing，不建任务
            existing_doc = existing_map.get(item.video_id)
            if payload.skip_existing and existing_doc:
                skipped_existing.append({"video_id": item.video_id, "document_id": existing_doc})
                continue

            import uuid

            task_id = str(uuid.uuid4())
            params = {
                "video_url": url,
                "platform": payload.platform,
                "title": item.title,
                "quality": "fast",  # 批量转写用快速档，控制耗时
                "batch": True,
                "output_mode": "verbatim_only" if item.mode == "verbatim_only" else None,
            }
            record, is_new, deduped = task_dao.create_task(
                task_id=task_id,
                video_id=item.video_id,
                platform=payload.platform,
                video_url=url,
                params=params,
                title=item.title,
                dedupe=True,
            )
            batch_dao.attach_task(batch["id"], record["task_id"], seq)
            if deduped:
                batch_dao.mark_task_skipped_existing(record["task_id"])
                continue
            created.append(record["task_id"])

        detail = batch_dao.get_batch(batch["id"])
        detail["created"] = created
        detail["skipped_existing"] = skipped_existing
        detail["collection_id"] = collection_id
        return R.success(detail, msg=f"批次已创建：完整笔记 {len(created)} 条")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("收藏夹整批提交失败")
        return R.error(msg=f"提交失败：{e}", code=500)
