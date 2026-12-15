"""小宇宙播客单集下载器。

小宇宙没有公开 API，单集页是 Next.js 渲染：正文里带一段
`<script id="__NEXT_DATA__">` JSON，其中 `props.pageProps.episode`
就是单集元信息（eid / pid / 标题 / 时长 / 音频地址 / 所属播客）。
解析不到时退回 `og:audio` 兜底。

音频为 m4a，下载后用系统 ffmpeg 转 mp3（与其它平台保持统一的输入格式，
转写器不用再按平台分支）。

小宇宙是纯音频：`media_type = "audio"`，上限流程不下载视频、不生成截图。
"""
import json
import os
import re
import shutil
import subprocess
from typing import Optional, Union
from urllib.parse import urlparse

import requests

from app.downloaders.base import Downloader, QUALITY_MAP, DownloadQuality
from app.enmus.error_code import TaskErrorCode
from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult
from app.utils.logger import get_logger
from app.utils.path_helper import get_data_dir
from app.utils.url_parser import BROWSER_UA, extract_xiaoyuzhou_eid

logger = get_logger(__name__)

XYZ_HOME = "https://www.xiaoyuzhoufm.com"
_NEXT_DATA_RE = re.compile(
    r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S
)
_OG_AUDIO_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\']og:audio["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)
_OG_TITLE_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
    re.I,
)


class XiaoyuzhouDownloadError(Exception):
    """小宇宙解析 / 下载失败。task_error_code 供 NoteGenerator 映射错误三段文案。"""

    def __init__(self, message: str, task_error_code=TaskErrorCode.XYZ_PARSE_FAILED):
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code


class XiaoyuzhouDownloader(Downloader):
    # 纯音频节目：后续流程不下载视频、不生成截图
    media_type = "audio"

    def __init__(self):
        super().__init__()

    # ---------------- 元信息解析 ----------------

    @staticmethod
    def _is_podcast_url(url: str) -> bool:
        try:
            return "/podcast/" in (urlparse(str(url or "")).path or "")
        except ValueError:
            return False

    def fetch_episode_meta(self, video_url: str, session: Optional[requests.Session] = None) -> dict:
        """抓单集页并解析元信息；失败抛受控异常。"""
        url = str(video_url or "").strip()
        if self._is_podcast_url(url):
            raise XiaoyuzhouDownloadError(
                "小宇宙整档播客（/podcast/）不支持整档转写，请提供单集链接",
                TaskErrorCode.XYZ_EPISODE_REQUIRED,
            )

        eid = extract_xiaoyuzhou_eid(url)
        if not eid:
            raise XiaoyuzhouDownloadError(
                "链接里没有小宇宙单集 ID（eid），请确认是 /episode/ 单集链接",
                TaskErrorCode.XYZ_EPISODE_REQUIRED,
            )

        page_url = f"{XYZ_HOME}/episode/{eid}"
        http = session or requests.Session()
        resp = http.get(
            page_url,
            headers={"User-Agent": BROWSER_UA, "Referer": XYZ_HOME},
            timeout=15,
            allow_redirects=True,
        )
        status = getattr(resp, "status_code", 200)
        html = str(getattr(resp, "text", "") or "")
        if status == 404 or (status >= 400 and not html):
            raise XiaoyuzhouDownloadError(
                "小宇宙单集不存在或已下架",
                TaskErrorCode.XYZ_PARSE_FAILED,
            )

        meta = self._parse_meta(html, eid)
        if not meta.get("audio_url"):
            raise XiaoyuzhouDownloadError(
                "未能解析到小宇宙单集的音频地址，页面结构可能已变化",
                TaskErrorCode.XYZ_PARSE_FAILED,
            )
        meta["page_url"] = page_url
        logger.info(
            "小宇宙单集解析成功: eid=%s title=%s duration=%.0fs",
            meta.get("eid"), meta.get("title"), meta.get("duration") or 0,
        )
        return meta

    @staticmethod
    def _parse_meta(html: str, eid: str) -> dict:
        """从 __NEXT_DATA__ 解析单集信息，解析不到再用 og:audio 兜底。"""
        episode = XiaoyuzhouDownloader._extract_episode_node(html)
        if isinstance(episode, dict):
            enclosure = episode.get("enclosure") or {}
            podcast = episode.get("podcast") or {}
            audio_url = enclosure.get("url") if isinstance(enclosure, dict) else None
            if not audio_url:
                match = _OG_AUDIO_RE.search(html)
                audio_url = match.group(1) if match else None
            return {
                "eid": episode.get("eid") or eid,
                "pid": episode.get("pid") or (podcast.get("pid") if isinstance(podcast, dict) else None),
                "title": episode.get("title") or XiaoyuzhouDownloader._og_title(html) or eid,
                "description": episode.get("description") or "",
                "shownotes": episode.get("shownotes") or "",
                "duration": float(episode.get("duration") or 0),
                "audio_url": audio_url,
                "podcast": {
                    "pid": podcast.get("pid") if isinstance(podcast, dict) else None,
                    "title": podcast.get("title") if isinstance(podcast, dict) else None,
                },
            }

        # 兜底：页面里没有 __NEXT_DATA__ 时至少拿到 og:audio + og:title
        match = _OG_AUDIO_RE.search(html)
        if match:
            return {
                "eid": eid,
                "pid": None,
                "title": XiaoyuzhouDownloader._og_title(html) or eid,
                "description": "",
                "shownotes": "",
                "duration": 0.0,
                "audio_url": match.group(1),
                "podcast": {"pid": None, "title": None},
            }
        return {}

    @staticmethod
    def _extract_episode_node(html: str) -> Optional[dict]:
        match = _NEXT_DATA_RE.search(html)
        if not match:
            return None
        try:
            data = json.loads(match.group(1))
        except (json.JSONDecodeError, TypeError):
            return None
        page_props = ((data or {}).get("props") or {}).get("pageProps") or {}
        episode = page_props.get("episode")
        if isinstance(episode, dict) and episode:
            return episode
        # 兜底：递归找第一个带 eid + enclosure 的节点（页面结构变动时不至于直接失败）
        return XiaoyuzhouDownloader._find_episode(data)

    @staticmethod
    def _find_episode(node, depth: int = 0) -> Optional[dict]:
        if depth > 6 or not isinstance(node, dict):
            return None
        if node.get("eid") and isinstance(node.get("enclosure"), dict):
            return node
        for value in node.values():
            found = XiaoyuzhouDownloader._find_episode(value, depth + 1)
            if found:
                return found
        return None

    @staticmethod
    def _og_title(html: str) -> Optional[str]:
        match = _OG_TITLE_RE.search(html)
        return match.group(1).strip() if match else None

    # ---------------- 下载 ----------------

    def download(
        self,
        video_url: str,
        output_dir: Union[str, None] = None,
        quality: DownloadQuality = "fast",
        need_video: Optional[bool] = False,
        skip_download: bool = False,
    ) -> AudioDownloadResult:
        """解析单集并下载音频；skip_download=True 时只返回元信息。"""
        if output_dir is None:
            output_dir = get_data_dir()
        if not output_dir:
            output_dir = self.cache_data
        os.makedirs(output_dir, exist_ok=True)

        meta = self.fetch_episode_meta(video_url)
        eid = meta.get("eid") or "xiaoyuzhou"
        file_path = ""
        if not skip_download:
            m4a_path = os.path.join(output_dir, f"{eid}.m4a")
            mp3_path = os.path.join(output_dir, f"{eid}.mp3")
            if not os.path.exists(mp3_path):
                self._download_audio_file(meta["audio_url"], m4a_path)
                self._convert_to_mp3(m4a_path, mp3_path, quality)
                try:
                    os.remove(m4a_path)
                except OSError:
                    pass
            file_path = mp3_path

        podcast_title = (meta.get("podcast") or {}).get("title")
        tags = [podcast_title] if podcast_title else []
        return AudioDownloadResult(
            file_path=file_path,
            title=meta.get("title") or eid,
            duration=meta.get("duration") or 0,
            cover_url=None,
            platform="xiaoyuzhou",
            video_id=meta.get("eid") or eid,
            raw_info={
                "tags": tags,
                "description": meta.get("description") or "",
                "shownotes": meta.get("shownotes") or "",
                "podcast": meta.get("podcast") or {},
                "audio_url": meta.get("audio_url"),
                "webpage_url": meta.get("page_url") or f"{XYZ_HOME}/episode/{eid}",
            },
            video_path=None,
            media_type="audio",
        )

    def download_video(self, video_url: str, output_dir: Union[str, None] = None) -> str:
        """小宇宙是纯音频节目，没有视频可下。"""
        raise XiaoyuzhouDownloadError(
            "小宇宙是纯音频节目，不支持视频下载与截图",
            TaskErrorCode.VIDEO_DOWNLOAD_FAILED,
        )

    def download_subtitles(self, video_url: str, output_dir: str = None,
                           langs: list = None) -> Optional[TranscriptResult]:
        """小宇宙不提供字幕文件，统一走音频转写。"""
        return None

    # ---------------- 文件处理 ----------------

    @staticmethod
    def _download_audio_file(audio_url: str, target_path: str) -> None:
        try:
            with requests.get(
                audio_url,
                headers={"User-Agent": BROWSER_UA, "Referer": XYZ_HOME},
                stream=True,
                timeout=60,
            ) as resp:
                resp.raise_for_status()
                with open(target_path, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=1024 * 256):
                        if chunk:
                            f.write(chunk)
        except requests.RequestException as exc:
            raise XiaoyuzhouDownloadError(
                f"小宇宙音频下载失败：{exc}",
                TaskErrorCode.AUDIO_DOWNLOAD_FAILED,
            ) from exc

    @staticmethod
    def _ffmpeg_bin() -> str:
        configured = os.getenv("FFMPEG_BIN_PATH")
        if configured:
            candidate = configured
            if os.path.isdir(configured):
                for name in ("ffmpeg", "ffmpeg.exe"):
                    if os.path.exists(os.path.join(configured, name)):
                        candidate = os.path.join(configured, name)
                        break
            if os.path.exists(candidate):
                return candidate
        return shutil.which("ffmpeg") or "ffmpeg"

    def _convert_to_mp3(self, source: str, target: str, quality: DownloadQuality) -> None:
        bitrate = QUALITY_MAP.get(
            quality.value if hasattr(quality, "value") else str(quality), "64"
        )
        command = [
            self._ffmpeg_bin(),
            "-y",
            "-i", source,
            "-vn",
            "-codec:a", "libmp3lame",
            "-b:a", f"{bitrate}k",
            target,
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True)
        except (FileNotFoundError, OSError) as exc:
            raise XiaoyuzhouDownloadError(
                "未找到 ffmpeg，无法把小宇宙音频转成 mp3；请安装 ffmpeg 或配置 FFMPEG_BIN_PATH",
                TaskErrorCode.AUDIO_DOWNLOAD_FAILED,
            ) from exc
        if result.returncode != 0 or not os.path.exists(target):
            raise XiaoyuzhouDownloadError(
                f"小宇宙音频转码失败：{result.stderr[-500:]}",
                TaskErrorCode.AUDIO_DOWNLOAD_FAILED,
            )
        logger.info("小宇宙音频已转码: %s (%s kbps)", target, bitrate)
