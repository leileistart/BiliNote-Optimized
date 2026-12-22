"""小红书下载器。

视频笔记复用 yt-dlp 内置的 xiaohongshu extractor 取流，Cookie 通过
Netscape 格式临时文件注入（与 B 站下载器同一套做法）。

鉴权与风控的差异点：
- 小红书几乎全量要求登录态，没有 Cookie 时会在下载前直接抛
  `xhs_cookie_required`，不会发起任何 yt-dlp 请求；
- 风控 / 登录态失效分别映射成 `xhs_risk_control` / `xhs_cookie_expired`。

图文笔记通道（`build_image_source`）见 PR-4，视频通道不解析图片。
"""
import json
import os
import re
import tempfile
from typing import Optional, Union


import yt_dlp

from app.downloaders.base import Downloader, DownloadQuality
from app.downloaders.xiaohongshu_helper.preflight import (
    XhsPreflightError,
    check_note_detail,
    fetch_note_page,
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
# 图文笔记最多保留的配图数量（超出截断，并在笔记末尾注明）
XHS_MAX_IMAGES = int(os.getenv("XHS_MAX_IMAGES", "9"))

_INITIAL_STATE_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*", re.S)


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

    # ---------------- 图文通道 ----------------

    def build_image_source(self, video_url: str, explicit: bool = False) -> Optional[AudioDownloadResult]:
        """解析图文笔记，返回 images 形态的元信息。

        :param explicit: 客户端明确指定了「图文」模式。
            为 False（自动识别）时，若该笔记其实是视频笔记则返回 None，
            交给视频通道下载；为 True 时直接报错提示改成视频模式。
        :return: AudioDownloadResult(media_type="images") 或 None
        """
        _final_url, html = fetch_note_page(video_url, self._cookie)
        note = self._parse_note(html)
        check_note_detail(note)

        if self._is_video_note(note):
            if explicit:
                raise XiaohongshuDownloadError(
                    "该链接是视频笔记，请把「内容形态」切换为视频后重试",
                    TaskErrorCode.XHS_PARSE_FAILED,
                )
            return None

        note_id = note.get("noteId") or extract_xiaohongshu_note_id(video_url) or "xiaohongshu"
        desc = str(note.get("desc") or "").strip()
        title = str(note.get("title") or "").strip() or self._title_from_desc(desc) or note_id

        all_images = self._extract_images(note)
        images = all_images[:XHS_MAX_IMAGES]
        truncated = max(0, len(all_images) - len(images))
        if truncated:
            logger.info(
                "小红书图文共 %d 张，按 XHS_MAX_IMAGES=%d 截断（丢弃 %d 张）",
                len(all_images), XHS_MAX_IMAGES, truncated,
            )

        return AudioDownloadResult(
            file_path="",
            title=title,
            duration=0,
            cover_url=images[0] if images else None,
            platform="xiaohongshu",
            video_id=note_id,
            raw_info={
                "tags": ["小红书图文"],
                "description": desc,
                "images_truncated": truncated,
                "images_total": len(all_images),
                "webpage_url": self._canonical_url(note_id),
            },
            video_path=None,
            media_type="images",
            images=images,
        )

    @staticmethod
    def _canonical_url(note_id: str) -> str:
        return f"{XHS_HOME}explore/{note_id}"

    @staticmethod
    def _title_from_desc(desc: str) -> Optional[str]:
        for line in (desc or "").splitlines():
            text = line.strip().lstrip("#").strip()
            if text:
                return text[:60]
        return None

    @staticmethod
    def _is_video_note(note: dict) -> bool:
        return str(note.get("type") or "").lower() == "video" or bool(note.get("video"))

    @staticmethod
    def _extract_images(note: dict) -> list:
        urls = []
        for item in note.get("imageList") or []:
            if not isinstance(item, dict):
                continue
            url = item.get("urlDefault") or item.get("url") or item.get("urlPre")
            if not url:
                info_list = item.get("infoList") or []
                if info_list and isinstance(info_list[0], dict):
                    url = info_list[0].get("url")
            if url:
                urls.append(url)
        return urls

    @staticmethod
    def _parse_note(html: str) -> Optional[dict]:
        """从页面里取出笔记详情节点。

        优先 `window.__INITIAL_STATE__.note.noteDetailMap`；页面结构变动时
        退回递归查找「带 imageList / desc 的 note 节点」。
        """
        state = XiaohongshuDownloader._extract_initial_state(html)
        note_map = (((state or {}).get("note") or {}).get("noteDetailMap")
                    or (state or {}).get("noteDetailMap")
                    or {})
        if isinstance(note_map, dict) and note_map:
            for entry in note_map.values():
                note = entry.get("note") if isinstance(entry, dict) else None
                if isinstance(note, dict) and note:
                    return note
        return XiaohongshuDownloader._find_note_node(state)

    @staticmethod
    def _extract_initial_state(html: str) -> Optional[dict]:
        match = _INITIAL_STATE_RE.search(html or "")
        if not match:
            return None
        raw = XiaohongshuDownloader._balanced_json(html, match.end())
        if not raw:
            return None
        # 页面里的 JS 字面量会带 undefined，JSON 不接受
        raw = re.sub(r"\bundefined\b", "null", raw)
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    @staticmethod
    def _balanced_json(text: str, start: int, limit: int = 4_000_000) -> Optional[str]:
        """从 start 位置开始做括号配平，截出完整的 JSON 对象字符串。"""
        depth = 0
        in_str = False
        escape = False
        for idx in range(start, min(len(text), start + limit)):
            ch = text[idx]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:idx + 1]
        return None

    @staticmethod
    def _find_note_node(node, depth: int = 0) -> Optional[dict]:
        if depth > 9 or not isinstance(node, dict):
            return None
        if ("imageList" in node or "desc" in node) and ("noteId" in node or "title" in node):
            return node
        for value in node.values():
            found = XiaohongshuDownloader._find_note_node(value, depth + 1)
            if found:
                return found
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
