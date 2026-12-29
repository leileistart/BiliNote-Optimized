"""新增任务 / 笔记库接口的离线接口测试（TestClient，不触网）。"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import document_dao, task_dao
from app.db.engine import get_db
from app.db.models.tasks import Task
from app.enmus.task_status_enums import TaskStatus
from app.routers import library, tasks


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(tasks.router, prefix="/api")
    app.include_router(library.router, prefix="/api")
    return TestClient(app)


def _params(**overrides):
    params = {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
        "format": ["link"],
        "screenshot": False,
        "link": True,
    }
    params.update(overrides)
    return params


def test_task_list_detail_and_filters(client):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params(), title="Python 入门")
    task_dao.create_task("t2", "yt1", "youtube", params=_params(), title="Rust 实战")
    task_dao.sync_task_status("t2", TaskStatus.FAILED, error_code="unknown", throttle=False)

    body = client.get("/api/tasks").json()
    assert body["code"] == 0
    assert body["data"]["total"] == 2
    assert {item["task_id"] for item in body["data"]["items"]} == {"t1", "t2"}

    filtered = client.get("/api/tasks", params={"status": "FAILED"}).json()
    assert filtered["data"]["total"] == 1
    assert filtered["data"]["items"][0]["task_id"] == "t2"

    multi = client.get("/api/tasks", params={"status": "PENDING,FAILED"}).json()
    assert multi["data"]["total"] == 2

    keyword = client.get("/api/tasks", params={"keyword": "Python"}).json()
    assert keyword["data"]["total"] == 1

    platform = client.get("/api/tasks", params={"platform": "youtube"}).json()
    assert platform["data"]["total"] == 1

    bad_status = client.get("/api/tasks", params={"status": "WHATEVER"}).json()
    assert bad_status["code"] == 400

    bad_time = client.get("/api/tasks", params={"start_time": "不是时间"}).json()
    assert bad_time["code"] == 400

    detail = client.get("/api/tasks/t1").json()
    assert detail["code"] == 0
    assert detail["data"]["params"]["model_name"] == "test-model"
    assert detail["data"]["has_result"] is False

    missing = client.get("/api/tasks/not-exist").json()
    assert missing["code"] == 404


def test_task_detail_reports_result_file(client, isolated_env):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    (isolated_env / "t1.json").write_text(json.dumps({"markdown": "# x"}), encoding="utf-8")

    detail = client.get("/api/tasks/t1").json()
    assert detail["data"]["has_result"] is True


def test_batch_status_endpoint(client):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.create_task("t2", "bv2", "bilibili", params=_params())

    body = client.get("/api/tasks/batch_status", params={"task_ids": "t2,missing,t1"}).json()
    assert body["code"] == 0
    assert [item["task_id"] for item in body["data"]["items"]] == ["t2", "t1"]
    assert body["data"]["missing"] == ["missing"]

    empty = client.get("/api/tasks/batch_status").json()
    assert empty["code"] == 400


def test_cancel_endpoint(client):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())

    ok = client.post("/api/tasks/t1/cancel").json()
    assert ok["code"] == 0
    assert ok["data"]["status"] == TaskStatus.CANCELLED.value

    again = client.post("/api/tasks/t1/cancel").json()
    assert again["code"] == 409

    missing = client.post("/api/tasks/nope/cancel").json()
    assert missing["code"] == 404


def test_retry_endpoint_resets_and_schedules(client, monkeypatch):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status(
        "t1", TaskStatus.FAILED, error_code="network_timeout", message="timeout", throttle=False
    )

    scheduled = {}

    def fake_schedule(background_tasks, task_id, params):
        scheduled["task_id"] = task_id
        scheduled["params"] = params

    monkeypatch.setattr(tasks, "_schedule_retry", fake_schedule)

    body = client.post("/api/tasks/t1/retry").json()
    assert body["code"] == 0
    assert body["data"]["status"] == TaskStatus.PENDING.value
    assert body["data"]["retry_count"] == 1
    assert scheduled["task_id"] == "t1"
    assert scheduled["params"]["model_name"] == "test-model"

    missing = client.post("/api/tasks/nope/retry").json()
    assert missing["code"] == 404


def test_retry_rejects_task_without_params(client):
    task_dao.create_task("legacy", "bv1", "bilibili", params={})
    task_dao.sync_task_status("legacy", TaskStatus.FAILED, throttle=False)

    body = client.post("/api/tasks/legacy/retry").json()
    assert body["code"] == 409
    assert "参数快照" in body["msg"]


def test_delete_task_endpoint(client):
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    body = client.delete("/api/tasks/t1").json()
    assert body["code"] == 0
    assert client.get("/api/tasks/t1").json()["code"] == 404


def _seed_document(document_id="d1", title="视频一", platform="bilibili"):
    document_dao.upsert_document(
        document_id=document_id,
        task_id=document_id,
        video_id=f"v-{document_id}",
        platform=platform,
        title=title,
        content=f"# {title}\n\n正文",
    )
    return document_dao.get_document(document_id)


def test_document_endpoints(client):
    _seed_document()
    _seed_document("d2", "Rust 实战", "youtube")

    body = client.get("/api/documents").json()
    assert body["code"] == 0
    assert body["data"]["total"] == 2

    detail = client.get("/api/documents/d1").json()
    assert detail["code"] == 0
    assert detail["data"]["content"].startswith("# 视频一")
    assert detail["data"]["tags"] == []

    assert client.get("/api/documents/nope").json()["code"] == 404

    collection = client.post(
        "/api/collections", json={"name": "学习", "description": "技术"}
    ).json()["data"]

    updated = client.patch(
        "/api/documents/d1",
        json={"favorite": True, "tags": ["AI", "视频"], "collection_ids": [collection["id"]]},
    ).json()
    assert updated["code"] == 0
    assert updated["data"]["favorite"] is True
    assert [t["name"] for t in updated["data"]["tags"]] == ["AI", "视频"]
    assert [c["name"] for c in updated["data"]["collections"]] == ["学习"]

    assert client.patch("/api/documents/nope", json={"favorite": True}).json()["code"] == 404
    bad = client.patch("/api/documents/d1", json={"collection_ids": [999]}).json()
    assert bad["code"] == 400

    by_tag = client.get("/api/documents", params={"tag": "ai"}).json()
    assert by_tag["data"]["total"] == 1

    by_collection = client.get(
        "/api/documents", params={"collection_id": collection["id"]}
    ).json()
    assert by_collection["data"]["total"] == 1

    assert client.delete("/api/documents/d1").json()["code"] == 0
    assert client.delete("/api/documents/d1").json()["code"] == 404


def test_tag_and_collection_endpoints(client):
    tag = client.post("/api/tags", json={"name": "AI"}).json()
    assert tag["code"] == 0
    duplicated = client.post("/api/tags", json={"name": "ai"}).json()
    assert duplicated["code"] == 400
    assert client.post("/api/tags", json={"name": " "}).json()["code"] == 400

    renamed = client.patch(f"/api/tags/{tag['data']['id']}", json={"name": "人工智能"}).json()
    assert renamed["data"]["name"] == "人工智能"
    assert client.patch("/api/tags/9999", json={"name": "x"}).json()["code"] == 404

    listed = client.get("/api/tags").json()
    assert listed["data"]["items"][0]["name"] == "人工智能"
    assert client.delete(f"/api/tags/{tag['data']['id']}").json()["code"] == 0

    collection = client.post("/api/collections", json={"name": "学习"}).json()
    assert collection["code"] == 0
    assert client.post("/api/collections", json={"name": "学习"}).json()["code"] == 400
    patched = client.patch(
        f"/api/collections/{collection['data']['id']}", json={"description": "说明"}
    ).json()
    assert patched["data"]["description"] == "说明"
    assert client.patch("/api/collections/9999", json={"name": "x"}).json()["code"] == 404
    assert client.delete(f"/api/collections/{collection['data']['id']}").json()["code"] == 0


def test_task_deleted_by_video_cleanup_helpers():
    """旧 /api/delete_task 依赖的按视频清理能力。"""
    task_dao.create_task("t1", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status("t1", TaskStatus.SUCCESS, throttle=False)
    task_dao.create_task("t2", "bv1", "bilibili", params=_params())

    assert set(task_dao.get_task_ids_by_video("bv1", "bilibili")) == {"t1", "t2"}
    assert set(task_dao.delete_tasks_by_video("bv1", "bilibili")) == {"t1", "t2"}

    db = next(get_db())
    try:
        assert db.query(Task).filter(Task.video_id == "bv1").count() == 0
    finally:
        db.close()


def test_task_list_overlays_status_file_fields(client, tmp_path, monkeypatch):
    monkeypatch.setenv("NOTE_OUTPUT_DIR", str(tmp_path))
    task_dao.create_task("t-ov", "bv-ov", "bilibili", params=_params(), title="字幕视频")
    (tmp_path / "t-ov.status.json").write_text(
        json.dumps(
            {
                "status": "SUMMARIZING",
                "sub": "VERBATIM_CLEANING",
                "message": "正在按块整理书面原文",
                "progress": 40,
                "events": [
                    {"ts": "2026-12-29T12:00:00", "level": "progress", "sub": "VERBATIM_CLEANING", "message": "正在整理书面原文（2/5 块）"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    resp = client.get("/api/tasks", params={"page": 1, "page_size": 20})
    body = resp.json()
    assert body["code"] == 0
    item = next(x for x in body["data"]["items"] if x["task_id"] == "t-ov")
    assert item["sub"] == "VERBATIM_CLEANING"
    assert item["message"] == "正在按块整理书面原文"
    assert item["progress"] == 40
    assert item["events"][-1]["message"] == "正在整理书面原文（2/5 块）"


def test_task_list_overlays_status_file_fields(client, tmp_path, monkeypatch):
    monkeypatch.setenv("NOTE_OUTPUT_DIR", str(tmp_path))
    task_dao.create_task("t-ov", "bv-ov", "bilibili", params=_params(), title="字幕视频")
    (tmp_path / "t-ov.status.json").write_text(
        json.dumps(
            {
                "status": "SUMMARIZING",
                "sub": "VERBATIM_CLEANING",
                "message": "正在按块整理书面原文",
                "progress": 40,
                "events": [
                    {"ts": "2026-12-29T12:00:00", "level": "progress", "sub": "VERBATIM_CLEANING", "message": "正在整理书面原文（2/5 块）"}
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    resp = client.get("/api/tasks", params={"page": 1, "page_size": 20})
    body = resp.json()
    assert body["code"] == 0
    item = next(x for x in body["data"]["items"] if x["task_id"] == "t-ov")
    assert item["sub"] == "VERBATIM_CLEANING"
    assert item["message"] == "正在按块整理书面原文"
    assert item["progress"] == 40
    assert item["events"][-1]["message"] == "正在整理书面原文（2/5 块）"
