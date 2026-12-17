"""局域网地址探测：算出「手机能打开的本机地址」。

手机投递要求手机与电脑在同一局域网，因此设置页需要本机的局域网 IPv4。
这里刻意不引入 psutil：

- Windows：``socket.getaddrinfo(socket.gethostname())`` 会返回各网卡（含 Wi-Fi /
  以太网）的 IPv4，这是 Windows 上最稳的「拿到 Wi-Fi 地址」方式；
- Linux：getaddrinfo 在部分发行版只返回 127.0.1.1，额外解析
  ``/proc/net/fib_trie`` 补多网卡地址；
- 通用：向 8.8.8.8 建立一个 UDP socket 再读 ``getsockname()``，拿到默认路由
  使用的本机地址（UDP connect 不发送任何报文，离线也能用）。

是否「手机真的能连上」用本地 TCP connect 探测：服务绑定 0.0.0.0 时局域网
地址可连，只绑定 127.0.0.1 时连不上——这比读环境变量更接近事实。
"""

import ipaddress
import os
import socket
import threading
import time
from typing import Dict, List, Optional

from app.utils.logger import get_logger

logger = get_logger(__name__)

CAPTURE_PAGE_PATH = "/capture"
_PROBE_TIMEOUT = 0.25
_CACHE_TTL_SECONDS = 5.0
_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, object] = {"key": None, "at": 0.0, "value": None}


def is_usable_ipv4(value: str) -> bool:
    """只保留「手机能访问」的局域网 IPv4（排除回环 / 链路本地 / 公网）。"""
    try:
        ip = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return False
    if ip.version == 6:
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is None:
            return False
        ip = mapped
    return bool(ip.is_private) and not ip.is_loopback and not ip.is_link_local


def _from_getaddrinfo() -> List[str]:
    try:
        hostname = socket.gethostname()
        infos = socket.getaddrinfo(hostname, None, socket.AF_INET, socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return []
    result = []
    for info in infos:
        try:
            result.append(info[4][0])
        except (IndexError, TypeError):
            continue
    return result


def _from_route_probe() -> Optional[str]:
    """UDP connect 不发送报文，只让内核选一条默认路由。"""
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(_PROBE_TIMEOUT)
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _from_proc_fib_trie(path: str = "/proc/net/fib_trie") -> List[str]:
    """解析 Linux 的 fib_trie：``|-- 192.168.1.5`` + ``/32 host LOCAL``。"""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            lines = handle.read().splitlines()
    except OSError:
        return []

    found = []
    candidate = None
    for line in lines:
        text = line.strip()
        if text.startswith("|-- "):
            candidate = text[4:].strip()
            continue
        if candidate and "/32 host LOCAL" in text:
            found.append(candidate)
            candidate = None
    return found


def collect_lan_ips() -> List[str]:
    """收集本机局域网 IPv4，去重并按「默认路由 -> 其他」排序。"""
    ordered: List[str] = []
    primary = _from_route_probe()
    if primary:
        ordered.append(primary)
    for source in (_from_getaddrinfo(), _from_proc_fib_trie()):
        ordered.extend(source)

    seen = set()
    result: List[str] = []
    for ip in ordered:
        if ip in seen or not is_usable_ipv4(ip):
            continue
        seen.add(ip)
        result.append(ip)
    return result


def is_reachable(ip: str, port: int, timeout: float = _PROBE_TIMEOUT) -> bool:
    """本地 TCP connect：判断服务是否真的在这个地址上监听。"""
    if not port:
        return False
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        return sock.connect_ex((ip, int(port))) == 0
    except OSError:
        return False
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def _host_setting() -> str:
    return str(os.getenv("BACKEND_HOST", "0.0.0.0") or "").strip()


def _declared_loopback_only(host: str) -> bool:
    return host in ("127.0.0.1", "localhost", "::1")


def _format_url(ip: str, port: int) -> str:
    suffix = "" if port in (80, None) else f":{int(port)}"
    return f"http://{ip}{suffix}{CAPTURE_PAGE_PATH}"


def server_info(port: Optional[int] = None, use_cache: bool = True) -> Dict[str, object]:
    """返回设置页 / 投递页需要的服务可达性信息（含中文排查提示）。"""
    port_value = int(port or os.getenv("BACKEND_PORT", "8483") or 8483)
    cache_key = f"{port_value}:{_host_setting()}"
    now = time.monotonic()
    if use_cache:
        with _CACHE_LOCK:
            if _CACHE["key"] == cache_key and now - float(_CACHE["at"] or 0) < _CACHE_TTL_SECONDS:
                return dict(_CACHE["value"] or {})

    ips = collect_lan_ips()
    addresses = []
    for index, ip in enumerate(ips):
        addresses.append(
            {
                "ip": ip,
                "url": _format_url(ip, port_value),
                "reachable": is_reachable(ip, port_value),
                "preferred": index == 0,
            }
        )

    reachable_any = any(item["reachable"] for item in addresses)
    host = _host_setting()
    if addresses:
        loopback_only = not reachable_any
    else:
        loopback_only = _declared_loopback_only(host)

    if loopback_only:
        hint = (
            "服务目前只在 127.0.0.1 上监听，手机连不上。"
            "请用 BACKEND_HOST=0.0.0.0 启动后端（默认就是 0.0.0.0），或检查启动参数里的 --host。"
        )
    elif not addresses:
        hint = "没有探测到局域网 IP：请确认电脑已连接 Wi-Fi 或网线，再点「刷新」。"
    else:
        hint = "手机与电脑连同一个 Wi-Fi，扫码即可打开投递页。"

    primary_url = next((item["url"] for item in addresses if item["reachable"]), None)
    if primary_url is None and addresses:
        primary_url = str(addresses[0]["url"])

    value = {
        "host": host,
        "port": port_value,
        "page_path": CAPTURE_PAGE_PATH,
        "loopback_only": loopback_only,
        "addresses": addresses,
        "primary_url": primary_url,
        "hint": hint,
    }
    if use_cache:
        with _CACHE_LOCK:
            _CACHE["key"] = cache_key
            _CACHE["at"] = now
            _CACHE["value"] = value
    return dict(value)


def clear_cache() -> None:
    """测试用：清掉可达性缓存。"""
    with _CACHE_LOCK:
        _CACHE["key"] = None
        _CACHE["at"] = 0.0
        _CACHE["value"] = None
