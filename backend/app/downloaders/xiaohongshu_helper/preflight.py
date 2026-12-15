"""小红书下载前置检查。

小红书对未登录 / 登录态失效 / 高频请求的链接都会返回「看似正常」的
HTML（或直接 302 到 404 页），yt-dlp 要到很后面才报一句难懂的错误。
这里在**发起下载之前**把最常见的三种情况翻译成明确的中文错误码：

- 未配置 Cookie             → xhs_cookie_required
- Cookie 失效（登录页 / 空笔记）→ xhs_cookie_expired
- 被风控（/404?...error_code=300031）→ xhs_risk_control

这样前端能直接跳到设置页，用户不用读 yt-dlp 的英文堆栈。
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse

import requests

from app.enmus.error_code import TaskErrorCode
from app.utils.logger import get_logger
from app.utils.url_parser import BROWSER_UA, SHORT_LINK_HOSTS, resolve_short_url

logger = get_logger(__name__)

XHS_HOME = "https://www.xiaohongshu.com/"
# 风控重定向：/404?....error_code=300031
RISK_CONTROL_MARKERS = ("error_code=300031", "error_code%3D300031", "300031")
# 登录页特征：登录后才会出现 noteDetailMap
LOGIN_PAGE_MARKERS = ("登录后查看", "请先登录", "扫码登录", "login-container")
# 笔记数据挂载点：正常页面一定会带 noteDetailMap
NOTE_DETAIL_MARKER = "noteDetailMap"
_EMPTY_NOTE_DETAIL = re.compile(r'"noteDetailMap"\s*:\s*\{\s*\}')


class XhsPreflightError(Exception):
    """小红书预检失败；task_error_code 供 NoteGenerator 映射中文三段文案。"""

    def __init__(self, message: str, task_error_code: TaskErrorCode):
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code


def ensure_cookie(cookie: Optional[str]) -> str:
    """未配置 Cookie 时立刻失败（此时不应发出任何 yt-dlp 请求）。"""
    value = (cookie or "").strip()
    if not value:
        raise XhsPreflightError(
            "小红书未配置 Cookie，无法获取视频流",
            TaskErrorCode.XHS_COOKIE_REQUIRED,
        )
    return value


def _host(url: str) -> str:
    try:
        return (urlparse(str(url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""


def _looks_risk_control(url: str) -> bool:
    lowered = (url or "").lower()
    if "/404" in lowered and "error" in lowered:
        return True
    return any(marker in lowered for marker in RISK_CONTROL_MARKERS)


def _looks_cookie_expired(text: str) -> bool:
    if not text:
        return False
    if _EMPTY_NOTE_DETAIL.search(text):
        return True
    if NOTE_DETAIL_MARKER in text:
        return False
    # 没有笔记数据，同时出现登录引导 → 登录态失效
    return any(marker in text for marker in LOGIN_PAGE_MARKERS)


def resolve_note_url(url: str) -> str:
    """短链（xhslink.com / xhslink.cn）先解析成真实笔记地址。"""
    if _host(url) not in SHORT_LINK_HOSTS:
        return url
    resolved = resolve_short_url(url)
    if not resolved:
        raise XhsPreflightError(
            "小红书短链解析失败，可能已过期",
            TaskErrorCode.XHS_PARSE_FAILED,
        )
    return resolved


def fetch_note_page(
    url: str,
    cookie: Optional[str],
    session: Optional[requests.Session] = None,
    timeout: float = 10,
) -> tuple:
    """抓取笔记页并完成鉴权 / 风控检查，返回 (最终地址, 页面 HTML)。

    网络层异常（超时 / 连不上）保持原样抛出，交给上层归类成网络错误；
    只有「没有 Cookie / Cookie 失效 / 被风控」换成明确的小红书错误码。
    """
    cookie = ensure_cookie(cookie)
    target = resolve_note_url(url)

    if _looks_risk_control(target):
        raise XhsPreflightError(
            "小红书请求被风控拦截（error_code=300031）",
            TaskErrorCode.XHS_RISK_CONTROL,
        )

    http = session or requests.Session()
    headers = {
        "User-Agent": BROWSER_UA,
        "Referer": XHS_HOME,
        "Cookie": cookie,
    }
    resp = http.get(target, headers=headers, timeout=timeout, allow_redirects=True)
    final_url = str(getattr(resp, "url", "") or target)
    text = str(getattr(resp, "text", "") or "")

    if _looks_risk_control(final_url):
        logger.warning(f"小红书被风控重定向：{final_url}")
        raise XhsPreflightError(
            f"小红书请求被风控拦截：{final_url}",
            TaskErrorCode.XHS_RISK_CONTROL,
        )
    if getattr(resp, "status_code", 200) in (401, 403):
        raise XhsPreflightError(
            f"小红书返回 {resp.status_code}，登录态可能已失效",
            TaskErrorCode.XHS_COOKIE_EXPIRED,
        )
    if _looks_cookie_expired(text):
        logger.warning("小红书页面未返回笔记数据，判断为 Cookie 失效")
        raise XhsPreflightError(
            "小红书页面未返回笔记数据，Cookie 可能已失效",
            TaskErrorCode.XHS_COOKIE_EXPIRED,
        )

    logger.info(f"小红书预检通过：{final_url}")
    return final_url, text


def preflight(
    url: str,
    cookie: Optional[str],
    session: Optional[requests.Session] = None,
    timeout: float = 10,
) -> str:
    """下载前预检，返回可用于取流的笔记地址。"""
    final_url, _text = fetch_note_page(url, cookie, session=session, timeout=timeout)
    return final_url


def check_note_detail(note_map: Optional[dict]) -> None:
    """校验笔记详情是否存在（供图文通道复用同一套错误码）。"""
    if not note_map:
        raise XhsPreflightError(
            "小红书未返回笔记详情，Cookie 可能已失效",
            TaskErrorCode.XHS_COOKIE_EXPIRED,
        )
