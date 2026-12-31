"""持久化任务队列的 DAO。

职责：
- 任务记录落库（参数快照 / 状态 / 错误码 / 重试次数 / 时间戳 / 队列位置）
- 同一 video_id + platform 的未完成任务去重
- 列表筛选 + 分页、批量查询
- 取消 / 重试 / 删除
- 服务启动时把残留的未完成任务标成可恢复的中断态
- 生成流程中的状态镜像（sync_task_status，只更新不插入，失败不影响主流程）
"""
import json
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Iterable, Optional

from sqlalchemy import func, or_

from app.db.engine import get_db
from app.db.models.documents import Document
from app.db.models.tasks import Task
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import (
    ACTIVE_STATUSES,
    FINISHED_STATUSES,
    TaskStatus,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

PENDING = TaskStatus.PENDING.value
INTERRUPTED = TaskStatus.INTERRUPTED.value
CANCELLED = TaskStatus.CANCELLED.value
FAILED = TaskStatus.FAILED.value
SUCCESS = TaskStatus.SUCCESS.value
# 旧版本没有 RUNNING 状态，这里兼容历史数据 / 外部写入
RUNNING = "RUNNING"

# 未完成（占用队列或正在执行）的状态
UNFINISHED_STATUSES = frozenset({PENDING, RUNNING}) | ACTIVE_STATUSES
# 可重试的终态
RETRYABLE_STATUSES = frozenset({FAILED, INTERRUPTED, CANCELLED})

# 状态镜像节流：同一状态 1 秒内只写一次数据库，避免进度回调把 SQLite 打爆
_SYNC_MIN_INTERVAL = 1.0
_last_sync: dict = {}
_sync_lock = threading.Lock()


def _now() -> datetime:
    """服务端本地时间（与本项目状态文件里的 ISO 时间一致，便于直接比较）。"""
    return datetime.now()


def _dt_iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def parse_time_bound(value: Optional[str], is_end: bool = False) -> Optional[datetime]:
    """解析筛选时间。

    - 支持 `YYYY-MM-DD` 与完整 ISO8601（含 Z）
    - 纯日期作为 end 时自动 +1 天，让「到某天为止」包含当天
    - 带时区的时间统一转成本地 naive 时间，和写入时保持一致
    """
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    date_only = len(raw) == 10
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"时间格式不正确：{value}（应为 YYYY-MM-DD 或 ISO8601）")
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    if date_only and is_end:
        dt = dt + timedelta(days=1)
    return dt


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()


def _status_value(status) -> str:
    return status.value if isinstance(status, TaskStatus) else str(status)


def _load_params(row: Task) -> dict:
    if not row.params_json:
        return {}
    try:
        value = json.loads(row.params_json)
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def merge_task_params(task_id: str, extra: dict) -> bool:
    """把 extra 合并进任务 params_json（浅合并，键覆盖）。

    FR-20/FR-21 用它把字幕元数据、extras 快照等运行期信息补进任务详情。
    任务不存在或已结束仍可写（params 是静态快照，不影响状态机）。
    任何异常由调用方兜底，不抛出。
    """
    if not task_id or not isinstance(extra, dict) or not extra:
        return False
    try:
        with _session() as db:
            row = db.query(Task).filter(Task.task_id == task_id).first()
            if not row:
                return False
            params = _load_params(row)
            params.update(extra)
            row.params_json = json.dumps(params, ensure_ascii=False)
            db.commit()
            return True
    except Exception:
        return False


def _to_dict(row: Task, include_params: bool = False, document_ids: Optional[set] = None) -> dict:
    from app.services.task_failure_copy import describe_task_error, resolve_task_phase

    data = {
        "task_id": row.task_id,
        "video_id": row.video_id,
        "platform": row.platform,
        "video_url": row.video_url,
        "title": row.title,
        "status": row.status,
        "stage": row.stage,
        # 失败卡「卡在哪一步」：把 sub 标记归一成 DOWNLOADING / TRANSCRIBING 等阶段
        "phase": resolve_task_phase(row.stage),
        "progress": row.progress,
        "error_code": row.error_code,
        "error_message": row.error_message,
        "retry_count": row.retry_count or 0,
        "queue_position": row.queue_position or 0,
        "run_id": row.run_id,
        "last_progress_at": _dt_iso(row.last_progress_at),
        "created_at": _dt_iso(row.created_at),
        "updated_at": _dt_iso(row.updated_at),
        "started_at": _dt_iso(row.started_at),
        "finished_at": _dt_iso(row.finished_at),
    }
    # 有错误才写三段文案：没失败过的任务不出现空的 error_title，避免前端展示空白
    if row.error_code or row.error_message:
        data.update(describe_task_error(row.error_code, row.stage, row.error_message))
    if include_params:
        data["params"] = _load_params(row)
    if document_ids is not None:
        has_document = row.task_id in document_ids
        data["has_document"] = has_document
        data["document_id"] = row.task_id if has_document else None
    return data


def _document_task_ids(db, task_ids: Iterable[str]) -> set:
    ids = [t for t in task_ids if t]
    if not ids:
        return set()
    rows = db.query(Document.document_id).filter(Document.document_id.in_(ids)).all()
    return {r[0] for r in rows}


def _resequence_pending(db) -> None:
    """按创建顺序重排队列位置（1 起）。队列通常很短，整表重排代价可忽略。

    注意：session 关闭了 autoflush，必须先 flush，否则刚改的状态查不出来，
    会把已取消 / 已开始的任务也算进队列。
    """
    db.flush()
    rows = (
        db.query(Task)
        .filter(Task.status == PENDING)
        .order_by(Task.created_at.asc(), Task.id.asc())
        .all()
    )
    for idx, row in enumerate(rows, start=1):
        if row.queue_position != idx:
            row.queue_position = idx


def _next_queue_position(db) -> int:
    current = (
        db.query(func.max(Task.queue_position))
        .filter(Task.status == PENDING)
        .scalar()
    )
    if current:
        return int(current) + 1
    pending_count = db.query(func.count(Task.id)).filter(Task.status == PENDING).scalar() or 0
    return int(pending_count) + 1


def _dedupe_query(db, video_id: str, platform: str):
    return (
        db.query(Task)
        .filter(Task.video_id == video_id)
        .filter(Task.platform == platform)
        .filter(Task.status.in_(list(UNFINISHED_STATUSES)))
        .order_by(Task.created_at.desc(), Task.id.desc())
    )


def create_task(
    task_id: str,
    video_id: Optional[str],
    platform: Optional[str],
    video_url: Optional[str] = None,
    params: Optional[dict] = None,
    title: Optional[str] = None,
    dedupe: bool = True,
) -> tuple:
    """创建任务记录，返回 (record, created, deduped)。

    - 指定 task_id 且已存在：未完成 → 直接复用（deduped=True，调用方不要再执行）；
      已结束 → 重置为 PENDING 重跑（deduped=False）
    - 未指定 task_id 且同一 video_id+platform 还有未完成任务：返回已有任务（deduped=True）
    """
    params_json = json.dumps(params or {}, ensure_ascii=False)
    explicit_id = bool(task_id)
    with _session() as db:
        now = _now()
        if explicit_id:
            existing = db.query(Task).filter(Task.task_id == task_id).first()
            if existing:
                if existing.status in UNFINISHED_STATUSES:
                    # 已在排队 / 正在执行：不要重置，也不要重复执行
                    return _to_dict(existing, include_params=True), False, True
                return _reset_for_run(db, existing, video_url, params_json, title, now), False, False

        if dedupe and video_id and platform:
            existing = _dedupe_query(db, video_id, platform).first()
            if existing:
                return _to_dict(existing, include_params=True), False, True

        row = Task(
            task_id=task_id,
            video_id=video_id,
            platform=platform,
            video_url=video_url,
            title=title,
            status=PENDING,
            stage=None,
            progress=0,
            error_code=None,
            error_message=None,
            retry_count=0,
            queue_position=_next_queue_position(db),
            params_json=params_json,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        logger.info(f"任务已入库 (task_id={task_id}, queue_position={row.queue_position})")
        return _to_dict(row, include_params=True), True, False


def _reset_for_run(
    db,
    row: Task,
    video_url: Optional[str],
    params_json: str,
    title: Optional[str],
    now: datetime,
) -> dict:
    """把已有任务重置为排队中（重试 / 前端复用 task_id）。"""
    previous = row.status
    row.status = PENDING
    row.stage = None
    row.progress = 0
    row.error_code = None
    row.error_message = None
    row.finished_at = None
    row.started_at = None
    row.run_id = None
    row.last_progress_at = now
    row.queue_position = _next_queue_position(db)
    row.params_json = params_json
    if video_url:
        row.video_url = video_url
    if title:
        row.title = title
    if previous in RETRYABLE_STATUSES:
        row.retry_count = (row.retry_count or 0) + 1
    row.updated_at = now
    db.commit()
    db.refresh(row)
    return _to_dict(row, include_params=True)


def get_task(task_id: str, include_params: bool = False) -> Optional[dict]:
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return None
        document_ids = _document_task_ids(db, [row.task_id])
        return _to_dict(row, include_params=include_params, document_ids=document_ids)


def list_tasks(
    statuses: Optional[Iterable[str]] = None,
    platform: Optional[str] = None,
    keyword: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    page, page_size = _normalize_page(page, page_size)
    start = parse_time_bound(start_time, is_end=False)
    end = parse_time_bound(end_time, is_end=True)

    with _session() as db:
        query = db.query(Task)
        if statuses:
            status_list = [s for s in (_status_value(x) for x in statuses) if s]
            if status_list:
                query = query.filter(Task.status.in_(status_list))
        if platform:
            query = query.filter(Task.platform == platform)
        if keyword:
            like = f"%{keyword.strip()}%"
            query = query.filter(
                or_(
                    Task.task_id.like(like),
                    Task.video_id.like(like),
                    Task.title.like(like),
                    Task.video_url.like(like),
                )
            )
        if start:
            query = query.filter(Task.created_at >= start)
        if end:
            query = query.filter(Task.created_at < end)

        total = query.count()
        rows = (
            query.order_by(Task.created_at.desc(), Task.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        document_ids = _document_task_ids(db, [r.task_id for r in rows])
        items = [_to_dict(r, document_ids=document_ids) for r in rows]
        return _page_payload(items, total, page, page_size)


def latest_task_by_video(video_id: str, platform: str, exclude_task_id: Optional[str] = None) -> Optional[dict]:
    """同一 video_id + platform 最近的一条任务（用于提示「这个链接投递过」）。"""
    if not video_id or not platform:
        return None
    with _session() as db:
        query = (
            db.query(Task)
            .filter(Task.video_id == video_id)
            .filter(Task.platform == platform)
        )
        if exclude_task_id:
            query = query.filter(Task.task_id != exclude_task_id)
        row = query.order_by(Task.created_at.desc(), Task.id.desc()).first()
        return _to_dict(row) if row else None


def list_tasks_by_source(source: str, limit: int = 10) -> list:
    """按参数快照里的 source 取最近任务（手机投递 recent 列表用）。

    params_json 是 JSON 文本，先用 LIKE 粗筛再在内存里精确比对，
    不依赖 SQLite 的 JSON1 扩展。
    """
    try:
        size = max(1, min(int(limit), 50))
    except (TypeError, ValueError):
        size = 10
    needle = f'"source": "{source}"'
    compact = f'"source":"{source}"'
    with _session() as db:
        rows = (
            db.query(Task)
            .filter(or_(Task.params_json.like(f"%{needle}%"), Task.params_json.like(f"%{compact}%")))
            .order_by(Task.created_at.desc(), Task.id.desc())
            .limit(size * 4)
            .all()
        )
        matched = [row for row in rows if (_load_params(row) or {}).get("source") == source]
        return [_to_dict(row, include_params=True) for row in matched[:size]]


def get_tasks_by_ids(task_ids: Iterable[str]) -> list:
    ids = [t for t in task_ids if t]
    if not ids:
        return []
    with _session() as db:
        rows = db.query(Task).filter(Task.task_id.in_(ids)).all()
        by_id = {r.task_id: r for r in rows}
        document_ids = _document_task_ids(db, ids)
        # 保持请求顺序，方便调用方按序对齐
        return [
            _to_dict(by_id[tid], document_ids=document_ids)
            for tid in ids
            if tid in by_id
        ]


def sync_task_status(
    task_id: str,
    status,
    stage: Optional[str] = None,
    progress: Optional[int] = None,
    error_code: Optional[str] = None,
    message: Optional[str] = None,
    throttle: bool = True,
    run_id: Optional[str] = None,
) -> bool:
    """把生成流程里的状态镜像到数据库（只更新已存在的任务，不新建）。

    run_id 非空时做执行代次校验：数据库里记录的 run_id 与此不一致，
    说明是旧实例在写，直接拒绝，避免旧实例覆盖新实例的状态。

    任何异常都由调用方兜底，不能影响笔记生成主流程。
    """
    if not task_id:
        return False
    status_value = _status_value(status)
    now_mono = time.monotonic()
    if throttle:
        with _sync_lock:
            last = _last_sync.get(task_id)
            if (
                last
                and last[0] == status_value
                and status_value not in FINISHED_STATUSES
                and now_mono - last[1] < _SYNC_MIN_INTERVAL
            ):
                return False
            _last_sync[task_id] = (status_value, now_mono)

    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False
        if run_id and row.run_id and row.run_id != run_id:
            logger.warning(
                f"忽略旧执行实例的状态写入 (task_id={task_id}, "
                f"current_run={row.run_id}, stale_run={run_id})"
            )
            return False
        # 已被取消的任务不允许被后台线程重新拉回执行态
        if row.status == CANCELLED and status_value not in FINISHED_STATUSES:
            return False

        previous = row.status
        now = _now()
        row.status = status_value
        row.last_progress_at = now
        if stage is not None:
            row.stage = stage
        if progress is not None:
            row.progress = max(0, min(100, int(progress)))
        if error_code:
            row.error_code = error_code
        if message:
            row.error_message = message
        if status_value in ACTIVE_STATUSES and not row.started_at:
            row.started_at = now
        if status_value in FINISHED_STATUSES:
            row.finished_at = now
        if status_value != PENDING:
            row.queue_position = 0
        row.updated_at = now
        if previous == PENDING and status_value != PENDING:
            _resequence_pending(db)
        db.commit()
        return True


def clear_sync_cache() -> None:
    """测试用：清空状态镜像节流缓存。"""
    with _sync_lock:
        _last_sync.clear()


def cancel_task(task_id: str) -> tuple:
    """取消排队中的任务。返回 (ok, reason, record)。"""
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False, "not_found", None
        if row.status in ACTIVE_STATUSES:
            return False, "running", _to_dict(row)
        if row.status in RETRYABLE_STATUSES or row.status == SUCCESS:
            return False, "already_finished", _to_dict(row)
        if row.status != PENDING:
            return False, "not_cancellable", _to_dict(row)

        now = _now()
        row.status = CANCELLED
        row.stage = None
        row.queue_position = 0
        row.finished_at = now
        row.updated_at = now
        _resequence_pending(db)
        db.commit()
        db.refresh(row)
        logger.info(f"任务已取消 (task_id={task_id})")
        return True, "ok", _to_dict(row)


def prepare_retry(task_id: str) -> tuple:
    """把失败 / 中断 / 已取消的任务重置为排队中。返回 (ok, reason, record)。"""
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False, "not_found", None
        if row.status == SUCCESS:
            return False, "already_succeeded", _to_dict(row)
        if row.status in ACTIVE_STATUSES:
            return False, "running", _to_dict(row)
        if row.status == PENDING:
            return False, "queued", _to_dict(row)
        if row.status not in RETRYABLE_STATUSES:
            return False, "not_retryable", _to_dict(row)

        now = _now()
        row.status = PENDING
        row.stage = None
        row.progress = 0
        row.error_code = None
        row.error_message = None
        row.started_at = None
        row.finished_at = None
        row.run_id = None
        row.last_progress_at = now
        row.retry_count = (row.retry_count or 0) + 1
        row.queue_position = _next_queue_position(db)
        row.updated_at = now
        db.commit()
        db.refresh(row)
        logger.info(f"任务重新入队 (task_id={task_id}, retry_count={row.retry_count})")
        return True, "ok", _to_dict(row, include_params=True)


def delete_task(task_id: str) -> bool:
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False
        db.delete(row)
        db.commit()
        with _sync_lock:
            _last_sync.pop(task_id, None)
        logger.info(f"任务记录已删除 (task_id={task_id})")
        return True


def claim_run(task_id: str, run_id: str) -> bool:
    """登记当前执行实例 token（开始执行时调用）。"""
    if not task_id or not run_id:
        return False
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False
        now = _now()
        row.run_id = run_id
        row.last_progress_at = now
        if not row.started_at:
            row.started_at = now
        row.updated_at = now
        db.commit()
        return True


def touch_task(task_id: str, run_id: Optional[str] = None) -> bool:
    """只刷新心跳时间（last_progress_at），不改状态。"""
    if not task_id:
        return False
    with _session() as db:
        row = db.query(Task).filter(Task.task_id == task_id).first()
        if not row:
            return False
        if run_id and row.run_id and row.run_id != run_id:
            return False
        now = _now()
        row.last_progress_at = now
        row.updated_at = now
        db.commit()
        return True


def get_task_ids_by_video(video_id: str, platform: str) -> list:
    if not video_id or not platform:
        return []
    with _session() as db:
        rows = (
            db.query(Task.task_id)
            .filter(Task.video_id == video_id, Task.platform == platform)
            .all()
        )
        return [row[0] for row in rows]


def delete_tasks_by_video(video_id: str, platform: str) -> list:
    """按 video_id+platform 删除任务记录（兼容旧 /api/delete_task 的清理语义）。"""
    if not video_id or not platform:
        return []
    with _session() as db:
        rows = (
            db.query(Task)
            .filter(Task.video_id == video_id, Task.platform == platform)
            .all()
        )
        task_ids = [row.task_id for row in rows]
        for row in rows:
            db.delete(row)
        db.commit()
    with _sync_lock:
        for task_id in task_ids:
            _last_sync.pop(task_id, None)
    return task_ids


def is_task_cancelled(task_id: str) -> bool:
    if not task_id:
        return False
    with _session() as db:
        row = db.query(Task.status).filter(Task.task_id == task_id).first()
        return bool(row and row[0] == CANCELLED)


def recover_interrupted_tasks() -> list:
    """启动时把残留的未完成任务标为 INTERRUPTED（可重试），返回被处理的任务。"""
    with _session() as db:
        rows = (
            db.query(Task)
            .filter(Task.status.in_(list(UNFINISHED_STATUSES)))
            .order_by(Task.created_at.asc(), Task.id.asc())
            .all()
        )
        if not rows:
            return []
        now = _now()
        recovered = []
        for row in rows:
            recovered.append({"task_id": row.task_id, "previous_status": row.status})
            row.status = INTERRUPTED
            row.stage = None
            row.error_code = TaskErrorCode.TASK_INTERRUPTED.value
            row.error_message = "服务重启时任务尚未完成，已标记为中断"
            row.queue_position = 0
            row.run_id = None
            row.finished_at = now
            row.updated_at = now
        db.commit()
    with _sync_lock:
        for item in recovered:
            _last_sync.pop(item["task_id"], None)
    logger.warning(f"已将 {len(recovered)} 个残留任务标记为 INTERRUPTED")
    return recovered


def _normalize_page(page: int, page_size: int) -> tuple:
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = int(page_size)
    except (TypeError, ValueError):
        page_size = 20
    page_size = max(1, min(100, page_size))
    return page, page_size


def _page_payload(items: list, total: int, page: int, page_size: int) -> dict:
    pages = (total + page_size - 1) // page_size if page_size else 0
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }
