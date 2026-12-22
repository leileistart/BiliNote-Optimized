"""Agent 接入层契约测试：提交立即返回 / 未知任务 404 / 失败错误码 / 取消拒绝 / 鉴权。

全部离线：入队与默认模型解析被替换，不加载下载器、转写器，也不访问外网。
"""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import task_dao
from app.db.models import capture as capture_models  # noqa: F401  确保建表
from app.routers import agent as agent_router
from app.services import capture_service
from app.services.capture_token import issue_token

BILIBILI_URL = "https://www.bilibili.com/video/BV1xx411c7mD"


@pytest.fixture()
def enqueued(monkeypatch):
    """替换入队 / PENDING 标记 / 默认模型，记录实际排了哪些任务。"""
    calls = []
    monkeypatch.setattr(
        capture_service,
        "_enqueue_note",
        lambda background_tasks, task_id, url, platform, params: calls.append(
            {"task_id": task_id, "url": url, "platform": platform, "params": params}
        ),
    )
    monkeypatch.setattr(capture_service, "_mark_pending", lambda task_id: None)
    monkeypatch.setattr(capture_service, "resolve_default_model", lambda db=None: ("p1", "gpt-4o-mini"))
    return calls


@pytest.fixture()
def app():
    application = FastAPI()
    application.include_router(agent_router.router, prefix="/api")
    return application


@pytest.fixture()
def client(app):
    return TestClient(app)


@pytest.fixture()
def remote_client(app):
    """模拟来自局域网 / 公网的调用（非回环）。"""
    return TestClient(app, client=("192.168.1.23", 50000))


def _create_task(task_id="task-1", status=None, **kwargs):
    task_dao.create_task(
        task_id=task_id,
        video_id="BV1xx411c7mD",
        platform="bilibili",
        video_url=BILIBILI_URL,
        params={"source": "agent"},
        title=kwargs.pop("title", "示例视频"),
        dedupe=False,
    )
    if status:
        task_dao.sync_task_status(task_id, status, **kwargs)
    return task_id


# ---------------- 提交 ----------------


def test_submit_returns_task_id_without_waiting(client, enqueued):
    response = client.post(
        "/api/agent/tasks",
        json={
            "url": BILIBILI_URL,
            "note_style_type": "tutorial",
            "note_depth": "deep",
            "transcriber_type": "bcut",
            "language": "zh",
        },
    )
    body = response.json()

    assert response.status_code == 200
    assert body["code"] == "ok"
    data = body["data"]
    # 立即返回：只有 task_id / 状态，没有任何生成结果
    assert data["task_id"]
    assert data["status"] == "PENDING"
    assert data["terminal"] is False
    assert "markdown" not in data
    assert data["status_url"] == f"/api/agent/tasks/{data['task_id']}"

    assert len(enqueued) == 1
    params = enqueued[0]["params"]
    assert params["source"] == "agent"
    assert params["note_style_type"] == "tutorial"
    assert params["note_depth"] == "deep"
    assert params["transcriber_type"] == "bcut"
    assert params["language"] == "zh"


def test_submit_rejects_unsupported_platform(client, enqueued):
    response = client.post("/api/agent/tasks", json={"url": "https://example.com/video/1"})
    body = response.json()

    assert response.status_code == 400
    assert body["code"] == "invalid_request"
    assert "只支持" in body["msg"]
    assert enqueued == []


def test_submit_rejects_unknown_transcriber(client, enqueued):
    response = client.post(
        "/api/agent/tasks", json={"url": BILIBILI_URL, "transcriber_type": "no-such-engine"}
    )
    assert response.status_code == 422
    assert enqueued == []


# ---------------- 状态 ----------------


def test_unknown_task_returns_404_not_pending(client):
    response = client.get("/api/agent/tasks/does-not-exist")
    body = response.json()

    assert response.status_code == 404
    assert body["code"] == "task_not_found"
    assert body["data"] is None


def test_running_task_is_not_terminal(client):
    task_id = _create_task("running-1", status="TRANSCRIBING")
    data = client.get(f"/api/agent/tasks/{task_id}").json()["data"]

    assert data["status"] == "TRANSCRIBING"
    assert data["terminal"] is False
    assert data["status_label"] == "转写中"


def test_failed_task_returns_decidable_error_code(client, isolated_env):
    task_id = _create_task(
        "failed-1",
        status="FAILED",
        stage="SUMMARIZING",
        error_code="llm_rate_limited",
        message="429 Too Many Requests",
    )
    # 同时写状态文件，覆盖「磁盘状态源」这条路径
    (isolated_env / f"{task_id}.status.json").write_text(
        json.dumps(
            {
                "status": "FAILED",
                "code": "llm_rate_limited",
                "message": "429",
                "title": "LLM 限流",
                "detail": "请求太快",
                "suggestion": "等 1 分钟重试",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    response = client.get(f"/api/agent/tasks/{task_id}")
    data = response.json()["data"]

    assert response.status_code == 200
    assert data["terminal"] is True
    assert data["success"] is False
    assert data["error"]["code"] == "llm_rate_limited"
    assert data["error"]["title"] == "LLM 限流"
    assert data["error"]["suggestion"] == "等 1 分钟重试"

    # 取笔记：不是 200 + 空结果，而是可判定的 409 + 同一个错误码
    note_response = client.get(f"/api/agent/tasks/{task_id}/note")
    note_body = note_response.json()
    assert note_response.status_code == 409
    assert note_body["code"] == "llm_rate_limited"
    assert note_body["data"]["terminal"] is True


def test_note_on_running_task_returns_409_not_finished(client):
    task_id = _create_task("running-2", status="DOWNLOADING")
    response = client.get(f"/api/agent/tasks/{task_id}/note")

    assert response.status_code == 409
    assert response.json()["code"] == "task_not_finished"


def test_success_note_returns_markdown_and_transcript(client, isolated_env):
    task_id = _create_task("success-1", status="SUCCESS")
    result = {
        "markdown": "# 标题\n\n正文",
        "transcript": {
            "language": "zh",
            "full_text": "第一句。第二句。",
            "segments": [{"start": 0.0, "end": 1.0, "text": "第一句。"}],
        },
        "audio_meta": {"media_type": "video"},
    }
    (isolated_env / f"{task_id}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    markdown_file = isolated_env / f"{task_id}_markdown.md"
    markdown_file.write_text("# 标题\n\n正文", encoding="utf-8")

    data = client.get(f"/api/agent/tasks/{task_id}/note").json()["data"]

    assert data["markdown"].startswith("# 标题")
    assert data["transcript"]["full_text"] == "第一句。第二句。"
    assert data["transcript"]["truncated"] is False
    assert data["markdown_path"] == str(markdown_file.resolve())

    limited = client.get(
        f"/api/agent/tasks/{task_id}/note", params={"max_chars": 3}
    ).json()["data"]
    assert limited["transcript"]["full_text"] == "第一句"
    assert limited["transcript"]["truncated"] is True

    no_transcript = client.get(
        f"/api/agent/tasks/{task_id}/note", params={"include_transcript": "false"}
    ).json()["data"]
    assert "transcript" not in no_transcript

    state = client.get(f"/api/agent/tasks/{task_id}").json()["data"]
    assert state["terminal"] is True and state["success"] is True
    assert state["has_result"] is True


def test_list_tasks_returns_recent(client):
    _create_task("list-1", status="SUCCESS")
    _create_task("list-2", status="FAILED", error_code="network_timeout")

    data = client.get("/api/agent/tasks", params={"limit": 10}).json()["data"]

    assert data["total"] == 2
    assert {item["task_id"] for item in data["items"]} == {"list-1", "list-2"}
    assert all("terminal" in item for item in data["items"])

    only_failed = client.get("/api/agent/tasks", params={"status": "FAILED"}).json()["data"]
    assert [item["task_id"] for item in only_failed["items"]] == ["list-2"]

    bad = client.get("/api/agent/tasks", params={"status": "NOT_A_STATUS"})
    assert bad.status_code == 400


# ---------------- 取消 ----------------


def test_cancel_pending_task(client):
    task_id = _create_task("cancel-1")
    response = client.post(f"/api/agent/tasks/{task_id}/cancel")
    body = response.json()

    assert response.status_code == 200
    assert body["data"]["status"] == "CANCELLED"
    assert body["data"]["terminal"] is True
    assert task_dao.get_task(task_id)["status"] == "CANCELLED"


def test_cancel_running_task_returns_explicit_reason(client):
    task_id = _create_task("cancel-2", status="SUMMARIZING")
    response = client.post(f"/api/agent/tasks/{task_id}/cancel")
    body = response.json()

    assert response.status_code == 409
    assert body["code"] == "task_running"
    assert "不支持中止运行中的任务" in body["msg"]
    assert body["data"]["status"] == "SUMMARIZING"


def test_cancel_unknown_task_returns_404(client):
    response = client.post("/api/agent/tasks/no-such-task/cancel")
    assert response.status_code == 404
    assert response.json()["code"] == "task_not_found"


# ---------------- 鉴权 ----------------


def test_loopback_allows_without_token(client, enqueued):
    response = client.post("/api/agent/tasks", json={"url": BILIBILI_URL})
    assert response.status_code == 200


def test_non_loopback_without_token_is_rejected(remote_client, enqueued):
    response = remote_client.post("/api/agent/tasks", json={"url": BILIBILI_URL})
    body = response.json()

    assert response.status_code == 401
    assert body["code"] == "agent_access_denied"
    assert "令牌" in body["msg"]
    assert enqueued == []

    assert remote_client.get("/api/agent/tasks").status_code == 401


def test_non_loopback_with_valid_token_is_allowed(remote_client, enqueued):
    token = issue_token()["token"]

    response = remote_client.post(
        "/api/agent/tasks",
        json={"url": BILIBILI_URL},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200

    wrong = remote_client.post(
        "/api/agent/tasks",
        json={"url": BILIBILI_URL},
        headers={"Authorization": "Bearer blc_not-the-right-one"},
    )
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "invalid_token"
