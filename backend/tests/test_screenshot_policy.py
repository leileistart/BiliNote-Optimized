"""原片截图：配额、模型降级与长视频章节插图的离线测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.gpt.model_capabilities import supports_image_input
from app.gpt.prompt_builder import generate_base_prompt
from app.gpt.screenshot_policy import (
    enforce_screenshot_limit,
    screenshot_quota_per_chapter,
    screenshot_total_limit,
)
from app.models.audio_model import AudioDownloadResult
from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.services import note as note_service


def _transcript(duration: float = 600.0) -> TranscriptResult:
    return TranscriptResult(
        language="zh",
        full_text="第一步打开界面。第二步点击保存。",
        segments=[
            TranscriptSegment(start=0, end=5, text="第一步打开界面"),
            TranscriptSegment(start=5, end=10, text="第二步点击保存"),
        ],
    )


class FakeDownloader:
    media_type = "video"

    def __init__(self, tmp_path: Path):
        self.tmp_path = tmp_path
        self.calls: list[str] = []

    def download_subtitles(self, *args, **kwargs):
        self.calls.append("subtitles")
        return None

    def download(self, **kwargs):
        self.calls.append("download")
        return AudioDownloadResult(
            file_path=str(self.tmp_path / "audio.mp3"),
            title="教程视频",
            duration=600,
            cover_url=None,
            platform="bilibili",
            video_id="v1",
            raw_info={},
            media_type="video",
        )

    def download_video(self, *args, **kwargs):
        self.calls.append("download_video")
        return str(self.tmp_path / "video.mp4")


class FakeGPT:
    def __init__(self, model: str, markdown: str):
        self.model = model
        self.markdown = markdown
        self.sources = []

    def summarize(self, source, on_chunk=None):
        self.sources.append(source)
        return self.markdown


def _make_generator(downloader, gpt):
    generator = note_service.NoteGenerator.__new__(note_service.NoteGenerator)
    generator.model_size = "tiny"
    generator.device = None
    generator.transcriber_type = "fast-whisper"
    generator.transcriber = None
    generator.video_path = None
    generator.video_img_urls = []
    generator._run_token = None
    generator._task_id = None
    generator._long_video_degradation = None
    generator._get_downloader = lambda platform: downloader
    generator._get_gpt = lambda model_name, provider_id: gpt
    return generator


def _write_transcript_cache(note_dir: Path, task_id: str) -> None:
    note_dir.mkdir(parents=True, exist_ok=True)
    (note_dir / f"{task_id}_transcript.json").write_text(
        json.dumps(
            {
                "language": "zh",
                "full_text": "第一步打开界面。第二步点击保存。",
                "segments": [
                    {"start": 0, "end": 5, "text": "第一步打开界面"},
                    {"start": 5, "end": 10, "text": "第二步点击保存"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_quota_matrix_and_prompt_are_consistent():
    assert screenshot_quota_per_chapter("tutorial", "brief") == 0
    assert screenshot_quota_per_chapter("tutorial", "standard") == 2
    assert screenshot_quota_per_chapter("tutorial", "deep") == 3
    assert screenshot_total_limit("tutorial", "deep", chapter_count=1) == 3
    assert screenshot_total_limit("tutorial", "deep", chapter_count=99) == 12

    deep_prompt = generate_base_prompt(
        title="教程",
        segment_text="00:00 - 内容",
        tags=None,
        _format=["screenshot"],
        note_style_type="tutorial",
        note_depth="deep",
    )
    brief_prompt = generate_base_prompt(
        title="教程",
        segment_text="00:00 - 内容",
        tags=None,
        _format=["screenshot"],
        note_style_type="tutorial",
        note_depth="brief",
    )
    assert "本轮生效上限 **3 张**" in deep_prompt
    assert "本轮生效上限 **0 张**" not in deep_prompt
    assert "配额为 **0 张**" in brief_prompt
    assert "本轮生效上限" not in brief_prompt


def test_enforce_screenshot_limit_trims_extra_markers():
    markdown = "A *Screenshot-[00:01] B *Screenshot-[00:02] C *Screenshot-[00:03]"

    trimmed = enforce_screenshot_limit(markdown, 2)

    assert "*Screenshot-[00:01]" in trimmed
    assert "*Screenshot-[00:02]" in trimmed
    assert "*Screenshot-[00:03]" not in trimmed
    assert enforce_screenshot_limit(markdown, 0).strip() == "A  B  C"


def test_hour_long_video_markers_are_parsed_without_truncation():
    from app.utils.screenshot_marker import extract_screenshot_timestamps

    matches = extract_screenshot_timestamps(
        "A *Screenshot-[1:02:03]* B *Screenshot-00:05"
    )

    assert [seconds for _, seconds in matches] == [3723, 5]
    assert enforce_screenshot_limit("A *Screenshot-[1:02:03]* B", 0).strip() == "A  B"


def test_model_capability_known_text_and_vision_models():
    assert supports_image_input("deepseek-chat") is False
    assert supports_image_input("deepseek-reasoner") is False
    assert supports_image_input("qwen-turbo") is False
    assert supports_image_input("gpt-4o-mini") is True
    assert supports_image_input("gemini-2.5-pro") is True
    assert supports_image_input("qwen2.5-vl-72b") is True


def test_non_vision_model_degrades_without_download_or_failure(monkeypatch, isolated_env, tmp_path):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    _write_transcript_cache(isolated_env, "t-degrade")
    downloader = FakeDownloader(tmp_path)
    gpt = FakeGPT(
        "deepseek-chat",
        "## 教程\n\n第一步打开界面 *Screenshot-[00:01]",
    )
    generator = _make_generator(downloader, gpt)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="t-degrade",
        model_name="deepseek-chat",
        provider_id="p1",
        _format=["screenshot"],
        screenshot=True,
        video_understanding=True,
        note_style_type="tutorial",
        note_depth="deep",
    )

    assert result is not None
    assert "截图已跳过" in result.markdown
    assert "视频理解已跳过" in result.markdown
    assert "deepseek-chat" in result.markdown
    assert "*Screenshot-" not in result.markdown
    assert "download_video" not in downloader.calls


def test_tutorial_screenshot_generates_images_and_respects_quota(monkeypatch, isolated_env, tmp_path):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    monkeypatch.setattr(note_service, "IMAGE_OUTPUT_DIR", str(tmp_path / "screenshots"))
    _write_transcript_cache(isolated_env, "t-shot")
    downloader = FakeDownloader(tmp_path)
    gpt = FakeGPT(
        "gpt-4o",
        "## 教程\n\n"
        "*Screenshot-[00:01]*\n"
        "*Screenshot-[00:02]*\n"
        "*Screenshot-[00:03]*\n"
        "*Screenshot-[00:04]*",
    )
    generator = _make_generator(downloader, gpt)

    def fake_generate_screenshot(video_path, output_dir, timestamp, index, task_id=None):
        target = Path(output_dir) / str(task_id) / f"screenshot_{index:03}.jpg"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"jpg")
        return str(target)

    monkeypatch.setattr(note_service, "generate_screenshot", fake_generate_screenshot)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="t-shot",
        model_name="gpt-4o",
        provider_id="p1",
        _format=["screenshot"],
        screenshot=True,
        note_style_type="tutorial",
        note_depth="deep",
    )

    assert result is not None
    assert "download_video" in downloader.calls
    # tutorial/deep 短视频配额 3 张：第 4 个标记被程序截断
    assert result.markdown.count("![](") == 3
    assert "*Screenshot-" not in result.markdown


def test_brief_depth_has_no_screenshot_and_no_video_download(monkeypatch, isolated_env, tmp_path):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    _write_transcript_cache(isolated_env, "t-brief")
    downloader = FakeDownloader(tmp_path)
    gpt = FakeGPT("gpt-4o", "## 精简\n\n只有一句话 *Screenshot-[00:01]")
    generator = _make_generator(downloader, gpt)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="t-brief",
        model_name="gpt-4o",
        provider_id="p1",
        _format=["screenshot"],
        screenshot=True,
        note_style_type="tutorial",
        note_depth="brief",
    )

    assert result is not None
    assert "download_video" not in downloader.calls
    assert "*Screenshot-" not in result.markdown
    assert "![](" not in result.markdown
