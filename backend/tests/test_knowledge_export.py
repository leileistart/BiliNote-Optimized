"""知识库导出测试：临时目录模拟 Obsidian vault，不依赖真实 LLM / 网络。"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import knowledge_dao
from app.db.engine import Base
from app.db.models import knowledge as knowledge_models  # noqa: F401  确保建表
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_export import (
    ObsidianExporter,
    handle_note_generated,
    register_document_from_note,
    slugify,
)

FIXED_MTIME = datetime(2026, 3, 5, 10, 0, 0).timestamp()
EXPECTED_DATE_DIR = ("2026", "03")
EXPECTED_FILE_PREFIX = "2026-03-05-"

MARKDOWN = """## 简介

这期视频讲如何把碎片视频加工成可复用的知识。

## 背景

信息过载，收藏夹越堆越多。

## 核心内容

1\\. **固定流水线**：视频 → 笔记 → 知识库
2\\. **每日回顾**：只处理当天的增量和未归档内容

## 案例

用 BiliNote 生成笔记后自动写入 Obsidian Inbox。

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
    path.mkdir()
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
            "cover_url": None,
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


def read_frontmatter(file_path):
    text = file_path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "文件必须以 YAML frontmatter 开头"
    _, frontmatter, body = text.split("---\n", 2)
    return yaml.safe_load(frontmatter), body, text


def configure(config_manager, db, vault, **overrides):
    values = {
        "vault_path": str(vault),
        "target_folder": "BiliNote/Inbox",
        "enabled": True,
        "auto_export": True,
    }
    values.update(overrides)
    return config_manager.update_config(values, db=db)


def md_files(vault):
    return sorted(vault.rglob("*.md"))


def test_export_writes_frontmatter_and_original_quotes(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    # 标签 / 合集以 documents 表为准（模拟后续维护 Agent 的归并结果）
    row = knowledge_dao.get_document(document["id"], db=db)
    knowledge_dao.set_document_lists(row, tags=["知识管理", "AI"], collections=["AI 学习"])
    knowledge_dao.save_document(row, db=db)

    result = exporter.export_document(document["id"], db=db)

    assert result["status"] == "success"
    target = vault / "BiliNote" / "Inbox" / EXPECTED_DATE_DIR[0] / EXPECTED_DATE_DIR[1] / (
        EXPECTED_FILE_PREFIX + slugify(document["title"]) + ".md"
    )
    assert result["file_path"] == str(target)
    assert target.exists()

    frontmatter, body, _ = read_frontmatter(target)
    assert frontmatter["title"] == document["title"]
    assert frontmatter["source"] == "B站"
    assert frontmatter["platform"] == "bilibili"
    assert frontmatter["url"] == "https://www.bilibili.com/video/BV1xx411c7mD"
    assert frontmatter["duration"] == 372
    assert frontmatter["processed_at"] == "2026-03-05T10:00:00"
    assert frontmatter["tags"] == ["知识管理", "AI"]
    assert frontmatter["summary"] == "这是一期讲 AI 知识流水线的视频，重点是自动化与每日回顾。"
    assert "简介" in frontmatter["key_points"]
    assert "AI 总结" not in frontmatter["key_points"]
    assert "做笔记不是为了收藏，而是为了行动。" in frontmatter["quotes"]
    assert frontmatter["related"] == ["[[AI 学习]]"]
    assert frontmatter["bili_task_id"] == task_id
    assert frontmatter["status"] == "processed"
    # 必需字段一个都不能少
    for key in (
        "title", "source", "platform", "url", "duration", "processed_at", "tags",
        "summary", "key_points", "quotes", "related", "bili_task_id", "status",
    ):
        assert key in frontmatter

    # 正文保留原始笔记，并在末尾追加原片引用
    assert "## 简介" in body
    assert "## 行动建议" in body
    assert "## 原片引用" in body
    assert "[00:00]" in body
    assert "[01:15]" in body
    assert "https://www.bilibili.com/video/BV1xx411c7mD?t=75" in body


def test_repeat_export_is_idempotent(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["id"], db=db)
    second = exporter.export_document(document["id"], db=db)

    assert first["status"] == second["status"] == "success"
    assert first["file_path"] == second["file_path"]
    assert "幂等" in second["message"]
    assert len(md_files(vault)) == 1
    records = knowledge_dao.list_export_records(document["id"], db=db)
    assert len(records) == 2
    assert all(r["status"] == "success" for r in records)


def test_manual_modification_is_not_overwritten(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["id"], db=db)
    original = vault.joinpath(first["file_path"]).resolve()
    original.write_text(original.read_text(encoding="utf-8") + "\n\n用户补充的内容\n", encoding="utf-8")

    second = exporter.export_document(document["id"], db=db)

    assert second["status"] == "conflict"
    assert second["file_path"].endswith("-v2.md")
    assert "未覆盖" in second["message"]
    # 原文件保留用户修改
    assert "用户补充的内容" in original.read_text(encoding="utf-8")
    v2 = vault.joinpath(second["file_path"]).resolve()
    assert v2.exists()
    assert "用户补充的内容" not in v2.read_text(encoding="utf-8")
    assert len(md_files(vault)) == 2

    # 再导出：v2 未被修改，继续以 v2 幂等覆盖，不再无限产生 v3
    third = exporter.export_document(document["id"], db=db)
    assert third["status"] == "success"
    assert third["file_path"] == second["file_path"]
    assert len(md_files(vault)) == 2

    statuses = [r["status"] for r in knowledge_dao.list_export_records(document["id"], db=db)]
    assert statuses == ["success", "conflict", "success"]


def test_existing_file_without_record_is_not_overwritten(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    target = vault / "BiliNote" / "Inbox" / "2026" / "03" / (
        EXPECTED_FILE_PREFIX + slugify(document["title"]) + ".md"
    )
    target.parent.mkdir(parents=True)
    target.write_text("用户自己写的同名笔记\n", encoding="utf-8")

    result = exporter.export_document(document["id"], db=db)

    assert result["status"] == "conflict"
    assert result["file_path"].endswith("-v2.md")
    assert target.read_text(encoding="utf-8") == "用户自己写的同名笔记\n"


def test_tags_and_collections_come_from_documents_table(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["id"], db=db)
    first_frontmatter, _, _ = read_frontmatter(vault.joinpath(first["file_path"]).resolve())
    assert first_frontmatter["tags"] == ["AI", "效率工具"]
    assert first_frontmatter["related"] == []

    row = knowledge_dao.get_document(document["id"], db=db)
    knowledge_dao.set_document_lists(row, tags=["播客", "知识管理"], collections=["产品思考"])
    knowledge_dao.save_document(row, db=db)

    second = exporter.export_document(document["id"], db=db)
    assert second["status"] == "success"
    assert second["file_path"] == first["file_path"]
    second_frontmatter, _, _ = read_frontmatter(vault.joinpath(second["file_path"]).resolve())
    assert second_frontmatter["tags"] == ["播客", "知识管理"]
    assert second_frontmatter["related"] == ["[[产品思考]]"]


def test_auto_export_switch(db, vault, note_dir, config_manager, exporter):
    task_id = write_note(note_dir)

    configure(config_manager, db, vault, auto_export=False)
    disabled = handle_note_generated(
        task_id, note=make_note(), db=db, exporter=exporter
    )
    assert disabled["registered"] is True
    assert disabled["exported"] is False
    assert "自动导出" in disabled["reason"]
    assert md_files(vault) == []

    configure(config_manager, db, vault, auto_export=True)
    enabled = handle_note_generated(
        task_id, note=make_note(), db=db, exporter=exporter
    )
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


def test_export_fails_when_vault_directory_disappears(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    # 模拟配置保存后 vault 被移动 / 删除
    removed = vault.parent / "vault-moved"
    vault.rename(removed)

    result = exporter.export_document(document["id"], db=db)

    assert result["status"] == "failed"
    assert "不存在" in result["message"]
    records = knowledge_dao.list_export_records(document["id"], db=db)
    assert records[0]["status"] == "failed"
    assert "不存在" in records[0]["error"]


def test_changing_target_folder_writes_to_new_location(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["id"], db=db)
    configure(config_manager, db, vault, target_folder="BiliNote/Archive")
    second = exporter.export_document(document["id"], db=db)

    assert second["status"] == "success"
    assert "/BiliNote/Archive/" in second["file_path"]
    assert second["file_path"] != first["file_path"]
    assert Path(first["file_path"]).exists()
    assert Path(second["file_path"]).exists()


def test_deleted_export_is_rewritten(db, vault, note_dir, config_manager, exporter):
    configure(config_manager, db, vault)
    task_id = write_note(note_dir)
    document = register_document_from_note(task_id, db=db, note_output_dir=note_dir)

    first = exporter.export_document(document["id"], db=db)
    Path(first["file_path"]).unlink()
    second = exporter.export_document(document["id"], db=db)

    assert second["status"] == "success"
    assert Path(second["file_path"]).exists()
    assert Path(second["file_path"]).read_text(encoding="utf-8").startswith("---\n")


def test_slugify_sanitizes_title():
    assert slugify("【AI 学习】第 1 期：大模型入门！") == "AI-学习-第-1-期-大模型入门"
    assert slugify("a/b\\c:d*e?f\"g<h>i|j") == "a-b-c-d-e-f-g-h-i-j"
    assert slugify("   ") == "untitled"
    assert len(slugify("长" * 200)) <= 60
