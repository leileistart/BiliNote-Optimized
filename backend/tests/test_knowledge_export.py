"""知识库导出测试：临时目录模拟 Obsidian vault，不依赖真实 LLM / 网络。

覆盖：
  - 文件契约（frontmatter / bili 区块 / agent 区块）
  - 重导出只替换系统区块，保留 Agent 与区块外内容
  - 标记被删时追加区块并记 partial_update
  - 幂等、人工修改、无标记同名文件、旧 documents 表迁移
"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db import knowledge_dao
from app.db.engine import Base
from app.db.knowledge_migrations import ensure_documents_compat_columns
from app.db.models import documents as documents_models  # noqa: F401  确保建表
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_export import (
    AGENT_BEGIN,
    AGENT_END,
    BILI_BEGIN,
    BILI_END,
    BILI_SCHEMA,
    ObsidianExporter,
    handle_note_generated,
    register_document_from_note,
    slugify,
)

FIXED_MTIME = datetime(2026, 3, 5, 10, 0, 0).timestamp()
EXPECTED_FILE_PREFIX = "2026-03-05-"

MARKDOWN = """## 简介

这期视频讲如何把碎片视频加工成可复用的知识。

## 背景

信息过载，收藏夹越堆越多。

## 核心内容

1\\. **固定流水线**：视频 → 笔记 → 知识库
2\\. **每日回顾**：只处理当天的增量和未归档内容

## 案例

用书童生成笔记后自动写入 Obsidian Inbox。

> 做笔记不是为了收藏，而是为了行动。

## 结论

流水线比工具更重要。

## AI 总结

这是一期讲 AI 知识流水线的视频，重点是自动化与每日回顾。

## 行动建议

先跑通一条最小流水线，再逐步加自动化。
"""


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
def config_manager():
    return KnowledgeConfigManager()


@pytest.fixture()
def exporter(config_manager, note_dir):
    return ObsidianExporter(config_manager=config_manager, note_output_dir=note_dir)


def make_note(title="AI 效率工作流：从收藏到行动") -> dict:
    return {
        "markdown": MARKDOWN,
        "transcript": {
            "language": "zh",
            "full_text": "开场 核心观点",
            "segments": [
                {"start": 0, "end": 4.5, "text": "开场介绍这期视频的主题"},
                {"start": 75, "end": 80, "text": "核心观点：先跑通最小流水线"},
            ],
        },
        "audio_meta": {
            "file_path": "",
            "title": title,
            "duration": 372.5,
            "cover_url": "https://example.com/cover.jpg",
            "platform": "bilibili",
            "video_id": "BV1xx411c7mD",
            "raw_info": {
                "tags": ["AI", "效率工具"],
                "webpage_url": "https://www.bilibili.com/video/BV1xx411c7mD",
            },
            "video_path": None,
        },
    }


def write_note(note_dir, task_id="task-001", note=None) -> str:
    payload = note or make_note()
    path = note_dir / f"{task_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.utime(path, (FIXED_MTIME, FIXED_MTIME))
    return task_id


def read_frontmatter(file_path) -> tuple:
    text = file_path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "文件必须以 YAML frontmatter 开头"
    _, frontmatter, body = text.split("---\n", 2)
    return yaml.safe_load(frontmatter), body, text


def configure(config_manager, db, vault, **overrides):
    values = {
        "vault_path": str(vault),
        "target_folder": "Pageboy/Inbox",
        "enabled": True,
        "auto_export": True,
    }
    values.update(overrides)
    return config_manager.update_config(values, db=db)


def md_files(vault):
    return sorted(vault.rglob("*.md"))


def block_content(text: str, begin: str, end: str) -> str:
    start = text.index(begin) + len(begin)
    stop = text.index(end, start)
    return text[start:stop]


def test_export_writes_contract_frontmatter_and_blocks(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    # 标签 / 合集以关系表为准（模拟维护 Agent 的归并结果）
    knowledge_dao.set_document_lists(
        document["document_id"], tags=["知识管理", "AI"], collections=["AI 学习"], db=db
    )

    result = exporter.export_document(document["document_id"], db=db)

    assert result["status"] == "success"
    target = vault / "Pageboy" / "Inbox" / "2026" / "03" / (
        EXPECTED_FILE_PREFIX + slugify(document["title"]) + ".md"
    )
    assert result["file_path"] == str(target)
    assert target.exists()

    frontmatter, body, text = read_frontmatter(target)
    assert frontmatter["title"] == document["title"]
    assert frontmatter["source"] == "B站"
    assert frontmatter["platform"] == "bilibili"
    assert frontmatter["url"] == "https://www.bilibili.com/video/BV1xx411c7mD"
    assert frontmatter["duration"] == 372
    assert frontmatter["processed_at"] == "2026-03-05T10:00:00"
    assert frontmatter["tags"] == ["AI", "知识管理"]
    assert frontmatter["summary"] == "这是一期讲 AI 知识流水线的视频，重点是自动化与每日回顾。"
    assert "简介" in frontmatter["key_points"]
    assert "AI 总结" not in frontmatter["key_points"]
    assert "做笔记不是为了收藏，而是为了行动。" in frontmatter["quotes"]
    assert frontmatter["related"] == ["[[AI 学习]]"]
    assert frontmatter["pageboy_schema"] == BILI_SCHEMA
    assert frontmatter["pageboy_id"] == task_id
    assert frontmatter["pageboy_task_id"] == task_id
    assert frontmatter["status"] == "processed"

    # 系统内容被 bili 区块包住，且保留原笔记正文 + 原片引用
    system = block_content(text, BILI_BEGIN, BILI_END)
    assert "## 简介" in system
    assert "## 行动建议" in system
    assert "## 原片引用" in system
    assert "[00:00]" in system and "[01:15]" in system
    assert "https://www.bilibili.com/video/BV1xx411c7mD?t=75" in system
    # Agent 区块已预留
    assert AGENT_BEGIN in text and AGENT_END in text
    assert body.index(BILI_BEGIN) < body.index(AGENT_BEGIN)


def test_repeat_export_is_idempotent(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["document_id"], db=db)
    second = exporter.export_document(document["document_id"], db=db)

    assert first["status"] == second["status"] == "success"
    assert first["file_path"] == second["file_path"]
    assert "幂等" in second["message"]
    assert len(md_files(vault)) == 1
    records = knowledge_dao.list_export_records(document["document_id"], db=db)
    assert len(records) == 2
    assert all(r["status"] == "success" for r in records)


def test_reexport_updates_system_block_only(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    first = exporter.export_document(document["document_id"], db=db)

    target = Path(first["file_path"])
    original = target.read_text(encoding="utf-8")
    # 维护 Agent 写入 agent 区块，用户在区块外追加内容
    original = original.replace(
        f"{AGENT_BEGIN}\n\n{AGENT_END}",
        f"{AGENT_BEGIN}\n\nAgent 已归并：放入学习主题\n\n{AGENT_END}",
    )
    original += "\n用户手写：这条笔记待实践。\n"
    target.write_text(original, encoding="utf-8")

    # 笔记内容变化（标题、正文都变），模拟重新生成
    updated_note = make_note(title="AI 效率工作流（第二版）")
    updated_note["markdown"] = MARKDOWN + "\n## 新增章节\n\n这是二次生成新增的内容。\n"
    write_note(note_dir, task_id=task_id, note=updated_note)

    second = exporter.export_document(document["document_id"], db=db)

    assert second["status"] == "success"
    assert second["file_path"] == first["file_path"]
    assert len(md_files(vault)) == 1
    text_after = target.read_text(encoding="utf-8")
    assert "Agent 已归并：放入学习主题" in text_after
    assert "用户手写：这条笔记待实践。" in text_after
    assert "## 新增章节" in block_content(text_after, BILI_BEGIN, BILI_END)
    assert "AI 效率工作流（第二版）" in text_after.split("---\n")[1]

    records = knowledge_dao.list_export_records(document["document_id"], db=db)
    assert records[0]["status"] == "success"


def test_deleted_markers_append_block_and_record_partial_update(
    db, vault, note_dir, config_manager, exporter
):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    first = exporter.export_document(document["document_id"], db=db)

    target = Path(first["file_path"])
    text_before = target.read_text(encoding="utf-8")
    # 手工删掉系统标记，保留原内容并追加用户内容
    text_before = text_before.replace(BILI_BEGIN, "").replace(BILI_END, "")
    text_before += "\n用户新增：标记被我删掉了。\n"
    target.write_text(text_before, encoding="utf-8")

    second = exporter.export_document(document["document_id"], db=db)

    assert second["status"] == "partial_update"
    assert "partial_update" in second["message"]
    text_after = target.read_text(encoding="utf-8")
    # 用户内容和旧内容都保留
    assert "用户新增：标记被我删掉了。" in text_after
    assert "## 简介" in text_after
    # 追加了一个新的系统区块，且没有重复追加 Agent 区块
    assert text_after.count(BILI_BEGIN) == 1
    assert text_after.count(AGENT_BEGIN) == 1
    assert "## 原片引用" in block_content(text_after, BILI_BEGIN, BILI_END)
    assert text_after.count("## 原片引用") == 2  # 旧正文里的 + 新系统区块里的

    records = knowledge_dao.list_export_records(document["document_id"], db=db)
    assert records[0]["status"] == "partial_update"
    assert records[0]["error"]

    # 下一次导出标记已存在，恢复为原地更新
    third = exporter.export_document(document["document_id"], db=db)
    assert third["status"] == "success"
    text_third = target.read_text(encoding="utf-8")
    assert text_third.count(BILI_BEGIN) == 1
    assert "用户新增：标记被我删掉了。" in text_third


def test_all_markers_deleted_appends_system_and_agent_blocks(
    db, vault, note_dir, config_manager, exporter
):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    first = exporter.export_document(document["document_id"], db=db)

    target = Path(first["file_path"])
    text_before = target.read_text(encoding="utf-8")
    for marker in (BILI_BEGIN, BILI_END, AGENT_BEGIN, AGENT_END):
        text_before = text_before.replace(marker, "")
    target.write_text(text_before, encoding="utf-8")

    second = exporter.export_document(document["document_id"], db=db)

    assert second["status"] == "partial_update"
    text_after = target.read_text(encoding="utf-8")
    assert text_after.count(BILI_BEGIN) == 1
    assert text_after.count(AGENT_BEGIN) == 1
    assert "## 简介" in text_after


def test_foreign_file_without_markers_is_not_overwritten(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    target = vault / "Pageboy" / "Inbox" / "2026" / "03" / (
        EXPECTED_FILE_PREFIX + slugify(document["title"]) + ".md"
    )
    target.parent.mkdir(parents=True)
    target.write_text("用户自己写的同名笔记\n", encoding="utf-8")

    result = exporter.export_document(document["document_id"], db=db)

    assert result["status"] == "conflict"
    assert result["file_path"].endswith("-v2.md")
    assert "没有系统标记" in result["message"]
    assert target.read_text(encoding="utf-8") == "用户自己写的同名笔记\n"
    assert len(md_files(vault)) == 2


def test_tags_and_collections_come_from_relation_tables(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["document_id"], db=db)
    first_frontmatter, _, _ = read_frontmatter(Path(first["file_path"]))
    # 关系表为空时回退 note JSON 里的平台标签
    assert first_frontmatter["tags"] == ["AI", "效率工具"]
    assert first_frontmatter["related"] == []

    knowledge_dao.set_document_lists(
        document["document_id"],
        tags=["播客", "知识管理"],
        collections=["产品思考"],
        db=db,
    )

    second = exporter.export_document(document["document_id"], db=db)
    assert second["status"] == "success"
    second_frontmatter, _, _ = read_frontmatter(Path(second["file_path"]))
    assert second_frontmatter["tags"] == ["播客", "知识管理"]
    assert second_frontmatter["related"] == ["[[产品思考]]"]


def test_auto_export_switch(db, vault, note_dir, config_manager, exporter):
    task_id = write_note(note_dir)

    configure(config_manager, db, vault, auto_export=False)
    disabled = handle_note_generated(task_id, note=make_note(), db=db, exporter=exporter)
    assert disabled["registered"] is True
    assert disabled["exported"] is False
    assert "自动导出" in disabled["reason"]
    assert md_files(vault) == []

    configure(config_manager, db, vault, auto_export=True)
    enabled = handle_note_generated(task_id, note=make_note(), db=db, exporter=exporter)
    assert enabled["exported"] is True
    assert len(md_files(vault)) == 1
    assert enabled["export"]["status"] == "success"


def test_disabled_knowledge_switch_blocks_auto_export(db, vault, note_dir, config_manager, exporter):
    task_id = write_note(note_dir)
    configure(config_manager, db, vault, enabled=False, auto_export=True)

    result = handle_note_generated(task_id, note=make_note(), db=db, exporter=exporter)

    assert result["registered"] is True
    assert result["exported"] is False
    assert "总开关" in result["reason"]
    assert md_files(vault) == []


def test_export_falls_back_to_documents_content_without_note_file(
    db, vault, note_dir, config_manager, exporter
):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)
    (note_dir / f"{task_id}.json").unlink()

    result = exporter.export_document(document["document_id"], db=db)

    assert result["status"] == "success"
    _, _, text = read_frontmatter(Path(result["file_path"]))
    assert "## 简介" in text


def test_export_fails_when_vault_directory_disappears(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    removed = vault.parent / "vault-moved"
    vault.rename(removed)

    result = exporter.export_document(document["document_id"], db=db)

    assert result["status"] == "failed"
    assert "不存在" in result["message"]
    records = knowledge_dao.list_export_records(document["document_id"], db=db)
    assert records[0]["status"] == "failed"
    assert "不存在" in records[0]["error"]


def test_legacy_documents_table_is_migrated(tmp_path, config_manager):
    """旧 documents 表缺少 key_points/quotes/status/updated_at 时，迁移补列后仍可导出。"""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'legacy.db'}",
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as conn:
        conn.execute(text(
            """
            CREATE TABLE documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id VARCHAR NOT NULL UNIQUE,
                task_id VARCHAR UNIQUE,
                video_id VARCHAR,
                platform VARCHAR,
                title VARCHAR,
                duration FLOAT,
                cover_url VARCHAR,
                source_url VARCHAR,
                language VARCHAR,
                summary TEXT,
                content TEXT,
                favorite BOOLEAN NOT NULL DEFAULT 0,
                tags TEXT,
                collections TEXT,
                created_at DATETIME NOT NULL
            )
            """
        ))
        conn.execute(text(
            """
            INSERT INTO documents
                (document_id, task_id, platform, title, content, summary, favorite,
                 tags, collections, created_at)
            VALUES
                ('legacy-task', 'legacy-task', 'youtube', '旧版笔记',
                 '## 旧正文\n\n来自旧 documents 表的内容。',
                 '旧摘要', 0, '["旧标签"]', '["旧合集"]', '2026-03-05 10:00:00')
            """
        ))

    # create_all 只补缺表（tags/collections/knowledge_*），不会改 documents
    Base.metadata.create_all(engine)
    added = ensure_documents_compat_columns(engine)
    assert set(added) == {
        "key_points",
        "quotes",
        "status",
        "updated_at",
        "note_style_type",
        "note_depth",
        "verbatim_content",
        "verbatim_status",
    }

    vault = tmp_path / "vault"
    vault.mkdir()
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    try:
        configure(config_manager, session, vault)
        exporter = ObsidianExporter(
            config_manager=config_manager, note_output_dir=tmp_path / "no_notes"
        )
        result = exporter.export_document("legacy-task", db=session)

        assert result["status"] == "success"
        frontmatter, _, body_text = read_frontmatter(Path(result["file_path"]))
        assert frontmatter["pageboy_id"] == "legacy-task"
        assert frontmatter["title"] == "旧版笔记"
        # 关系表为空时回退老库的 JSON 列
        assert frontmatter["tags"] == ["旧标签"]
        assert frontmatter["related"] == ["[[旧合集]]"]
        assert "旧正文" in body_text
        # 旧行没有笔记结果文件，原片引用回退为正文章节里的时间标记
        assert "## 原片引用" in body_text
    finally:
        session.close()
        engine.dispose()


def test_slugify_sanitizes_title():
    assert slugify("【AI 学习】第 1 期：大模型入门！") == "AI-学习-第-1-期-大模型入门"
    assert slugify("a/b\\c:d*e?f\"g<h>i|j") == "a-b-c-d-e-f-g-h-i-j"
    assert slugify("   ") == "untitled"
    assert len(slugify("长" * 200)) <= 60
