"""纯音频（小宇宙）通道与转写引擎容量预检的离线测试。"""
import json

import pytest

from app.enmus.error_code import TaskErrorCode
from app.exceptions.note import AudioEngineLimitError
from app.models.audio_model import AudioDownloadResult
from app.services import note as note_service
from app.services.note import NoteGenerator

EID = "65f0a1b2c3d4e5f60718293a"


class FakeAudioDownloader:
    media_type = "audio"

    def __init__(self):
        self.calls = []

    def download_subtitles(self, *args, **kwargs):
        self.calls.append("download_subtitles")
        return None

    def download(self, **kwargs):
        self.calls.append("download")
        return AudioDownloadResult(
            file_path="/tmp/xyz_episode.mp3",
            title="第 12 期：聊聊长音频",
            duration=120,
            cover_url=None,
            platform="xiaoyuzhou",
            video_id=EID,
            raw_info={"tags": ["示例播客"], "description": "节目简介"},
            video_path=None,
            media_type="audio",
        )

    def download_video(self, *args, **kwargs):
        self.calls.append("download_video")
        raise AssertionError("纯音频内容不应下载视频")


class FakeGPT:
    model = "fake-model"

    def summarize(self, source, on_chunk=None):
        return "## 节目要点\n\n*Content-[00:01] 开场白 *Screenshot-[00:02]"


def _make_generator(downloader, gpt, transcriber_type="fast-whisper"):
    generator = NoteGenerator.__new__(NoteGenerator)
    generator.model_size = "tiny"
    generator.device = None
    generator.transcriber_type = transcriber_type
    generator.transcriber = None
    generator.video_path = None
    generator.video_img_urls = []
    generator._get_downloader = lambda platform: downloader
    generator._get_gpt = lambda model_name, provider_id: gpt
    return generator


def _write_transcript_cache(task_id):
    note_service.NOTE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = note_service.NOTE_OUTPUT_DIR / f"{task_id}_transcript.json"
    cache.write_text(
        json.dumps(
            {
                "language": "zh",
                "full_text": "开场白 正题",
                "segments": [
                    {"start": 0, "end": 1, "text": "开场白"},
                    {"start": 60, "end": 61, "text": "正题"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_audio_media_type_skips_video_and_screenshots():
    downloader = FakeAudioDownloader()
    generator = _make_generator(downloader, FakeGPT())
    _write_transcript_cache("t-audio-1")

    result = generator.generate(
        video_url=f"https://www.xiaoyuzhoufm.com/episode/{EID}",
        platform="xiaoyuzhou",
        task_id="t-audio-1",
        model_name="fake-model",
        provider_id="p1",
        _format=["screenshot", "link"],
        screenshot=True,
        video_understanding=True,
    )

    assert result is not None
    assert result.audio_meta.media_type == "audio"
    assert "download_video" not in downloader.calls      # 全程不下载视频
    assert "![](" not in result.markdown                  # 没有截图产物
    # 小宇宙只输出纯文本时间戳，不生成带 t= 的伪跳转链接
    assert "[00:01]" in result.markdown
    assert "t=" not in result.markdown


def test_groq_audio_too_long_for_engine():
    generator = _make_generator(FakeAudioDownloader(), FakeGPT(), transcriber_type="groq")

    with pytest.raises(AudioEngineLimitError) as exc:
        generator._ensure_transcriber_capacity("", duration=3600)  # 60 分钟

    assert exc.value.task_error_code == TaskErrorCode.AUDIO_TOO_LONG_FOR_ENGINE
    assert NoteGenerator._classify_exception(exc.value) == TaskErrorCode.AUDIO_TOO_LONG_FOR_ENGINE

    # 20 分钟远低于 18MB 估算上限，不应拦截
    generator._ensure_transcriber_capacity("", duration=1200)


def test_non_groq_engine_is_not_limited():
    generator = _make_generator(FakeAudioDownloader(), FakeGPT(), transcriber_type="fast-whisper")
    generator._ensure_transcriber_capacity("", duration=3 * 3600)


def test_audio_engine_limit_error_exposes_chinese_suggestion():
    title, detail, suggestion = TaskErrorCode.description(
        TaskErrorCode.AUDIO_TOO_LONG_FOR_ENGINE
    )
    assert "音频" in title
    assert "本地 Whisper" in suggestion
    assert detail
