"""任务队列 API：列表 / 详情 / 批量状态 / 取消 / 重试 / 删除。

响应沿用项目统一的 ResponseWrapper：HTTP 恒 200，业务码在 body.code。
旧接口（/api/generate_note、/api/task_status、/api/task_stream、/api/delete_task）
保持原样，本模块只是新增的持久化视图。
"""
import os
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Query

from app.db import task_dao
from app.enmus.task_status_enums import ACTIVE_STATUSES, TaskStatus
from app.services.task_run_registry import task_run_registry
from app.services.task_storage import cleanup_task
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(prefix="/tasks", tags=["tasks"])

_NOTE_OUTPUT_DIR = lambda: os.getenv("NOTE_OUTPUT_DIR", "note_results")


def _flatten(values: Optional[List[str]]) -> list:
    """把可重复 query 参数与逗号分隔写法统一成列表。"""
    result = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if part:
                result.append(part)
    return result


def _has_result(task_id: str) -> bool:
    return os.path.exists(os.path.join(_NOTE_OUTPUT_DIR(), f"{task_id}.json"))


_FAILED_STATUSES = {
    TaskStatus.FAILED.value,
    TaskStatus.INTERRUPTED.value,
    TaskStatus.CANCELLED.value,
}


def _attach_failure_artifacts(task: dict) -> dict:
    """失败 / 中断的任务补上「已经保留了什么」，与 task_status 的 artifacts 同源。"""
    if task.get("status") in _FAILED_STATUSES:
        from app.services.task_storage import artifact_summary

        task["artifacts"] = artifact_summary(task.get("task_id") or "")
    return task


def _overlay_status_file(task: dict) -> dict:
    """从状态文件补齐 sub / message / progress / events。

    数据库只同步 _update_status 的粗粒度状态与 sub 键，_emit_event 的细粒度进度
    （如「正在整理书面原文（2/5 块）」）与日志事件只落在状态文件里。列表接口不下发这些，
    前端只能把英文 sub 键当当前动作显示、日志永远为空。这里只增/刷新这些展示字段，
    不改动 status / group 口径；状态文件缺失时原样返回。
    """
    task_id = str(task.get("task_id") or "")
    if not task_id:
        return task
    import json
    import re
    from pathlib import Path

    safe_id = re.sub(r"[^0-9A-Za-z._-]", "_", task_id)
    path = Path(_NOTE_OUTPUT_DIR()) / f"{safe_id}.status.json"
    try:
        if not path.is_file():
            return task
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return task
    except Exception:
        return task

    if data.get("sub"):
        task["sub"] = data["sub"]
    if data.get("message"):
        task["message"] = data["message"]
    if isinstance(data.get("progress"), (int, float)):
        task["progress"] = data["progress"]
    if data.get("media_type"):
        task["media_type"] = data["media_type"]
    if isinstance(data.get("events"), list):
        task["events"] = data["events"][-60:]
    return task


@router.get("")
def list_tasks(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    page_size: int = Query(20, ge=1, le=100, description="每页条数，最大 100"),
    status: Optional[List[str]] = Query(None, description="状态筛选，可重复或逗号分隔"),
    platform: Optional[str] = Query(None, description="平台筛选，如 bilibili"),
    keyword: Optional[str] = Query(None, description="关键词：task_id / video_id / 标题 / 链接"),
    start_time: Optional[str] = Query(None, description="创建时间下界，YYYY-MM-DD 或 ISO8601"),
    end_time: Optional[str] = Query(None, description="创建时间上界，纯日期包含当天"),
):
    try:
        statuses = _flatten(status)
        valid = {item.value for item in TaskStatus}
        invalid = [s for s in statuses if s not in valid]
        if invalid:
            return R.error(msg=f"不支持的任务状态：{invalid}", code=400)
        data = task_dao.list_tasks(
            statuses=statuses,
            platform=platform,
            keyword=keyword,
            start_time=start_time,
            end_time=end_time,
            page=page,
            page_size=page_size,
        )
        data["items"] = [_attach_failure_artifacts(_overlay_status_file(item)) for item in data.get("items", [])]
        return R.success(data)
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("查询任务列表失败")
        return R.error(msg=f"查询任务列表失败：{e}", code=500)


@router.get("/batch_status")
def batch_status(
    task_ids: Optional[List[str]] = Query(None, description="task_id 列表，可重复或逗号分隔"),
):
    ids = _flatten(task_ids)
    if not ids:
        return R.error(msg="task_ids 不能为空", code=400)
    if len(ids) > 200:
        return R.error(msg="一次最多查询 200 个任务", code=400)
    try:
        items = task_dao.get_tasks_by_ids(ids)
        found = {item["task_id"] for item in items}
        return R.success(
            {
                "items": [_attach_failure_artifacts(_overlay_status_file(item)) for item in items],
                "missing": [task_id for task_id in ids if task_id not in found],
            }
        )
    except Exception as e:
        logger.exception("批量查询任务状态失败")
        return R.error(msg=f"批量查询失败：{e}", code=500)


@router.get("/{task_id}")
def get_task_detail(task_id: str):
    try:
        task = task_dao.get_task(task_id, include_params=True)
        if not task:
            return R.error(msg="任务不存在", code=404)
        task["has_result"] = _has_result(task_id)
        return R.success(_attach_failure_artifacts(_overlay_status_file(task)))
    except Exception as e:
        logger.exception(f"查询任务详情失败 (task_id={task_id})")
        return R.error(msg=f"查询任务详情失败：{e}", code=500)


@router.post("/{task_id}/cancel")
def cancel_task(task_id: str):
    try:
        ok, reason, task = task_dao.cancel_task(task_id)
        if ok:
            return R.success(task, msg="任务已取消")
        if reason == "not_found":
            return R.error(msg="任务不存在", code=404)
        if reason == "running":
            return R.error(msg="任务已开始执行，无法取消", code=409)
        if reason == "already_finished":
            return R.error(msg="任务已结束，无需取消", code=409)
        return R.error(msg="当前状态不可取消", code=409)
    except Exception as e:
        logger.exception(f"取消任务失败 (task_id={task_id})")
        return R.error(msg=f"取消任务失败：{e}", code=500)


@router.post("/{task_id}/retry")
def retry_task(task_id: str, background_tasks: BackgroundTasks):
    try:
        task = task_dao.get_task(task_id, include_params=True)
        if not task:
            return R.error(msg="任务不存在", code=404)
        if not task.get("params"):
            return R.error(
                msg="该任务缺少参数快照（通常是历史回填记录），请重新发起生成",
                code=409,
            )
        # 内存租约仍在：即便数据库状态刚好落到终态，也不能启动第二个实例
        if task_run_registry.is_running(task_id):
            return R.error(msg="任务正在执行中，请稍后再试", code=409)
        ok, reason, retried = task_dao.prepare_retry(task_id)
        if not ok:
            messages = {
                "already_succeeded": "任务已成功，无需重试",
                "running": "任务正在执行中，请稍后再试",
                "queued": "任务已在队列中",
                "not_retryable": "当前状态不可重试",
            }
            return R.error(msg=messages.get(reason, "当前状态不可重试"), code=409)

        _schedule_retry(background_tasks, task_id, retried.get("params") or {})
        return R.success(retried, msg="任务已重新入队")
    except Exception as e:
        logger.exception(f"重试任务失败 (task_id={task_id})")
        return R.error(msg=f"重试任务失败：{e}", code=500)


@router.post("/{task_id}/retry_verbatim")
def retry_verbatim_task(task_id: str):
    """只重跑书面原文，不重新生成总结。"""
    from app.services.verbatim.retry import VerbatimRetryError, retry_verbatim

    if task_run_registry.is_running(task_id):
        return R.error(msg="任务正在执行中，请稍后再试", code=409)
    token = task_run_registry.try_acquire(task_id)
    if token is None:
        return R.error(msg="任务正在执行中，请稍后再试", code=409)
    try:
        payload = retry_verbatim(task_id)
        return R.success({"task_id": task_id, "verbatim": payload}, msg="书面原文已重新生成")
    except VerbatimRetryError as e:
        return R.error(msg=str(e), code=e.code)
    except Exception as e:
        logger.exception(f"重跑书面原文失败 (task_id={task_id})")
        return R.error(msg=f"重跑书面原文失败：{e}", code=500)
    finally:
        task_run_registry.release(task_id, token)


@router.delete("/{task_id}")
def delete_task(task_id: str):
    try:
        task = task_dao.get_task(task_id)
        if not task:
            return R.error(msg="任务不存在", code=404)
        status = task.get("status")
        # 已开始执行的任务不能直接删：后台线程可能还在写状态与结果文件
        if status in ACTIVE_STATUSES:
            return R.error(
                msg="任务正在执行，请等待结束或先取消后再删除",
                code=409,
                data={"task_id": task_id, "status": status},
            )
        # 状态可能刚更新，但后台线程已经拿到执行租约：同样不能删
        if task_run_registry.is_running(task_id):
            return R.error(
                msg="任务正在执行，请等待结束或先取消后再删除",
                code=409,
                data={"task_id": task_id, "status": status},
            )
        # 排队中的任务先取消，避免后台线程接单后继续写文件
        if status == TaskStatus.PENDING.value:
            task_dao.cancel_task(task_id)

        # 删除期间占住执行租约，阻止刚好要启动 / 正在启动的后台实例继续写
        delete_token = task_run_registry.try_acquire(task_id)
        if delete_token is None:
            return R.error(
                msg="任务正在执行，请等待结束或先取消后再删除",
                code=409,
                data={"task_id": task_id, "status": status},
            )
        try:
            # 先清理文件（需要任务参数快照定位上传源文件），再删数据库记录
            cleanup = cleanup_task(task_id)
            deleted = task_dao.delete_task(task_id)
        finally:
            task_run_registry.release(task_id, delete_token)
        if not deleted:
            return R.error(msg="任务不存在", code=404)
        return R.success(
            {"task_id": task_id, "deleted": True, "cleanup": cleanup},
            msg="任务记录已删除",
        )
    except Exception as e:
        logger.exception(f"删除任务失败 (task_id={task_id})")
        return R.error(msg=f"删除任务失败：{e}", code=500)


def _schedule_retry(background_tasks: BackgroundTasks, task_id: str, params: dict) -> None:
    """按参数快照重新执行任务。

    延迟 import 生成流程，避免本模块在离线单测里拉起 yt-dlp / 转写依赖；
    单测里也会替换本函数来验证入队逻辑。
    """
    from app.enmus.note_enums import DownloadQuality
    from app.routers.note import run_note_task

    try:
        quality = DownloadQuality(params.get("quality") or DownloadQuality.medium.value)
    except ValueError:
        quality = DownloadQuality.medium

    background_tasks.add_task(
        run_note_task,
        task_id,
        params.get("video_url"),
        params.get("platform"),
        quality,
        bool(params.get("link", False)),
        bool(params.get("screenshot", False)),
        params.get("model_name"),
        params.get("provider_id"),
        params.get("format") or [],
        params.get("style"),
        params.get("extras"),
        bool(params.get("video_understanding", False)),
        params.get("video_interval") or 0,
        params.get("grid_size") or [],
        params.get("quality_tier"),
        params.get("note_type"),
        params.get("note_style_type"),
        params.get("note_depth"),
        # 单任务转写策略：从快照回放，保证重试与首次提交用同一套引擎/模型/设备/语言
        bool(params.get("force_cpu", False)),
        params.get("transcriber_type"),
        params.get("whisper_model_size"),
        params.get("whisper_device"),
        params.get("language"),
    )
