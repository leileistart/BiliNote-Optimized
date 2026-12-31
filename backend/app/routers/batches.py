"""FR-34：批量队列 API。

- POST /api/batches/preview   多行/整段混排文本解析 → 确认清单（可处理/重复/不支持）
- POST /api/batches           建批次 + N 条任务（pending）
- GET  /api/batches           批次列表（含进度）
- GET  /api/batches/{id}      批次详情（含条目）
- POST /api/batches/{id}/pause|resume|cancel|retry_failed
- DELETE /api/batches/{id}    仅 done/cancelled；条目只清 batch_id
"""
import re
from typing import List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.db import batch_dao, task_dao
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(tags=["batches"])

# 单次入队上限（FR-35 §10.2 同口径）
MAX_BATCH_ITEMS = 500


class PreviewPayload(BaseModel):
    text: str = Field(min_length=1, max_length=100000)


class CreateBatchPayload(BaseModel):
    name: Optional[str] = None
    items: List[dict] = Field(min_length=1)  # [{video_url, platform?, title?}]
    concurrency: int = 1
    interval_min_ms: int = 2000
    interval_max_ms: int = 5000
    collection_id: Optional[int] = None
    skip_existing: bool = False


def _parse_lines(text: str) -> dict:
    """逐行抽链接 → 去重（platform + video_id）→ 标注不支持项。"""
    from app.utils.url_parser import detect_platform, extract_video_id, extract_video_url_from_text
    from app.validators.video_url_validator import is_supported_video_url

    items: List[dict] = []
    unsupported: List[dict] = []
    seen: set = set()
    duplicate_count = 0

    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        url = extract_video_url_from_text(line)
        if not url or not str(url).lower().startswith(("http://", "https://")):
            unsupported.append({"line": line, "reason": "没有找到链接"})
            continue
        platform = detect_platform(url)
        if not platform or not is_supported_video_url(url):
            unsupported.append({"line": line, "reason": "暂不支持的平台或链接"})
            continue
        video_id = extract_video_id(url, platform) or url
        key = f"{platform}:{video_id}"
        if key in seen:
            duplicate_count += 1
            continue
        seen.add(key)
        items.append({"video_url": url, "platform": platform, "video_id": video_id})

    return {
        "items": items,
        "unsupported": unsupported,
        "duplicates": duplicate_count,
        "total_lines": sum(1 for l in str(text or "").splitlines() if l.strip()),
    }


@router.post("/batches/preview")
def preview_batch(payload: PreviewPayload):
    """多行粘贴解析：共 N 条、可处理 M 条、重复 x、不支持 y。"""
    try:
        result = _parse_lines(payload.text)
        result["processable"] = len(result["items"])
        return R.success(result)
    except Exception as e:
        logger.exception("批次预览解析失败")
        return R.error(msg=f"解析失败：{e}", code=500)


@router.post("/batches")
def create_batch(payload: CreateBatchPayload):
    """建批次 + 逐条建任务（PENDING，带 batch_id/batch_seq）。"""
    if len(payload.items) > MAX_BATCH_ITEMS:
        return R.error(msg=f"单次最多 {MAX_BATCH_ITEMS} 条，建议分批", code=400)
    try:
        from app.utils.url_parser import detect_platform, extract_video_id, extract_video_url_from_text

        batch = batch_dao.create_batch(
            payload.name or "粘贴批次",
            source="paste",
            concurrency=payload.concurrency,
            interval_min_ms=payload.interval_min_ms,
            interval_max_ms=payload.interval_max_ms,
            collection_id=payload.collection_id,
            total=len(payload.items),
        )
        created: List[str] = []
        skipped: List[dict] = []
        seq = 0
        for item in payload.items:
            url = extract_video_url_from_text(str(item.get("video_url") or ""))
            platform = item.get("platform") or detect_platform(url)
            if not platform:
                skipped.append({"video_url": url, "reason": "无法识别平台"})
                continue
            video_id = item.get("video_id") or extract_video_id(url, platform) or url
            import uuid

            task_id = str(uuid.uuid4())
            record, is_new, deduped = task_dao.create_task(
                task_id=task_id,
                video_id=video_id,
                platform=platform,
                video_url=url,
                params={
                    "video_url": url,
                    "platform": platform,
                    "title": item.get("title"),
                    "quality": item.get("quality") or "medium",
                    "batch": True,
                    "skip_existing": bool(payload.skip_existing),
                },
                title=item.get("title"),
                dedupe=True,
            )
            if deduped:
                # 已有进行中任务：按「跳过已有」处理，不算失败
                skipped.append({"video_url": url, "reason": "已有进行中的任务", "task_id": record["task_id"]})
                batch_dao.attach_task(batch["id"], record["task_id"], seq + 1)
                batch_dao.mark_task_skipped_existing(record["task_id"])
                seq += 1
                continue
            batch_dao.attach_task(batch["id"], record["task_id"], seq + 1)
            created.append(record["task_id"])
            seq += 1
        detail = batch_dao.get_batch(batch["id"])
        detail["created"] = created
        detail["skipped_items"] = skipped
        return R.success(detail, msg=f"批次已创建：{len(created)} 条任务入队")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("创建批次失败")
        return R.error(msg=f"创建批次失败：{e}", code=500)


@router.get("/batches")
def list_batches():
    try:
        return R.success({"items": batch_dao.list_batches()})
    except Exception as e:
        logger.exception("获取批次列表失败")
        return R.error(msg=f"获取批次列表失败：{e}", code=500)


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int):
    try:
        batch = batch_dao.get_batch(batch_id)
        if not batch:
            return R.error(msg="批次不存在", code=404)
        return R.success(batch)
    except Exception as e:
        logger.exception(f"获取批次详情失败 (batch_id={batch_id})")
        return R.error(msg=f"获取批次详情失败：{e}", code=500)


@router.post("/batches/{batch_id}/pause")
def pause_batch(batch_id: int):
    try:
        batch = batch_dao.pause_batch(batch_id)
        if not batch:
            return R.error(msg="批次不存在", code=404)
        return R.success(batch, msg="批次已暂停：运行中的会跑完，剩余不再启动")
    except Exception as e:
        return R.error(msg=f"暂停失败：{e}", code=500)


@router.post("/batches/{batch_id}/resume")
def resume_batch(batch_id: int):
    try:
        batch = batch_dao.resume_batch(batch_id)
        if not batch:
            return R.error(msg="批次不存在", code=404)
        return R.success(batch, msg="批次已继续")
    except Exception as e:
        return R.error(msg=f"继续失败：{e}", code=500)


@router.post("/batches/{batch_id}/cancel")
def cancel_batch(batch_id: int):
    try:
        batch = batch_dao.cancel_batch(batch_id)
        if not batch:
            return R.error(msg="批次不存在", code=404)
        return R.success(batch, msg="批次已取消：运行中的条目不受影响，可单独取消")
    except Exception as e:
        return R.error(msg=f"取消失败：{e}", code=500)


@router.post("/batches/{batch_id}/retry_failed")
def retry_failed(batch_id: int):
    try:
        batch = batch_dao.retry_failed(batch_id)
        if not batch:
            return R.error(msg="批次不存在", code=404)
        return R.success(batch, msg=f"已重排 {batch.get('retried', 0)} 条失败任务")
    except Exception as e:
        return R.error(msg=f"重试失败：{e}", code=500)


@router.delete("/batches/{batch_id}")
def delete_batch(batch_id: int):
    try:
        if not batch_dao.delete_batch(batch_id):
            return R.error(msg="批次不存在", code=404)
        return R.success({"deleted": True}, msg="批次已删除（笔记不受影响）")
    except ValueError as e:
        return R.error(msg=str(e), code=409)
    except Exception as e:
        logger.exception(f"删除批次失败 (batch_id={batch_id})")
        return R.error(msg=f"删除失败：{e}", code=500)
