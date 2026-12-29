"""局域网守卫（lan_guard）与投递隐私接口的离线测试。

覆盖三层：
  1. 白名单纯函数 lan_allowed()：手机投递链路放行、其余拒绝；
  2. LanGuardMiddleware ASGI 行为：回环放行、未知来源放行、非回环按白名单；
  3. /api/capture/recent 强制令牌、/api/capture/info 的 recent 仅回环或持令牌可见。
"""

import asyncio

import httpx
import pytest
from fastapi import FastAPI

from app.routers import capture as capture_router
from app.services.capture_token import issue_token
from app.utils.lan_guard import LanGuardMiddleware, guard_enabled, lan_allowed

LAN_HOST = "192.168.1.50"


# ---------------- 白名单纯函数 ----------------


@pytest.mark.parametrize(
    "method,path,expected",
    [
        ("GET", "/capture", True),
        ("POST", "/api/capture", True),
        ("GET", "/api/capture/recent", True),
        ("GET", "/api/tasks/batch_status", True),
        # 非白名单路径：供应商 Key、笔记全文、上传文件
        ("GET", "/api/get_all_providers", False),
        ("GET", "/api/documents", False),
        ("GET", "/uploads/whatever.mp4", False),
        ("GET", "/static/screenshots/x.jpg", False),
        # 管理动作：令牌铸造 / 作废、投递开关，绝不暴露给局域网
        ("POST", "/api/capture/token", False),
        ("DELETE", "/api/capture/token", False),
        ("PUT", "/api/capture/settings", False),
        # 方法不匹配：GET 打到投递 POST 接口上
        ("GET", "/api/capture", False),
        # 前缀碰瓷：借白名单前缀进别的接口
        ("GET", "/api/capture_faked", False),
        ("GET", "/api/tasks/batch_status_extra", False),
    ],
)
def test_lan_allowed_matrix(method, path, expected):
    assert lan_allowed(method, path) is expected


# ---------------- 中间件 ASGI 行为 ----------------


def _run_guard(method: str, path: str, client_host, enabled: bool = True) -> bool:
    """跑一遍守卫，返回是否放行到下游。enabled=False 时预先关闭环境开关。"""
    import os

    if not enabled:
        os.environ["PAGEBOY_LAN_GUARD"] = "0"
    try:
        called = []

        async def downstream(scope, receive, send):
            called.append(scope["path"])

        async def receive():
            return {"type": "http.request"}

        async def send(message):
            return None

        mw = LanGuardMiddleware(downstream)
        scope = {
            "type": "http",
            "method": method,
            "path": path,
            "client": (client_host, 50000) if client_host else None,
            "headers": [],
        }
        asyncio.run(mw(scope, receive, send))
        return bool(called)
    finally:
        if not enabled:
            os.environ.pop("PAGEBOY_LAN_GUARD", None)


def test_guard_blocks_lan_client_on_sensitive_paths():
    assert _run_guard("GET", "/api/get_all_providers", LAN_HOST) is False


def test_guard_allows_lan_client_on_capture_paths():
    assert _run_guard("POST", "/api/capture", LAN_HOST) is True
    assert _run_guard("GET", "/api/capture/recent", LAN_HOST) is True
    assert _run_guard("GET", "/api/tasks/batch_status", LAN_HOST) is True
    assert _run_guard("GET", "/capture", LAN_HOST) is True


def test_guard_passes_loopback_and_unknown_clients():
    assert _run_guard("GET", "/api/get_all_providers", "127.0.0.1") is True
    assert _run_guard("GET", "/api/get_all_providers", "::1") is True
    # TestClient / 测试桩的 client 不是合法 IP：放行，交由业务层把关
    assert _run_guard("GET", "/api/get_all_providers", "testclient") is True


def test_guard_disabled_by_env(monkeypatch):
    monkeypatch.setenv("PAGEBOY_LAN_GUARD", "0")
    assert guard_enabled() is False
    # 环境开关生效后，非回环来源也全量放行（Docker 反代场景）
    assert _run_guard("GET", "/api/get_all_providers", LAN_HOST) is True


# ---------------- /recent 强制令牌、/info 的 recent 可见性 ----------------


@pytest.fixture()
def app():
    application = FastAPI()
    application.include_router(capture_router.router, prefix="/api")
    application.include_router(capture_router.page_router)
    application.add_middleware(capture_router.CaptureBodyLimitMiddleware)
    application.add_middleware(LanGuardMiddleware)
    return application


def _transport_for(app, host: str) -> httpx.ASGITransport:
    return httpx.ASGITransport(app=app, client=(host, 50000))


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_recent_requires_token(app):
    async with httpx.AsyncClient(
        transport=_transport_for(app, LAN_HOST), base_url="http://testserver"
    ) as client:
        response = await client.get("/api/capture/recent")
        assert response.status_code == 401


@pytest.mark.anyio
async def test_recent_accepts_valid_token(app):
    token = issue_token()["token"]
    async with httpx.AsyncClient(
        transport=_transport_for(app, LAN_HOST), base_url="http://testserver"
    ) as client:
        response = await client.get(
            "/api/capture/recent", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        assert response.json()["code"] == 0


@pytest.mark.anyio
async def test_info_hides_recent_from_tokenless_lan_client(app):
    async with httpx.AsyncClient(
        transport=_transport_for(app, LAN_HOST), base_url="http://testserver"
    ) as client:
        data = (await client.get("/api/capture/info")).json()["data"]
        # 开关 / 令牌存在性 / 局域网地址仍需返回：手机页的横幅提示依赖它们
        assert "enabled" in data
        assert "token" in data
        assert "server" in data
        assert data.get("recent", []) == []


@pytest.mark.anyio
async def test_info_shows_recent_to_loopback_desktop(app):
    from app.db import task_dao

    task_dao.create_task(
        task_id="capture-task-1",
        video_id="BVlan",
        platform="bilibili",
        video_url="https://www.bilibili.com/video/BVlan",
        params={"source": "capture"},
    )
    async with httpx.AsyncClient(
        transport=_transport_for(app, "127.0.0.1"), base_url="http://testserver"
    ) as client:
        data = (await client.get("/api/capture/info")).json()["data"]
        assert "capture-task-1" in [item["task_id"] for item in data.get("recent", [])]


@pytest.mark.anyio
async def test_info_shows_recent_to_tokened_lan_client(app):
    from app.db import task_dao

    task_dao.create_task(
        task_id="capture-task-2",
        video_id="BVlan2",
        platform="bilibili",
        video_url="https://www.bilibili.com/video/BVlan2",
        params={"source": "capture"},
    )
    token = issue_token()["token"]
    async with httpx.AsyncClient(
        transport=_transport_for(app, LAN_HOST), base_url="http://testserver"
    ) as client:
        response = await client.get(
            "/api/capture/info", headers={"Authorization": f"Bearer {token}"}
        )
        data = response.json()["data"]
        assert "capture-task-2" in [item["task_id"] for item in data.get("recent", [])]
