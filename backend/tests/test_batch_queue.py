"""FR-34 批量队列测试：preview 解析 / 建批 / 状态机 / 执行器推进 / 重启恢复。"""

import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import batch_dao, task_dao
from app.routers import batches as batches_router

URL1 = "https://www.bilibili.com/video/BV1xx411c7mD"
URL2 = "https://www.bilibili.com/video/BV1xx411c7mE"
URL3 = "https://www.bilibili.com/video/BV1xx411c7mF"
UNSUPPORTED = "随便写的一行没有链接"


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(batches_router.router, prefix="/api")
    return TestClient(app)


def _make_batch_with_tasks(n: int, status: str = "pending"):
    batch = batch_dao.create_batch("测试批次", total=n, interval_min_ms=0, interval_max_ms=0)
    ids = []
    for i in range(n):
        record, _, _ = task_dao.create_task(
            task_id=f"bt_{i}",
            video_id=f"BV{i}",
            platform="bilibili",
            video_url=f"https://www.bilibili.com/video/BV{i}",
            params={"quality": "medium", "platform": "bilibili"},
            dedupe=False,
        )
        batch_dao.attach_task(batch["id"], record["task_id"], i + 1)
        ids.append(record["task_id"])
    if status != "pending":
        batch_dao.mark_running(batch["id"])
        if status != "running":
            batch_dao._set_status(batch["id"], status)
    return batch, ids


class TestPreview:
    def test_mixed_paste(self, client):
        """混排粘贴：可处理 M 条、重复 x、不支持 y。"""
        text = f"第一集 {URL1}\n{URL2}\n{URL1}\n{UNSUPPORTED}\n看看这个 {URL3}"
        resp = client.post("/api/batches/preview", json={"text": text})
        data = resp.json()["data"]
        assert data["processable"] == 3
        assert data["duplicates"] == 1
        assert len(data["unsupported"]) == 1
        assert data["unsupported"][0]["line"] == UNSUPPORTED
        assert len(data["items"]) == 3
        assert all(i["platform"] == "bilibili" for i in data["items"])

    def test_all_unsupported(self, client):
        resp = client.post("/api/batches/preview", json={"text": "纯文本没有任何链接"})
        data = resp.json()["data"]
        assert data["processable"] == 0


class TestCreateBatch:
    def test_create_attaches_tasks(self, client):
        resp = client.post("/api/batches", json={
            "name": "我的批次",
            "items": [{"video_url": URL1, "platform": "bilibili"},
                      {"video_url": URL2, "platform": "bilibili"}],
            "concurrency": 1,
        })
        data = resp.json()["data"]
        assert resp.json()["code"] == 0
        assert data["total"] == 2
        assert len(data["created"]) == 2
        entries = data["entries"]
        assert [e["seq"] for e in entries] == [1, 2]
        assert all(e["status"] == "PENDING" for e in entries)

    def test_duplicate_video_deduped_as_skipped(self, client):
        """同视频已有进行中任务 → 记为跳过，不重复建任务。"""
        task_dao.create_task(
            task_id="existing_1", video_id="BV1xx411c7mD", platform="bilibili",
            video_url=URL1, params={}, dedupe=False,
        )
        resp = client.post("/api/batches", json={
            "items": [{"video_url": URL1, "platform": "bilibili"}],
        })
        data = resp.json()["data"]
        assert len(data["created"]) == 0
        assert data["skipped_items"][0]["task_id"] == "existing_1"

    def test_over_limit_rejected(self, client):
        items = [{"video_url": URL1}] * 501
        resp = client.post("/api/batches", json={"items": items})
        assert resp.json()["code"] != 0


class TestBatchLifecycle:
    def test_pause_resume(self, client):
        batch, _ = _make_batch_with_tasks(2)
        resp = client.post(f"/api/batches/{batch['id']}/pause")
        assert resp.json()["data"]["status"] == "paused"
        resp = client.post(f"/api/batches/{batch['id']}/resume")
        assert resp.json()["data"]["status"] == "running"

    def test_cancel_resets_pending_entries(self, client):
        batch, _ = _make_batch_with_tasks(2)
        client.post(f"/api/batches/{batch['id']}/cancel")
        detail = client.get(f"/api/batches/{batch['id']}").json()["data"]
        assert detail["status"] == "cancelled"
        assert all(e["status"] == "CANCELLED" for e in detail["entries"])

    def test_retry_failed_only_failed(self, client):
        batch, ids = _make_batch_with_tasks(3)
        batch_dao._set_status(batch["id"], "running")
        from app.enmus.task_status_enums import TaskStatus

        task_dao.sync_task_status(ids[0], TaskStatus.FAILED, message="超时")
        task_dao.sync_task_status(ids[1], TaskStatus.FAILED, message="风控")
        # ids[2] 保持 PENDING
        resp = client.post(f"/api/batches/{batch['id']}/retry_failed")
        data = resp.json()["data"]
        assert data["retried"] == 2
        detail = client.get(f"/api/batches/{batch['id']}").json()["data"]
        statuses = {e["task_id"]: e["status"] for e in detail["entries"]}
        assert statuses[ids[0]] == "PENDING"
        assert statuses[ids[1]] == "PENDING"
        assert statuses[ids[2]] == "PENDING"

    def test_delete_rules(self, client):
        batch, _ = _make_batch_with_tasks(1)
        # 未结束不能删
        resp = client.delete(f"/api/batches/{batch['id']}")
        assert resp.status_code == 200 and resp.json()["code"] != 0
        batch_dao.cancel_batch(batch["id"])
        resp = client.delete(f"/api/batches/{batch['id']}")
        assert resp.json()["code"] == 0
        # 条目任务还在（只清 batch_id）
        record = task_dao.get_task("bt_0")
        assert record is not None


class TestRunner:
    def test_advance_submits_in_order(self, monkeypatch):
        """串行推进：concurrency=1 时每次 tick 只提交下一条。"""
        from app.services import batch_runner as runner_mod

        batch, ids = _make_batch_with_tasks(3)
        batch_dao.mark_running(batch["id"])
        runner = runner_mod.BatchRunner()
        submitted = []
        monkeypatch.setattr(runner, "_submit", lambda bid, tid: submitted.append(tid))

        runner._advance(batch_dao.get_batch(batch["id"]))
        assert submitted == [ids[0]]
        # concurrency=1：第一条执行中（PARSING）时第二条不许提交
        from app.enmus.task_status_enums import TaskStatus

        task_dao.sync_task_status(ids[0], TaskStatus.PARSING)
        runner._advance(batch_dao.get_batch(batch["id"]))
        assert submitted == [ids[0]]
        # 第一条跑完（SUCCESS）→ 下一条接上
        task_dao.sync_task_status(ids[0], TaskStatus.SUCCESS)
        runner._advance(batch_dao.get_batch(batch["id"]))
        assert submitted == [ids[0], ids[1]]

    def test_done_when_all_finished(self, monkeypatch):
        from app.services import batch_runner as runner_mod

        batch, ids = _make_batch_with_tasks(2)
        batch_dao.mark_running(batch["id"])
        from app.enmus.task_status_enums import TaskStatus

        task_dao.sync_task_status(ids[0], TaskStatus.SUCCESS)
        task_dao.sync_task_status(ids[1], TaskStatus.SUCCESS)
        runner = runner_mod.BatchRunner()
        runner._advance(batch_dao.get_batch(batch["id"]))
        detail = batch_dao.get_batch(batch["id"])
        assert detail["status"] == "done"
        assert detail["done"] == 2

    def test_pending_batch_auto_starts(self, monkeypatch):
        from app.services import batch_runner as runner_mod

        batch, _ = _make_batch_with_tasks(1)  # pending
        runner = runner_mod.BatchRunner()
        runner._tick()
        assert batch_dao.get_batch(batch["id"])["status"] == "running"

    def test_pause_blocks_submission(self, monkeypatch):
        from app.services import batch_runner as runner_mod

        batch, _ = _make_batch_with_tasks(1)
        batch_dao.pause_batch(batch["id"])
        runner = runner_mod.BatchRunner()
        submitted = []
        monkeypatch.setattr(runner, "_submit", lambda bid, tid: submitted.append(tid))
        runner._advance(batch_dao.get_batch(batch["id"]))
        assert submitted == []


class TestRestartRecovery:
    def test_pause_all_running(self):
        batch, _ = _make_batch_with_tasks(1)
        batch_dao.mark_running(batch["id"])
        assert batch_dao.pause_all_running() >= 1
        assert batch_dao.get_batch(batch["id"])["status"] == "paused"
        # 幂等：再跑一遍不炸
        batch_dao.pause_all_running()
