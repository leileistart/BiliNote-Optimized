"""documents 表笔记类型 / 深度的迁移、写入与接口测试。"""
from datetime import datetime
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app.db import document_dao, task_dao
from app.db.engine import get_engine
from app.db.init_db import init_db
from app.db.knowledge_migrations import backfill_document_note_style
from app.routers import library


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(library.router, prefix="/api")
    return TestClient(app)


def _note():
    return SimpleNamespace(
        markdown="# 教程标题\n\n这是正文",
        audio_meta=SimpleNamespace(
            title="教程标题",
            duration=60.0,
            cover_url="https://example.com/c.jpg",
            platform="bilibili",
            video_id="bv1",
            raw_info={"webpage_url": "https://www.bilibili.com/video/BV1"},
        ),
        transcript=SimpleNamespace(language="zh"),
    )


def _insert_legacy_document(engine, document_id="old-doc", task_id="old-task"):
    """模拟加列前的 documents 表：先删列，再用裸 SQL 写入老数据。"""
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE documents DROP COLUMN note_style_type"))
        conn.execute(text("ALTER TABLE documents DROP COLUMN note_depth"))
        now = datetime.now()
        conn.execute(
            text(
                "INSERT INTO documents "
                "(document_id, task_id, video_id, platform, title, duration, cover_url, "
                "source_url, language, summary, content, favorite, key_points, quotes, "
                "status, created_at, updated_at) "
                "VALUES (:document_id, :task_id, 'bv1', 'bilibili', '老笔记', 60.0, NULL, "
                "NULL, 'zh', '摘要', '# 老笔记', 0, '[]', '[]', 'processed', :now, :now)"
            ),
            {"document_id": document_id, "task_id": task_id, "now": now},
        )


def test_generation_writes_note_style_and_api_returns_it():
    task_dao.create_task(
        "t1", "bv1", "bilibili",
        params={"note_style_type": "tutorial", "note_depth": "deep"},
    )

    document = document_dao.upsert_document_from_note(
        "t1", _note(), note_style_type="tutorial", note_depth="deep"
    )
    assert document["note_style_type"] == "tutorial"
    assert document["note_depth"] == "deep"

    client = _client()
    listed = client.get("/api/documents").json()["data"]["items"][0]
    assert listed["note_style_type"] == "tutorial"
    assert listed["note_depth"] == "deep"

    detail = client.get("/api/documents/t1").json()["data"]
    assert detail["note_style_type"] == "tutorial"
    assert detail["note_depth"] == "deep"


def test_new_document_defaults_to_general_standard():
    document = document_dao.upsert_document(
        document_id="d-default",
        task_id="d-default",
        title="默认类型",
        content="# 正文",
    )
    assert document["note_style_type"] == "general"
    assert document["note_depth"] == "standard"


def test_legacy_documents_migration_backfills_from_task_params():
    engine = get_engine()
    _insert_legacy_document(engine)
    task_dao.create_task(
        "old-task", "bv1", "bilibili", params={"style": "xiaohongshu"}
    )

    init_db()

    columns = {c["name"] for c in inspect(engine).get_columns("documents")}
    assert {"note_style_type", "note_depth"} <= columns

    document = document_dao.get_document("old-doc")
    assert document["note_style_type"] == "article"
    assert document["note_depth"] == "brief"


def test_legacy_backfill_keeps_null_when_task_params_have_no_style():
    engine = get_engine()
    _insert_legacy_document(engine, document_id="old-empty", task_id="old-empty-task")
    task_dao.create_task(
        "old-empty-task", "bv2", "bilibili", params={"model_name": "m"}
    )

    init_db()

    document = document_dao.get_document("old-empty")
    assert document["note_style_type"] is None
    assert document["note_depth"] is None

    # 再跑一次迁移也不会报错，且不会凭空补值
    assert backfill_document_note_style(engine) == 0


def test_empty_note_style_values_do_not_break_list_or_detail():
    now = datetime.now()
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO documents "
                "(document_id, task_id, title, content, favorite, key_points, quotes, "
                "status, note_style_type, note_depth, created_at, updated_at) "
                "VALUES ('d-null', 'd-null', '空类型', '# 正文', 0, '[]', '[]', "
                "'processed', NULL, NULL, :now, :now)"
            ),
            {"now": now},
        )

    client = _client()
    listed = client.get("/api/documents").json()["data"]["items"][0]
    assert listed["note_style_type"] is None
    assert listed["note_depth"] is None

    detail = client.get("/api/documents/d-null").json()["data"]
    assert detail["note_style_type"] is None
    assert detail["note_depth"] is None
