"""发布前验收 P0：失败卡四段式字段 + 简报 type / 未配置知识库错误。

覆盖：
- 全部错误码都有中文三段文案，设备类 9 个错误码单独校验
- 未知错误码 / 只有阶段时按阶段兜底，不返回空字符串
- /api/tasks、/api/tasks/{id}、/api/tasks/batch_status、/api/task_status 都带 error_* 字段
- 没有错误的任务不写空字段
- 简报接口缺 type 返回可读错误而不是 422/500；未配置 vault 返回可读中文
- 前端两处简报调用都带 type（源码契约检查，前端无单测框架）
"""
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import knowledge_dao, task_dao
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import TaskStatus
from app.routers import knowledge as knowledge_router
from app.routers import note as note_router
from app.routers import tasks as tasks_router
from app.services.task_failure_copy import describe_task_error, resolve_task_phase

_DEVICE_CODES = [
    "gpu_driver_missing",
    "gpu_driver_too_old",
    "gpu_cuda_runtime_missing",
    "gpu_cudnn_missing",
    "gpu_cublas_missing",
    "gpu_vram_insufficient",
    "gpu_probe_failed",
    "gpu_runtime_crashed",
    "gpu_safe_mode",
]

_CHINESE = re.compile(r"[\u4e00-\u9fff]")


def _params():
    return {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
    }


def _task_client() -> TestClient:
    app = FastAPI()
    app.include_router(tasks_router.router, prefix="/api")
    app.include_router(note_router.router, prefix="/api")
    return TestClient(app)


def _knowledge_client() -> TestClient:
    app = FastAPI()
    app.include_router(knowledge_router.router, prefix="/api")
    return TestClient(app)


# ---------------- R1：错误码文案 ----------------


def test_every_error_code_has_chinese_copy():
    for code in TaskErrorCode:
        copy = describe_task_error(code.value)
        for key in ("error_title", "error_detail", "error_suggestion"):
            assert copy[key].strip(), f"{code.value} 缺少 {key}"
        assert _CHINESE.search(
            copy["error_title"] + copy["error_detail"] + copy["error_suggestion"]
        ), f"{code.value} 的文案不是中文"


@pytest.mark.parametrize("code", _DEVICE_CODES)
def test_device_error_codes_have_impact_in_detail(code):
    copy = describe_task_error(code)
    assert copy["error_title"] == TaskErrorCode.description(TaskErrorCode(code))[0]
    # 设备类错误要把「本次还能不能用」写进原因里
    assert TaskErrorCode.impact_of(TaskErrorCode(code)) in copy["error_detail"]


def test_unknown_code_falls_back_by_stage_and_keeps_raw_message():
    copy = describe_task_error("brand_new_code", "TRANSCRIBING", "CUDA error: unknown")
    assert copy["error_title"] == "转写环节失败"
    assert "原始报错" in copy["error_detail"]
    assert "CUDA error: unknown" in copy["error_detail"]
    assert copy["error_suggestion"].strip()

    generic = describe_task_error("brand_new_code")
    assert generic["error_title"] == TaskErrorCode.description(TaskErrorCode.UNKNOWN)[0]
    assert generic["error_detail"].strip()


def test_phase_normalization_maps_sub_stage_to_business_phase():
    assert resolve_task_phase("AUDIO_FETCHING") == "DOWNLOADING"
    assert resolve_task_phase("TRANSCRIBING") == "TRANSCRIBING"
    assert resolve_task_phase("LLM_CALLING") == "SUMMARIZING"
    assert resolve_task_phase("WRITING_FILES") == "SAVING"
    assert resolve_task_phase(None) is None


# ---------------- R1：接口字段 ----------------


def test_task_endpoints_expose_structured_failure(isolated_env, monkeypatch):
    monkeypatch.setattr(note_router, "NOTE_OUTPUT_DIR", str(isolated_env))
    task_dao.create_task("t-fail", "bv1", "bilibili", params=_params(), title="失败任务")
    task_dao.sync_task_status(
        "t-fail",
        TaskStatus.FAILED,
        stage="TRANSCRIBING",
        error_code="gpu_cudnn_missing",
        message="Could not locate cudnn_ops64_9.dll",
        throttle=False,
    )
    (isolated_env / "t-fail_transcript.json").write_text(
        json.dumps({"segments": [{"start": 0, "end": 1, "text": "内容"}]}), encoding="utf-8"
    )
    (isolated_env / "t-fail.status.json").write_text(
        json.dumps(
            {
                "status": "FAILED",
                "code": "llm_rate_limited",
                "message": "429 Too Many Requests",
                "events": [
                    {"phase": "TRANSCRIBING", "level": "progress", "message": "转写中"},
                    {"phase": "SUMMARIZING", "level": "error", "message": "模型限流"},
                ],
            }
        ),
        encoding="utf-8",
    )

    client = _task_client()

    listed = client.get("/api/tasks").json()["data"]["items"][0]
    assert listed["error_code"] == "gpu_cudnn_missing"
    assert listed["error_message"] == "Could not locate cudnn_ops64_9.dll"
    assert listed["error_title"] == "缺少 cuDNN 9"
    assert listed["error_detail"]
    assert listed["error_suggestion"]
    assert listed["phase"] == "TRANSCRIBING"
    assert listed["artifacts"]["transcript"] is True

    detail = client.get("/api/tasks/t-fail").json()["data"]
    assert detail["error_title"] == listed["error_title"]
    assert detail["error_detail"] == listed["error_detail"]
    assert detail["error_suggestion"] == listed["error_suggestion"]
    assert detail["phase"] == "TRANSCRIBING"
    assert detail["artifacts"]["transcript"] is True

    batch = client.get("/api/tasks/batch_status", params={"task_ids": "t-fail"}).json()
    assert batch["data"]["items"][0]["error_title"] == listed["error_title"]

    status = client.get("/api/task_status/t-fail").json()["data"]
    assert status["status"] == TaskStatus.FAILED.value
    assert status["error_code"] == "llm_rate_limited"
    assert status["error_title"] == status["title"]
    assert status["error_detail"] == status["detail"]
    assert status["error_suggestion"] == status["suggestion"]
    assert status["error_title"] and status["error_detail"] and status["error_suggestion"]
    assert status["phase"] == "SUMMARIZING"


def test_task_without_error_does_not_write_empty_copy():
    task_dao.create_task("t-ok", "bv2", "bilibili", params=_params(), title="成功任务")
    task_dao.sync_task_status("t-ok", TaskStatus.SUCCESS, throttle=False)

    client = _task_client()
    item = client.get("/api/tasks").json()["data"]["items"][0]
    assert "error_title" not in item
    assert "error_detail" not in item
    assert "error_suggestion" not in item

    detail = client.get("/api/tasks/t-ok").json()["data"]
    assert "error_title" not in detail


# ---------------- R2：简报 type / 未配置知识库 ----------------


def test_briefing_requires_type_with_readable_error():
    client = _knowledge_client()

    read_resp = client.get("/api/knowledge/briefing")
    assert read_resp.status_code == 200
    read_body = read_resp.json()
    assert read_body["code"] == 400
    assert "type" in read_body["msg"] and "daily" in read_body["msg"]

    run_resp = client.post("/api/knowledge/briefing/run")
    assert run_resp.status_code == 200
    run_body = run_resp.json()
    assert run_body["code"] == 400
    assert "type" in run_body["msg"] and "weekly" in run_body["msg"]

    bad = client.get("/api/knowledge/briefing", params={"type": "monthly"}).json()
    assert bad["code"] == 400
    assert "daily 或 weekly" in bad["msg"]


def test_briefing_without_vault_returns_readable_error():
    client = _knowledge_client()

    read_body = client.get("/api/knowledge/briefing", params={"type": "daily"}).json()
    assert read_body["code"] == 400
    assert "知识库" in read_body["msg"]
    assert "设置" in read_body["msg"]

    knowledge_dao.upsert_document(
        document_id="d-brief",
        task_id="d-brief",
        video_id="v-brief",
        platform="bilibili",
        title="当天的笔记",
        content="# 笔记",
        created_at=datetime.now(),
    )
    run_body = client.post(
        "/api/knowledge/briefing/run", params={"type": "weekly"}
    ).json()
    assert run_body["code"] == 400
    assert "知识库" in run_body["msg"]
    assert "设置" in run_body["msg"]


def test_frontend_briefing_calls_pass_type():
    """前端没有单测框架，这里用源码契约保证两处调用都带 type。"""
    root = Path(__file__).resolve().parents[2] / "BillNote_frontend" / "src"
    service = root / "services" / "knowledge.ts"
    page = root / "pages" / "BriefingPage" / "index.tsx"
    if not service.exists() or not page.exists():
        pytest.skip("前端源码不在当前环境")

    service_text = service.read_text(encoding="utf-8")
    assert "params: { type }" in service_text
    assert "'/knowledge/briefing/run'" in service_text
    assert "'/knowledge/briefing'" in service_text

    page_text = page.read_text(encoding="utf-8")
    assert "getBriefing(briefingType)" in page_text
    assert "runBriefing(briefingType)" in page_text
    assert "setBriefingType" in page_text
