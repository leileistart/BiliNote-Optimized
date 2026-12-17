"""任务生命周期与存储 P0 的离线测试（不触网、不启用真实转写 / LLM）。"""
import json
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import task_dao
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import TaskStatus
from app.models.audio_model import AudioDownloadResult
from app.models.notes_model import NoteResult
from app.models.transcriber_model import TranscriptResult, TranscriptSegment
from app.routers import note as note_router
from app.routers import tasks as tasks_router
from app.services import note as note_service
from app.services.task_run_registry import task_run_registry
from app.services.task_storage import cleanup_task
from app.utils import video_helper


def _params(**overrides):
    params = {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
    }
    params.update(overrides)
    return params


def _transcript(text="内容"):
    return TranscriptResult(
        language="zh",
        full_text=text,
        segments=[TranscriptSegment(start=0, end=5, text=text)],
    )


def _audio(file_path=""):
    return AudioDownloadResult(
        file_path=file_path,
        title="测试视频",
        duration=10,
        cover_url=None,
        platform="bilibili",
        video_id="v1",
        raw_info={},
        media_type="video",
    )


class FakeDownloader:
    media_type = "video"

    def __init__(self, audio_file: Path | None = None):
        self.calls = []
        self.audio_file = audio_file

    def download_subtitles(self, *args, **kwargs):
        self.calls.append("subtitles")
        return None

    def download(self, video_url=None, quality=None, output_dir=None, need_video=False, skip_download=False):
        self.calls.append("download")
        if self.audio_file is not None:
            self.audio_file.write_bytes(b"audio")
            return _audio(str(self.audio_file))
        return _audio("")


class FakeGPT:
    model = "fake-model"

    def summarize(self, source, on_chunk=None):
        return "## 标题\n\n正文"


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
    generator._get_downloader = lambda platform: downloader
    generator._get_gpt = lambda model_name, provider_id: gpt
    return generator


def _write_cache(note_dir: Path, task_id: str, **kwargs):
    cache = note_dir / f"{task_id}_transcript.json"
    payload = {
        "language": "zh",
        "full_text": "缓存内容",
        "segments": [{"start": 0, "end": 5, "text": "缓存内容"}],
    }
    payload.update(kwargs)
    cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return cache


# ---------------- 1. 任务级互斥 ----------------


def test_concurrent_retry_runs_only_one_instance(monkeypatch):
    task_dao.create_task("t-concurrent", "bv1", "bilibili", params=_params())
    task_run_registry.reset()

    counter = {"calls": 0}
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    class SlowGenerator:
        def generate(self, **kwargs):
            with lock:
                counter["calls"] += 1
            time.sleep(0.25)
            return NoteResult(markdown="# ok", transcript=_transcript(), audio_meta=_audio())

    monkeypatch.setattr(note_router, "NoteGenerator", lambda: SlowGenerator())

    def worker():
        barrier.wait()
        note_router.run_note_task(
            "t-concurrent",
            "https://www.bilibili.com/video/BV1xx411c7mD",
            "bilibili",
            "medium",
            model_name="m",
            provider_id="p",
        )

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    task_run_registry.reset()

    assert counter["calls"] == 1


def test_old_instance_cannot_overwrite_new_status(isolated_env, monkeypatch):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    first = task_run_registry.try_acquire("t-old")
    assert first
    old_generator = _make_generator(FakeDownloader(), FakeGPT())
    old_generator._run_token = first
    old_generator._update_status("t-old", TaskStatus.PENDING)

    task_run_registry.release("t-old", first)
    second = task_run_registry.try_acquire("t-old")
    assert second and second != first

    # 旧实例醒来后继续写状态：必须被忽略
    old_generator._update_status("t-old", TaskStatus.SUMMARIZING, sub="LLM_CALLING")
    content = json.loads((isolated_env / "t-old.status.json").read_text(encoding="utf-8"))
    assert content["status"] == TaskStatus.PENDING.value
    task_run_registry.reset()


# ---------------- 2. 截图存储 ----------------


def test_screenshot_path_is_task_scoped_and_overwrites(monkeypatch, tmp_path):
    created = []

    class Result:
        returncode = 0
        stderr = ""

    def fake_run(command, capture_output=True, text=True):
        target = Path(command[-2])
        target.write_bytes(b"jpg")
        created.append(target)
        return Result()

    monkeypatch.setattr(video_helper.subprocess, "run", fake_run)

    first = video_helper.generate_screenshot("v.mp4", str(tmp_path), 5, 0, task_id="task-1")
    second = video_helper.generate_screenshot("v.mp4", str(tmp_path), 6, 0, task_id="task-1")

    assert Path(first) == tmp_path / "task-1" / "screenshot_000.jpg"
    assert first == second
    assert len(created) == 2


def test_screenshot_failure_raises(monkeypatch, tmp_path):
    class Result:
        returncode = 1
        stderr = "boom"

    monkeypatch.setattr(video_helper.subprocess, "run", lambda *a, **k: Result())

    with pytest.raises(RuntimeError):
        video_helper.generate_screenshot("v.mp4", str(tmp_path), 5, 0, task_id="task-1")


def test_single_screenshot_failure_keeps_markdown(monkeypatch, tmp_path):
    ok_path = tmp_path / "task-1" / "screenshot_001.jpg"

    def fake_screenshot(video_path, output_dir, ts, index, task_id=None):
        if index == 0:
            raise RuntimeError("ffmpeg failed")
        return str(ok_path)

    monkeypatch.setattr(note_service, "generate_screenshot", fake_screenshot)
    generator = _make_generator(FakeDownloader(), FakeGPT())
    generator._task_id = "task-1"

    markdown = "A *Screenshot-[00:05] B *Screenshot-[00:10] C"
    result = generator._insert_screenshots(markdown, Path("v.mp4"))

    assert result is not None
    assert "*Screenshot-[00:05]" in result       # 失败的标记保留
    assert "![](/static/screenshots/task-1/screenshot_001.jpg)" in result
    assert "C" in result


def test_all_screenshots_failed_keeps_markdown(monkeypatch):
    def always_fail(*args, **kwargs):
        raise RuntimeError("ffmpeg failed")

    monkeypatch.setattr(note_service, "generate_screenshot", always_fail)
    generator = _make_generator(FakeDownloader(), FakeGPT())
    markdown = "A *Screenshot-[00:05] B"

    result = generator._insert_screenshots(markdown, Path("v.mp4"), task_id="task-1")

    assert result == markdown


# ---------------- 3. cleanup_task ----------------


def test_cleanup_task_removes_all_task_files(monkeypatch, tmp_path, isolated_env):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    upload = tmp_path / "uploads" / "source.mp4"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"video")

    task_dao.create_task(
        "t-clean", "v1", "local", video_url="/uploads/source.mp4", params=_params(video_url="/uploads/source.mp4")
    )

    note_dir = isolated_env
    for suffix in (
        ".json",
        ".status.json",
        "_transcript.json",
        "_audio.json",
        "_markdown.md",
        ".stream.md",
        ".gpt.checkpoint.json",
    ):
        (note_dir / f"t-clean{suffix}").write_text("x", encoding="utf-8")
    artifacts = note_dir / "artifacts" / "t-clean"
    artifacts.mkdir(parents=True)
    (artifacts / "note.md").write_text("x", encoding="utf-8")
    shots = Path(os.environ["OUT_DIR"]) / "t-clean"
    shots.mkdir(parents=True)
    (shots / "screenshot_000.jpg").write_bytes(b"jpg")

    result = cleanup_task("t-clean")

    assert result["errors"] == []
    assert not upload.exists()
    for suffix in (".json", ".status.json", "_transcript.json", "_audio.json",
                   "_markdown.md", ".stream.md", ".gpt.checkpoint.json"):
        assert not (note_dir / f"t-clean{suffix}").exists()
    assert not artifacts.exists()
    assert not shots.exists()


def test_cleanup_keeps_upload_used_by_other_task(monkeypatch, tmp_path):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    upload = tmp_path / "uploads" / "shared.mp4"
    upload.parent.mkdir(parents=True)
    upload.write_bytes(b"video")
    params = _params(video_url="/uploads/shared.mp4")

    task_dao.create_task("t-a", "v1", "local", video_url="/uploads/shared.mp4", params=params)
    task_dao.create_task(
        "t-b", "v2", "local", video_url="/uploads/shared.mp4", params=params, dedupe=False
    )

    result = cleanup_task("t-a")

    assert upload.exists()
    assert result["skipped_uploads"] == ["/uploads/shared.mp4"]


# ---------------- 4. 缓存有效性 ----------------


def test_transcript_cache_missing_or_empty_triggers_rerun(isolated_env):
    cache = isolated_env / "t-cache_transcript.json"
    cache.write_text("", encoding="utf-8")  # 空文件：不能复用

    calls = {"count": 0}

    class FakeTranscriber:
        def transcript(self, file_path, on_progress=None):
            calls["count"] += 1
            return _transcript("重新转写")

    generator = _make_generator(FakeDownloader(), FakeGPT())
    generator.transcriber = FakeTranscriber()
    transcript = generator._transcribe_audio(
        audio_file="a.mp3",
        transcript_cache_file=cache,
        status_phase=TaskStatus.TRANSCRIBING,
    )

    assert calls["count"] == 1
    assert transcript.full_text == "重新转写"
    assert cache.stat().st_size > 0


def test_audio_cache_with_missing_file_triggers_redownload(monkeypatch, isolated_env, tmp_path):
    audio_file = tmp_path / "audio.mp3"
    cache = isolated_env / "t-audio_audio.json"
    cache.write_text(
        json.dumps(
            {
                "file_path": str(tmp_path / "gone.mp3"),
                "title": "t",
                "duration": 1,
                "cover_url": None,
                "platform": "bilibili",
                "video_id": "v1",
                "raw_info": {},
            }
        ),
        encoding="utf-8",
    )

    downloader = FakeDownloader(audio_file=audio_file)
    generator = _make_generator(downloader, FakeGPT())
    audio = generator._download_media(
        downloader=downloader,
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        quality="medium",
        audio_cache_file=cache,
        status_phase=TaskStatus.DOWNLOADING,
        platform="bilibili",
        output_path=None,
        screenshot=False,
        video_understanding=False,
        video_interval=0,
        grid_size=[],
        skip_download=False,
    )

    assert "download" in downloader.calls
    assert audio.file_path == str(audio_file)


# ---------------- 5. 结果写入与假成功 ----------------


def test_result_write_failure_marks_failed(monkeypatch, isolated_env):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    _write_cache(isolated_env, "t-write")
    generator = _make_generator(FakeDownloader(), FakeGPT())

    def boom(task_id, note):
        raise OSError("disk full")

    monkeypatch.setattr(note_service, "write_note_result", boom)

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="t-write",
        model_name="m",
        provider_id="p",
    )

    assert result is None
    status = json.loads((isolated_env / "t-write.status.json").read_text(encoding="utf-8"))
    assert status["status"] == TaskStatus.FAILED.value
    assert status["code"] == TaskErrorCode.DISK_IO_ERROR.value
    assert not (isolated_env / "t-write.json").exists()


def test_success_always_has_result_file(monkeypatch, isolated_env):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    _write_cache(isolated_env, "t-success")
    generator = _make_generator(FakeDownloader(), FakeGPT())

    result = generator.generate(
        video_url="https://www.bilibili.com/video/BV1xx411c7mD",
        platform="bilibili",
        task_id="t-success",
        model_name="m",
        provider_id="p",
    )

    assert result is not None
    assert (isolated_env / "t-success.json").exists()
    status = json.loads((isolated_env / "t-success.status.json").read_text(encoding="utf-8"))
    assert status["status"] == TaskStatus.SUCCESS.value


def test_status_api_reports_missing_result_as_actionable(isolated_env, monkeypatch):
    monkeypatch.setattr(note_router, "NOTE_OUTPUT_DIR", str(isolated_env))
    (isolated_env / "t-ghost.status.json").write_text(
        json.dumps({"status": "SUCCESS", "events": [], "updated_at": "x"}),
        encoding="utf-8",
    )

    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    client = TestClient(app)

    body = client.get("/api/task_status/t-ghost").json()
    assert body["code"] == 0
    data = body["data"]
    assert data["status"] == TaskStatus.INTERRUPTED.value
    assert data["status"] != TaskStatus.PENDING.value
    assert data["code"] == TaskErrorCode.TASK_INTERRUPTED.value
    assert data["result_missing"] is True
    assert data["suggestion"]


# ---------------- 6. 心跳 ----------------


def test_status_update_writes_heartbeat_to_file_and_db(isolated_env, monkeypatch):
    monkeypatch.setattr(note_service, "NOTE_OUTPUT_DIR", isolated_env)
    task_dao.create_task("t-heart", "bv1", "bilibili", params=_params())
    generator = _make_generator(FakeDownloader(), FakeGPT())

    generator._update_status("t-heart", TaskStatus.DOWNLOADING, sub="AUDIO_FETCHING")

    content = json.loads((isolated_env / "t-heart.status.json").read_text(encoding="utf-8"))
    assert content["last_progress_at"]
    payload = note_router._task_payload(content, "t-heart", content["status"])
    assert payload["last_progress_at"] == content["last_progress_at"]
    record = task_dao.get_task("t-heart")
    assert record["last_progress_at"] is not None
    assert record["status"] == TaskStatus.DOWNLOADING.value


# ---------------- 7. 删除进行中任务 ----------------


def test_delete_running_task_is_rejected(isolated_env):
    task_dao.create_task("t-run", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status("t-run", TaskStatus.TRANSCRIBING, throttle=False)

    app = FastAPI()
    app.include_router(tasks_router.router, prefix="/api")
    client = TestClient(app)

    body = client.delete("/api/tasks/t-run").json()
    assert body["code"] == 409
    assert task_dao.get_task("t-run") is not None


def test_delete_finished_task_cleans_files(isolated_env):
    task_dao.create_task("t-done", "bv1", "bilibili", params=_params())
    task_dao.sync_task_status("t-done", TaskStatus.SUCCESS, throttle=False)
    (isolated_env / "t-done.json").write_text("{}", encoding="utf-8")
    (isolated_env / "t-done.status.json").write_text("{}", encoding="utf-8")

    app = FastAPI()
    app.include_router(tasks_router.router, prefix="/api")
    client = TestClient(app)

    body = client.delete("/api/tasks/t-done").json()
    assert body["code"] == 0
    assert not (isolated_env / "t-done.json").exists()
    assert not (isolated_env / "t-done.status.json").exists()
    assert task_dao.get_task("t-done") is None


# ---------------- 8. 失败卡：产物摘要 / 失败阶段 / 重试参数 ----------------


def test_task_payload_reports_retained_artifacts(isolated_env, monkeypatch):
    monkeypatch.setattr(note_router, "NOTE_OUTPUT_DIR", str(isolated_env))
    audio_file = isolated_env / "t-art.m4a"
    audio_file.write_bytes(b"audio")
    (isolated_env / "t-art_audio.json").write_text(
        json.dumps({"file_path": str(audio_file)}), encoding="utf-8"
    )
    (isolated_env / "t-art_transcript.json").write_text(
        json.dumps(
            {
                "language": "zh",
                "full_text": "内容",
                "segments": [{"start": 0, "end": 1, "text": "内容"}],
            }
        ),
        encoding="utf-8",
    )
    (isolated_env / "t-art_markdown.md").write_text("# 草稿", encoding="utf-8")
    cards_dir = isolated_env / "artifacts" / "t-art" / "cards"
    cards_dir.mkdir(parents=True)
    (cards_dir / "chapter_01.json").write_text("{}", encoding="utf-8")
    (cards_dir / "chapter_02.json").write_text("{}", encoding="utf-8")

    payload = note_router._task_payload({"status": "FAILED", "events": []}, "t-art", "FAILED")
    artifacts = payload["artifacts"]
    assert artifacts["audio"] is True
    assert artifacts["transcript"] is True
    assert artifacts["transcript_segments"] == 1
    assert artifacts["chapters"] == 2
    assert artifacts["draft"] is True
    assert artifacts["result"] is False


def test_task_payload_failure_phase_falls_back_to_last_business_phase():
    content = {
        "status": "FAILED",
        "events": [
            {"phase": "TRANSCRIBING", "level": "progress", "message": "转录中"},
            {"phase": "FAILED", "level": "error", "message": "转写失败"},
        ],
    }
    payload = note_router._task_payload(content, "t-phase", "FAILED")
    assert payload["phase"] == "TRANSCRIBING"

    running = note_router._task_payload({"status": "SUMMARIZING", "events": []}, "t-run", "SUMMARIZING")
    assert running["phase"] == "SUMMARIZING"


def test_reset_task_caches_removes_intermediates_but_keeps_result(isolated_env, monkeypatch):
    monkeypatch.setattr(note_router, "NOTE_OUTPUT_DIR", str(isolated_env))
    for suffix in ("_audio.json", "_transcript.json", "_markdown.md", ".stream.md"):
        (isolated_env / f"t-fresh{suffix}").write_text("{}", encoding="utf-8")
    (isolated_env / "t-fresh.status.json").write_text("{}", encoding="utf-8")
    artifacts = isolated_env / "artifacts" / "t-fresh"
    artifacts.mkdir(parents=True)
    (artifacts / "note.md").write_text("x", encoding="utf-8")
    (isolated_env / "t-fresh.json").write_text("{}", encoding="utf-8")

    note_router._reset_task_caches("t-fresh")

    assert not (isolated_env / "t-fresh_audio.json").exists()
    assert not (isolated_env / "t-fresh_transcript.json").exists()
    assert not (isolated_env / "t-fresh_markdown.md").exists()
    assert not (isolated_env / "t-fresh.stream.md").exists()
    assert not (isolated_env / "t-fresh.status.json").exists()
    assert not artifacts.exists()
    # 最终结果与上传源文件不属于中间产物，不能被清掉
    assert (isolated_env / "t-fresh.json").exists()


def test_run_note_task_passes_force_cpu_to_generator(isolated_env, monkeypatch):
    task_dao.create_task("t-forcecpu", "bv1", "bilibili", params=_params())
    created = []

    class FakeGenerator:
        def __init__(self, force_cpu: bool = False):
            self.force_cpu = force_cpu
            created.append(self)

        def generate(self, **kwargs):
            return NoteResult(markdown="# ok", transcript=_transcript(), audio_meta=_audio())

    monkeypatch.setattr(note_router, "NoteGenerator", FakeGenerator)

    note_router.run_note_task(
        "t-forcecpu",
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "bilibili",
        "medium",
        model_name="m",
        provider_id="p",
        force_cpu=True,
    )

    assert created and created[0].force_cpu is True
