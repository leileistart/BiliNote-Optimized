"""启动期任务恢复。

进程重启后，内存里的线程池队列和正在跑的任务都没了：
- 数据库里残留的 PENDING / 进行中任务统一标记为 INTERRUPTED（可重试）
- 同步把 note_results/{task_id}.status.json 收口成 FAILED + 中文错误文案，
  这样不改前端的前提下，旧的 /task_status 轮询也不会永远停在「处理中」
"""
import json
import os
from datetime import datetime
from pathlib import Path

from app.db import task_dao
from app.enmus.error_code import TaskErrorCode
from app.enmus.task_status_enums import TaskStatus
from app.utils.logger import get_logger

logger = get_logger(__name__)

SERVICE_RESTART_MESSAGE = "服务重启时任务尚未完成，已中断"


def _note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def mark_interrupted_tasks() -> dict:
    """启动时调用。返回恢复统计，便于启动日志一眼看清。"""
    recovered = task_dao.recover_interrupted_tasks()
    files_updated = 0
    for item in recovered:
        if _mark_status_file_interrupted(item["task_id"], item["previous_status"]):
            files_updated += 1
    result = {
        "recovered": len(recovered),
        "status_files_updated": files_updated,
        "task_ids": [item["task_id"] for item in recovered],
    }
    logger.info(f"启动任务恢复完成：{result}")
    return result


def _mark_status_file_interrupted(task_id: str, previous_status: str) -> bool:
    status_file = _note_output_dir() / f"{task_id}.status.json"
    if not status_file.exists():
        return False

    try:
        existing = json.loads(status_file.read_text(encoding="utf-8"))
        if not isinstance(existing, dict):
            existing = {}
    except Exception:
        existing = {}

    title, detail, suggestion = TaskErrorCode.description(TaskErrorCode.TASK_INTERRUPTED)
    now = _now_iso()
    events = existing.get("events")
    if not isinstance(events, list):
        events = []
    events.append(
        {
            "ts": now,
            "level": "error",
            "phase": TaskStatus.FAILED.value,
            "sub": None,
            "code": TaskErrorCode.TASK_INTERRUPTED.value,
            "message": f"{title}：{detail}",
            "raw": f"previous_status={previous_status}",
        }
    )

    data = dict(existing)
    data.update(
        {
            "status": TaskStatus.FAILED.value,
            "sub": None,
            "code": TaskErrorCode.TASK_INTERRUPTED.value,
            "title": title,
            "detail": detail,
            "suggestion": suggestion,
            "message": SERVICE_RESTART_MESSAGE,
            "updated_at": now,
            "events": events[-200:],
        }
    )

    try:
        temp_file = status_file.with_suffix(".tmp")
        temp_file.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temp_file.replace(status_file)
        return True
    except Exception as e:
        logger.warning(f"回写中断状态文件失败 (task_id={task_id})：{e}")
        return False
