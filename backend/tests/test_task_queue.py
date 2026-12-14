"""任务队列 DAO / 启动恢复的离线单测（不依赖网络、LLM、转写）。"""
import json
from datetime import datetime

import pytest

from app.db import task_dao
from app.db.engine import get_db
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import TaskStatus
from app.services.task_recovery import mark_interrupted_tasks


def _params(**overrides):
    params = {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
        "format": ["link"],
    }
    params.update(overrides)
    return params


def _set_created(task_id: str, value: datetime) -> None:
    db = next(get_db())
    try:
        from app.db.models.tasks import Task

        row = db.query(Task).filter(Task.task_id == task_id).first()
        row.created_at = value
        db.commit()
    finally:
        db.close()


def test_create_task_persists_snapshot_and_queue_position():
    record, created, deduped = task_dao.create_task(
        "t1", "bv1", "bilibili", _params()["video_url"], _params(), title="视频一"
    )
    assert created is True and deduped is False
    assert record["status"] == TaskStatus.PENDING.value
    assert record["queue_position"] == 1

    second, created, _ = task_dao.create_task(
        "t2", "bv2", "bilibili", _params()["video_url"], _params()
    )
    assert created is True
    assert second["queue_position"] == 2

    detail = task_dao.get_task("t1", include_params=True)
    # 参数快照完整落库，但绝不能包含密钥
    assert detail["params"]["model_name"] == "test-model"
    assert "api_key" not in json.dumps(detail["params"])
    assert detail["title"] == "视频一"
    assert detail["created_at"]


def test_dedupe_same_video_and_platform():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())

    # 同一视频 + 平台，还有未完成任务 → 复用已有任务，不新建
    record, created, deduped = task_dao.create_task("t3", "bv1", "bilibili", params=_params())
    assert created is False and deduped is True
    assert record["task_id"] == "t1"

    # 平台不同不参与去重
    other, created, deduped = task_dao.create_task("t4", "bv1", "youtube", params=_params())
    assert created is True and deduped is False
    assert other["task_id"] == "t4"

    # 前一个任务已结束 → 允许重新生成
    task_dao.sync_task_status("t1", TaskStatus.SUCCESS, throttle=False)
    again, created, deduped = task_dao.create_task("t5", "bv1", "bilibili", params=_params())
    assert created is True and deduped is False


def test_explicit_task_id_reuse_resets_only_finished_task():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status(
        "t1", TaskStatus.FAILED, error_code=TaskErrorCode.UNKNOWN.value, message="boom",
        throttle=False,
    )

    record, created, deduped = task_dao.create_task(
        "t1", "bv1", "bilibili", params=_params(style="简洁")
    )
    assert created is False and deduped is False
    assert record["status"] == TaskStatus.PENDING.value
    assert record["retry_count"] == 1
    assert record["error_code"] is None
    assert record["params"]["style"] == "简洁"

    # 正在执行的任务被重复提交 → 不复位、不重复执行
    task_dao.sync_task_status("t1", TaskStatus.PARSING, throttle=False)
    running, created, deduped = task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    assert deduped is True and created is False
    assert running["status"] == TaskStatus.PARSING.value


def test_sync_status_only_updates_existing_task_and_throttles():
    assert task_dao.sync_task_status("missing", TaskStatus.PARSING) is False

    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    assert task_dao.sync_task_status("t1", TaskStatus.PARSING, stage="URL_VALIDATING") is True
    # 同一状态 1 秒内重复写入被节流
    assert task_dao.sync_task_status("t1", TaskStatus.PARSING, stage="PLATFORM_PARSED") is False
    assert task_dao.sync_task_status(
        "t1", TaskStatus.PARSING, stage="PLATFORM_PARSED", throttle=False
    ) is True

    detail = task_dao.get_task("t1")
    assert detail["stage"] == "PLATFORM_PARSED"
    assert detail["started_at"] is not None
    assert detail["queue_position"] == 0


def test_cancelled_task_is_not_resurrected_by_pipeline():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    ok, reason, _ = task_dao.cancel_task("t1")
    assert ok is True and reason == "ok"

    assert task_dao.sync_task_status("t1", TaskStatus.PARSING, throttle=False) is False
    assert task_dao.get_task("t1")["status"] == TaskStatus.CANCELLED.value
    assert task_dao.is_task_cancelled("t1") is True


def test_cancel_resequences_queue_and_rejects_running():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.create_task("t2", "bv2", "bilibili", params=_params())
    task_dao.create_task("t3", "bv3", "bilibili", params=_params())

    ok, reason, _ = task_dao.cancel_task("t2")
    assert ok and reason == "ok"
    assert task_dao.get_task("t3")["queue_position"] == 2

    # 重复取消
    ok, reason, _ = task_dao.cancel_task("t2")
    assert ok is False and reason == "already_finished"

    # 执行中的任务不可取消
    task_dao.sync_task_status("t3", TaskStatus.TRANSCRIBING, throttle=False)
    ok, reason, _ = task_dao.cancel_task("t3")
    assert ok is False and reason == "running"

    ok, reason, _ = task_dao.cancel_task("not-exist")
    assert ok is False and reason == "not_found"


def test_retry_resets_failed_task():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status(
        "t1", TaskStatus.FAILED, error_code=TaskErrorCode.NETWORK_TIMEOUT.value,
        message="timeout", throttle=False,
    )

    ok, reason, record = task_dao.prepare_retry("t1")
    assert ok is True and reason == "ok"
    assert record["status"] == TaskStatus.PENDING.value
    assert record["retry_count"] == 1
    assert record["error_code"] is None
    assert record["queue_position"] >= 1

    # 已在队列中 / 已成功 / 执行中 都拒绝重试
    ok, reason, _ = task_dao.prepare_retry("t1")
    assert ok is False and reason == "queued"

    task_dao.sync_task_status("t1", TaskStatus.SUCCESS, throttle=False)
    ok, reason, _ = task_dao.prepare_retry("t1")
    assert ok is False and reason == "already_succeeded"

    ok, reason, _ = task_dao.prepare_retry("not-exist")
    assert ok is False and reason == "not_found"


def test_list_tasks_filters_and_pagination():
    task_dao.create_task("a1", "bv1", "bilibili", params=_params(), title="Python 入门")
    task_dao.create_task("a2", "yt1", "youtube", params=_params(), title="Rust 实战")
    task_dao.create_task("a3", "bv3", "bilibili", params=_params(), title="数据库原理")
    _set_created("a1", datetime(2026, 1, 1, 10, 0, 0))
    _set_created("a2", datetime(2026, 1, 15, 10, 0, 0))
    _set_created("a3", datetime(2026, 2, 10, 10, 0, 0))

    by_keyword = task_dao.list_tasks(keyword="Python")
    assert by_keyword["total"] == 1
    assert by_keyword["items"][0]["task_id"] == "a1"

    by_platform = task_dao.list_tasks(platform="bilibili")
    assert by_platform["total"] == 2

    by_status = task_dao.list_tasks(statuses=[TaskStatus.PENDING.value])
    assert by_status["total"] == 3

    by_time = task_dao.list_tasks(start_time="2026-01-01", end_time="2026-01-31")
    assert {item["task_id"] for item in by_time["items"]} == {"a1", "a2"}

    page_two = task_dao.list_tasks(page=2, page_size=2)
    assert page_two["total"] == 3
    assert page_two["pages"] == 2
    assert len(page_two["items"]) == 1
    # 默认按创建时间倒序
    assert page_two["items"][0]["task_id"] == "a1"

    with pytest.raises(ValueError):
        task_dao.list_tasks(start_time="不是时间")


def test_batch_lookup_keeps_request_order():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.create_task("t2", "bv2", "bilibili", params=_params())

    items = task_dao.get_tasks_by_ids(["t2", "missing", "t1"])
    assert [item["task_id"] for item in items] == ["t2", "t1"]


def test_delete_task():
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    assert task_dao.delete_task("t1") is True
    assert task_dao.get_task("t1") is None
    assert task_dao.delete_task("t1") is False

    task_dao.create_task("t2", "bv2", "bilibili", params=_params())
    task_dao.sync_task_status("t2", TaskStatus.SUCCESS, throttle=False)
    task_dao.create_task("t3", "bv2", "bilibili", params=_params())
    assert set(task_dao.get_task_ids_by_video("bv2", "bilibili")) == {"t2", "t3"}
    assert set(task_dao.delete_tasks_by_video("bv2", "bilibili")) == {"t2", "t3"}
    assert task_dao.get_task_ids_by_video("bv2", "bilibili") == []


def test_startup_recovery_marks_unfinished_and_rewrites_status_file(isolated_env):
    task_dao.create_task("queued", "bv1", "bilibili", params=_params())
    task_dao.create_task("running", "bv2", "bilibili", params=_params())
    task_dao.create_task("done", "bv3", "bilibili", params=_params())
    task_dao.sync_task_status("running", TaskStatus.TRANSCRIBING, throttle=False)
    task_dao.sync_task_status("done", TaskStatus.SUCCESS, throttle=False)

    status_file = isolated_env / "running.status.json"
    status_file.write_text(
        json.dumps({"status": "TRANSCRIBING", "events": [], "updated_at": "x"}),
        encoding="utf-8",
    )

    result = mark_interrupted_tasks()
    assert result["recovered"] == 2
    assert set(result["task_ids"]) == {"queued", "running"}
    assert result["status_files_updated"] == 1

    for task_id in ("queued", "running"):
        record = task_dao.get_task(task_id)
        assert record["status"] == TaskStatus.INTERRUPTED.value
        assert record["error_code"] == TaskErrorCode.TASK_INTERRUPTED.value
        assert record["queue_position"] == 0

    assert task_dao.get_task("done")["status"] == TaskStatus.SUCCESS.value

    recovered_file = json.loads(status_file.read_text(encoding="utf-8"))
    assert recovered_file["status"] == TaskStatus.FAILED.value
    assert recovered_file["code"] == TaskErrorCode.TASK_INTERRUPTED.value
    assert recovered_file["events"][-1]["code"] == TaskErrorCode.TASK_INTERRUPTED.value
    # 中断态可以被重试
    ok, _, record = task_dao.prepare_retry("running")
    assert ok is True
    assert record["status"] == TaskStatus.PENDING.value
