"""手机投递接口测试：令牌 / 鉴权 / 平台校验 / 去重 / 限流 / 请求体限制。

全部离线：入队环节被替换掉，不加载下载器、转写器，也不访问任何外网。
"""

from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import capture_dao, task_dao
from app.db.models import capture as capture_models  # noqa: F401  确保建表
from app.routers import capture as capture_router
from app.services import capture_service
from app.services.capture_token import hash_token, token_hint

BILIBILI_URL = "https://www.bilibili.com/video/BV1xx411c7mD"


@pytest.fixture(autouse=True)
def clean_limiter():
    capture_service.capture_limiter.reset()
    yield
    capture_service.capture_limiter.reset()


@pytest.fixture()
def enqueued(monkeypatch):
    """替换入队与 PENDING 标记，记录手机投递实际排了哪些任务。"""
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
def client():
    app = FastAPI()
    app.include_router(capture_router.router, prefix="/api")
    app.include_router(capture_router.page_router)
    app.add_middleware(capture_router.CaptureBodyLimitMiddleware)
    return TestClient(app)


def issue(client) -> str:
    body = client.post("/api/capture/token").json()
    assert body["code"] == 0
    return body["data"]["token"]


def post_capture(client, token, url=BILIBILI_URL, note=None, **kwargs):
    headers = kwargs.pop("headers", {})
    if token:
        headers.setdefault("Authorization", f"Bearer {token}")
    return client.post("/api/capture", json={"url": url, "note": note}, headers=headers, **kwargs)


# ---------------- 令牌 ----------------


def test_token_lifecycle(client):
    assert client.get("/api/capture/token").json()["data"]["exists"] is False

    created = client.post("/api/capture/token").json()
    assert created["code"] == 0
    token = created["data"]["token"]
    assert token.startswith("blc_")
    assert created["data"]["expires_at"]
    assert created["data"]["token_hint"].startswith("blc_")

    # 数据库只存哈希
    row = capture_dao.get_token_row()
    assert row is not None
    assert row.token_hash == hash_token(token)
    assert row.token_hash != token
    assert token not in (row.token_hash or "")

    state = client.get("/api/capture/token").json()["data"]
    assert state["exists"] is True
    assert state["expired"] is False
    assert state["last_used_at"] is None
    assert state["token_hint"] == token_hint(token)
    assert "token" not in state
    assert token not in str(state)

    # 轮换后旧令牌立即失效
    rotated = client.post("/api/capture/token").json()["data"]["token"]
    assert rotated != token
    assert client.get("/api/capture/token").json()["data"]["token_hint"] == token_hint(rotated)
    assert post_capture(client, token).status_code == 401

    revoked = client.delete("/api/capture/token").json()
    assert revoked["code"] == 0
    assert revoked["data"]["revoked"] is True
    assert client.get("/api/capture/token").json()["data"]["exists"] is False

    again = client.delete("/api/capture/token").json()
    assert again["data"]["revoked"] is False


def test_token_expiry_is_reported_and_rejected(client):
    now = datetime.now()
    token = "blc_expired-token-value"
    capture_dao.save_token(
        token_hash=hash_token(token),
        token_hint=token_hint(token),
        created_at=now - timedelta(days=200),
        expires_at=now - timedelta(days=1),
    )

    state = client.get("/api/capture/token").json()["data"]
    assert state["exists"] is True
    assert state["expired"] is True

    response = post_capture(client, token)
    assert response.status_code == 401


def test_capture_requires_token(client, enqueued):
    body = post_capture(client, token="").json()
    assert body["code"] == 401
    assert "令牌" in body["msg"]
    assert enqueued == []


def test_capture_rejects_wrong_token(client, enqueued):
    issue(client)
    response = post_capture(client, "blc_not-the-right-one")
    assert response.status_code == 401
    assert "无效" in response.json()["msg"]
    assert enqueued == []


def test_capture_accepts_query_token_and_marks_last_used(client, enqueued):
    token = issue(client)
    response = client.post("/api/capture", params={"token": token}, json={"url": BILIBILI_URL})
    body = response.json()

    assert response.status_code == 200
    assert body["code"] == 0
    assert body["msg"] == "已入队"
    assert body["data"]["task_id"] in [call["task_id"] for call in enqueued]
    assert client.get("/api/capture/token").json()["data"]["last_used_at"] is not None


# ---------------- 平台校验 ----------------


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/video/123",
        "https://vimeo.com/123456",
        "https://evil.example.com/?redirect=douyin.com",
        "ftp://www.bilibili.com/video/BV1xx411c7mD",
    ],
)
def test_capture_rejects_unsupported_platform(client, enqueued, url):
    token = issue(client)
    response = post_capture(client, token, url=url)

    assert response.status_code == 400
    assert "只支持" in response.json()["msg"]
    assert enqueued == []


@pytest.mark.parametrize(
    "url, platform, video_id",
    [
        ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili", "BV1xx411c7mD"),
        ("https://m.bilibili.com/video/BV1xx411c7mD?p=2", "bilibili", "BV1xx411c7mD"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ", "youtube", "dQw4w9WgXcQ"),
        ("https://www.douyin.com/video/7300000000000000000", "douyin", "7300000000000000000"),
        ("https://v.kuaishou.com/short-video/3xabc123", "kuaishou", "3xabc123"),
    ],
)
def test_platform_detection_and_video_id(url, platform, video_id):
    assert capture_service.detect_platform(url) == platform
    assert capture_service.extract_capture_video_id(url, platform) == video_id


def test_bilibili_short_link_falls_back_to_url_key():
    url = "https://b23.tv/AbCdEf"
    assert capture_service.detect_platform(url) == "bilibili"
    # 短链不解析（不发网络请求），去重键退回 URL 摘要
    assert capture_service.extract_capture_video_id(url, "bilibili") is None
    assert capture_service.dedupe_key(url, "bilibili").startswith("url-")


# ---------------- 入队与去重 ----------------


def test_capture_enqueues_task_with_snapshot(client, enqueued):
    token = issue(client)
    body = post_capture(client, token, note="地铁上看到的").json()

    assert body["code"] == 0
    data = body["data"]
    assert data["deduped"] is False
    assert data["platform"] == "bilibili"
    assert data["status_url"] == f"/api/task_status/{data['task_id']}"
    assert data["queue_url"] == "/queue"

    assert len(enqueued) == 1
    call = enqueued[0]
    assert call["task_id"] == data["task_id"]
    assert call["platform"] == "bilibili"
    assert call["params"]["model_name"] == "gpt-4o-mini"
    assert call["params"]["provider_id"] == "p1"
    assert call["params"]["source"] == "capture"
    assert call["params"]["note"] == "地铁上看到的"

    task = task_dao.get_task(data["task_id"], include_params=True)
    assert task["platform"] == "bilibili"
    assert task["video_id"] == "BV1xx411c7mD"
    assert task["title"] == "地铁上看到的"
    assert task["status"] == "PENDING"


def test_capture_dedupes_unfinished_task(client, enqueued):
    token = issue(client)
    first = post_capture(client, token).json()["data"]
    second = post_capture(client, token).json()

    data = second["data"]
    assert second["code"] == 0
    assert data["deduped"] is True
    assert data["task_id"] == first["task_id"]
    assert "复用" in second["msg"]
    assert len(enqueued) == 1


def test_capture_without_usable_model_returns_400(client, enqueued, monkeypatch):
    token = issue(client)

    def _raise(db=None):
        raise capture_service.CaptureError("后端还没有可用的模型供应商")

    monkeypatch.setattr(capture_service, "resolve_default_model", _raise)
    response = post_capture(client, token)

    assert response.status_code == 400
    assert "模型供应商" in response.json()["msg"]


# ---------------- 限流与请求体 ----------------


def test_capture_rate_limit(client, enqueued, monkeypatch):
    monkeypatch.setenv("CAPTURE_RATE_LIMIT_PER_MINUTE", "2")
    token = issue(client)

    assert post_capture(client, token).status_code == 200
    assert post_capture(client, token, url="https://www.youtube.com/watch?v=dQw4w9WgXcQ").status_code == 200

    blocked = post_capture(client, token, url="https://www.douyin.com/video/7300000000000000001")
    assert blocked.status_code == 429
    assert "频繁" in blocked.json()["msg"]
    assert int(blocked.headers["Retry-After"]) >= 1


def test_capture_rejects_oversized_body(client):
    big_note = "x" * (capture_router.DEFAULT_MAX_BODY_BYTES + 100)
    response = client.post(
        "/api/capture",
        json={"url": BILIBILI_URL, "note": big_note},
        headers={"Authorization": "Bearer blc_whatever"},
    )
    assert response.status_code == 413
    assert "请求体过大" in response.json()["msg"]


def test_capture_page_is_plain_html(client):
    response = client.get("/capture")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    html = response.text
    assert "BiliNote 手机投递" in html
    assert "投递令牌" in html
    assert "/api/capture" in html
    # 极简页：不引入任何前端框架
    assert "react" not in html.lower()
    assert "vue" not in html.lower()
    assert "width=device-width" in html
