"""简报 webhook 推送测试：全部 mock，不发真实网络请求。"""

from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.engine import Base, get_db
from app.db.models import knowledge as knowledge_models  # noqa: F401  确保建表
from app.routers import knowledge as knowledge_router
from app.services import knowledge_webhook
from app.services.knowledge_config_manager import KnowledgeConfigManager
from app.services.knowledge_scheduler import KnowledgeScheduler
from app.services.knowledge_webhook import (
    build_briefing_payload,
    build_test_payload,
    extract_briefing_points,
    notify_briefing,
    notify_if_generated,
    send_test_message,
)

DAILY_MARKDOWN = """---
title: 每日简报 · 2026-03-05
bili_id: briefing:daily:2026-03-05
---

# 每日简报 · 2026-03-05

<!-- bili:begin -->

> 今日收录 2 篇。

## 今日收录

- [[BiliNote/Inbox/a|笔记 A]] — 摘要
- [[BiliNote/Inbox/b|笔记 B]] — 摘要

## 三条值得记住

1. **把流程拆成可执行步骤** — 具体到每一步才能复用
2. **每天固定回顾** — 回顾比收集更重要
3. **先输出再完善** — 用输出倒逼输入

## 两个连接

- 笔记 A ↔ 笔记 B：都在讲自动化

<!-- bili:end -->
"""

WEEKLY_MARKDOWN = """# 每周回顾 · 2026-W10

## 本周主题

### 收集到输出的流水线

本周关注自动化

引用：[[a]]

## 知识缺口

- 缺少回顾机制：只收集不整理
"""


class FakeResponse:
    def __init__(self, status_code=200):
        self.status_code = status_code


@pytest.fixture()
def db(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'webhook.db'}",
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
def posts(monkeypatch):
    """拦截真实网络请求，记录发出去的 body。"""
    sent = []

    def _fake_post(url, payload, timeout):
        sent.append({"url": url, "payload": payload, "timeout": timeout})
        return FakeResponse(200)

    monkeypatch.setattr(knowledge_webhook, "_post_json", _fake_post)
    return sent


def enable_webhook(db, url="https://hook.example.com/bot"):
    return KnowledgeConfigManager().update_config(
        {"webhook_enabled": True, "webhook_url": url}, db=db
    )


# ---------------- 要点提取与 payload ----------------


def test_extract_points_prefers_highlight_section():
    points = extract_briefing_points(DAILY_MARKDOWN)

    assert len(points) == 3
    assert points[0].startswith("把流程拆成可执行步骤")
    assert "每天固定回顾" in points[1]
    # Markdown 链接 / 加粗都被清理成纯文本
    assert "[[" not in "".join(points)
    assert "**" not in "".join(points)
    # 「今日收录」的条目不该抢占要点
    assert "摘要" not in "".join(points)


def test_extract_points_weekly_uses_theme_section():
    points = extract_briefing_points(WEEKLY_MARKDOWN)
    # 周报主题是 ### 小标题，小标题本身就是要点
    assert points == ["收集到输出的流水线"]


def test_extract_points_without_content_returns_empty():
    assert extract_briefing_points("") == []
    assert extract_briefing_points("# 只有标题\n") == []


def test_build_payload_is_compatible_with_three_bot_platforms():
    result = {
        "type": "daily",
        "date": "2026-03-05",
        "file_path": "/vault/BiliNote/Daily/2026-03-05.md",
        "document_id": "briefing:daily:2026-03-05",
    }
    payload = build_briefing_payload(result, points=["要点一", "要点二", "要点三", "要点四"])

    # 飞书：msg_type + content.text
    assert payload["msg_type"] == "text"
    assert payload["content"]["text"]
    # 企业微信 / 钉钉：msgtype + text.content
    assert payload["msgtype"] == "text"
    assert payload["text"]["content"] == payload["content"]["text"]

    text = payload["content"]["text"]
    assert "每日简报 · 2026-03-05" in text
    assert "2026-03-05" in text
    assert "要点一" in text and "要点二" in text and "要点三" in text
    assert "要点四" not in text  # 最多 3 条
    assert "/vault/BiliNote/Daily/2026-03-05.md" in text

    # 结构化字段给自建 webhook 消费
    assert payload["event"] == "knowledge.briefing"
    assert payload["points"] == ["要点一", "要点二", "要点三"]
    assert payload["file_path"] == "/vault/BiliNote/Daily/2026-03-05.md"


def test_build_payload_weekly_title_uses_week_label():
    payload = build_briefing_payload(
        {"type": "weekly", "date": "2026-03-08", "week": "2026-W10"}, points=[]
    )
    assert "每周回顾 · 2026-W10" in payload["title"]
    assert "没有可提炼" in payload["content"]["text"]


def test_test_payload_marks_itself():
    payload = build_test_payload()
    assert payload["event"] == "knowledge.webhook.test"
    assert "测试" in payload["content"]["text"]
    assert payload["msgtype"] == "text"


# ---------------- 推送行为 ----------------


def test_notify_briefing_skipped_when_disabled(db, posts):
    result = {"type": "daily", "date": "2026-03-05", "file_path": "/tmp/none.md"}

    outcome = notify_briefing(result, db=db)

    assert outcome["pushed"] is False
    assert "未启用" in outcome["reason"]
    assert posts == []


def test_notify_briefing_skipped_without_url(db, posts):
    # 直接写入配置行，绕过「开启必须填地址」的校验，模拟历史脏配置
    from app.db import knowledge_dao

    knowledge_dao.update_config_row({"webhook_enabled": True, "webhook_url": ""}, db=db)

    outcome = notify_briefing({"type": "daily", "date": "2026-03-05"}, db=db)

    assert outcome["pushed"] is False
    assert "未配置" in outcome["reason"]
    assert posts == []


def test_notify_briefing_posts_points_and_path(db, posts, tmp_path):
    enable_webhook(db)
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    result = {
        "type": "daily",
        "date": "2026-03-05",
        "document_id": "briefing:daily:2026-03-05",
        "file_path": str(path),
    }

    outcome = notify_briefing(result, db=db)

    assert outcome["pushed"] is True
    assert len(posts) == 1
    assert posts[0]["url"] == "https://hook.example.com/bot"
    payload = posts[0]["payload"]
    assert payload["event"] == "knowledge.briefing"
    assert len(payload["points"]) == 3
    assert payload["file_path"] == str(path)
    assert "每日简报 · 2026-03-05" in payload["content"]["text"]


def test_notify_briefing_failure_only_logs(db, monkeypatch, tmp_path):
    enable_webhook(db)

    def _boom(url, payload, timeout):
        raise RuntimeError("连接超时")

    monkeypatch.setattr(knowledge_webhook, "_post_json", _boom)
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")

    outcome = notify_briefing({"type": "daily", "date": "2026-03-05", "file_path": str(path)}, db=db)

    assert outcome["pushed"] is False
    assert "连接超时" in outcome["reason"]


def test_notify_briefing_http_error_is_reported(db, monkeypatch):
    enable_webhook(db)
    monkeypatch.setattr(
        knowledge_webhook, "_post_json", lambda url, payload, timeout: FakeResponse(500)
    )

    outcome = notify_briefing({"type": "daily", "date": "2026-03-05"}, db=db)

    assert outcome["pushed"] is False
    assert outcome["status_code"] == 500
    assert "HTTP 500" in outcome["reason"]


# ---------------- 路由 ----------------


class FakeBriefingService:
    def __init__(self, path):
        self.path = path

    def _result(self, kind, target, status="success"):
        return {
            "document_id": f"briefing:{kind}:{target.isoformat()}",
            "type": kind,
            "date": target.isoformat(),
            "week": "2026-W10" if kind == "weekly" else "",
            "status": status,
            "message": "生成成功",
            "file_path": str(self.path),
            "path": str(self.path),
            "document_count": 3,
            "error": "",
        }

    def generate_daily(self, target, db=None):
        return self._result("daily", target)

    def generate_weekly(self, target, db=None):
        return self._result("weekly", target)


def test_briefing_run_pushes_webhook_on_success(client, db, posts, tmp_path, monkeypatch):
    enable_webhook(db)
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    monkeypatch.setattr(
        knowledge_router, "BriefingService", lambda: FakeBriefingService(path)
    )

    body = client.post(
        "/api/knowledge/briefing/run", params={"type": "daily", "date": "2026-03-05"}
    ).json()

    assert body["code"] == 0
    assert body["data"]["webhook"]["pushed"] is True
    assert len(posts) == 1
    assert len(posts[0]["payload"]["points"]) == 3


def test_briefing_run_does_not_fail_when_webhook_broken(client, db, tmp_path, monkeypatch):
    enable_webhook(db)

    def _boom(url, payload, timeout):
        raise RuntimeError("webhook 挂了")

    monkeypatch.setattr(knowledge_webhook, "_post_json", _boom)
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    monkeypatch.setattr(
        knowledge_router, "BriefingService", lambda: FakeBriefingService(path)
    )

    body = client.post(
        "/api/knowledge/briefing/run", params={"type": "daily", "date": "2026-03-05"}
    ).json()

    # 简报生成结果照常返回，只是带上 webhook 失败原因
    assert body["code"] == 0
    assert body["data"]["status"] == "success"
    assert body["data"]["webhook"]["pushed"] is False
    assert "webhook 挂了" in body["data"]["webhook"]["reason"]


def test_webhook_test_route_success(client, db, posts, tmp_path):
    enable_webhook(db)

    body = client.post("/api/knowledge/webhook/test").json()

    assert body["code"] == 0
    assert body["msg"] == "测试消息已发送"
    assert body["data"]["pushed"] is True
    assert posts[0]["payload"]["event"] == "knowledge.webhook.test"


def test_webhook_test_route_accepts_inline_url(client, db, posts):
    body = client.post(
        "/api/knowledge/webhook/test", json={"webhook_url": "https://inline.example.com/hook"}
    ).json()

    assert body["code"] == 0
    assert posts[0]["url"] == "https://inline.example.com/hook"


def test_webhook_test_route_without_url_returns_error(client, db, posts):
    body = client.post("/api/knowledge/webhook/test").json()

    assert body["code"] != 0
    assert "webhook" in body["msg"]
    assert posts == []


def test_webhook_test_route_reports_failure(client, db, monkeypatch):
    enable_webhook(db)

    def _boom(url, payload, timeout):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(knowledge_webhook, "_post_json", _boom)

    body = client.post("/api/knowledge/webhook/test").json()

    assert body["code"] != 0
    assert "connection refused" in body["msg"]


def test_send_test_message_uses_saved_url(db, posts):
    enable_webhook(db, url="https://saved.example.com/hook")

    outcome = send_test_message(db=db)

    assert outcome["pushed"] is True
    assert posts[0]["url"] == "https://saved.example.com/hook"


# ---------------- 定时调度：与手动生成共用推送逻辑 ----------------


class SchedulerConfig:
    """同时充当调度器配置与 webhook 配置，避免用例里到处传 db。"""

    def __init__(self, **overrides):
        self.config = {
            "enabled": True,
            "daily_brief_time": "21:30",
            "weekly_review_time": "20:00",
            "weekly_review_day": 6,
            "webhook_enabled": True,
            "webhook_url": "https://hook.example.com/bot",
        }
        self.config.update(overrides)

    def get_config(self, db=None):
        return dict(self.config)


class FakeSchedulerBriefing:
    def __init__(self, path, status="success"):
        self.path = path
        self.status = status
        self.calls = []

    def _result(self, kind, target):
        return {
            "document_id": f"briefing:{kind}:{target.isoformat()}",
            "type": kind,
            "date": target.isoformat(),
            "week": "2026-W10" if kind == "weekly" else "",
            "status": self.status,
            "message": "生成成功",
            "file_path": str(self.path),
            "path": str(self.path),
            "document_count": 3,
            "error": "",
        }

    def generate_daily(self, target, db=None):
        self.calls.append(("daily", target))
        return self._result("daily", target)

    def generate_weekly(self, target, db=None):
        self.calls.append(("weekly", target))
        return self._result("weekly", target)


def make_scheduler(service, monkeypatch, **overrides):
    config = SchedulerConfig(**overrides)
    # notify_briefing 内部通过模块级 knowledge_config_manager 读配置
    monkeypatch.setattr(knowledge_webhook, "knowledge_config_manager", config)
    return KnowledgeScheduler(
        config_manager=config, tick_seconds=60, briefing_service=service
    )


def test_scheduler_daily_brief_pushes_webhook(monkeypatch, posts, tmp_path):
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    scheduler = make_scheduler(FakeSchedulerBriefing(path), monkeypatch)

    result = scheduler._run_daily_brief(datetime(2026, 3, 5, 21, 30))

    assert result["status"] == "success"
    assert result["webhook"]["pushed"] is True
    assert len(posts) == 1
    payload = posts[0]["payload"]
    assert payload["event"] == "knowledge.briefing"
    assert payload["briefing_type"] == "daily"
    assert payload["date"] == "2026-03-05"
    assert len(payload["points"]) == 3
    assert payload["file_path"] == str(path)


def test_scheduler_tick_triggers_daily_webhook(monkeypatch, posts, tmp_path):
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    scheduler = make_scheduler(FakeSchedulerBriefing(path), monkeypatch)

    ticked = scheduler.tick(now=datetime(2026, 3, 5, 21, 30))

    assert ticked["daily_brief"] is True
    assert len(posts) == 1
    assert scheduler.state()["last_daily_brief_at"] == "2026-03-05T21:30:00"


def test_scheduler_weekly_review_pushes_webhook(monkeypatch, posts, tmp_path):
    path = tmp_path / "2026-W10.md"
    path.write_text(WEEKLY_MARKDOWN, encoding="utf-8")
    scheduler = make_scheduler(FakeSchedulerBriefing(path), monkeypatch)

    result = scheduler._run_weekly_review(datetime(2026, 3, 8, 20, 0))

    assert result["webhook"]["pushed"] is True
    payload = posts[0]["payload"]
    assert payload["briefing_type"] == "weekly"
    assert "每周回顾 · 2026-W10" in payload["title"]
    assert payload["points"] == ["收集到输出的流水线"]


def test_scheduler_skips_webhook_when_disabled(monkeypatch, posts, tmp_path):
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    scheduler = make_scheduler(
        FakeSchedulerBriefing(path), monkeypatch, webhook_enabled=False
    )

    result = scheduler._run_daily_brief(datetime(2026, 3, 5, 21, 30))

    # 简报照常生成，只是不推送
    assert result["status"] == "success"
    assert result["webhook"]["pushed"] is False
    assert "未启用" in result["webhook"]["reason"]
    assert posts == []


def test_scheduler_webhook_failure_does_not_break_briefing(monkeypatch, tmp_path):
    path = tmp_path / "2026-03-05.md"
    path.write_text(DAILY_MARKDOWN, encoding="utf-8")
    scheduler = make_scheduler(FakeSchedulerBriefing(path), monkeypatch)

    def _boom(url, payload, timeout):
        raise RuntimeError("webhook 挂了")

    monkeypatch.setattr(knowledge_webhook, "_post_json", _boom)

    ticked = scheduler.tick(now=datetime(2026, 3, 5, 21, 30))

    # 跑在调度线程里的任务不能因为推送失败被判定为「简报失败」
    assert ticked["daily_brief"] is True
    assert scheduler.state()["last_error"] == ""
    assert scheduler.state()["last_daily_brief_at"] == "2026-03-05T21:30:00"


def test_scheduler_does_not_push_when_briefing_skipped(monkeypatch, posts, tmp_path):
    scheduler = make_scheduler(
        FakeSchedulerBriefing(tmp_path / "x.md", status="skipped"), monkeypatch
    )

    result = scheduler._run_daily_brief(datetime(2026, 3, 5, 21, 30))

    assert result["webhook"]["pushed"] is False
    assert "跳过推送" in result["webhook"]["reason"]
    assert posts == []


@pytest.mark.parametrize("status", ["skipped", "failed"])
def test_notify_if_generated_only_pushes_for_generated_status(status, posts):
    outcome = notify_if_generated(
        {"type": "daily", "date": "2026-03-05", "status": status}, db=None
    )

    assert outcome["pushed"] is False
    assert "跳过推送" in outcome["reason"]
    assert posts == []

