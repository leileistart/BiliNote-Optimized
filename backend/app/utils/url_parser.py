import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests

from app.utils.logger import get_logger

logger = get_logger(__name__)

# 浏览器 UA：小红书 / 小宇宙都会按 UA 返回不同页面（移动端 / 桌面端），
# 短链解析与页面抓取统一用它，避免被当成爬虫直接重定向到验证页。
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# 平台 -> 允许的域名后缀（含子域）。detect_platform 是平台判定的唯一真相源，
# 其它地方（接口入参纠正、下载器选择、短链识别）都应该复用它，不要再各自维护一份。
PLATFORM_HOST_SUFFIXES = {
    "bilibili": ("bilibili.com", "b23.tv"),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "douyin": ("douyin.com", "iesdouyin.com"),
    "kuaishou": ("kuaishou.com", "chenzhongtech.com"),
    "xiaohongshu": ("xiaohongshu.com", "xhslink.com", "xhslink.cn"),
    "xiaoyuzhou": ("xiaoyuzhoufm.com", "xyzfm.link"),
}

# 需要先发一次 HTTP 重定向解析的短链域名
SHORT_LINK_HOSTS = frozenset({"b23.tv", "xhslink.com", "xhslink.cn", "xyzfm.link"})

# 小红书短链跳转时会带上这两个参数：丢了就取不到笔记（会被判成未登录 / 无权限）
_XHS_SENSITIVE_QUERY_KEYS = ("xsec_token", "xsec_source")

# 从「分享文案」里抓出真正的 http(s) 链接：
# B 站 / 抖音 / 小红书 App 的「复制分享」会把标题、口令、表情一起复制进来，
# 例如「【标题-哔哩哔哩】 https://b23.tv/VAhCjk0」或
# 「0.74 复制打开抖音，看看【xxx】... https://v.douyin.com/xxx/ :9pm 12/26 vsr:/ h@O.Kj」。
# 遇到中文/全角标点就截断，避免把后面的中文口令拼进 URL。
_TEXT_URL_RE = re.compile(r'https?://[^\s<>"\'，。；：！？（）【】《》、\u3000]+')
_TRAILING_PUNCT = ".,;:!?)]}】》'\"，。；：！？"


def extract_video_url_from_text(text: str) -> str:
    """从整段粘贴内容中提取第一个有效 http(s) 链接；没有链接时原样返回。"""
    raw = str(text or "").strip()
    if not raw:
        return ""
    match = _TEXT_URL_RE.search(raw)
    if not match:
        return raw
    return match.group(0).rstrip(_TRAILING_PUNCT)


def _host(url: str) -> str:
    try:
        return (urlparse(str(url or "").strip()).hostname or "").lower()
    except ValueError:
        return ""


def _match_host(host: str, suffix: str) -> bool:
    return host == suffix or host.endswith("." + suffix)


def detect_platform(url: str) -> Optional[str]:
    """按域名判断链接属于哪个平台；无法判断返回 None。

    只认 http(s) + 域名后缀，避免 `https://example.com/?q=douyin` 这类
    伪造链接混进平台判定。
    """
    text = str(url or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        return None
    host = _host(text)
    if not host:
        return None
    for platform, suffixes in PLATFORM_HOST_SUFFIXES.items():
        for suffix in suffixes:
            if _match_host(host, suffix):
                return platform
    return None


def _merge_short_link_query(short_url: str, final_url: str) -> str:
    """短链解析结果补全鉴权参数（xsec_token / xsec_source）。

    正常跳转的 Location 里本来就带这两个参数，但部分入口（分享卡片、插件）
    只在短链上带参数、跳转后丢弃。缺了它们小红书会返回「笔记不存在」，
    所以这里把短链上的敏感参数补回最终链接。
    """
    if not final_url:
        return final_url
    try:
        final_parsed = urlparse(final_url)
        short_query = dict(parse_qsl(urlparse(short_url).query, keep_blank_values=True))
        if not any(short_query.get(key) for key in _XHS_SENSITIVE_QUERY_KEYS):
            return final_url

        final_query = dict(parse_qsl(final_parsed.query, keep_blank_values=True))
        merged = dict(final_query)
        for key in _XHS_SENSITIVE_QUERY_KEYS:
            if short_query.get(key) and not merged.get(key):
                merged[key] = short_query[key]
        if merged == final_query:
            return final_url
        return urlunparse(final_parsed._replace(query=urlencode(merged)))
    except Exception as e:  # 参数合并失败不应该影响主流程
        logger.warning(f"短链参数合并失败，返回原始跳转地址: {e}")
        return final_url


def resolve_short_url(url: str, timeout: float = 10) -> Optional[str]:
    """解析短链，返回重定向后的真实链接（保留完整 query）。

    与小宇宙 / 小红书短链（xhslink、xyzfm.link）共用；B 站沿用
    resolve_bilibili_short_url（HEAD 请求，历史行为不改）。
    """
    try:
        response = requests.get(
            url,
            allow_redirects=True,
            timeout=timeout,
            headers={"User-Agent": BROWSER_UA},
        )
        final_url = response.url
    except requests.RequestException as e:
        logger.warning(f"解析短链失败: {e}")
        return None
    return _merge_short_link_query(url, final_url)


def extract_xiaohongshu_note_id(url: str) -> Optional[str]:
    """从小红书链接提取笔记 ID（24 位十六进制）。

    支持：
      - https://www.xiaohongshu.com/explore/{note_id}?xsec_token=...
      - https://www.xiaohongshu.com/discovery/item/{note_id}
      - https://www.xiaohongshu.com/user/profile/{uid}/{note_id}
      - https://xhslink.com/a/xxxx 、https://xhslink.cn/a/xxxx（先解析短链）
    """
    target = str(url or "").strip()
    if not target:
        return None
    if _host(target) in SHORT_LINK_HOSTS:
        # 短链先解析真实地址；解析失败就退回原文继续尝试
        resolved = resolve_short_url(target)
        if resolved:
            target = resolved

    patterns = (
        r"/explore/([0-9a-zA-Z]{16,32})",
        r"/discovery/item/([0-9a-zA-Z]{16,32})",
        r"/user/profile/[0-9a-zA-Z]+/([0-9a-zA-Z]{16,32})",
        r"[?&]noteId=([0-9a-zA-Z]{16,32})",
    )
    for pattern in patterns:
        match = re.search(pattern, target)
        if match:
            return match.group(1)
    return None


def extract_xiaoyuzhou_eid(url: str) -> Optional[str]:
    """从小宇宙链接提取单集 eid。

    支持：
      - https://www.xiaoyuzhoufm.com/episode/{eid}
      - https://xyzfm.link/xxxx（先解析短链）
    `/podcast/{pid}` 是整档播客，不是单集，返回 None。
    """
    target = str(url or "").strip()
    if not target:
        return None
    if _host(target) in SHORT_LINK_HOSTS:
        resolved = resolve_short_url(target)
        if resolved:
            target = resolved
    match = re.search(r"/episode/([0-9a-zA-Z]+)", target)
    return match.group(1) if match else None


def extract_video_id(url: str, platform: str) -> Optional[str]:
    """
    从视频链接中提取视频 ID

    :param url: 视频链接
    :param platform: 平台名（bilibili / youtube / douyin / xiaohongshu / xiaoyuzhou）
    :return: 提取到的视频 ID 或 None
    """
    if platform == "bilibili":
        # 如果是短链接，则解析真实链接
        if "b23.tv" in url:
            resolved_url = resolve_bilibili_short_url(url)
            if resolved_url:
                url = resolved_url

        # 匹配 BV号（如 BV1vc411b7Wa）
        match = re.search(r"BV([0-9A-Za-z]+)", url)
        return f"BV{match.group(1)}" if match else None

    elif platform == "youtube":
        # 匹配 v=xxxxx、youtu.be/xxxxx 或 shorts/xxxxx，ID 长度通常为 11
        match = re.search(r"(?:v=|youtu\.be/|shorts/)([0-9A-Za-z_-]{11})", url)
        return match.group(1) if match else None

    elif platform == "douyin":
        # App 分享的 v.douyin.com / iesdouyin.com 短链先解析成真实视频页，再取 ID
        target = url
        if "v.douyin.com" in target or "iesdouyin.com" in target:
            target = resolve_short_url(target) or target
        # 匹配 douyin.com/video/1234567890123456789
        match = re.search(r"/video/(\d+)", target)
        return match.group(1) if match else None

    elif platform == "xiaohongshu":
        return extract_xiaohongshu_note_id(url)

    elif platform == "xiaoyuzhou":
        return extract_xiaoyuzhou_eid(url)

    return None


def resolve_bilibili_short_url(short_url: str) -> Optional[str]:
    """
    解析哔哩哔哩短链接以获取真实视频链接

    :param short_url: Bilibili短链接（如"https://b23.tv/xxxxxx"）
    :return: 真实的视频链接或None
    """
    try:
        response = requests.head(
            short_url,
            allow_redirects=True,
            headers={"User-Agent": BROWSER_UA},
        )
        if response.url and "b23.tv" not in (urlparse(response.url).hostname or "").lower():
            return response.url
        # 部分短链服务器拒绝 HEAD，退回 GET 拿 Location
        resolved = resolve_short_url(short_url)
        return resolved
    except requests.RequestException as e:
        logger.warning(f"Error resolving short URL: {e}")
        return resolve_short_url(short_url)


def extract_bilibili_p_number(url: str) -> Optional[int]:
    """
    从 B 站分 P 视频 URL 中提取 p 参数（分 P 序号）。

    支持格式：
      - https://www.bilibili.com/video/BVxxx/?p=36
      - https://www.bilibili.com/video/BVxxx?p=5
      - https://b23.tv/xxxxx?p=10
      - https://www.bilibili.com/video/BVxxx/pN (尾缀形式)

    :param url: B 站视频链接
    :return: 分 P 序号（从 1 开始），非分 P 视频返回 None
    """
    if "b23.tv" in url:
        url = resolve_bilibili_short_url(url) or url

    # 匹配 ?p=NNN 或 &p=NNN
    match = re.search(r'[?&]p=(\d+)', url)
    if match:
        p = int(match.group(1))
        if p >= 1:
            return p

    # 匹配 /pN 尾缀形式（较少见）
    match = re.search(r'/p(\d+)(?:/?$|\?|&)', url)
    if match:
        p_val = int(match.group(1))
        if p_val >= 1:
            return p_val

    return None
