"""局域网访问守卫：后端监听 0.0.0.0（手机投递需要）时，把非本机来源限制在白名单里。

背景：
  桌面场景下后端必须监听 0.0.0.0 手机才能连上投递页，但这意味着同一局域网的
  任何设备都能访问全部 API——包括供应商 API Key 配置接口、笔记全文与截图。
  本中间件在「来源不是本机回环」时只放行手机投递链路，其余一律 403：

    - GET  /capture                 投递页（自包含 HTML）
    - POST /api/capture             投递接口（内部令牌校验）
    - GET  /api/capture/recent      最近投递（内部令牌校验）
    - GET  /api/tasks/batch_status  手机页进度轮询（只回状态字段，任务 ID 不可枚举）

约定：
  - PAGEBOY_LAN_GUARD=0 可整体关闭。Docker 部署必须关闭：nginx 反代到后端的
    来源是容器 IP（非回环），全量 API 都要经它转发（compose / supervisord 已显式配置）。
  - client host 不是合法 IP（如 Starlette 测试客户端）时放行，与
    capture_service.is_lan_client 的约定一致：交给令牌等业务层把关。
"""

import ipaddress
import logging
import os

from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

_LOOPBACK_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("::ffff:127.0.0.0/104"),
)

# 手机投递链路白名单：(方法, 路径)，路径精确匹配。
# /api/capture/info 不带令牌时仅返回开关/令牌存在性/局域网地址/选项；
# 隐私字段 recent 已在 handler 内按令牌与回环来源门禁。
_ALLOWED = (
    ("GET", "/capture"),
    ("POST", "/api/capture"),
    ("GET", "/api/capture/recent"),
    ("GET", "/api/capture/info"),
    ("GET", "/api/tasks/batch_status"),
)


def guard_enabled() -> bool:
    """守卫总开关，PAGEBOY_LAN_GUARD=0/false/off/no 关闭。"""
    raw = str(os.getenv("PAGEBOY_LAN_GUARD", "1")).strip().lower()
    return raw not in ("0", "false", "off", "no")


def is_loopback_host(host) -> bool:
    try:
        ip = ipaddress.ip_address(str(host or "").strip())
    except ValueError:
        return False
    return any(ip in net for net in _LOOPBACK_NETS)


def _client_host(scope) -> str:
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and len(client) >= 1:
        return str(client[0] or "")
    return str(getattr(client, "host", "") or "")


def lan_allowed(method: str, path: str) -> bool:
    """非回环来源的白名单判定（纯函数，路径精确匹配，便于单测）。

    注意必须精确匹配：POST /api/capture/token（令牌铸造）不能因共享前缀
    而被当成投递接口放行。
    """
    if method.upper() == "OPTIONS":
        return True  # CORS 预检不携带业务语义
    for m, exact in _ALLOWED:
        if path == exact and method.upper() == m:
            return True
    return False


class LanGuardMiddleware:
    """非回环来源只放行手机投递链路；回环与未知来源不受影响。"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not guard_enabled():
            await self.app(scope, receive, send)
            return

        host = _client_host(scope)
        if not host or not _parse_ip(host):
            # 未知来源（测试客户端 / 反代剥离 client）放行，交由业务层把关
            await self.app(scope, receive, send)
            return

        if is_loopback_host(host):
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method") or "GET").upper()
        path = str(scope.get("path") or "/")
        if lan_allowed(method, path):
            await self.app(scope, receive, send)
            return

        logger.warning(f"LAN_GUARD 拒绝非本机来源访问 (client={host}) {method} {path}")
        response = JSONResponse(
            status_code=403,
            content={"code": 403, "msg": "仅限本机访问：手机投递相关功能不受影响", "data": None},
        )
        await response(scope, receive, send)


def _parse_ip(text: str):
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None
