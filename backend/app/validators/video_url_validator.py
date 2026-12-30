from pydantic import AnyUrl, BaseModel, field_validator
import re
from urllib.parse import urlparse

from app.utils.url_parser import extract_video_url_from_text

SUPPORTED_PLATFORMS = {
    "bilibili": r"(https?://)?(www\.)?bilibili\.com/video/[a-zA-Z0-9]+",
    "youtube": r"(https?://)?(www\.)?(youtube\.com/(watch\?v=|shorts/)|youtu\.be/)[\w\-]+",
    "douyin": "douyin",
    "kuaishou": "kuaishou"
}

# 新增平台的链接白名单：只放行「笔记 / 单集」页，整档播客页（/podcast/）也放行，
# 由下载器返回 xyz_episode_required，错误提示比「不支持该平台」更准确。
NEW_PLATFORM_PATTERNS = {
    "xiaohongshu": r"(https?://)?(www\.)?xiaohongshu\.com/(explore|discovery/item)/[0-9a-zA-Z]+",
    "xiaoyuzhou": r"(https?://)?(www\.)?xiaoyuzhoufm\.com/(episode|podcast)/[0-9a-zA-Z]+",
}

# 短链域名：先放行，真实形态由 url_parser.resolve_short_url 在下载阶段解析
SHORT_LINK_HOSTS = frozenset({"b23.tv", "xhslink.com", "xhslink.cn", "xyzfm.link"})


def is_supported_video_url(url: str) -> bool:
    url = extract_video_url_from_text(url)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()

    # 检查是否为短链接（B 站 / 小红书 / 小宇宙）
    if host in SHORT_LINK_HOSTS:
        return True

    for name, pattern in SUPPORTED_PLATFORMS.items():
        if pattern in ["douyin", "kuaishou"]:
            if pattern in url:
                return True
        else:
            if re.match(pattern, url):
                return True

    for pattern in NEW_PLATFORM_PATTERNS.values():
        if re.match(pattern, url):
            return True
    return False


class VideoRequest(BaseModel):
    url: AnyUrl
    platform: str

    @field_validator("url", mode="before")
    def extract_url_before_validation(cls, v):
        return extract_video_url_from_text(str(v))

    @field_validator("url")
    def validate_video_url(cls, v):
        if not is_supported_video_url(str(v)):
            raise ValueError("暂不支持该视频平台或链接格式无效")
        return v
