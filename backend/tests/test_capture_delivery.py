"""手机投递 P1 新增能力测试：开关 / 局域网限制 / 笔记类型深度 / 最近记录 / 重复链接 / 地址探测 / 日志脱敏。

全部离线：地址探测被替换成固定值，入队环节被替换掉，不加载下载器与转写器。
"""

import logging

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import task_dao
from app.db.models import capture as capture_models  # noqa: F401  确保建表
from app.enmus.task_status_enums import TaskStatus
from app.routers import capture as capture_router
from app.services import capture_service
from app.utils import lan_address
from app.utils.log_redaction import SecretRedactingFilter, mask_query_token

BILIBILI_URL = "https://www.bilibili.com/video/BV1xx411c7mD"
YOUTUBE_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@pytest.fixture(autouse=True)
def clean_state():
    capture_service.capture_limiter.reset()
    lan_address.clear_cache()
    yield
    capture_service.capture_limiter.reset()
    lan_address.clear_cache()


@pytest.fixture()
def enqueued(monkeypatch):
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


def build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(capture_router.router, prefix="/api")
    app.include_router(capture_router.page_router)
    return app


@pytest.fixture()
def client():
    return TestClient(build_app())


@pytest.fixture()
def issue(client):
    def _issue() -> str:
        body = client.post("/api/capture/token").json()
        assert body["code"] == 0
        return body["data"]["token"]

    return _issue


def post_capture(client, token, url=BILIBILI_URL, **payload):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/api/capture", json={"url": url, **payload}, headers=headers)


# ---------------- 总开关 ----------------


def test_settings_toggle_blocks_and_allows_capture(client, enqueued, issue):
    token = issue()

    off = client.put("/api/capture/settings", json={"enabled": False})
    assert off.json()["code"] == 0
    assert off.json()["data"]["enabled"] is False

    blocked = post_capture(client, token)
    assert blocked.status_code == 403
    assert "关闭" in blocked.json()["msg"]
    assert enqueued == []

    on = client.put("/api/capture/settings", json={"enabled": True})
    assert on.json()["data"]["enabled"] is True
    assert post_capture(client, token).status_code == 200


def test_info_reports_switch_and_token_state(client, issue):
    info = client.get("/api/capture/info").json()["data"]
    assert info["enabled"] is True
    assert info["token"]["exists"] is False
    assert [item["value"] for item in info["note_style_types"]][:2] == ["general", "article"]
    assert "standard" in [item["value"] for item in info["note_depths"]]
    assert "bilibili" in info["platforms"]

    issue()
    info = client.get("/api/capture/info").json()["data"]
    assert info["token"]["exists"] is True
    # 明文令牌绝不出现在信息接口里
    assert "token" not in info["token"]


# ---------------- 局域网限制 ----------------


@pytest.mark.parametrize(
    "host,allowed",
    [
        ("192.168.1.20", True),
        ("10.0.0.5", True),
        ("127.0.0.1", True),
        ("8.8.8.8", False),
        ("2001:4860:4860::8888", False),
        ("testclient", True),  # 无法解析的 host 交给令牌把关
    ],
)
def test_is_lan_client(host, allowed):
    assert capture_service.is_lan_client(host) is allowed


def test_capture_rejects_public_client_ip(issue, enqueued):
    public_client = TestClient(build_app(), client=("8.8.8.8", 51234))
    token = public_client.post("/api/capture/token").json()["data"]["token"]

    response = post_capture(public_client, token)
    assert response.status_code == 403
    assert "局域网" in response.json()["msg"]
    assert enqueued == []


def test_capture_rejects_public_client_ip_can_be_disabled(monkeypatch, issue, enqueued):
    monkeypatch.setenv("CAPTURE_LAN_ONLY", "0")
    public_client = TestClient(build_app(), client=("8.8.8.8", 51234))
    token = public_client.post("/api/capture/token").json()["data"]["token"]
    assert post_capture(public_client, token).status_code == 200


# ---------------- 笔记类型 / 深度 ----------------


def test_capture_passes_note_style_and_depth(client, enqueued, issue):
    token = issue()
    body = post_capture(client, token, note_style_type="tutorial", note_depth="deep").json()

    assert body["code"] == 0
    assert body["data"]["note_style_type"] == "tutorial"
    assert body["data"]["note_depth"] == "deep"
    call = enqueued[0]
    assert call["params"]["note_style_type"] == "tutorial"
    assert call["params"]["note_depth"] == "deep"


def test_capture_defaults_to_general_standard(client, enqueued, issue):
    token = issue()
    body = post_capture(client, token).json()

    assert body["data"]["note_style_type"] == "general"
    assert body["data"]["note_depth"] == "standard"


def test_capture_rejects_unknown_note_style(client, enqueued, issue):
    token = issue()
    response = post_capture(client, token, note_style_type="poem")

    assert response.status_code == 400
    assert "笔记类型" in response.json()["msg"]
    assert enqueued == []


# ---------------- 最近投递 ----------------


def test_recent_lists_capture_tasks_only(client, enqueued, issue):
    token = issue()
    post_capture(client, token)
    post_capture(client, token, url=YOUTUBE_URL)
    # 网页端任务不应出现在手机投递记录里
    task_dao.create_task(
        task_id="web-task",
        video_id="BVwebonly",
        platform="bilibili",
        video_url="https://www.bilibili.com/video/BVwebonly",
        params={"source": "web"},
    )

    body = client.get(
        "/api/capture/recent", headers={"Authorization": f"Bearer {token}"}
    ).json()
    assert body["code"] == 0
    items = body["data"]["items"]
    assert len(items) == 2
    assert {item["platform"] for item in items} == {"bilibili", "youtube"}
    assert items[0]["status"] == "PENDING"
    assert items[0]["status_label"] == "排队中"
    assert "web-task" not in [item["task_id"] for item in items]


def test_recent_rejects_expired_token(client, issue):
    issue()
    response = client.get("/api/capture/recent", headers={"Authorization": "Bearer blc_wrong"})
    assert response.status_code == 401
    assert "无效" in response.json()["msg"]


# ---------------- 重复链接 ----------------


def test_repeated_link_while_pending_is_deduped(client, enqueued, issue):
    token = issue()
    first = post_capture(client, token).json()["data"]
    second = post_capture(client, token).json()

    assert second["data"]["deduped"] is True
    assert second["data"]["task_id"] == first["task_id"]
    assert "previous_task" not in second["data"]
    assert len(enqueued) == 1


def test_repeated_link_after_finish_reports_previous_task(client, enqueued, issue):
    token = issue()
    first = post_capture(client, token).json()["data"]
    task_dao.sync_task_status(first["task_id"], TaskStatus.SUCCESS, throttle=False)

    second = post_capture(client, token).json()
    data = second["data"]

    assert data["deduped"] is False
    assert data["task_id"] != first["task_id"]
    assert data["previous_task"]["task_id"] == first["task_id"]
    assert data["previous_task"]["status"] == "SUCCESS"
    assert second["msg"] == "已重新加入队列"


# ---------------- 局域网地址探测 ----------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ("192.168.31.7", True),
        ("10.1.2.3", True),
        ("172.20.0.2", True),
        ("127.0.0.1", False),
        ("169.254.1.1", False),
        ("8.8.8.8", False),
        ("not-an-ip", False),
        ("fe80::1", False),
    ],
)
def test_is_usable_ipv4(value, expected):
    assert lan_address.is_usable_ipv4(value) is expected


def test_collect_lan_ips_prefers_route_and_dedupes(monkeypatch):
    # Windows 场景：getaddrinfo 同时返回 Wi-Fi 与以太网地址
    monkeypatch.setattr(lan_address, "_from_route_probe", lambda: "192.168.1.5")
    monkeypatch.setattr(
        lan_address,
        "_from_getaddrinfo",
        lambda: ["192.168.1.5", "10.0.0.8", "127.0.0.1", "169.254.3.4"],
    )
    monkeypatch.setattr(lan_address, "_from_proc_fib_trie", lambda path="/proc/net/fib_trie": [])

    assert lan_address.collect_lan_ips() == ["192.168.1.5", "10.0.0.8"]


def test_server_info_flags_loopback_only(monkeypatch):
    monkeypatch.setattr(lan_address, "collect_lan_ips", lambda: ["192.168.1.5"])
    monkeypatch.setattr(lan_address, "is_reachable", lambda ip, port, timeout=0.25: False)

    info = lan_address.server_info(port=8483, use_cache=False)
    assert info["loopback_only"] is True
    assert "127.0.0.1" in info["hint"]
    assert info["addresses"][0]["url"] == "http://192.168.1.5:8483/capture"


def test_server_info_marks_reachable_address(monkeypatch):
    monkeypatch.setattr(lan_address, "collect_lan_ips", lambda: ["192.168.1.5", "10.0.0.8"])
    monkeypatch.setattr(
        lan_address,
        "is_reachable",
        lambda ip, port, timeout=0.25: ip == "10.0.0.8",
    )

    info = lan_address.server_info(port=8483, use_cache=False)
    assert info["loopback_only"] is False
    assert info["primary_url"] == "http://10.0.0.8:8483/capture"
    assert [item["ip"] for item in info["addresses"]] == ["192.168.1.5", "10.0.0.8"]


def test_server_info_without_lan_ip_falls_back_to_host_setting(monkeypatch):
    monkeypatch.setattr(lan_address, "collect_lan_ips", lambda: [])
    monkeypatch.setenv("BACKEND_HOST", "127.0.0.1")

    info = lan_address.server_info(port=8483, use_cache=False)
    assert info["loopback_only"] is True
    assert info["addresses"] == []
    assert info["primary_url"] is None


# ---------------- 令牌日志脱敏 ----------------


def test_mask_query_token():
    text = 'GET /api/capture?token=blc_secretvalue&x=1 HTTP/1.1'
    masked = mask_query_token(text)
    assert "blc_secretvalue" not in masked
    # 统一打码成「前 4 位 + ***」，便于定位是哪枚令牌
    assert "token=blc_***" in masked
    assert "x=1" in masked


def test_access_log_filter_redacts_token():
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("192.168.1.9:5000", "POST", "/api/capture?token=blc_leaked", "1.1", 200),
        exc_info=None,
    )
    SecretRedactingFilter().filter(record)
    rendered = record.getMessage()
    assert "blc_leaked" not in rendered
    assert "token=blc_***" in rendered


# ---------------- 投递页 ----------------


def test_capture_page_is_mobile_ready(client):
    response = client.get("/capture")
    html = response.text

    assert response.status_code == 200
    assert "width=device-width" in html
    assert "投递令牌" in html
    # 笔记类型 / 深度下拉框
    assert 'id="note-style"' in html
    assert 'id="note-depth"' in html
    assert ">通用笔记</option>" in html
    assert ">标准</option>" in html
    assert "已加入队列，电脑上会开始处理" in html
    assert "/api/capture" in html
    # 依然是零框架的极简页
    assert "react" not in html.lower()
    assert "vue" not in html.lower()
