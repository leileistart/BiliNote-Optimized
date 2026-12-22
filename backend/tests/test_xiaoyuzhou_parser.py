"""小宇宙单集解析 / 音频适配的离线测试（全部打桩，不联网、不转码）。"""
import json

import pytest

from app.downloaders.xiaoyuzhou_downloader import (
    XiaoyuzhouDownloader,
    XiaoyuzhouDownloadError,
)
from app.enmus.error_code import TaskErrorCode

EID = "65f0a1b2c3d4e5f60718293a"
PODCAST_URL = "https://www.xiaoyuzhoufm.com/podcast/abc123"


class _Response:
    def __init__(self, text="", status_code=200, url="https://www.xiaoyuzhoufm.com/episode/x"):
        self.text = text
        self.status_code = status_code
        self.url = url


class _Session:
    def __init__(self, response):
        self.response = response
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1
        return self.response


def _episode_html(duration=3600.4):
    payload = {
        "props": {
            "pageProps": {
                "episode": {
                    "eid": EID,
                    "pid": "podcast-1",
                    "title": "第 12 期：聊聊长音频",
                    "description": "本期节目介绍播客制作流程。",
                    "shownotes": "00:00 开场\n10:00 正题",
                    "duration": duration,
                    "enclosure": {"url": "https://media.xyzcdn.net/audio/ep12.m4a"},
                    "podcast": {"pid": "podcast-1", "title": "示例播客"},
                }
            }
        }
    }
    return (
        '<html><head><meta property="og:title" content="示例播客 - 第 12 期"></head>'
        f'<body><script id="__NEXT_DATA__" type="application/json">{json.dumps(payload)}</script></body></html>'
    )


def test_parse_meta_from_next_data():
    meta = XiaoyuzhouDownloader._parse_meta(_episode_html(), EID)

    assert meta["eid"] == EID
    assert meta["pid"] == "podcast-1"
    assert meta["title"] == "第 12 期：聊聊长音频"
    assert abs(meta["duration"] - 3600.4) < 1   # 时长与页面一致（±1 秒）
    assert meta["audio_url"] == "https://media.xyzcdn.net/audio/ep12.m4a"
    assert meta["podcast"]["title"] == "示例播客"


def test_parse_meta_falls_back_to_og_audio():
    html = (
        '<html><head>'
        '<meta property="og:audio" content="https://media.xyzcdn.net/audio/fallback.m4a">'
        '<meta property="og:title" content="兜底标题">'
        '</head><body></body></html>'
    )

    meta = XiaoyuzhouDownloader._parse_meta(html, EID)

    assert meta["audio_url"] == "https://media.xyzcdn.net/audio/fallback.m4a"
    assert meta["title"] == "兜底标题"
    assert meta["duration"] == 0


def test_podcast_url_returns_xyz_episode_required():
    downloader = XiaoyuzhouDownloader()

    with pytest.raises(XiaoyuzhouDownloadError) as exc:
        downloader.fetch_episode_meta(PODCAST_URL)

    assert exc.value.task_error_code == TaskErrorCode.XYZ_EPISODE_REQUIRED
    assert "单集" in exc.value.message


def test_invalid_eid_page_returns_parse_failed():
    downloader = XiaoyuzhouDownloader()
    session = _Session(_Response(text="", status_code=404))

    with pytest.raises(XiaoyuzhouDownloadError) as exc:
        downloader.fetch_episode_meta(
            "https://www.xiaoyuzhoufm.com/episode/deleted-episode", session=session
        )

    assert exc.value.task_error_code == TaskErrorCode.XYZ_PARSE_FAILED
    assert "不存在" in exc.value.message


def test_skip_download_returns_metadata_only(monkeypatch, tmp_path):
    downloader = XiaoyuzhouDownloader()
    meta = downloader._parse_meta(_episode_html(), EID)
    monkeypatch.setattr(downloader, "fetch_episode_meta", lambda url, session=None: dict(meta))

    result = downloader.download(
        f"https://www.xiaoyuzhoufm.com/episode/{EID}",
        output_dir=str(tmp_path),
        skip_download=True,
    )

    assert result.media_type == "audio"
    assert result.platform == "xiaoyuzhou"
    assert result.file_path == ""
    assert result.title == "第 12 期：聊聊长音频"
    assert result.video_id == EID
    assert result.raw_info["tags"] == ["示例播客"]


def test_download_video_is_rejected():
    downloader = XiaoyuzhouDownloader()

    with pytest.raises(XiaoyuzhouDownloadError) as exc:
        downloader.download_video(f"https://www.xiaoyuzhoufm.com/episode/{EID}")

    assert exc.value.task_error_code == TaskErrorCode.VIDEO_DOWNLOAD_FAILED


def test_download_subtitles_returns_none():
    assert XiaoyuzhouDownloader().download_subtitles("any") is None
