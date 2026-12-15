"""小宇宙播客单集下载器。

小宇宙没有公开 API，单集页是 Next.js 渲染：正文里带一段
`<script id="__NEXT_DATA__">` JSON，其中 `props.pageProps.episode`
就是单集元信息（标题 / 时长 / 音频地址 / 所属播客）。

平台骨架阶段（PR-1）先占位，未实现能力抛受控异常。
"""
from typing import Optional

from app.downloaders.base import Downloader, DownloadQuality
from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult


class XiaoyuzhouDownloadError(Exception):
    """小宇宙解析 / 下载失败。task_error_code 供 NoteGenerator 映射错误三段文案。"""

    def __init__(self, message: str, task_error_code=None):
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code


class XiaoyuzhouDownloader(Downloader):
    # 纯音频节目：后续流程不下载视频、不生成截图
    media_type = "audio"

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
        raise XiaoyuzhouDownloadError("小宇宙单集解析能力尚未实现")

    def download_video(self, video_url: str, output_dir: Optional[str] = None) -> str:
        raise XiaoyuzhouDownloadError("小宇宙是纯音频节目，不支持视频下载")

    def download_subtitles(self, video_url: str, output_dir: str = None,
                           langs: list = None) -> Optional[TranscriptResult]:
        return None
