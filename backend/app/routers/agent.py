"""Agent 接入层：/api/agent/*。

给 codex / Claude Code / Trae / 豆包工作 这类 agent 用的机器友好接口，
底层复用 /api/capture 同一条生成链路（capture_service.enqueue_capture）。

与旧接口的差别，都是为了不让 agent 死等或误判：
  - 真实 HTTP 状态码 + 稳定的字符串错误码（成功恒为 code="ok"）
  - 未知 task_id 返回 404，而不是一直 PENDING
  - 终态显式 terminal，失败任务带 error.code（不会 200 + 空结果）
  - 取消运行中的任务明确返回 409 与原因
  - 笔记接口一次给全：Markdown 总结 + 书面原文（转写全文）

鉴权：默认只允许本机回环；非回环必须带 Bearer 令牌，
令牌沿用手机投递那一套（同一张表、同一套 sha256 + TTL 校验），不新造机制。
"""

import ipaddress
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.db import task_dao
from app.db.engine import get_db
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import FINISHED_STATUSES, TaskStatus
from app.services import capture_service
from app.services.capture_service import CaptureError, TASK_STATUS_LABELS
from app.services.capture_token import verify_token
from app.services.task_failure_copy import describe_task_error
from app.utils.logger import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/agent", tags=["agent"])

SUCCESS_STATUS = TaskStatus.SUCCESS.value
CANCELLED_STATUS = TaskStatus.CANCELLED.value

# agent 侧专用错误码（与生成链路的 TaskErrorCode 分开，只用于「任务级」判断）
CODE_TASK_NOT_FOUND = "task_not_found"
CODE_TASK_RUNNING = "task_running"
CODE_TASK_FINISHED = "task_finished"
CODE_TASK_NOT_READY = "task_not_finished"
CODE_TASK_CANCELLED = "task_cancelled"
CODE_RESULT_MISSING = "task_result_missing"
CODE_FORBIDDEN = "agent_access_denied"
CODE_INVALID_TOKEN = "invalid_token"

ALLOWED_TRANSCRIBERS = {"fast-whisper", "mlx-whisper", "bcut", "kuaishou", "groq"}
ALLOWED_WHISPER_DEVICES = {"auto", "cpu", "cuda"}


class AgentSubmitRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048, description="视频链接")
    # 笔记类型 / 深度：留空按「通用 + 标准」处理
    note_style_type: Optional[str] = Field(default=None, max_length=32, description="笔记类型")
    note_depth: Optional[str] = Field(default=None, max_length=32, description="笔记深度")
    # 单任务转写策略：留空跟随全局「音频转写配置」
    transcriber_type: Optional[str] = Field(default=None, max_length=32, description="转写引擎")
    whisper_model_size: Optional[str] = Field(default=None, max_length=64, description="Whisper 模型档位")
    whisper_device: Optional[str] = Field(default=None, max_length=16, description="推理设备")
    language: Optional[str] = Field(default=None, max_length=16, description="转写语言")

    @field_validator("transcriber_type")
    def _validate_transcriber_type(cls, value):
        text = str(value or "").strip().lower()
        if not text:
            return None
        if text not in ALLOWED_TRANSCRIBERS:
            raise ValueError(
                f"不支持的转写引擎：{value}（可选：{', '.join(sorted(ALLOWED_TRANSCRIBERS))}）"
            )
        return text

    @field_validator("whisper_model_size", "language")
    def _strip_optional_text(cls, value):
        text = str(value or "").strip()
        return text or None

    @field_validator("whisper_device")
    def _validate_whisper_device(cls, value):
        text = str(value or "").strip().lower()
        if not text:
            return None
        if text not in ALLOWED_WHISPER_DEVICES:
            raise ValueError("whisper_device 只支持 auto / cpu / cuda")
        return text


def _ok(data: Any, msg: str = "ok") -> JSONResponse:
    return JSONResponse(content={"code": "ok", "msg": msg, "data": data})


def _error(status_code: int, code: str, msg: str, data: Any = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "msg": msg, "data": data},
    )


# ---------------- 鉴权：本机回环放行，其它来源必须带令牌 ----------------


def _extract_token(request: Request) -> str:
    """优先 Authorization: Bearer，其次 ?token=（访问日志由 log_redaction 脱敏）。"""
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return str(request.query_params.get("token") or "").strip()


def is_loopback_client(host: Optional[str]) -> bool:
    """是否本机回环来源。

    解析不出 IP 时（单测的 TestClient、unix socket）按本机处理：
    这类调用本来就没法从网络进来。IPv4-mapped IPv6（::ffff:127.0.0.1）先拆出 IPv4。
    """
    text = str(host or "").strip()
    if not text:
        return True
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return bool(ip.is_loopback)


def _reject_if_unauthorized(request: Request, db: Session) -> Optional[JSONResponse]:
    """返回 None 表示放行，否则返回 401 响应。"""
    client = getattr(request, "client", None)
    client_host = getattr(client, "host", None)
    if is_loopback_client(client_host):
        return None

    token = _extract_token(request)
    if not token:
        logger.warning(f"拒绝未带令牌的 agent 请求 (client={client_host})")
        return _error(
            401,
            CODE_FORBIDDEN,
            "agent 接口默认只允许本机访问；从其它地址调用请携带 Authorization: Bearer <令牌>"
            "（令牌在电脑端「设置 → 手机投递」生成）",
        )
    try:
        valid = verify_token(token, db=db)
    except Exception as e:
        logger.error(f"校验 agent 令牌失败：{e}", exc_info=True)
        return _error(500, "token_check_failed", "校验令牌失败")
    if not valid:
        logger.warning(f"拒绝令牌无效的 agent 请求 (client={client_host})")
        return _error(401, CODE_INVALID_TOKEN, "令牌无效或已过期，请重新生成投递令牌")
    return None


# ---------------- 状态合并 ----------------


def _note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def _read_json_file(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _status_file(task_id: str) -> Dict[str, Any]:
    return _read_json_file(_note_output_dir() / f"{task_id}.status.json")


def _result_file(task_id: str) -> Dict[str, Any]:
    return _read_json_file(_note_output_dir() / f"{task_id}.json")


def _resolve_status(task: Dict[str, Any], status_content: Dict[str, Any]) -> str:
    """数据库与状态文件合并：终态以数据库为准，进行中优先状态文件（更细）。"""
    db_status = str(task.get("status") or "")
    file_status = str(status_content.get("status") or "")
    if db_status in FINISHED_STATUSES:
        return db_status
    if file_status in FINISHED_STATUSES:
        return file_status
    return file_status or db_status or TaskStatus.PENDING.value


def _error_payload(task: Dict[str, Any], status_content: Dict[str, Any], status: str) -> Optional[Dict[str, str]]:
    """失败 / 中断 / 取消时给出可判定的错误码与中文三段文案。"""
    if status == CANCELLED_STATUS:
        return {
            "code": CODE_TASK_CANCELLED,
            "title": "任务已取消",
            "detail": "任务在排队阶段被取消，没有产出笔记",
            "suggestion": "需要时重新提交同一条链接即可",
        }
    if status not in (TaskStatus.FAILED.value, TaskStatus.INTERRUPTED.value):
        return None

    code = str(status_content.get("code") or task.get("error_code") or "").strip()
    if not code:
        code = TaskErrorCode.UNKNOWN.value
    message = str(status_content.get("message") or task.get("error_message") or "")
    copy = describe_task_error(code, task.get("stage"), message)
    return {
        "code": code,
        "title": str(status_content.get("title") or copy.get("error_title") or ""),
        "detail": str(status_content.get("detail") or copy.get("error_detail") or ""),
        "suggestion": str(status_content.get("suggestion") or copy.get("error_suggestion") or ""),
        "message": message,
    }


def _task_payload(task_id: str, task: Dict[str, Any]) -> Dict[str, Any]:
    status_content = _status_file(task_id)
    status = _resolve_status(task, status_content)
    terminal = status in FINISHED_STATUSES
    return {
        "task_id": task_id,
        "status": status,
        "status_label": TASK_STATUS_LABELS.get(status, status),
        "terminal": terminal,
        "success": status == SUCCESS_STATUS,
        "stage": status_content.get("stage") or task.get("stage"),
        "phase": task.get("phase"),
        "progress": status_content.get("progress", task.get("progress")),
        "message": status_content.get("message") or task.get("error_message") or "",
        "video_url": task.get("video_url"),
        "platform": task.get("platform"),
        "title": task.get("title") or "",
        "created_at": task.get("created_at"),
        "updated_at": task.get("updated_at"),
        "document_id": task.get("document_id"),
        "has_result": (_note_output_dir() / f"{task_id}.json").is_file(),
        "error": _error_payload(task, status_content, status),
        "status_url": f"/api/agent/tasks/{task_id}",
    }


def _require_task(task_id: str) -> Optional[Dict[str, Any]]:
    return task_dao.get_task(task_id)


# ---------------- 接口 ----------------


@router.post("/tasks")
def submit_task(
    data: AgentSubmitRequest,
    background_tasks: BackgroundTasks,
    request: Request,
    db: Session = Depends(get_db),
):
    """提交一条视频链接，立即返回 task_id（后台生成，绝不在这里等结果）。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    try:
        payload = capture_service.enqueue_capture(
            background_tasks,
            data.url,
            db=db,
            note_style_type=data.note_style_type,
            note_depth=data.note_depth,
            source="agent",
            transcriber_type=data.transcriber_type,
            whisper_model_size=data.whisper_model_size,
            whisper_device=data.whisper_device,
            language=data.language,
        )
    except CaptureError as e:
        return _error(400, "invalid_request", str(e))
    except Exception as e:
        logger.error(f"agent 提交任务失败 (url={data.url})：{e}", exc_info=True)
        return _error(500, "submit_failed", f"提交失败：{e}")

    task_id = payload.get("task_id")
    return _ok(
        {
            "task_id": task_id,
            "platform": payload.get("platform"),
            "status": payload.get("status") or TaskStatus.PENDING.value,
            "status_label": TASK_STATUS_LABELS.get(
                str(payload.get("status") or TaskStatus.PENDING.value), "排队中"
            ),
            "deduped": bool(payload.get("deduped")),
            "note_style_type": payload.get("note_style_type"),
            "note_depth": payload.get("note_depth"),
            "transcriber_type": data.transcriber_type,
            "terminal": False,
            "status_url": f"/api/agent/tasks/{task_id}",
            "note_url": f"/api/agent/tasks/{task_id}/note",
            "poll_interval_seconds": 3,
            "hint": "任务已入队，请轮询 status_url 直到 terminal=true；不要重复提交同一条链接",
        },
        msg="任务已提交",
    )


@router.get("/tasks")
def list_agent_tasks(
    request: Request,
    limit: int = Query(10, ge=1, le=50, description="返回条数"),
    status: Optional[str] = Query(None, description="状态筛选，逗号分隔"),
    db: Session = Depends(get_db),
):
    """最近任务列表（按创建时间倒序）。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    statuses = [item.strip() for item in str(status or "").split(",") if item.strip()]
    valid = {item.value for item in TaskStatus}
    invalid = [item for item in statuses if item not in valid]
    if invalid:
        return _error(400, "invalid_request", f"不支持的任务状态：{invalid}")

    try:
        page = task_dao.list_tasks(statuses=statuses, page=1, page_size=limit)
    except Exception as e:
        logger.error(f"agent 查询任务列表失败：{e}", exc_info=True)
        return _error(500, "list_failed", f"查询任务列表失败：{e}")

    items = []
    for task in page.get("items", []):
        task_id = task.get("task_id") or ""
        items.append(
            {
                "task_id": task_id,
                "title": task.get("title") or "",
                "platform": task.get("platform"),
                "status": task.get("status"),
                "status_label": TASK_STATUS_LABELS.get(str(task.get("status") or ""), ""),
                "terminal": task.get("status") in FINISHED_STATUSES,
                "progress": task.get("progress"),
                "created_at": task.get("created_at"),
                "error_code": task.get("error_code"),
            }
        )
    return _ok({"items": items, "total": page.get("total", len(items))})


@router.get("/tasks/{task_id}")
def get_agent_task(task_id: str, request: Request, db: Session = Depends(get_db)):
    """查询任务状态；未知 task_id 返回 404，不返回 PENDING。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    task = _require_task(task_id)
    if not task:
        return _error(404, CODE_TASK_NOT_FOUND, f"任务不存在：{task_id}")
    return _ok(_task_payload(task_id, task))


@router.get("/tasks/{task_id}/note")
def get_agent_note(
    task_id: str,
    request: Request,
    include_transcript: bool = Query(True, description="是否返回书面原文（转写全文）"),
    max_chars: int = Query(0, ge=0, description="书面原文最大字符数，0 表示不截断"),
    db: Session = Depends(get_db),
):
    """取回笔记：Markdown 总结 + 书面原文。非成功状态返回可判定的错误码。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    task = _require_task(task_id)
    if not task:
        return _error(404, CODE_TASK_NOT_FOUND, f"任务不存在：{task_id}")

    state = _task_payload(task_id, task)
    status = state["status"]
    if status != SUCCESS_STATUS:
        terminal = status in FINISHED_STATUSES
        error = state.get("error") or {}
        code = error.get("code") or (CODE_TASK_NOT_READY if not terminal else CODE_RESULT_MISSING)
        msg = (
            f"任务尚未完成（当前状态：{state['status_label']}），请先等待 terminal=true"
            if not terminal
            else f"任务未成功（{state['status_label']}），没有可用的笔记"
        )
        return _error(409, code, msg, data={"task_id": task_id, "status": status, "terminal": terminal})

    result = _result_file(task_id)
    markdown = str(result.get("markdown") or "")
    if not markdown:
        return _error(
            409,
            CODE_RESULT_MISSING,
            "任务状态为成功，但结果文件缺失或损坏（可能已被清理），请重新生成",
            data={"task_id": task_id, "status": status, "terminal": True},
        )

    data: Dict[str, Any] = {
        "task_id": task_id,
        "status": status,
        "title": state.get("title") or "",
        "platform": state.get("platform"),
        "video_url": state.get("video_url"),
        "document_id": task.get("document_id"),
        "markdown": markdown,
        "markdown_path": _markdown_path(task_id),
        "media_type": (result.get("audio_meta") or {}).get("media_type") or "video",
    }

    if include_transcript:
        transcript = result.get("transcript") or {}
        full_text = str(transcript.get("full_text") or "")
        truncated = bool(max_chars and len(full_text) > max_chars)
        data["transcript"] = {
            "language": transcript.get("language"),
            "full_text": full_text[:max_chars] if truncated else full_text,
            "segment_count": len(transcript.get("segments") or []),
            "truncated": truncated,
            "total_chars": len(full_text),
        }
    return _ok(data)


def _markdown_path(task_id: str) -> Optional[str]:
    """Markdown 草稿的磁盘路径（存在才返回），方便 agent 直接挂文件。"""
    path = _note_output_dir() / f"{task_id}_markdown.md"
    return str(path.resolve()) if path.is_file() else None


@router.post("/tasks/{task_id}/cancel")
def cancel_agent_task(task_id: str, request: Request, db: Session = Depends(get_db)):
    """取消任务；运行中明确拒绝并说明原因，绝不静默返回成功。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    try:
        ok, reason, task = task_dao.cancel_task(task_id)
    except Exception as e:
        logger.error(f"agent 取消任务失败 (task_id={task_id})：{e}", exc_info=True)
        return _error(500, "cancel_failed", f"取消任务失败：{e}")

    if ok:
        return _ok(
            {"task_id": task_id, "status": CANCELLED_STATUS, "terminal": True, "cancelled": True},
            msg="任务已取消",
        )
    if reason == "not_found":
        return _error(404, CODE_TASK_NOT_FOUND, f"任务不存在：{task_id}")
    if reason == "running":
        return _error(
            409,
            CODE_TASK_RUNNING,
            "任务已开始执行，当前版本不支持中止运行中的任务：下载 / 转写 / 总结阶段没有中断检查点，"
            "请等待它结束（或用 DELETE /api/tasks/{id} 在结束后清理）",
            data={"task_id": task_id, "status": (task or {}).get("status")},
        )
    return _error(
        409,
        CODE_TASK_FINISHED,
        "任务已结束，无需取消",
        data={"task_id": task_id, "status": (task or {}).get("status")},
    )


# ---------------- FR-23：笔记库查询（MCP list_notes / get_note_transcript） ----------------


@router.get("/notes")
def list_agent_notes(
    request: Request,
    keyword: str = Query("", description="标题/关键词筛选"),
    platform: str = Query("", description="平台筛选，如 bilibili"),
    collection_id: int = Query(0, ge=0, description="合集筛选"),
    limit: int = Query(10, ge=1, le=50, description="返回条数"),
    db: Session = Depends(get_db),
):
    """列出笔记库文档（不含正文），供 MCP list_notes 使用。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied
    from app.db import document_dao

    result = document_dao.list_documents(
        keyword=(keyword or "").strip() or None,
        platform=(platform or "").strip() or None,
        collection_id=collection_id or None,
        page=1,
        page_size=min(max(1, limit), 50),
    )
    items = []
    for doc in result.get("items") or []:
        items.append(
            {
                "document_id": doc.get("document_id") or doc.get("id"),
                "task_id": doc.get("taskId") or doc.get("task_id"),
                "title": doc.get("title"),
                "platform": doc.get("platform"),
                "video_url": doc.get("videoUrl") or doc.get("video_url"),
                "created_at": doc.get("createdAt") or doc.get("created_at"),
                "char_count": doc.get("charCount") or doc.get("char_count"),
                "has_verbatim": bool(doc.get("hasVerbatim") or doc.get("has_verbatim")),
            }
        )
    return _ok({"items": items, "total": result.get("total") or len(items)})


@router.get("/notes/{document_id}/transcript")
def get_agent_note_transcript(
    document_id: str,
    request: Request,
    max_chars: int = Query(20000, ge=0, description="原文最大字符数，0 表示不截断"),
    db: Session = Depends(get_db),
):
    """取回书面原文 / 转写全文，供 MCP get_note_transcript 使用。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied
    from app.db import document_dao

    doc = document_dao.get_document(document_id)
    if not doc:
        return _error(404, "note_not_found", f"笔记不存在：{document_id}")
    verbatim = str(doc.get("verbatimContent") or doc.get("verbatim_content") or "")
    if not verbatim.strip():
        return _error(
            409,
            "transcript_missing",
            "这篇笔记还没有书面原文（可能生成时未保留原文，或仍在整理中）",
            data={"document_id": document_id},
        )
    truncated = bool(max_chars and len(verbatim) > max_chars)
    return _ok(
        {
            "document_id": document_id,
            "title": doc.get("title"),
            "platform": doc.get("platform"),
            "video_url": doc.get("videoUrl") or doc.get("video_url"),
            "verbatim": verbatim[:max_chars] if truncated else verbatim,
            "truncated": truncated,
            "total_chars": len(verbatim),
        }
    )


@router.get("/mcp_info")
def mcp_info(request: Request, db: Session = Depends(get_db)):
    """MCP 接入信息（FR-23）：pageboy-mcp.exe 检测结果 + 端口，供设置页拼配置模板。"""
    denied = _reject_if_unauthorized(request, db)
    if denied is not None:
        return denied

    import os

    port = os.getenv("BACKEND_PORT", "8483")
    # exe 探测：后端可执行文件同目录 / 上层的 mcp/pageboy-mcp(.exe)
    candidates = []
    here = Path(__file__).resolve()
    for base in (here.parent.parent, here.parent.parent.parent):
        for name in ("pageboy-mcp.exe", "pageboy-mcp"):
            candidates.append(base / "mcp" / name)
    frozen_exe = getattr(sys, "frozen", False) and getattr(sys, "executable", None)
    if frozen_exe:
        exe_dir = Path(sys.executable).resolve().parent
        for name in ("pageboy-mcp.exe", "pageboy-mcp"):
            candidates.append(exe_dir / "mcp" / name)
            candidates.append(exe_dir / name)
    exe_path = next((str(p) for p in candidates if p.is_file()), None)
    return _ok(
        {
            "port": port,
            "api_base": f"http://127.0.0.1:{port}",
            "exe_path": exe_path,
            "exe_installed": bool(exe_path),
        }
    )
