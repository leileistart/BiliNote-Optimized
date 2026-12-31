"""FR-35：收藏夹 / 播放列表展开。

- B站收藏夹：/x/v3/fav/resource/list（分页 ps=20），带 bilibili Cookie；
  错误映射 -101/-400/-412/-352 → 人话；attr 失效条目标 invalid。
- YouTube：yt-dlp --flat-playlist -J 解析 entries；私密播放列表需登录态，
  v1 用已存 Cookie 临时生成 Netscape cookies.txt（用完即删）。

备注：接口路径与返回结构按 r6 教训「实现时以实测为准」，这里对响应字段
做了容错读取（medias 缺失 / has_more 缺失均按空处理，不炸 500）。
"""
import os
import subprocess
import tempfile
from typing import List, Optional

import httpx

from app.services.cookie_manager import CookieConfigManager
from app.utils.logger import get_logger

logger = get_logger(__name__)

FAVLIST_API = "https://api.bilibili.com/x/v3/fav/resource/list"
# 收藏夹信息接口：用来把链接里的 fid 换算成列表接口要的 media_id（见 _resolve_bilibili_media_id）
FAVLIST_INFO_API = "https://api.bilibili.com/x/v3/fav/folder/info"
PAGE_SIZE = 20
# 默认一次最多展开 100 条；前端可让用户显式改到 500
DEFAULT_LIMIT = 100
HARD_LIMIT = 500

# B站收藏夹条目 attr 位：bit0 置 1 = 失效/已删除（以实测为准，缺省按有效处理）
_ATTR_INVALID_BIT = 1


class PlaylistError(Exception):
    """展开失败：code 供前端映射人话，message 直接可显示。"""

    def __init__(self, code: str, message: str, need_cookie: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.need_cookie = need_cookie

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "need_cookie": self.need_cookie}


def parse_bilibili_favlist(url: str) -> Optional[dict]:
    """从链接里提取 mid 与 fid。

    注意：链接里的 fid ≠ 列表接口（resource/list）要的 media_id！
    B站现行的 folder id（即 media_id）= fid×100+12（2026-12 对 26 个收藏夹全部实测吻合），
    两者差一位就会「查到别人的空收藏夹」—— fid 恰好也是某个真实存在的文件夹 id。
    换算逻辑见 _resolve_bilibili_media_id。
    """
    import re

    fid_match = re.search(r"[?&]fid=(\d+)", url)
    mid_match = re.search(r"space\.bilibili\.com/(\d+)", url)
    if not fid_match:
        return None
    return {"mid": mid_match.group(1) if mid_match else None, "fid": fid_match.group(1)}


def _risk_or_auth_message(code: int, message: str) -> PlaylistError:
    if code == -101:
        return PlaylistError("NEED_LOGIN", "这是私密收藏夹或需要登录：请先到 设置 → 下载器 → B站 导入 Cookie", need_cookie=True)
    if code == -400:
        return PlaylistError("BAD_REQUEST", "收藏夹不存在或无权访问：检查链接是否完整（要带 fid= 数字）")
    if code in (-412, -352):
        return PlaylistError("RISK_CONTROL", "触发了 B站风控：稍后再试，不要连续刷新")
    return PlaylistError("API_ERROR", f"B站接口返回异常（{code}）：{message}")


def _normalize_media(item: dict) -> dict:
    bvid = str(item.get("bvid") or "")
    attr = int(item.get("attr") or 0)
    title = str(item.get("title") or "").strip()
    # 收藏夹接口的标题可能带「已失效」前缀，直接以 attr 位为准
    invalid = bool(attr & _ATTR_INVALID_BIT) or title.startswith("已失效")
    duration = float(item.get("duration") or 0)
    cover = str(item.get("cover") or "")
    upper = ((item.get("upper") or {}) if isinstance(item.get("upper"), dict) else {})
    return {
        "video_id": bvid,
        "title": title,
        "duration": duration,
        "cover": cover,
        "owner": str(upper.get("name") or ""),
        "url": f"https://www.bilibili.com/video/{bvid}" if bvid else "",
        "invalid": invalid,
        "invalid_reason": "条目已失效或被删除" if invalid else "",
    }


def _resolve_bilibili_media_id(fid: str, headers: dict) -> str:
    """把收藏夹链接里的 fid 换算成 resource/list 要的 media_id。

    B站现行 folder id 方案：media_id = fid×100+12。直接拿 fid 去查不会报错，
    而是静默解析成「另一个恰好同 id 的收藏夹」（实测返回默认收藏夹 0 条），
    用户会看到假空清单。这里用 folder/info 做校验式换算：

    1) 首选 fid×100+12：folder/info 返回的 fid 与链接 fid 一致 → 采用；
    2) 兜底原值：兼容直接粘贴 id 形式链接的老习惯（info.id 与链接一致）；
    3) 两个候选都校验不过 → 收藏夹不存在或无权访问，给人话。
    """
    try:
        fid_int = int(fid)
    except ValueError:
        raise PlaylistError("BAD_REQUEST", f"收藏夹 fid 不合法：{fid!r}（要纯数字）") from None

    candidates = [str(fid_int * 100 + 12)]
    if fid_int * 100 + 12 != fid_int:
        candidates.append(fid)

    last_code = 0
    last_message = ""
    for cand in candidates:
        try:
            resp = httpx.get(
                FAVLIST_INFO_API,
                params={"media_id": cand},
                headers=headers,
                timeout=15,
            )
        except httpx.HTTPError as e:
            raise PlaylistError("NETWORK", f"网络请求失败：{e}") from e
        try:
            body = resp.json()
        except Exception as e:
            raise PlaylistError("API_ERROR", f"B站返回内容无法解析（HTTP {resp.status_code}）") from e
        code = int(body.get("code") or 0)
        if code != 0:
            last_code, last_message = code, str(body.get("message") or "")
            continue
        info = body.get("data")
        if not isinstance(info, dict):
            continue
        # 强校验：folder/info 的 fid 与链接 fid 一致（首选候选）；兜底候选只认 id 一致
        if int(info.get("fid") or -1) == fid_int or int(info.get("id") or -1) == fid_int:
            return cand

    if last_code != 0:
        raise _risk_or_auth_message(last_code, last_message)
    raise PlaylistError(
        "BAD_REQUEST",
        "收藏夹不存在或无权访问：检查链接是否完整（要带 fid= 数字），"
        "私密收藏夹请先到 设置 → 下载器 → B站 导入 Cookie",
    )


def resolve_bilibili_favlist(fid: str, *, limit: int = DEFAULT_LIMIT) -> dict:
    """展开 B站收藏夹（逐页取到无更多或触及上限）。"""
    cookie = CookieConfigManager().get("bilibili")
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Pageboy/2.0",
        "Referer": "https://space.bilibili.com/",
    }
    if cookie:
        headers["Cookie"] = cookie

    media_id = _resolve_bilibili_media_id(str(fid), headers)

    items: List[dict] = []
    title = ""
    owner = ""
    pn = 1
    has_more = True
    while has_more and len(items) < limit:
        try:
            resp = httpx.get(
                FAVLIST_API,
                params={"media_id": media_id, "pn": pn, "ps": PAGE_SIZE, "platform": "web"},
                headers=headers,
                timeout=15,
            )
        except httpx.HTTPError as e:
            raise PlaylistError("NETWORK", f"网络请求失败：{e}") from e
        try:
            body = resp.json()
        except Exception as e:
            raise PlaylistError("API_ERROR", f"B站返回内容无法解析（HTTP {resp.status_code}）") from e
        code = int(body.get("code") or 0)
        if code != 0:
            raise _risk_or_auth_message(code, str(body.get("message") or ""))
        if body.get("data") is None and pn == 1:
            # B站近年对「私密收藏夹 / 无权访问 / 链接不正确」的匿名请求不再返回
            # 错误码，而是 code=0 + data=null（实测 2026-12）。按需要 Cookie 引导。
            raise PlaylistError(
                "NEED_LOGIN",
                "B站没有返回这个收藏夹的内容：常见原因是它不是公开的（需登录 Cookie 才能看到），"
                "或链接不正确 / 已被删除。请先到 设置 → 下载器 → B站 导入 Cookie 后重试",
                need_cookie=True,
            )
        data = body.get("data") or {}
        info = data.get("info") or {}
        title = str(info.get("title") or title)
        upper = info.get("upper") if isinstance(info.get("upper"), dict) else {}
        owner = str(upper.get("name") or owner)
        medias = data.get("medias") or []
        for m in medias:
            if isinstance(m, dict):
                items.append(_normalize_media(m))
        has_more = bool(data.get("has_more"))
        pn += 1

    return {
        "platform": "bilibili",
        "title": title or f"收藏夹 {fid}",
        "owner": owner,
        "total": len(items),
        "items": items[:limit],
        "has_more": len(items) >= limit,
        "next_cursor": None,
    }


def _netscape_cookie_file(cookie: str) -> str:
    """把已存 Cookie 字符串临时写成 Netscape cookies.txt（用完即删，不落日志）。"""
    lines = ["# Netscape HTTP Cookie File"]
    for pair in cookie.split(";"):
        pair = pair.strip()
        if not pair or "=" not in pair:
            continue
        name, _, value = pair.partition("=")
        domain = ".youtube.com"
        lines.append(
            f"{domain}\tTRUE\t/\tTRUE\t0\t{name.strip()}\t{value.strip()}"
        )
    fd, path = tempfile.mkstemp(suffix=".txt", prefix="pb_cookies_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def resolve_youtube_playlist(list_id: str, *, limit: int = DEFAULT_LIMIT) -> dict:
    """yt-dlp --flat-playlist 展开（不逐条请求详情，快）。"""
    url = f"https://www.youtube.com/playlist?list={list_id}"
    cookie = CookieConfigManager().get("youtube")
    cookie_file = None
    if cookie:
        cookie_file = _netscape_cookie_file(cookie)
    cmd = ["yt-dlp", "--flat-playlist", "-J", "--playlist-end", str(max(limit, 1))]
    if cookie_file:
        cmd += ["--cookies", cookie_file]
    cmd.append(url)
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8")
    except subprocess.TimeoutExpired as e:
        raise PlaylistError("TIMEOUT", "展开超时：播放列表可能过大，稍后再试") from e
    finally:
        if cookie_file:
            try:
                os.unlink(cookie_file)
            except OSError:
                pass
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()
        tail = err[-1] if err else "未知错误"
        lowered = tail.lower()
        if "private" in lowered or "sign in" in lowered or "login" in lowered:
            raise PlaylistError(
                "NEED_LOGIN",
                "这是私密播放列表：YouTube 私密列表暂不支持，请确认列表是公开或不公开（有链接即可看）",
                need_cookie=False,
            )
        raise PlaylistError("API_ERROR", f"yt-dlp 解析失败：{tail[:200]}")
    import json

    try:
        data = json.loads(proc.stdout)
    except Exception as e:
        raise PlaylistError("API_ERROR", "yt-dlp 返回内容无法解析") from e
    entries = data.get("entries") or []
    items: List[dict] = []
    for e in entries[:limit]:
        vid = str(e.get("id") or "")
        items.append(
            {
                "video_id": vid,
                "title": str(e.get("title") or "").strip(),
                "duration": float(e.get("duration") or 0),
                "cover": "",
                "owner": str((e.get("uploader") or e.get("channel") or "")),
                "url": f"https://www.youtube.com/watch?v={vid}" if vid else "",
                "invalid": False,
                "invalid_reason": "",
            }
        )
    return {
        "platform": "youtube",
        "title": str(data.get("title") or f"播放列表 {list_id}"),
        "owner": str(data.get("uploader") or data.get("channel") or ""),
        "total": len(items),
        "items": items,
        "has_more": len(entries) > limit,
        "next_cursor": None,
    }


def parse_youtube_list_id(url: str) -> Optional[str]:
    """playlist?list=<id> / watch?v=..&list=<id> / youtu.be/..?list=<id>。"""
    import re

    m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", url)
    if not m:
        return None
    list_id = m.group(1)
    # RD 前缀是电台/混播列表，不是真播放列表，明确不支持
    if list_id.startswith("RD"):
        return None
    return list_id


def resolve_playlist(platform: str, url: str, *, limit: int = DEFAULT_LIMIT) -> dict:
    if platform == "bilibili":
        parsed = parse_bilibili_favlist(url)
        if not parsed:
            raise PlaylistError("BAD_REQUEST", "这不是 B站收藏夹链接（需要 space.bilibili.com/.../favlist?fid=... 格式）")
        return resolve_bilibili_favlist(parsed["fid"], limit=limit)
    if platform == "youtube":
        list_id = parse_youtube_list_id(url)
        if not list_id:
            raise PlaylistError("BAD_REQUEST", "这不是 YouTube 播放列表链接（需要 list= 参数）")
        return resolve_youtube_playlist(list_id, limit=limit)
    raise PlaylistError("UNSUPPORTED", "收藏夹整批目前支持 B站收藏夹与 YouTube 播放列表")
