"""FR-34：批量队列执行器。

后台守护线程轮询 active 批次：
- running 批次 → 批内运行中任务数 < concurrency 时，取下一条 PENDING 提交；
  两条之间 random.uniform(interval) 秒；单条失败不改批次状态，继续下一条；
- 全部条目终态 → 批次置 done；
- paused / pending 批次不提交（pending 在第一次轮询时自动转 running）。

提交 = 用独立线程跑 run_note_task（params 从快照回放），与手动任务共用
底层执行链路；批次并发上限 2，不与全局 worker 数联动。
"""
import random
import threading
import time
from typing import Optional

from app.db import batch_dao
from app.utils.logger import get_logger

logger = get_logger(__name__)

POLL_INTERVAL_S = 1.5

# 风控类错误码：命中即暂停批次（FR-35 §10.5；错误码由任务状态文件写入）
RISK_CONTROL_CODES = {"RISK_CONTROL", "-412", "-352", "RATE_LIMITED"}


class BatchRunner:
    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="batch-runner", daemon=True)
        self._thread.start()
        logger.info("批次执行器已启动")

    def stop(self) -> None:
        self._stop.set()

    # ---------------- 主循环 ----------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as e:
                logger.exception(f"批次轮询异常（下轮继续）: {e}")
            self._stop.wait(POLL_INTERVAL_S)

    def _tick(self) -> None:
        batches = batch_dao.list_batches(limit=20)
        for batch in batches:
            if self._stop.is_set():
                return
            status = batch["status"]
            if status == "pending":
                # 首轮轮询自动启动（入队接口不直接开跑，交给执行器统一节奏）
                batch_dao.mark_running(batch["id"])
                continue
            if status != "running":
                continue
            self._advance(batch)

    def _advance(self, batch: dict) -> None:
        batch_id = batch["id"]
        # 防御性检查：paused / cancelled / done 批次一律不再提交
        if batch.get("status") != "running":
            return
        try:
            # 批内已全部终态 → done
            if batch_dao.mark_done_if_finished(batch_id):
                logger.info(f"批次完成 (batch_id={batch_id})")
                return
            running = batch_dao.count_running_tasks(batch_id)
            if running >= batch["concurrency"]:
                return
            nxt = batch_dao.next_pending_task(batch_id)
            if not nxt:
                return
            # 批间随机间隔：启动新条目前睡一觉（守护线程睡得起）
            lo = batch["interval_min_ms"] / 1000.0
            hi = batch["interval_max_ms"] / 1000.0
            if hi > 0:
                time.sleep(random.uniform(lo, hi))
                if self._stop.is_set():
                    return
            self._submit(batch_id, nxt["task_id"])
        except Exception as e:
            logger.exception(f"推进批次失败 (batch_id={batch_id}): {e}")

    def _submit(self, batch_id: int, task_id: str) -> None:
        params = batch_dao.batch_task_params(batch_id, task_id)
        if params is None:
            logger.warning(f"批次任务参数缺失，标记失败 (task_id={task_id})")
            batch_dao.mark_task_skipped_existing(task_id)  # 状态独立，不让批次卡死
            return

        # 模型兜底（D-14「模型默认跟随设置」）：粘贴批次 / 收藏夹批次不挑模型，
        # 任务快照里没有 model_name/provider_id → 执行时按手机投递同一条规则
        # 取「第一个已启用且填了 Key 的供应商下的第一个模型」。执行时解析而非
        # 入队时写死，用户后配模型也能跑。
        if not params.get("model_name") or not params.get("provider_id"):
            try:
                from app.services.capture_service import resolve_default_model

                provider_id, model_name = resolve_default_model()
                params["provider_id"] = provider_id
                params["model_name"] = model_name
                logger.info(f"批次任务使用默认模型 (task_id={task_id}, model={model_name})")
            except Exception as e:
                # 没有可用供应商：把人话写进任务失败信息，批次正常推进（失败隔离）
                logger.warning(f"批次任务解析默认模型失败 (task_id={task_id}): {e}")
                try:
                    batch_dao.mark_task_failed_if_unfinished(
                        task_id, f"{e}（批量任务不挑模型，自动使用「设置 → 模型供应商」里的默认模型）"
                    )
                    return
                except Exception:
                    logger.exception(f"兜底标记任务失败异常 (task_id={task_id})")
                    return

        def _run() -> None:
            try:
                from app.routers.note import run_note_task
                from app.enmus.note_enums import DownloadQuality

                run_note_task(
                    task_id,
                    params.get("video_url"),
                    params.get("platform"),
                    DownloadQuality(params.get("quality") or "medium"),
                    link=bool(params.get("link")),
                    screenshot=bool(params.get("screenshot")),
                    model_name=params.get("model_name"),
                    provider_id=params.get("provider_id"),
                    _format=params.get("format"),
                    style=params.get("style"),
                    extras=params.get("extras"),
                    video_understanding=bool(params.get("video_understanding")),
                    video_interval=params.get("video_interval") or 0,
                    grid_size=params.get("grid_size") or [],
                    note_type=params.get("note_type"),
                    note_style_type=params.get("note_style_type"),
                    note_depth=params.get("note_depth"),
                    transcriber_type=params.get("transcriber_type"),
                    whisper_model_size=params.get("whisper_model_size"),
                    whisper_device=params.get("whisper_device"),
                    language=params.get("language"),
                    output_mode=params.get("output_mode"),
                )
            except Exception as e:
                logger.exception(f"批次任务执行异常 (task_id={task_id}): {e}")
                # 兜底：run_note_task 的同步校验类失败（如「请选择模型和提供者」）
                # 在进入任务状态机前就抛出，任务停在 PENDING → runner 无限重提。
                # 这里把未终态的任务标 FAILED，让批次正常推进（失败隔离）。
                try:
                    batch_dao.mark_task_failed_if_unfinished(task_id, str(e))
                except Exception:
                    logger.exception(f"兜底标记任务失败异常 (task_id={task_id})")

        thread = threading.Thread(target=_run, name=f"batch-task-{task_id[:8]}", daemon=True)
        thread.start()
        logger.info(f"批次任务已提交 (batch_id={batch_id}, task_id={task_id})")


# 模块级单例：main.py lifespan 启动
batch_runner = BatchRunner()
