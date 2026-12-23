"""YouTube Cookie 的临时落地与清理。

「下载配置」里保存的是 `name=value; name=value` 形式的 Cookie 串，而 yt-dlp 要的是
Netscape 格式的 cookiefile、youtube-transcript-api 要的是带 Cookie 的 HTTP 会话。
这里统一做两件事：

1. 把 Cookie 串解析成 (name, value) 列表；
2. 写成临时 Netscape 文件，并保证用完即删 —— Cookie 是登录态凭据，不能留在磁盘上。

未配置 Cookie 时一律返回 None / 空会话，调用方按「未登录」继续跑，不改变原有流程。
"""

import os
import tempfile
from typing import Dict, List, Optional, Tuple

from app.services.cookie_manager import CookieConfigManager
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 与前端 constant/note.ts 的 videoPlatforms 保持一致
PLATFORM_KEY = "youtube"
COOKIE_DOMAIN = ".youtube.com"


def parse_cookie_string(cookie: Optional[str]) -> List[Tuple[str, str]]:
    """把 `a=1; b=2` 解析成 [("a", "1"), ("b", "2")]，脏片段直接丢掉。"""
    pairs: List[Tuple[str, str]] = []
    for chunk in str(cookie or "").split(";"):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            continue
        name, value = chunk.split("=", 1)
        name = name.strip()
        if not name:
            continue
        pairs.append((name, value.strip()))
    return pairs


def get_cookie_string() -> Optional[str]:
    """读「下载配置」里保存的 YouTube Cookie；没配返回 None。"""
    try:
        return CookieConfigManager().get(PLATFORM_KEY)
    except Exception as e:  # 配置文件损坏等不应让下载整体失败
        logger.warning(f"读取 YouTube Cookie 失败，按未登录处理：{e}")
        return None


def write_netscape_cookie_file(cookie: Optional[str]) -> Optional[str]:
    """写成 Netscape 格式临时文件，返回路径；没配或解析不出条目时返回 None。

    调用方负责删除（推荐用 ``YoutubeCookieFile`` 上下文管理器）。
    """
    pairs = parse_cookie_string(cookie)
    if not pairs:
        logger.info("YouTube Cookie 未配置，按未登录处理")
        return None

    lines = ["# Netscape HTTP Cookie File\n"]
    for name, value in pairs:
        lines.append(f"{COOKIE_DOMAIN}\tTRUE\t/\tTRUE\t0\t{name}\t{value}\n")

    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, encoding="utf-8"
    )
    try:
        tmp.writelines(lines)
        tmp.close()
        # 登录态凭据：只给当前用户可读写
        try:
            os.chmod(tmp.name, 0o600)
        except OSError:
            pass  # Windows 上 chmod 语义有限，忽略即可
    except Exception:
        tmp.close()
        _safe_remove(tmp.name)
        raise

    logger.info("已生成 YouTube Netscape Cookie 临时文件（条目: %d）", len(pairs))
    return tmp.name


def _safe_remove(path: Optional[str]) -> None:
    if not path:
        return
    try:
        os.remove(path)
    except OSError as e:
        logger.warning(f"清理 YouTube Cookie 临时文件失败：{path}（{e}）")


class YoutubeCookieFile:
    """上下文管理器：进入时写临时 cookiefile，退出时删除。

    用法::

        with YoutubeCookieFile() as cookiefile:
            if cookiefile:
                ydl_opts['cookiefile'] = cookiefile
            ...
    """

    def __init__(self) -> None:
        self.path: Optional[str] = None

    def __enter__(self) -> Optional[str]:
        self.path = write_netscape_cookie_file(get_cookie_string())
        return self.path

    def __exit__(self, exc_type, exc, tb) -> bool:
        _safe_remove(self.path)
        self.path = None
        return False


def apply_cookies_to_session(session) -> bool:
    """把已保存的 Cookie 挂到 requests.Session 上（供 youtube-transcript-api 用）。

    返回是否真的挂上了 Cookie。
    """
    pairs = parse_cookie_string(get_cookie_string())
    if not pairs:
        return False
    try:
        from requests.cookies import create_cookie

        for name, value in pairs:
            session.cookies.set_cookie(
                create_cookie(name=name, value=value, domain=COOKIE_DOMAIN, path="/")
            )
        logger.info("已为 YouTube 字幕请求挂上 Cookie（条目: %d）", len(pairs))
        return True
    except Exception as e:
        logger.warning(f"为 YouTube 字幕请求挂 Cookie 失败，按未登录处理：{e}")
        return False


def cookie_pairs_as_dict() -> Dict[str, str]:
    """需要以字典形式传 Cookie 的场景用。"""
    return dict(parse_cookie_string(get_cookie_string()))
