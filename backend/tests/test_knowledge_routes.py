"""知识库配置与路由契约测试。"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.engine import Base, get_db
from app.db.models import knowledge as knowledge_models  # noqa: F401  确保建表
from app.routers import knowledge as knowledge_router
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_export import ObsidianExporter, slugify

FIXED_MTIME = datetime(2026, 3, 5, 10, 0, 0).timestamp()


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(knowledge_router.router, prefix="/api")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


@pytest.fixture()
def vault(tmp_path):
    path = tmp_path / "vault"
    path.mkdir()
    return path


@pytest.fixture()
def note_dir(tmp_path):
    path = tmp_path / "note_results"
    # 全局 conftest 已为每个用例建好该目录，这里允许复用
    path.mkdir(exist_ok=True)
    return path


@pytest.fixture()
def exporter(note_dir):
    return ObsidianExporter(config_manager=KnowledgeConfigManager(), note_output_dir=note_dir)


def write_note(note_dir, task_id="task-route-001") -> str:
    payload = {
        "markdown": "## 简介\n\n内容。\n\n## AI 总结\n\n一句话总结。\n",
        "transcript": {
            "language": "zh",
            "full_text": "内容",
            "segments": [{"start": 0, "end": 2, "text": "开场"}],
        },
        "audio_meta": {
            "file_path": "",
            "title": "路由导出测试",
            "duration": 60,
            "cover_url": None,
            "platform": "youtube",
            "video_id": "abc123",
            "raw_info": {"webpage_url": "https://www.youtube.com/watch?v=abc123", "tags": ["测试"]},
            "video_path": None,
        },
    }
    path = note_dir / f"{task_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.utime(path, (FIXED_MTIME, FIXED_MTIME))
    return task_id


def test_get_config_defaults(client):
    response = client.get("/api/knowledge/config")
    body = response.json()

    assert body["code"] == 0
    data = body["data"]
    assert data["vault_path"] == ""
    assert data["target_folder"] == "Pageboy/Inbox"
    assert data["auto_export"] is False
    assert data["webhook_enabled"] is False
    assert data["daily_brief_time"] == "21:30"
    assert data["weekly_review_time"] == "20:00"
    assert data["weekly_review_day"] == 6
    assert data["weekly_review_day_label"] == "周日"
    assert data["enabled"] is False
    assert "scheduler" in data


def test_put_config_rejects_missing_vault_path(client):
    response = client.put("/api/knowledge/config", json={"vault_path": "/path/does/not/exist"})
    body = response.json()

    assert body["code"] != 0
    assert "不存在" in body["msg"]


@pytest.fixture()
def deny_write_on(monkeypatch):
    """Windows 管理员下 chmod 0o500 仍可写，用探针模拟只读目录。"""
    import tempfile
    from app.services import knowledge_config_manager

    real_named_temporary_file = tempfile.NamedTemporaryFile

    def _apply(readonly_dir: Path):
        def _fake_named_temporary_file(*args, **kwargs):
            if Path(kwargs.get("dir", "")).resolve() == readonly_dir.resolve():
                raise PermissionError(13, "Permission denied", str(readonly_dir))
            return real_named_temporary_file(*args, **kwargs)

        monkeypatch.setattr(knowledge_config_manager.tempfile, "NamedTemporaryFile", _fake_named_temporary_file)

    return _apply


def test_put_config_rejects_unwritable_vault_path(client, tmp_path, deny_write_on):
    readonly = tmp_path / "readonly"
    readonly.mkdir()
    readonly.chmod(0o500)
    deny_write_on(readonly)
    try:
        response = client.put("/api/knowledge/config", json={"vault_path": str(readonly)})
        body = response.json()
        assert body["code"] != 0
        assert "不可写" in body["msg"]
    finally:
        readonly.chmod(0o700)


def test_put_config_rejects_invalid_time(client, vault):
    response = client.put(
        "/api/knowledge/config",
        json={"vault_path": str(vault), "daily_brief_time": "25:99"},
    )
    body = response.json()

    assert body["code"] != 0
    assert "HH:MM" in body["msg"]


def test_config_test_endpoint_valid_path(client, vault):
    response = client.post(
        "/api/knowledge/config/test",
        json={"vault_path": str(vault), "target_folder": "Pageboy/Inbox"},
    )
    body = response.json()

    assert body["code"] == 0
    assert body["data"]["ok"] is True
    assert "路径可用" in body["data"]["message"]
    assert body["msg"] == body["data"]["message"]
    # 只校验，不保存
    assert client.get("/api/knowledge/config").json()["data"]["vault_path"] == ""


def test_config_test_endpoint_missing_path(client, tmp_path):
    missing = tmp_path / "not-exists"
    body = client.post(
        "/api/knowledge/config/test",
        json={"vault_path": str(missing), "target_folder": "Pageboy/Inbox"},
    ).json()

    assert body["code"] == 0
    assert body["data"]["ok"] is False
    assert "不存在" in body["data"]["message"]


def test_config_test_endpoint_unwritable_path(client, tmp_path, deny_write_on):
    readonly = tmp_path / "readonly-test"
    readonly.mkdir()
    readonly.chmod(0o500)
    deny_write_on(readonly)
    try:
        body = client.post(
            "/api/knowledge/config/test",
            json={"vault_path": str(readonly), "target_folder": "Pageboy/Inbox"},
        ).json()
        assert body["data"]["ok"] is False
        assert "不可写" in body["data"]["message"]
    finally:
        readonly.chmod(0o700)


def test_config_test_endpoint_invalid_folder(client, vault):
    body = client.post(
        "/api/knowledge/config/test",
        json={"vault_path": str(vault), "target_folder": "../outside"},
    ).json()

    assert body["data"]["ok"] is False
    assert ".." in body["data"]["message"]


def test_config_field_names_are_stable(client, vault):
    client.put(
        "/api/knowledge/config",
        json={
            "vault_path": str(vault),
            "daily_brief_time": "21:30",
            "weekly_review_time": "20:00",
            "weekly_review_day": 6,
        },
    )
    data = client.get("/api/knowledge/config").json()["data"]

    assert data["daily_brief_time"] == "21:30"
    assert data["weekly_review_time"] == "20:00"
    assert data["weekly_review_day"] == 6
    assert data["weekly_review_day_label"] == "周日"


def test_put_config_persists_and_get_returns_it(client, vault):
    payload = {
        "vault_path": str(vault),
        "target_folder": "Pageboy/Inbox/Web",
        "auto_export": True,
        "webhook_enabled": True,
        "webhook_url": "https://example.com/hook",
        "daily_brief_time": "9:05",
        "weekly_review_time": "20:30",
        "weekly_review_day": 5,
        "enabled": True,
    }
    saved = client.put("/api/knowledge/config", json=payload).json()
    assert saved["code"] == 0
    assert saved["data"]["daily_brief_time"] == "09:05"

    data = client.get("/api/knowledge/config").json()["data"]
    assert data["vault_path"] == str(vault)
    assert data["target_folder"] == "Pageboy/Inbox/Web"
    assert data["auto_export"] is True
    assert data["webhook_enabled"] is True
    assert data["webhook_url"] == "https://example.com/hook"
    assert data["weekly_review_day"] == 5
    assert data["weekly_review_day_label"] == "周六"
    assert data["enabled"] is True


def test_put_config_requires_webhook_url_when_enabled(client, vault):
    response = client.put(
        "/api/knowledge/config",
        json={"vault_path": str(vault), "webhook_enabled": True},
    )
    body = response.json()

    assert body["code"] != 0
    assert "webhook" in body["msg"]


def test_export_endpoint_and_records_query(client, db, vault, note_dir, exporter, monkeypatch):
    task_id = write_note(note_dir)
    client.put(
        "/api/knowledge/config",
        json={"vault_path": str(vault), "enabled": True, "auto_export": True},
    )
    # 路由内部 new 出来的 exporter 默认从后端起点的 note_results 读文件，
    # 测试里换成指向临时目录的实例。
    monkeypatch.setattr(knowledge_router, "ObsidianExporter", lambda: exporter)

    exported = client.post(f"/api/knowledge/export/{task_id}").json()
    assert exported["code"] == 0
    assert exported["data"]["status"] == "success"
    file_path = Path(exported["data"]["file_path"])
    assert file_path.exists()
    assert file_path.name == f"2026-03-05-{slugify('路由导出测试')}.md"

    document_id = exported["data"]["document_id"]
    records = client.get("/api/knowledge/exports", params={"document_id": document_id}).json()
    assert records["code"] == 0
    assert records["data"]["count"] == 1
    item = records["data"]["items"][0]
    assert item["status"] == "success"
    assert item["file_path"] == str(file_path)
    assert len(item["content_hash"]) == 64

    # 兼容 task_id 查询
    by_task = client.get("/api/knowledge/exports", params={"document_id": task_id}).json()
    assert by_task["data"]["count"] == 1


def test_export_endpoint_without_vault_returns_chinese_error(client, note_dir, monkeypatch):
    task_id = write_note(note_dir)
    monkeypatch.setattr(
        knowledge_router,
        "ObsidianExporter",
        lambda: ObsidianExporter(
            config_manager=KnowledgeConfigManager(), note_output_dir=note_dir
        ),
    )

    body = client.post(f"/api/knowledge/export/{task_id}").json()
    assert body["code"] != 0
    assert "vault" in body["msg"].lower() or "Obsidian" in body["msg"]

    records = client.get("/api/knowledge/exports", params={"document_id": task_id}).json()
    assert records["data"]["count"] == 1
    assert records["data"]["items"][0]["status"] == "failed"
    assert records["data"]["items"][0]["error"]


def test_export_unknown_document_returns_error(client, vault):
    client.put("/api/knowledge/config", json={"vault_path": str(vault), "enabled": True})
    body = client.post("/api/knowledge/export/not-exist-id").json()

    assert body["code"] != 0
    assert "未找到" in body["msg"]
