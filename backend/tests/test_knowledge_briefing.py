"""每日简报 / 每周回顾测试：mock LLM，不依赖真实模型与外网。"""

import re
from datetime import date, datetime, time
from urllib.parse import quote

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import knowledge_dao
from app.db.engine import Base, get_db
from app.db.models import documents as documents_models  # noqa: F401
from app.db.models.documents import Document
from app.routers import knowledge as knowledge_router
from app.services.knowledge_briefing import (
    BRIEFING_SCHEMA,
    BriefingService,
    briefing_path,
    daily_key,
    parse_briefing_date,
    weekly_key,
)
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_export import AGENT_BEGIN, AGENT_END, BILI_BEGIN, BILI_END


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'briefing.db'}",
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
def config_manager():
    return KnowledgeConfigManager()


@pytest.fixture()
def client(db):
    app = FastAPI()
    app.include_router(knowledge_router.router, prefix="/api")

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    return TestClient(app)


class FakeLLM:
    def __init__(self, response=None, error=None):
        self.response = response or {}
        self.error = error
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.response


def configure(config_manager, db, vault, **overrides):
    values = {"vault_path": str(vault), "enabled": True, "auto_export": True}
    values.update(overrides)
    return config_manager.update_config(values, db=db)


def add_document(
    db,
    document_id,
    title,
    created_at,
    tags=(),
    favorite=False,
    summary="一句话摘要",
    url=None,
):
    knowledge_dao.upsert_document(
        document_id=document_id,
        task_id=document_id,
        title=title,
        platform="bilibili",
        source_url=url or f"https://example.com/{document_id}",
        summary=summary,
        content=f"## {title}\n\n正文。",
        created_at=created_at,
        db=db,
    )
    if tags:
        knowledge_dao.set_document_lists(document_id, tags=list(tags), collections=[], db=db)
    if favorite:
        db.query(Document).filter(Document.document_id == document_id).update({"favorite": True})
        db.commit()


def read(path):
    return path.read_text(encoding="utf-8")


DAILY_TARGET = date(2026, 3, 5)


def make_daily_llm():
    return FakeLLM(
        {
            "highlights": [
                {"document_id": "d1", "reason": "把流程拆成可执行步骤"},
                {"document_id": "ghost-doc", "reason": "编造的内容"},
                {"document_id": "d2", "reason": "强调每天回顾"},
            ],
            "connections": [
                {"from_document_id": "d1", "to_document_id": "d2", "insight": "都在讲自动化"},
                {"from_document_id": "d1", "to_document_id": "ghost-doc", "insight": "无效连接"},
            ],
            "question": "哪些步骤可以交给脚本？参考 https://fake.example.com/x",
            "content_seed": {
                "title": "我的最小知识流水线",
                "angle": "从一条视频开始 [点这里](https://fake.example.com/seed)",
            },
        }
    )


# ---------------- 每日简报 ----------------


def test_daily_zero_documents_skips_without_file(db, vault, config_manager):
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=FakeLLM(), vault_path=vault)

    result = service.generate_daily(DAILY_TARGET, db=db)

    assert result["status"] == "skipped"
    assert result["file_path"] == ""
    assert not briefing_path(vault, "daily", DAILY_TARGET).exists()
    records = knowledge_dao.list_export_records(daily_key(DAILY_TARGET), db=db)
    assert records[0]["status"] == "skipped"
    assert "没有新增笔记" in records[0]["error"]


def test_daily_less_than_three_documents_does_not_pad(db, vault, config_manager):
    for index, document_id in enumerate(["d1", "d2"], 1):
        add_document(db, document_id, f"笔记 {index}", datetime(2026, 3, 5, 9 + index))
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_daily_llm(), vault_path=vault)

    result = service.generate_daily(DAILY_TARGET, db=db)

    assert result["status"] == "success"
    text = read(briefing_path(vault, "daily", DAILY_TARGET))
    highlights = re.findall(r"^\d+\. \*\*.+\*\* — .+$", text, re.M)
    assert len(highlights) == 2
    assert "ghost-doc" not in text
    assert "编造的内容" not in text
    # 编造的连接与链接都被丢弃
    assert "无效连接" not in text
    assert "fake.example.com" not in text
    assert "都在讲自动化" in text


def test_daily_invalid_references_are_dropped(db, vault, config_manager):
    for index, document_id in enumerate(["d1", "d2", "d3"], 1):
        add_document(db, document_id, f"笔记 {index}", datetime(2026, 3, 5, 9 + index))
    configure(config_manager, db, vault)
    llm = FakeLLM(
        {
            "highlights": [{"document_id": "not-exist", "reason": "假引用"}],
            "connections": [{"from_document_id": "d1", "to_document_id": "d3", "insight": "真实连接"}],
            "question": "真实问题",
            "content_seed": {"title": "真实选题", "angle": "真实角度"},
        }
    )
    service = BriefingService(config_manager, llm_call=llm, vault_path=vault)

    result = service.generate_daily(DAILY_TARGET, db=db)

    assert result["status"] == "success"
    text = read(briefing_path(vault, "daily", DAILY_TARGET))
    assert "假引用" not in text
    assert "not-exist" not in text
    assert "本次没有可确认的要点。" in text
    assert "真实连接" in text


def test_daily_llm_failure_records_failed_without_file(db, vault, config_manager):
    add_document(db, "d1", "笔记 1", datetime(2026, 3, 5, 10))
    configure(config_manager, db, vault)
    service = BriefingService(
        config_manager, llm_call=FakeLLM(error=RuntimeError("模型超时")), vault_path=vault
    )

    result = service.generate_daily(DAILY_TARGET, db=db)

    assert result["status"] == "failed"
    assert "模型超时" in result["error"]
    assert not briefing_path(vault, "daily", DAILY_TARGET).exists()
    records = knowledge_dao.list_export_records(daily_key(DAILY_TARGET), db=db)
    assert records[0]["status"] == "failed"
    assert "模型超时" in records[0]["error"]


def test_daily_rerun_is_idempotent_and_preserves_agent_block(db, vault, config_manager):
    for index, document_id in enumerate(["d1", "d2", "d3"], 1):
        add_document(db, document_id, f"笔记 {index}", datetime(2026, 3, 5, 9 + index))
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_daily_llm(), vault_path=vault)

    first = service.generate_daily(DAILY_TARGET, db=db)
    path = briefing_path(vault, "daily", DAILY_TARGET)
    original = read(path)
    original = original.replace(
        f"{AGENT_BEGIN}\n\n{AGENT_END}", f"{AGENT_BEGIN}\n\nAgent 已归并：放入效率主题\n\n{AGENT_END}"
    )
    path.write_text(original, encoding="utf-8")

    second = service.generate_daily(DAILY_TARGET, db=db)

    text = read(path)
    assert first["file_path"] == second["file_path"] == str(path)
    assert second["status"] == "success"
    assert "幂等" in second["message"]
    assert "Agent 已归并：放入效率主题" in text
    assert text.count(BILI_BEGIN) == 1
    assert text.count(AGENT_BEGIN) == 1
    assert len(knowledge_dao.list_export_records(daily_key(DAILY_TARGET), db=db)) == 2


def test_daily_deleted_markers_append_partial_update(db, vault, config_manager):
    for index, document_id in enumerate(["d1", "d2", "d3"], 1):
        add_document(db, document_id, f"笔记 {index}", datetime(2026, 3, 5, 9 + index))
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_daily_llm(), vault_path=vault)
    service.generate_daily(DAILY_TARGET, db=db)

    path = briefing_path(vault, "daily", DAILY_TARGET)
    text = read(path).replace(BILI_BEGIN, "").replace(BILI_END, "")
    text += "\n用户手写：保留我。\n"
    path.write_text(text, encoding="utf-8")

    result = service.generate_daily(DAILY_TARGET, db=db)

    text_after = read(path)
    assert result["status"] == "partial_update"
    assert "用户手写：保留我。" in text_after
    assert text_after.count(BILI_BEGIN) == 1
    assert text_after.count(AGENT_BEGIN) == 1


# ---------------- 每周回顾 ----------------


def seed_week(db):
    # 2026-03-02（周一）~ 2026-03-08（周日）
    add_document(db, "w1", "周一笔记：收集", datetime(2026, 3, 2, 9), tags=["收集"])
    add_document(db, "w2", "周二笔记：整理", datetime(2026, 3, 3, 9), tags=["整理"])
    add_document(db, "w3", "周三笔记：复盘", datetime(2026, 3, 4, 9), tags=["复盘"])
    add_document(db, "w4", "周四笔记：输出", datetime(2026, 3, 5, 9), tags=["输出"])
    add_document(db, "w5", "周五笔记：自动化", datetime(2026, 3, 6, 9), tags=["自动化"])
    add_document(
        db, "w6", "周日收藏：知识管理", datetime(2026, 3, 8, 9),
        tags=["收藏", "知识管理"], favorite=True,
    )


def make_weekly_llm():
    return FakeLLM(
        {
            "themes": [
                {"title": "收集到输出的流水线", "summary": "本周关注自动化", "document_ids": ["w1", "w4"]},
                {"title": "编造主题", "summary": "无引用", "document_ids": ["ghost-w"]},
            ],
            "repeated_viewpoints": [],
            "knowledge_gaps": [{"gap": "缺少回顾机制", "why": "只收集不整理"}],
            "next_week_suggestions": ["把收集步骤脚本化", "每周固定复盘"],
            "content_ideas": [{"title": "我的收集流水线", "angle": "从输入到输出"}],
        }
    )


def test_weekly_generates_deterministic_top5_and_no_fake_repeat(db, vault, config_manager):
    seed_week(db)
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_weekly_llm(), vault_path=vault)

    result = service.generate_weekly(date(2026, 3, 8), db=db)

    assert result["status"] == "success"
    path = briefing_path(vault, "weekly", date(2026, 3, 8))
    assert path.name == "2026-W10.md"
    text = read(path)
    assert "收集到输出的流水线" in text
    assert "编造主题" not in text
    assert "ghost-w" not in text
    # 没有重复观点时明确说明，不凑数
    assert "本周没有明显重复观点。" in text
    # 收藏笔记排在回看清单第一位
    top = text.split("## 最值得回看的 5 篇", 1)[1]
    items = [line for line in top.splitlines() if re.match(r"^\d+\. ", line)]
    assert len(items) == 5
    assert "周日收藏：知识管理" in items[0]
    assert "收藏" in items[0]

    again = service.generate_weekly(date(2026, 3, 8), db=db)
    assert again["status"] == "success"
    assert again["file_path"] == result["file_path"]
    assert "幂等" in again["message"]


def test_weekly_zero_documents_skips(db, vault, config_manager):
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=FakeLLM(), vault_path=vault)

    result = service.generate_weekly(date(2026, 3, 8), db=db)

    assert result["status"] == "skipped"
    assert not briefing_path(vault, "weekly", date(2026, 3, 8)).exists()
    records = knowledge_dao.list_export_records(weekly_key(date(2026, 3, 8)), db=db)
    assert records[0]["status"] == "skipped"


def test_weekly_llm_failure_records_failed(db, vault, config_manager):
    seed_week(db)
    configure(config_manager, db, vault)
    service = BriefingService(
        config_manager, llm_call=FakeLLM(error=ValueError("bad json")), vault_path=vault
    )

    result = service.generate_weekly(date(2026, 3, 8), db=db)

    assert result["status"] == "failed"
    assert not briefing_path(vault, "weekly", date(2026, 3, 8)).exists()
    records = knowledge_dao.list_export_records(weekly_key(date(2026, 3, 8)), db=db)
    assert records[0]["status"] == "failed"


# ---------------- 文件契约 / 路由 ----------------


def test_daily_frontmatter_contract(db, vault, config_manager):
    add_document(db, "d1", "笔记 1", datetime(2026, 3, 5, 10))
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_daily_llm(), vault_path=vault)
    result = service.generate_daily(DAILY_TARGET, db=db)

    text = read(briefing_path(vault, "daily", DAILY_TARGET))
    frontmatter = yaml.safe_load(text.split("---\n")[1])
    assert frontmatter["pageboy_schema"] == BRIEFING_SCHEMA
    assert frontmatter["pageboy_id"] == daily_key(DAILY_TARGET)
    assert frontmatter["pageboy_task_id"] == daily_key(DAILY_TARGET)
    assert frontmatter["type"] == "daily"
    assert frontmatter["date"] == "2026-03-05"
    assert result["content_hash"] == __import__("hashlib").sha256(text.encode("utf-8")).hexdigest()


def test_parse_briefing_date_errors_are_chinese():
    assert parse_briefing_date("2026-03-05") == date(2026, 3, 5)
    with pytest.raises(Exception) as exc:
        parse_briefing_date("2026/03/05")
    assert "YYYY-MM-DD" in str(exc.value)


def test_obsidian_uri_encodes_vault_and_relative_path(db, tmp_path, config_manager):
    vault = tmp_path / "My Vault 知识库"
    vault.mkdir()
    service = BriefingService(config_manager, vault_path=vault)

    data = service.read_briefing("daily", DAILY_TARGET, db=db)

    expected_file = quote("Pageboy/Daily/2026-03-05.md", safe="")
    expected_vault = quote("My Vault 知识库", safe="")
    assert data["obsidian_uri"] == (
        f"obsidian://open?vault={expected_vault}&file={expected_file}"
    )
    assert "%20" in data["obsidian_uri"]
    assert "%2F" in data["obsidian_uri"]
    assert data["generated_at"] is None


def test_read_briefing_generated_at_uses_latest_success_record(db, vault, config_manager):
    for index, document_id in enumerate(["d1", "d2", "d3"], 1):
        add_document(db, document_id, f"笔记 {index}", datetime(2026, 3, 5, 9 + index))
    configure(config_manager, db, vault)
    service = BriefingService(config_manager, llm_call=make_daily_llm(), vault_path=vault)
    service.generate_daily(DAILY_TARGET, db=db)

    data = service.read_briefing("daily", DAILY_TARGET, db=db)
    records = knowledge_dao.list_export_records(daily_key(DAILY_TARGET), db=db)

    assert data["exists"] is True
    assert data["generated_at"] is not None
    assert data["generated_at"] == records[0]["exported_at"]
    assert data["obsidian_uri"].endswith(
        "&file=" + quote("Pageboy/Daily/2026-03-05.md", safe="")
    )


class FakeBriefingService:
    def generate_daily(self, target, db=None):
        return {
            "document_id": daily_key(target),
            "type": "daily",
            "date": target.isoformat(),
            "status": "success",
            "message": "生成成功",
            "file_path": "/tmp/fake.md",
            "document_count": 1,
            "error": "",
        }

    def generate_weekly(self, target, db=None):
        return {
            "document_id": weekly_key(target),
            "type": "weekly",
            "date": target.isoformat(),
            "status": "success",
            "message": "生成成功",
            "file_path": "/tmp/fake.md",
            "document_count": 1,
            "error": "",
        }

    def read_briefing(self, kind, target, db=None):
        return {
            "type": kind,
            "date": target.isoformat(),
            "document_id": daily_key(target) if kind == "daily" else weekly_key(target),
            "path": "/tmp/fake.md",
            "exists": True,
            "content": "# fake",
            "records": [],
        }


def test_briefing_run_and_read_routes(client, monkeypatch):
    monkeypatch.setattr(knowledge_router, "BriefingService", lambda: FakeBriefingService())

    run = client.post("/api/knowledge/briefing/run", params={"type": "daily", "date": "2026-03-05"})
    body = run.json()
    assert body["code"] == 0
    assert body["data"]["status"] == "success"

    weekly = client.post("/api/knowledge/briefing/run", params={"type": "weekly", "date": "2026-03-08"})
    assert weekly.json()["data"]["type"] == "weekly"

    read_resp = client.get("/api/knowledge/briefing", params={"type": "daily", "date": "2026-03-05"})
    assert read_resp.json()["data"]["content"] == "# fake"

    bad = client.post("/api/knowledge/briefing/run", params={"type": "monthly"})
    assert bad.json()["code"] != 0
    assert "daily 或 weekly" in bad.json()["msg"]


def test_briefing_read_missing_file_returns_exists_false(client, db, vault, config_manager):
    configure(config_manager, db, vault)

    body = client.get("/api/knowledge/briefing", params={"type": "daily", "date": "2026-03-05"}).json()

    assert body["code"] == 0
    assert body["data"]["exists"] is False
    assert body["data"]["content"] == ""
