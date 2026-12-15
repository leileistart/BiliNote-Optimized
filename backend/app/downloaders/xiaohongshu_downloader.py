"""小红书下载器。

分两条通道：
- 视频笔记：复用 yt-dlp 内置的小红书 extractor 取流（PR-2 实现）
- 图文笔记：解析笔记页拿到配图，不走音视频下载（PR-4 实现）

平台骨架阶段（PR-1）先占位，未实现能力抛受控异常，保证
`SUPPORT_PLATFORM_MAP` 里 xiaohongshu 有下载器、错误可读。
"""
from typing import Optional

from app.downloaders.base import Downloader, DownloadQuality
from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult


class XiaohongshuDownloadError(Exception):
    """小红书下载 / 解析失败。task_error_code 供 NoteGenerator 映射错误三段文案。"""

    def __init__(self, message: str, task_error_code=None):
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code


class XiaohongshuDownloader(Downloader):
    # 平台产物形态：video / audio / images
    media_type = "video"

    def __init__(self):
        super().__init__()

    def download(
        self,
        video_url: str,
        output_dir: Optional[str] = None,
        quality: DownloadQuality = "fast",
        need_video: Optional[bool] = False,
        skip_download: bool = False,
    ) -> AudioDownloadResult:
        raise XiaohongshuDownloadError("小红书下载能力尚未实现")

    def download_video(self, video_url: str, output_dir: Optional[str] = None) -> str:
        raise XiaohongshuDownloadError("小红书视频下载能力尚未实现")

    def download_subtitles(self, video_url: str, output_dir: str = None,
                           langs: list = None) -> Optional[TranscriptResult]:
        return None
