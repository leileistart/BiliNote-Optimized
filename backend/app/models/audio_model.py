from dataclasses import dataclass
from typing import Optional


@dataclass
class AudioDownloadResult:
    file_path: str               # 本地音频路径
    title: str                   # 视频标题
    duration: float              # 视频时长（秒）
    cover_url: Optional[str]     # 视频封面图
    platform: str                # 平台，如 "bilibili"
    video_id: str                # 唯一视频ID
    raw_info: dict               # yt-dlp 的原始 info 字典
    video_path: Optional[str] = None  #  新增字段：可选视频文件路径
    # 内容形态：video(视频) / audio(纯音频播客) / images(图文笔记)。
    # 给默认值保证旧缓存文件、旧下载器不受影响。
    media_type: str = "video"
    # 图文笔记的配图地址（media_type == "images" 时使用），最多 XHS_MAX_IMAGES 张
    images: Optional[list] = None

