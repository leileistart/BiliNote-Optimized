"""小红书下载器。

视频笔记复用 yt-dlp 内置的 xiaohongshu extractor 取流，Cookie 通过
Netscape 格式临时文件注入（与 B 站下载器同一套做法）。

鉴权与风控的差异点：
- 小红书几乎全量要求登录态，没有 Cookie 时会在下载前直接抛
  `xhs_cookie_required`，不会发起任何 yt-dlp 请求；
- 风控 / 登录态失效分别映射成 `xhs_risk_control` / `xhs_cookie_expired`。

图文笔记通道（`build_image_source`）见 PR-4，视频通道不解析图片。
"""
import os
import tempfile
from typing import Optional, Union

import yt_dlp

from app.downloaders.base import Downloader, DownloadQuality
from app.downloaders.xiaohongshu_helper.preflight import (
    XhsPreflightError,
    preflight,
)
from app.enmus.error_code import TaskErrorCode
from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult
from app.services.cookie_manager import CookieConfigManager
from app.utils.logger import get_logger
from app.utils.path_helper import get_data_dir
from app.utils.url_parser import BROWSER_UA, extract_xiaohongshu_note_id

logger = get_logger(__name__)

XHS_HOME = "https://www.xiaohongshu.com/"
XHS_COOKIE_DOMAIN = ".xiaohongshu.com"


class XiaohongshuDownloadError(Exception):
    """小红书下载 / 解析失败。task_error_code 供 NoteGenerator 映射错误三段文案。"""

    def __init__(self, message: str, task_error_code=TaskErrorCode.XHS_PARSE_FAILED):
        super().__init__(message)
        self.message = message
        self.task_error_code = task_error_code


class XiaohongshuDownloader(Downloader):
    # 平台产物形态：video / audio / images
    media_type = "video"

    def __init__(self):
        super().__init__()
        self._cookie_mgr = CookieConfigManager()
        self._cookie = self._cookie_mgr.get("xiaohongshu")
        self._cookiefile = self._write_netscape_cookie_file()

    # ---------------- Cookie ----------------

    def _write_netscape_cookie_file(self) -> Optional[str]:
        """把 Cookie 写成 Netscape 格式临时文件，供 yt-dlp 的 cookiefile 使用。"""
        if not self._cookie:
            logger.warning("小红书 Cookie 未配置，下载会在预检阶段失败")
            return None
        lines = ["# Netscape HTTP Cookie File\n"]
        for pair in self._cookie.split("; "):
            if "=" in pair:
                key, value = pair.split("=", 1)
                lines.append(f"{XHS_COOKIE_DOMAIN}\tTRUE\t/\tFALSE\t0\t{key}\t{value}\n")
        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False, encoding="utf-8")
        tmp.writelines(lines)
        tmp.close()
        logger.info("已生成小红书 Netscape Cookie 文件: %s (条目: %d)", tmp.name, len(lines) - 1)
        return tmp.name

    def _resolve_output_dir(self, output_dir: Optional[str]) -> str:
        if output_dir is None:
            output_dir = get_data_dir()
        if not output_dir:
            output_dir = self.cache_data
        os.makedirs(output_dir, exist_ok=True)
        return output_dir

    def _base_ydl_opts(self, output_dir: str, skip_download: bool) -> dict:
        opts: dict = {
            "outtmpl": os.path.join(output_dir, "%(id)s.%(ext)s"),
            "http_headers": {"Referer": XHS_HOME, "User-Agent": BROWSER_UA},
            # 小红书是国内站，强制直连，避免系统代理抖动导致取流失败
            "proxy": "",
            "noplaylist": True,
            "quiet": False,
        }
        if skip_download:
            # 只解析元信息时不转码，否则 yt-dlp 会找不到待转码文件而告警
            opts["skip_download"] = True
        else:
            opts["format"] = "bestaudio[ext=m4a]/bestaudio/best"
            opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "64",
                }
            ]
        if self._cookiefile:
            opts["cookiefile"] = self._cookiefile
        return opts

    # ---------------- 下载 ----------------

    def download(
        self,
        video_url: str,
        output_dir: Union[str, None] = None,
        quality: DownloadQuality = "fast",
        need_video: Optional[bool] = False,
        skip_download: bool = False,
    ) -> AudioDownloadResult:
        """下载音频（或只解析元信息）。

        :param skip_download: True 时只取标题 / 时长等元信息，不落盘文件。
        """
        output_dir = self._resolve_output_dir(output_dir)
        # 预检放在任何下载动作之前：没 Cookie / 失效 / 风控都不该发 yt-dlp 请求
        resolved_url = preflight(video_url, self._cookie)

        opts = self._base_ydl_opts(output_dir, skip_download)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(resolved_url, download=not skip_download)
        except yt_dlp.utils.DownloadError as exc:
            raise self._map_download_error(exc) from exc

        video_id = info.get("id") or extract_xiaohongshu_note_id(resolved_url) or "xiaohongshu"
        title = info.get("title") or info.get("description") or video_id
        duration = info.get("duration") or 0
        cover_url = info.get("thumbnail")
        audio_path = "" if skip_download else os.path.join(output_dir, f"{video_id}.mp3")

        return AudioDownloadResult(
            file_path=audio_path,
            title=title,
            duration=duration,
            cover_url=cover_url,
            platform="xiaohongshu",
            video_id=video_id,
            raw_info=info,
            video_path=None,
            media_type="video",
        )

    def download_video(
        self,
        video_url: str,
        output_dir: Union[str, None] = None,
    ) -> str:
        """下载视频文件（截图 / 视频理解用）。"""
        output_dir = self._resolve_output_dir(output_dir)
        resolved_url = preflight(video_url, self._cookie)
        video_id = extract_xiaohongshu_note_id(resolved_url) or "xiaohongshu"
        video_path = os.path.join(output_dir, f"{video_id}.mp4")
        if os.path.exists(video_path):
            return video_path

        opts = self._base_ydl_opts(output_dir, skip_download=True)
        opts.pop("skip_download", None)
        opts["format"] = "bv*[ext=mp4]/bestvideo+bestaudio/best"
        opts["merge_output_format"] = "mp4"
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(resolved_url, download=True)
        except yt_dlp.utils.DownloadError as exc:
            raise self._map_download_error(exc) from exc

        real_path = os.path.join(output_dir, f"{info.get('id') or video_id}.mp4")
        if os.path.exists(real_path):
            return real_path
        if not os.path.exists(video_path):
            raise XiaohongshuDownloadError(
                f"小红书视频文件未找到: {video_path}",
                TaskErrorCode.XHS_PARSE_FAILED,
            )
        return video_path

    def download_subtitles(self, video_url: str, output_dir: str = None,
                           langs: list = None) -> Optional[TranscriptResult]:
        """小红书没有可抓的字幕文件，统一走音频转写。"""
        return None

    # ---------------- 错误映射 ----------------

    @staticmethod
    def _map_download_error(exc: Exception) -> XiaohongshuDownloadError:
        raw = str(exc).lower()
        if "300031" in raw or "risk" in raw or "风控" in raw:
            return XiaohongshuDownloadError(
                f"小红书请求被风控拦截：{exc}",
                TaskErrorCode.XHS_RISK_CONTROL,
            )
        if any(token in raw for token in ("login", "登录", "cookie", "unauthorized", "401", "403")):
            return XiaohongshuDownloadError(
                f"小红书登录态失效：{exc}",
                TaskErrorCode.XHS_COOKIE_EXPIRED,
            )
        return XiaohongshuDownloadError(
            f"小红书笔记解析失败：{exc}",
            TaskErrorCode.XHS_PARSE_FAILED,
        )


__all__ = [
    "XiaohongshuDownloader",
    "XiaohongshuDownloadError",
    "XhsPreflightError",
]
