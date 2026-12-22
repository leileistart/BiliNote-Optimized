"""小红书图文通道的离线测试：不下载、不转写、产物为「正文 + 配图」。"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.models.audio_model import AudioDownloadResult
from app.routers import note as note_router
from app.services import note as note_service
from app.services.note import NoteGenerator


class FakeImageDownloader:
    """只实现图文通道需要的方法；视频/音频下载被调用即失败。"""

    media_type = "video"

    def __init__(self, images=None, video_note=False):
        self.calls = []
        self._images = images if images is not None else [
            "https://sns-img.xhscdn.com/a.jpg",
            "https://sns-img.xhscdn.com/b.jpg",
        ]
        self._video_note = video_note

    def build_image_source(self, url, explicit=False):
        self.calls.append("build_image_source")
        if self._video_note:
            return None
        return AudioDownloadResult(
            file_path="",
            title="一篇图文笔记",
            duration=0,
            cover_url=self._images[0] if self._images else None,
            platform="xiaohongshu",
            video_id="note-1",
            raw_info={"description": "第一段正文\n第二段正文", "tags": [], "images_truncated": 0},
            video_path=None,
            media_type="images",
            images=list(self._images),
        )

    def download_subtitles(self, *args, **kwargs):
        self.calls.append("download_subtitles")
        return None

    def download(self, **kwargs):
        self.calls.append("download")
        if not self._video_note:
            raise AssertionError("图文通道不应下载音频 / 视频")
        return AudioDownloadResult(
            file_path="",
            title="视频笔记",
            duration=30,
            cover_url=None,
            platform="xiaohongshu",
            video_id="note-1",
            raw_info={"tags": []},
            video_path=None,
            media_type="video",
        )

    def download_video(self, *args, **kwargs):
        self.calls.append("download_video")
        raise AssertionError("图文通道不应下载视频")


class FakeGPT:
    model = "fake-model"

    def __init__(self):
        self.sources = []

    def summarize(self, source, on_chunk=None):
        self.sources.append(source)
        return "## 笔记标题\n\n*Content-[00:00] 这是正文 *Screenshot-[00:05]"


def _make_generator(downloader, gpt):
    generator = NoteGenerator.__new__(NoteGenerator)
    generator.model_size = "tiny"
    generator.device = None
    generator.transcriber_type = "fast-whisper"
    generator.transcriber = None
    generator.video_path = None
    generator.video_img_urls = []
    generator._get_downloader = lambda platform: downloader
    generator._get_gpt = lambda model_name, provider_id: gpt
    return generator


def test_images_branch_skips_media_and_transcript():
    downloader = FakeImageDownloader()
    gpt = FakeGPT()
    generator = _make_generator(downloader, gpt)

    result = generator.generate(
        video_url="https://www.xiaohongshu.com/explore/65f0a1b2c3d4e5f60718293a?xsec_token=AB",
        platform="xiaohongshu",
        task_id="t-images-1",
        model_name="fake-model",
        provider_id="p1",
        _format=["link", "screenshot"],
        screenshot=True,
        note_type="images",
    )

    assert result is not None
    assert result.audio_meta.media_type == "images"
    assert downloader.calls == ["build_image_source"]      # 没有下载、没有字幕、没有转写
    assert result.transcript.segments                     # segments 非空
    assert "![配图 1](/api/image_proxy?url=" in result.markdown
    assert "*Screenshot-" not in result.markdown           # 图文产物没有截图占位
    assert "*Content-" not in result.markdown
    assert "[00:00]" in result.markdown                    # 时间戳退化为纯文本
    assert gpt.sources[0].note_type == "images"
    assert gpt.sources[0]._format == []                    # 不向模型要 link/screenshot 标记


def test_images_branch_without_images_degrades_to_text():
    downloader = FakeImageDownloader(images=[])
    gpt = FakeGPT()
    generator = _make_generator(downloader, gpt)

    result = generator.generate(
        video_url="https://www.xiaohongshu.com/explore/65f0a1b2c3d4e5f60718293a",
        platform="xiaohongshu",
        task_id="t-images-2",
        model_name="fake-model",
        provider_id="p1",
        note_type="images",
    )

    assert result is not None
    assert result.audio_meta.media_type == "images"
    assert "## 配图" not in result.markdown      # 0 图不上空标题
    assert "笔记标题" in result.markdown


def test_auto_mode_falls_back_to_video_note():
    downloader = FakeImageDownloader(video_note=True)
    gpt = FakeGPT()
    generator = _make_generator(downloader, gpt)

    # 预置转写缓存，避免走转写器
    note_service.NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = note_service.NOTE_OUTPUT_DIR / "t-images-3_transcript.json"
    cache.write_text(
        json.dumps(
            {
                "language": "zh",
                "full_text": "视频内容",
                "segments": [{"start": 0, "end": 5, "text": "视频内容"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = generator.generate(
        video_url="https://www.xiaohongshu.com/explore/65f0a1b2c3d4e5f60718293a",
        platform="xiaohongshu",
        task_id="t-images-3",
        model_name="fake-model",
        provider_id="p1",
    )

    assert result is not None
    assert result.audio_meta.media_type == "video"
    assert "download" in downloader.calls


def test_task_payload_includes_media_type():
    payload = note_router._task_payload(
        {"status": "SUCCESS", "media_type": "images"}, "t1", "SUCCESS"
    )
    assert payload["media_type"] == "images"

    default_payload = note_router._task_payload({"status": "SUCCESS"}, "t1", "SUCCESS")
    assert default_payload["media_type"] == "video"


@pytest.mark.parametrize(
    "url, allowed",
    [
        ("https://sns-img.xhscdn.com/a.jpg", True),
        ("https://image.xyzcdn.net/a.jpg", True),
        ("https://i0.hdslb.com/bfs/a.jpg", True),
        ("https://evil.example.com/a.jpg", False),
        ("file:///etc/passwd", False),
    ],
)
def test_image_proxy_whitelist(url, allowed):
    if allowed:
        assert note_router.get_image_proxy_referer(url)
    else:
        assert note_router.get_image_proxy_referer(url) is None


def test_image_proxy_endpoint_rejects_unlisted_host():
    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    client = TestClient(app)

    response = client.get("/api/image_proxy", params={"url": "https://evil.example.com/a.jpg"})
    assert response.status_code == 403


class _NoopGenerator:
    """只用于 /generate_note 入队阶段：不真正下载 / 转写。"""

    def _update_status(self, *args, **kwargs):
        return None

    def generate(self, *args, **kwargs):
        return None


def _note_request(**overrides):
    body = {
        "video_url": "https://www.xiaohongshu.com/explore/65f0a1b2c3d4e5f60718293a?xsec_token=AB",
        "platform": "bilibili",   # 客户端故意传错，应由服务端按 URL 纠正
        "quality": "medium",
        "model_name": "fake-model",
        "provider_id": "p1",
        "prefetched_transcript": {
            "language": "zh",
            "full_text": "内容",
            "segments": [{"start": 0, "end": 1, "text": "内容"}],
        },
    }
    body.update(overrides)
    return body


def test_generate_note_corrects_client_platform(monkeypatch):
    from app.db import task_dao

    monkeypatch.setattr(note_router, "NoteGenerator", lambda: _NoopGenerator())
    monkeypatch.setattr(note_router, "run_note_task", lambda *args, **kwargs: None)

    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    client = TestClient(app)

    body = client.post("/api/generate_note", json=_note_request()).json()
    assert body["code"] == 0

    task = task_dao.get_task(body["data"]["task_id"])
    assert task["platform"] == "xiaohongshu"   # 以 URL 识别结果为准


def test_generate_note_rejects_images_mode_on_other_platforms(monkeypatch):
    monkeypatch.setattr(note_router, "NoteGenerator", lambda: _NoopGenerator())
    monkeypatch.setattr(note_router, "run_note_task", lambda *args, **kwargs: None)

    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    client = TestClient(app)

    body = client.post(
        "/api/generate_note",
        json=_note_request(
            video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            platform="youtube",
            note_type="images",
        ),
    ).json()

    assert body["code"] == 300101
    assert "图文" in body["msg"]
