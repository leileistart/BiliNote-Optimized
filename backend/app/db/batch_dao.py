"""FR-34：批量队列 DAO。

批次本身只做编排；条目是 tasks 表里带 batch_id 的记录。
进度统计（done/failed/skipped）在轮询时从任务状态实时推导并回写批次行。
"""
import json
from datetime import datetime
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.engine import get_db
from app.db.models.batches import Batch
from app.db.models.tasks import Task
from app.db.task_dao import UNFINISHED_STATUSES
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 批次状态机
BATCH_ACTIVE = {"pending", "running", "paused"}

# 任务终态里算「成功完成」的
_TASK_DONE_STATUS = "SUCCESS"
_TASK_FAILED_STATUSES = {"FAILED"}
_TASK_SKIPPED_STATUS = "SKIPPED_EXISTING"


def _now() -> datetime:
    return datetime.now()


def _to_dict(row: Batch, entries: Optional[list] = None) -> dict:
    data = {
        "id": row.id,
        "name": row.name,
        "source": row.source,
        "source_url": row.source_url,
        "status": row.status,
        "total": row.total,
        "done": row.done,
        "failed": row.failed,
        "skipped": row.skipped,
        "collection_id": row.collection_id,
        "concurrency": row.concurrency,
        "interval_min_ms": row.interval_min_ms,
        "interval_max_ms": row.interval_max_ms,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }
    if entries is not None:
        data["entries"] = entries
    return data


def create_batch(
    name: str,
    *,
    source: str = "paste",
    source_url: Optional[str] = None,
    concurrency: int = 1,
    interval_min_ms: int = 2000,
    interval_max_ms: int = 5000,
    collection_id: Optional[int] = None,
    total: int = 0,
) -> dict:
    with _session() as db:
        now = _now()
        row = Batch(
            name=name,
            source=source,
            source_url=source_url,
            status="pending",
            total=total,
            collection_id=collection_id,
            concurrency=max(1, min(int(concurrency or 1), 2)),
            interval_min_ms=max(0, int(interval_min_ms)),
            interval_max_ms=max(int(interval_min_ms), int(interval_max_ms)),
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def attach_task(batch_id: int, task_id: str, seq: int) -> None:
    """把任务挂到批次（建任务后调用）。"""
    with _session() as db:
        db.execute(
            text("UPDATE tasks SET batch_id = :b, batch_seq = :s, updated_at = :n WHERE task_id = :t"),
            {"b": batch_id, "s": seq, "n": _now(), "t": task_id},
        )
        db.commit()


def list_batches(limit: int = 50) -> list:
    with _session() as db:
        rows = db.query(Batch).order_by(Batch.id.desc()).limit(limit).all()
        result = []
        for row in rows:
            stats = _batch_stats(db, row.id)
            data = _to_dict(row)
            data.update(stats)
            result.append(data)
        return result


def get_batch(batch_id: int, *, with_entries: bool = True) -> Optional[dict]:
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row:
            return None
        data = _to_dict(row)
        data.update(_batch_stats(db, batch_id))
        if with_entries:
            data["entries"] = _batch_entries(db, batch_id)
        return data


def _batch_stats(db: Session, batch_id: int) -> dict:
    rows = (
        db.query(Task.status)
        .filter(Task.batch_id == batch_id)
        .all()
    )
    total = len(rows)
    done = failed = skipped = active = 0
    for (status,) in rows:
        if status == _TASK_DONE_STATUS:
            done += 1
        elif status in _TASK_FAILED_STATUSES:
            failed += 1
        elif status == _TASK_SKIPPED_STATUS:
            skipped += 1
        elif status not in {"CANCELLED"}:
            active += 1
    return {"total": total, "done": done, "failed": failed, "skipped": skipped, "active": active}


def _batch_entries(db: Session, batch_id: int) -> list:
    rows = (
        db.query(Task)
        .filter(Task.batch_id == batch_id)
        .order_by(Task.batch_seq.asc())
        .all()
    )
    entries = []
    for r in rows:
        params = {}
        try:
            params = json.loads(r.params_json or "{}")
        except Exception:
            params = {}
        entries.append(
            {
                "task_id": r.task_id,
                "seq": r.batch_seq,
                "title": r.title or params.get("title") or r.video_url,
                "video_url": r.video_url,
                "platform": r.platform,
                "status": r.status,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
        )
    return entries


def next_pending_task(batch_id: int) -> Optional[dict]:
    """取批内下一条待执行任务（按 batch_seq 升序）。"""
    with _session() as db:
        row = (
            db.query(Task)
            .filter(Task.batch_id == batch_id, Task.status == "PENDING")
            .order_by(Task.batch_seq.asc())
            .first()
        )
        if not row:
            return None
        return {"task_id": row.task_id, "video_url": row.video_url, "seq": row.batch_seq}


def count_running_tasks(batch_id: int) -> int:
    """批内「正在执行」的任务数（PENDING 不算——那是排队还没提交的）。

    PENDING 也算进去会与「提交」产生竞态：runner 标记 RUNNING 前同一秒再轮询
    会重复提交。这里只统计已提交（RUNNING 及更晚的进行中状态）的任务。
    """
    running_statuses = {"RUNNING", "PARSING", "DOWNLOADING", "TRANSCRIBING", "SUMMARIZING", "FORMATTING", "SAVING"}
    with _session() as db:
        return (
            db.query(Task)
            .filter(Task.batch_id == batch_id, Task.status.in_(running_statuses))
            .count()
        )


def pause_batch(batch_id: int) -> Optional[dict]:
    return _set_status(batch_id, "paused")


def resume_batch(batch_id: int) -> Optional[dict]:
    """继续批次：置 running，并把本批次 INTERRUPTED 条目（服务重启残留）重新排队。

    不重不漏：INTERRUPTED 条目在 UNFINISHED_STATUSES 之外，runner 不会提交它们，
    必须在这里重置为 PENDING，「继续」才有意义。
    """
    with _session() as db:
        count = (
            db.query(Task)
            .filter(Task.batch_id == batch_id, Task.status == "INTERRUPTED")
            .update(
                {
                    Task.status: "PENDING",
                    Task.error_code: None,
                    Task.error_message: None,
                    Task.updated_at: _now(),
                },
                synchronize_session=False,
            )
        )
        db.commit()
        if count:
            logger.info(f"批次 {batch_id} 继续：{count} 个中断条目已重新排队")
    return _set_status(batch_id, "running")


def cancel_batch(batch_id: int) -> Optional[dict]:
    """取消批次：不再提交新条目；运行中条目由用户单独取消。"""
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row:
            return None
        row.status = "cancelled"
        row.finished_at = _now()
        row.updated_at = _now()
        # 剩余 PENDING 条目留在批次里但不执行；改标 CANCELLED 让进度一目了然
        db.query(Task).filter(
            Task.batch_id == batch_id, Task.status == "PENDING"
        ).update({Task.status: "CANCELLED", Task.updated_at: _now()}, synchronize_session=False)
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def retry_failed(batch_id: int) -> Optional[dict]:
    """把该批 FAILED / INTERRUPTED 条目重置为 PENDING 并重新排队。"""
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row:
            return None
        count = (
            db.query(Task)
            .filter(
                Task.batch_id == batch_id,
                Task.status.in_(["FAILED", "INTERRUPTED"]),
            )
            .update(
                {
                    Task.status: "PENDING",
                    Task.error_code: None,
                    Task.error_message: None,
                    Task.updated_at: _now(),
                },
                synchronize_session=False,
            )
        )
        if row.status in {"done", "cancelled"}:
            row.status = "running"
            row.finished_at = None
        row.updated_at = _now()
        db.commit()
        db.refresh(row)
        result = _to_dict(row)
        result["retried"] = count
        return result


def mark_running(batch_id: int) -> None:
    _set_status(batch_id, "running")


def mark_done_if_finished(batch_id: int) -> bool:
    """全部条目终态 → done，并把成功条目的笔记归入批次合集（FR-35 归集）。

    返回是否标记完成。
    """
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row or row.status != "running":
            return False
        unfinished = (
            db.query(Task)
            .filter(Task.batch_id == batch_id, Task.status.in_(UNFINISHED_STATUSES))
            .count()
        )
        if unfinished > 0:
            return False
        row.status = "done"
        row.finished_at = _now()
        row.updated_at = _now()
        collection_id = row.collection_id
        db.commit()
    if collection_id:
        try:
            _collect_success_documents(batch_id, collection_id)
        except Exception as e:
            logger.warning(f"批次归集失败（不影响批次完成）batch_id={batch_id}: {e}")
    return True


def _collect_success_documents(batch_id: int, collection_id: int) -> None:
    """把该批 SUCCESS 任务的笔记加入合集（已在该合集的不重复）。"""
    from sqlalchemy import func

    from app.db.document_dao import _now as doc_now
    from app.db.engine import get_db
    from app.db.models.documents import Collection, Document, DocumentCollection

    with _session() as db:
        task_ids = [
            row[0]
            for row in db.query(Task.task_id)
            .filter(Task.batch_id == batch_id, Task.status == _TASK_DONE_STATUS)
            .all()
        ]
    if not task_ids:
        return
    db2 = next(get_db())
    try:
        already = {
            row[0]
            for row in db2.query(DocumentCollection.document_id)
            .filter(DocumentCollection.collection_id == collection_id)
            .all()
        }
        docs = db2.query(Document).filter(Document.task_id.in_(task_ids)).all()
        added = 0
        for doc in docs:
            if doc.id in already:
                continue
            db2.add(DocumentCollection(document_id=doc.id, collection_id=collection_id))
            added += 1
        if added:
            # 刷新合集 updated_at，让列表排序感知变化
            coll = db2.query(Collection).filter(Collection.id == collection_id).first()
            if coll:
                coll.updated_at = doc_now()
        db2.commit()
        if added:
            logger.info(f"批次归集完成：{added} 篇笔记已加入合集 {collection_id}")
    finally:
        db2.close()


def pause_all_running() -> int:
    """进程重启恢复：把 running 批次置为 paused（启动时调用，幂等）。"""
    with _session() as db:
        count = (
            db.query(Batch)
            .filter(Batch.status == "running")
            .update({Batch.status: "paused", Batch.updated_at: _now()}, synchronize_session=False)
        )
        db.commit()
        if count:
            logger.info(f"重启恢复：{count} 个运行中批次已置为 paused")
        return count


def delete_batch(batch_id: int) -> bool:
    """删除批次（仅 done/cancelled）：条目只清 batch_id，不删任务与笔记。"""
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row:
            return False
        if row.status not in {"done", "cancelled"}:
            raise ValueError("只能删除已完成或已取消的批次")
        db.execute(
            text("UPDATE tasks SET batch_id = NULL, batch_seq = NULL WHERE batch_id = :b"),
            {"b": batch_id},
        )
        db.delete(row)
        db.commit()
        return True


def batch_task_params(batch_id: int, task_id: str) -> Optional[dict]:
    """回放任务的生成参数快照（执行器提交时用）。"""
    with _session() as db:
        row = (
            db.query(Task)
            .filter(Task.batch_id == batch_id, Task.task_id == task_id)
            .first()
        )
        if not row:
            return None
        try:
            return json.loads(row.params_json or "{}")
        except Exception:
            return {}


def mark_task_skipped_existing(task_id: str) -> None:
    """「跳过已有笔记」的条目：不算失败，标独立状态。"""
    with _session() as db:
        db.query(Task).filter(Task.task_id == task_id).update(
            {Task.status: _TASK_SKIPPED_STATUS, Task.updated_at: _now()},
            synchronize_session=False,
        )
        db.commit()


from contextlib import contextmanager


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()


def _set_status(batch_id: int, status: str) -> Optional[dict]:
    with _session() as db:
        row = db.query(Batch).filter(Batch.id == batch_id).first()
        if not row:
            return None
        row.status = status
        row.updated_at = _now()
        if status == "done":
            row.finished_at = _now()
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def mark_task_failed_if_unfinished(task_id: str, message: str) -> bool:
    """兜底：把仍处于未终态的任务标为 FAILED（批次执行器同步失败防护）。"""
    from app.db import task_dao as _task_dao

    with _session() as db:
        count = (
            db.query(Task)
            .filter(
                Task.task_id == task_id,
                Task.status.in_(sorted(_task_dao.UNFINISHED_STATUSES)),
            )
            .update(
                {
                    Task.status: "FAILED",
                    Task.error_code: "BATCH_SUBMIT_FAILED",
                    Task.error_message: message,
                    Task.updated_at: _now(),
                },
                synchronize_session=False,
            )
        )
        db.commit()
        return bool(count)
