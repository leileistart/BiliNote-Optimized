"""笔记库 DAO 与历史笔记回填的离线单测。"""
import json
import re
from datetime import datetime

import pytest

from app.db import document_dao
from app.db.migrations import backfill_note_results
from app.db.models.tasks import Task
from app.db.engine import get_db


def _note_payload(title: str, video_id: str, platform: str = "bilibili", markdown: str = ""):
    return {
        "markdown": markdown or f"# {title}\n\n这是 {title} 的正文摘要，包含**重点**内容。",
        "transcript": {"language": "zh", "full_text": "字幕内容", "segments": []},
        "audio_meta": {
            "file_path": "a.m4a",
            "title": title,
            "duration": 123.0,
            "cover_url": "https://example.com/cover.jpg",
            "platform": platform,
            "video_id": video_id,
            "raw_info": {"webpage_url": f"https://example.com/{video_id}"},
            "video_path": None,
        },
    }


def test_derive_summary_strips_markdown():
    markdown = "## 标题\n\n![图](https://x/y.png)\n\n正文**重点**和[链接](https://a)内容。"
    summary = document_dao.derive_summary(markdown, limit=200)
    assert "标题" in summary
    assert "重点" in summary
    assert "![图]" not in summary
    assert "https://" not in summary
    assert len(summary) <= 201


def test_backfill_note_results_is_idempotent(isolated_env):
    note_dir = isolated_env
    (note_dir / "task-a.json").write_text(
        json.dumps(_note_payload("视频 A", "bv1"), ensure_ascii=False), encoding="utf-8"
    )
    (note_dir / "task-b.json").write_text(
        json.dumps(_note_payload("视频 B", "yt1", "youtube"), ensure_ascii=False),
        encoding="utf-8",
    )
    # 这些不是笔记结果，必须跳过
    (note_dir / "task-a.status.json").write_text("{}", encoding="utf-8")
    (note_dir / "task-a_transcript.json").write_text("{}", encoding="utf-8")
    (note_dir / "task-a_audio.json").write_text("{}", encoding="utf-8")
    (note_dir / "broken.json").write_text("{not json", encoding="utf-8")
    (note_dir / "no-markdown.json").write_text('{"foo": 1}', encoding="utf-8")

    first = backfill_note_results(note_dir=str(note_dir), force=True)
    assert first["skipped"] is False
    assert first["imported"] == 2
    assert first["created_documents"] == 2
    assert first["failed"] == 1
    assert first["skipped_files"] == 1

    doc = document_dao.get_document("task-a")
    assert doc["title"] == "视频 A"
    assert doc["platform"] == "bilibili"
    assert doc["duration"] == 123.0
    assert doc["source_url"] == "https://example.com/bv1"
    assert doc["language"] == "zh"
    assert doc["content"].startswith("# 视频 A")
    assert doc["summary"]

    # 回填出的任务记录状态是 SUCCESS
    db = next(get_db())
    try:
        task = db.query(Task).filter(Task.task_id == "task-a").first()
        assert task is not None
        assert task.status == "SUCCESS"
    finally:
        db.close()

    # 有标记位时第二次启动直接跳过
    second = backfill_note_results(note_dir=str(note_dir))
    assert second["skipped"] is True
    assert second["reason"] == "already_done"

    # 强制重跑也不会产生重复文档
    third = backfill_note_results(note_dir=str(note_dir), force=True)
    assert third["imported"] == 2
    assert third["created_documents"] == 0
    assert document_dao.list_documents()["total"] == 2


def test_backfill_skips_when_note_dir_missing(tmp_path):
    result = backfill_note_results(note_dir=str(tmp_path / "not-exist"), force=True)
    assert result["skipped"] is True
    assert result["reason"] == "note_dir_not_found"


def test_init_db_marks_schema_and_backfills_once(isolated_env):
    from app.db.init_db import init_db
    from app.db.migrations import BACKFILL_KEY, SCHEMA_VERSION, SCHEMA_VERSION_KEY, get_meta

    (isolated_env / "legacy.json").write_text(
        json.dumps(_note_payload("历史视频", "bv9"), ensure_ascii=False), encoding="utf-8"
    )

    init_db()
    assert get_meta(SCHEMA_VERSION_KEY) == SCHEMA_VERSION
    assert get_meta(BACKFILL_KEY)
    assert document_dao.get_document("legacy") is not None

    # 再次启动幂等：不重复建文档
    init_db()
    assert document_dao.list_documents()["total"] == 1


def _create_doc(document_id: str, title: str, platform="bilibili", created=None, favorite=False):
    document_dao.upsert_document(
        document_id=document_id,
        task_id=document_id,
        video_id=f"v-{document_id}",
        platform=platform,
        title=title,
        content=f"# {title}\n\n正文内容",
        created_at=created,
    )
    if favorite:
        document_dao.update_document(document_id, favorite=True)
    return document_dao.get_document(document_id)


def test_document_upsert_updates_content_but_keeps_tags_and_favorite():
    doc = _create_doc("d1", "第一篇", favorite=True)
    assert doc["favorite"] is True

    tag = document_dao.create_tag("AI")
    document_dao.update_document("d1", tags=["AI"], collection_ids=[])

    updated = document_dao.upsert_document(
        document_id="d1", title="第一篇（修订）", content="# 新内容\n\n新的摘要"
    )
    assert updated["title"] == "第一篇（修订）"
    assert updated["favorite"] is True
    assert [t["name"] for t in updated["tags"]] == ["AI"]

    detail = document_dao.get_document("d1")
    assert detail["content"].startswith("# 新内容")
    assert detail["tags"] == [{"id": tag["id"], "name": "AI"}]


def test_document_update_tags_and_collections_replace_and_validate():
    _create_doc("d1", "文档一")
    collection = document_dao.create_collection("学习", "技术视频")

    updated = document_dao.update_document(
        "d1", tags=["AI", " 视频 ", "ai"], collection_ids=[collection["id"]]
    )
    # 大小写重复的标签会被合并
    assert [t["name"] for t in updated["tags"]] == ["AI", "视频"]
    assert [c["name"] for c in updated["collections"]] == ["学习"]

    # 整表替换
    updated = document_dao.update_document("d1", tags=["后端"], collection_ids=[])
    assert [t["name"] for t in updated["tags"]] == ["后端"]
    assert updated["collections"] == []

    updated = document_dao.update_document("d1", tags=[])
    assert updated["tags"] == []

    with pytest.raises(ValueError):
        document_dao.update_document("d1", collection_ids=[9999])

    assert document_dao.update_document("missing", favorite=True) is None


def test_list_documents_filters():
    _create_doc("d1", "Python 教程", created=datetime(2026, 1, 1, 10, 0, 0), favorite=True)
    _create_doc("d2", "Rust 实战", platform="youtube", created=datetime(2026, 1, 20, 10, 0, 0))
    _create_doc("d3", "数据库原理", created=datetime(2026, 2, 1, 10, 0, 0))

    collection = document_dao.create_collection("后端")
    document_dao.update_document("d1", tags=["Python"], collection_ids=[collection["id"]])
    document_dao.update_document("d3", tags=["数据库"])

    assert document_dao.list_documents(keyword="Python")["total"] == 1
    assert document_dao.list_documents(platform="youtube")["total"] == 1
    assert document_dao.list_documents(favorite=True)["total"] == 1

    by_tag_name = document_dao.list_documents(tag="python")
    assert [d["document_id"] for d in by_tag_name["items"]] == ["d1"]

    tag_id = by_tag_name["items"][0]["tags"][0]["id"]
    assert document_dao.list_documents(tag_id=tag_id)["total"] == 1
    assert document_dao.list_documents(collection_id=collection["id"])["total"] == 1

    by_time = document_dao.list_documents(start_time="2026-01-01", end_time="2026-01-31")
    assert {d["document_id"] for d in by_time["items"]} == {"d1", "d2"}

    # 同时按标签 + 合集筛选不会因为 join 放大出重复行
    combined = document_dao.list_documents(tag="Python", collection_id=collection["id"])
    assert combined["total"] == 1
    assert len(combined["items"]) == 1

    paged = document_dao.list_documents(page=2, page_size=2)
    assert paged["total"] == 3
    assert paged["pages"] == 2
    assert len(paged["items"]) == 1

    ordered = document_dao.list_documents(order_by="title")
    assert ordered["items"][0]["title"] == "Python 教程"


def test_init_db_upgrades_legacy_schema_without_touching_old_tables(isolated_env):
    """模拟老库升级：只有 models / providers / video_tasks，启动后补建新表并回填。"""
    from sqlalchemy import inspect

    from app.db.engine import Base, get_db, get_engine
    from app.db.init_db import init_db
    from app.db.models.models import Model
    from app.db.models.providers import Provider
    from app.db.models.video_tasks import VideoTask

    engine = get_engine()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(
        bind=engine,
        tables=[Model.__table__, Provider.__table__, VideoTask.__table__],
    )
    assert "tasks" not in inspect(engine).get_table_names()

    session = next(get_db())
    try:
        session.add(VideoTask(video_id="bv9", platform="bilibili", task_id="legacy"))
        session.commit()
    finally:
        session.close()

    (isolated_env / "legacy.json").write_text(
        json.dumps(_note_payload("历史视频", "bv9"), ensure_ascii=False), encoding="utf-8"
    )

    init_db()

    tables = set(inspect(engine).get_table_names())
    assert {
        "tasks",
        "documents",
        "tags",
        "collections",
        "document_tags",
        "document_collections",
        "app_meta",
        # 旧表保持不动
        "models",
        "providers",
        "video_tasks",
    } <= tables
    assert document_dao.get_document("legacy") is not None

    session = next(get_db())
    try:
        assert session.query(VideoTask).filter_by(task_id="legacy").count() == 1
    finally:
        session.close()


def test_upsert_document_from_note_writes_content_and_metadata():
    """生成成功后 run_note_task 走的就是这条路径。"""
    from types import SimpleNamespace

    from app.db import task_dao

    note = SimpleNamespace(
        markdown="# 视频标题\n\n这是正文",
        audio_meta=SimpleNamespace(
            title="视频标题",
            duration=95.5,
            cover_url="https://example.com/c.jpg",
            platform="bilibili",
            video_id="bv1",
            raw_info={"webpage_url": "https://www.bilibili.com/video/BV1"},
        ),
        transcript=SimpleNamespace(language="zh"),
    )
    task_dao.create_task("t1", "bv1", "bilibili", params={"model_name": "m"})

    document = document_dao.upsert_document_from_note("t1", note)
    assert document["document_id"] == "t1"
    assert document["title"] == "视频标题"
    assert document["duration"] == 95.5
    assert document["summary"]
    # 任务列表里的标题也会被补上
    assert task_dao.get_task("t1")["title"] == "视频标题"

    detail = document_dao.get_document("t1")
    assert detail["content"].startswith("# 视频标题")
    assert detail["task"]["status"] == "PENDING"


def test_tag_crud_and_delete_keeps_document():
    doc = _create_doc("d1", "文档一")
    tag = document_dao.create_tag("AI")
    document_dao.update_document("d1", tags=["AI"])

    assert document_dao.list_tags()[0]["document_count"] == 1

    with pytest.raises(ValueError):
        document_dao.create_tag("ai")

    renamed = document_dao.update_tag(tag["id"], "人工智能")
    assert renamed["name"] == "人工智能"
    assert document_dao.update_tag(9999, "x") is None

    assert document_dao.delete_tag(tag["id"]) is True
    assert document_dao.delete_tag(tag["id"]) is False
    # 删标签不影响笔记本身
    detail = document_dao.get_document(doc["document_id"])
    assert detail is not None
    assert detail["tags"] == []

    with pytest.raises(ValueError):
        document_dao.create_tag("   ")


def test_collection_crud_and_delete_keeps_document():
    _create_doc("d1", "文档一")
    collection = document_dao.create_collection("学习", "技术")

    with pytest.raises(ValueError):
        document_dao.create_collection("学习")

    updated = document_dao.update_collection(collection["id"], description="技术视频")
    assert updated["description"] == "技术视频"
    assert document_dao.update_collection(9999) is None

    document_dao.update_document("d1", collection_ids=[collection["id"]])
    listed = document_dao.list_collections()[0]
    assert listed["document_count"] == 1

    assert document_dao.delete_collection(collection["id"]) is True
    assert document_dao.delete_collection(collection["id"]) is False
    assert document_dao.get_document("d1")["collections"] == []


def test_delete_document_removes_relations():
    _create_doc("d1", "文档一")
    document_dao.update_document("d1", tags=["AI"])
    assert document_dao.delete_document("d1") is True
    assert document_dao.get_document("d1") is None
    assert document_dao.delete_document("d1") is False
    assert document_dao.list_tags()[0]["document_count"] == 0


def test_list_documents_returns_char_count_without_full_content(isolated_env):
    note_dir = isolated_env
    payload = _note_payload("字数卡片", "bv-char", markdown="# 标题\n\n一二 三\n四五六七")
    (note_dir / "task-char.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    backfill_note_results(note_dir=str(note_dir), force=True)

    listing = document_dao.list_documents(keyword="字数卡片")
    assert listing["total"] == 1
    item = listing["items"][0]
    # 非空白字符：一二三四五六七（7）+ 标题里的汉字「标题」（2）= 9，markdown 符号 # 计入（与前端口径一致）
    assert item["char_count"] == len(re.sub(r"\s+", "", payload["markdown"]))
    assert "content" not in item
    assert item["cover_url"] == "https://example.com/cover.jpg"

    detail = document_dao.get_document("task-char")
    assert detail["char_count"] == item["char_count"]
