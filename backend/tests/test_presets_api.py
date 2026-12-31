"""FR-21 API 层测试：/api/presets CRUD、/api/extras/check、generate_note 422 拦截。"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import presets as presets_router


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(presets_router.router, prefix="/api")
    return TestClient(app)


class TestPresetsApi:
    def test_list_contains_builtin_presets(self, client):
        from app.db import preset_dao

        preset_dao.seed_builtin_presets()
        resp = client.get("/api/presets")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["code"] == 0
        names = [p["name"] for p in payload["data"]["items"]]
        assert "通用笔记" in names
        builtin = next(p for p in payload["data"]["items"] if p["name"] == "通用笔记")
        assert builtin["builtin"] is True
        assert builtin["note_depth"] == "standard"
        assert builtin["format"] == ["toc", "link"]

    def test_create_and_delete(self, client):
        resp = client.post("/api/presets", json={
            "name": "API测试预设", "note_depth": "brief", "format": ["link"], "extras": "多举例子",
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["code"] == 0
        preset_id = data["data"]["id"]
        # 重名拒绝
        resp2 = client.post("/api/presets", json={"name": "api测试预设"})
        assert resp2.json()["code"] != 0
        # 删除
        resp3 = client.delete(f"/api/presets/{preset_id}")
        assert resp3.json()["data"]["deleted"] is True

    def test_update_builtin_rejected(self, client):
        from app.db import preset_dao

        preset_dao.seed_builtin_presets()
        builtin = next(p for p in preset_dao.list_presets() if p["name"] == "通用笔记")
        resp = client.patch(f"/api/presets/{builtin['id']}", json={"extras": "x"})
        assert resp.json()["code"] != 0
        resp2 = client.delete(f"/api/presets/{builtin['id']}")
        assert resp2.json()["code"] != 0

    def test_import_rejects_bad_enum_with_index(self, client):
        resp = client.post("/api/presets/import", json={
            "presets": [
                {"name": "好的导入", "note_depth": "brief"},
                {"name": "坏的导入", "note_depth": "ultra"},
            ]
        })
        data = resp.json()["data"]
        assert data["imported"] == 1
        assert data["rejected"] and data["rejected"][0]["index"] == 1

    def test_export_schema_version(self, client):
        from app.db import preset_dao

        preset_dao.seed_builtin_presets()
        resp = client.get("/api/presets/export")
        data = resp.json()["data"]
        assert data["schema_version"] == 1
        assert len(data["presets"]) >= 4


class TestExtrasCheckApi:
    def test_ok(self, client):
        resp = client.post("/api/extras/check", json={"extras": "多举例子", "format": ["link"]})
        assert resp.json()["data"]["level"] == "ok"

    def test_block(self, client):
        resp = client.post("/api/extras/check", json={"extras": "只输出一句话", "format": ["link"]})
        data = resp.json()["data"]
        assert data["level"] == "block"
        assert data["violations"]

    def test_conflict(self, client):
        resp = client.post("/api/extras/check", json={"extras": "不要时间戳", "format": ["link"]})
        data = resp.json()["data"]
        assert data["level"] == "warn"
        assert data["conflicts"][0]["switch"] == "link"


class TestGenerateNoteExtras422:
    def test_block_level_returns_422(self, monkeypatch):
        """绕过前端直调接口：block 级 extras → 422 EXTRAS_FORBIDDEN。"""
        from fastapi.testclient import TestClient

        from app.routers import note as note_router
        from app.enmus.note_enums import DownloadQuality

        app = FastAPI()
        app.include_router(note_router.router, prefix="/api")
        client = TestClient(app, raise_server_exceptions=False)

        payload = {
            "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "platform": "bilibili",
            "quality": "medium",
            "model_name": "m",
            "provider_id": "p",
            "extras": "只输出一句话",
            "format": ["link"],
        }
        resp = client.post("/api/generate_note", json=payload)
        assert resp.status_code == 422
        detail = resp.json()["detail"]
        assert detail["code"] == "EXTRAS_FORBIDDEN"
        assert detail["violations"]

    def test_warn_level_accepted(self, monkeypatch):
        """冲突级放行并留痕进 params 快照。"""
        from unittest import mock

        from fastapi.testclient import TestClient

        from app.routers import note as note_router
        from app.enmus.note_enums import DownloadQuality

        app = FastAPI()
        app.include_router(note_router.router, prefix="/api")
        client = TestClient(app, raise_server_exceptions=False)

        snapshot = {}
        captured = {}

        def fake_create_task(*args, **kwargs):
            snapshot.update(kwargs.get("params") or {})
            captured["task_id"] = "t_warn"
            return ({"task_id": "t_warn"}, True, False)

        monkeypatch.setattr(note_router.task_dao, "create_task", fake_create_task)
        monkeypatch.setattr(note_router, "run_note_task", lambda *a, **k: None)
        monkeypatch.setattr(note_router, "NoteGenerator", lambda: mock.MagicMock(_update_status=lambda *a, **k: None))

        payload = {
            "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "platform": "bilibili",
            "quality": "medium",
            "model_name": "m",
            "provider_id": "p",
            "extras": "不要时间戳",
            "format": ["link"],
            # 客户端已带字幕 → 跳过本地转写引擎就绪门禁，专心验证 extras 留痕
            "prefetched_transcript": {
                "language": "zh",
                "full_text": "测试",
                "segments": [{"start": 0, "end": 1, "text": "测试"}],
            },
        }
        resp = client.post("/api/generate_note", json=payload)
        assert resp.status_code == 200
        assert resp.json()["code"] == 0
        assert snapshot["extras_check"]["level"] == "warn"
        assert snapshot["extras_check"]["conflicts"][0]["id"] == "no_timestamp"
