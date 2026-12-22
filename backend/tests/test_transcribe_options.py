"""单任务转写策略（引擎 / 模型档位 / 设备 / 语言）的离线测试。

验证三件事：
1. /api/generate_note 接收字段并原样透传给 run_note_task；
2. 任务参数快照保留这些字段（重试接口靠快照回放）；
3. NoteGenerator 按任务覆盖值创建本地 Whisper，而不是继续复用全局单例。
"""

from app.routers import note as note_router
from app.services import note as note_service


def _payload(**overrides):
    payload = {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
        "format": [],
        "transcriber_type": "fast-whisper",
        "whisper_model_size": "small",
        "whisper_device": "cpu",
        "language": "zh",
    }
    payload.update(overrides)
    return payload


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    return TestClient(app)


def _ready(monkeypatch):
    from app.services.transcriber_config_manager import TranscriberConfigManager

    monkeypatch.setattr(
        TranscriberConfigManager,
        "is_model_ready",
        lambda self, transcriber_type=None, model_size=None: {
            "ready": True,
            "transcriber_type": transcriber_type or "fast-whisper",
            "model_size": model_size or "tiny",
            "downloading": False,
            "reason": "",
        },
    )


def test_generate_note_forwards_transcribe_options(monkeypatch):
    _ready(monkeypatch)
    captured = {}

    class FakeGenerator:
        def _update_status(self, *args, **kwargs):
            return None

    def fake_run_note_task(*args, **kwargs):
        captured["args"] = args

    monkeypatch.setattr(note_router, "NoteGenerator", lambda *a, **k: FakeGenerator())
    monkeypatch.setattr(note_router, "run_note_task", fake_run_note_task)

    response = _client().post("/api/generate_note", json=_payload())

    assert response.status_code == 200
    args = captured["args"]
    # 位置参数末尾依次是 force_cpu / 引擎 / 档位 / 设备 / 语言
    assert args[19] == "fast-whisper"
    assert args[20] == "small"
    assert args[21] == "cpu"
    assert args[22] == "zh"


def test_invalid_transcriber_type_rejected():
    response = _client().post("/api/generate_note", json=_payload(transcriber_type="unknown-engine"))

    assert response.status_code == 422


def test_invalid_whisper_device_rejected():
    response = _client().post("/api/generate_note", json=_payload(whisper_device="tpu"))

    assert response.status_code == 422


def test_task_snapshot_keeps_transcribe_options():
    request = note_router.VideoRequest(**_payload())

    snapshot = note_router._task_params_snapshot(request)

    assert snapshot["transcriber_type"] == "fast-whisper"
    assert snapshot["whisper_model_size"] == "small"
    assert snapshot["whisper_device"] == "cpu"
    assert snapshot["language"] == "zh"


def test_note_generator_uses_task_overrides(monkeypatch):
    from app.transcriber import whisper as whisper_module

    created = []

    class FakeWhisper:
        def __init__(self, model_size=None, device=None):
            created.append((model_size, device))

    monkeypatch.setattr(whisper_module, "WhisperTranscriber", FakeWhisper)

    generator = note_service.NoteGenerator(
        transcriber_type="fast-whisper",
        whisper_model_size="small",
        whisper_device="cpu",
        language="zh",
    )

    assert created == [("small", "cpu")]
    assert generator.model_size == "small"
    assert generator.device == "cpu"
    assert generator.language == "zh"


def test_generate_note_rejects_invalid_language():
    response = _client().post("/api/generate_note", json=_payload(language="中文<script>"))

    assert response.status_code == 422
