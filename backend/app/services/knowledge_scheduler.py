"""知识库调度器骨架。

当前只负责「到点触发」与配置读取：
  - 每日简报（默认 21:30）
  - 每周回顾（默认周日 20:00）

简报 / 周报的生成逻辑尚未实现（产品模板未定），所以两个任务只写日志并返回
``skipped_template_pending``，等模板确定后再往 `_run_daily_brief` /
`_run_weekly_review` 里填内容即可。

约束：
  - 跑在后端进程内的 daemon 线程里，stop() 不阻塞进程退出
  - 是否执行由 knowledge_config.enabled 控制（总开关）
  - 任何一次 tick / 任务异常都只记日志和 last_error，绝不冒泡影响主服务
"""

import threading
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from app.services.knowledge_config_manager import KnowledgeConfigManager, knowledge_config_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_TICK_SECONDS = 20.0


class KnowledgeScheduler:
    def __init__(
        self,
        config_manager: Optional[KnowledgeConfigManager] = None,
        tick_seconds: float = DEFAULT_TICK_SECONDS,
    ):
        self.config_manager = config_manager or knowledge_config_manager
        self.tick_seconds = tick_seconds
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._last_daily_key: Optional[str] = None
        self._last_weekly_key: Optional[str] = None
        self._state: Dict[str, Any] = {
            "running": False,
            "last_tick_at": None,
            "last_daily_brief_at": None,
            "last_weekly_review_at": None,
            "last_error": "",
        }

    # ---------------- 生命周期 ----------------

    def start(self) -> bool:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="knowledge-scheduler",
                daemon=True,
            )
            self._thread.start()
            self._state["running"] = True
        logger.info("知识库调度器已启动（每日简报 / 每周回顾为占位实现）")
        return True

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
            self._thread = None
            self._state["running"] = False
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        logger.info("知识库调度器已停止")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def state(self) -> Dict[str, Any]:
        with self._lock:
            data = dict(self._state)
        data["running"] = self.running
        return data

    # ---------------- 调度 ----------------

    def _loop(self) -> None:
        # 先等一个 tick 再执行，避免服务启动瞬间和初始化抢 SQLite 锁
        while not self._stop_event.wait(self.tick_seconds):
            try:
                self.tick()
            except Exception as e:  # 兜底：绝不让调度线程死掉
                logger.exception(f"知识库调度器 tick 异常（已忽略）：{e}")
                with self._lock:
                    self._state["last_error"] = f"{type(e).__name__}: {e}"

    def tick(self, now: Optional[datetime] = None) -> Dict[str, Any]:
        """执行一次到点检查；返回本次触发情况（便于测试与排查）。"""
        current = now or datetime.now()
        result = {"daily_brief": False, "weekly_review": False, "reason": ""}

        with self._lock:
            self._state["last_tick_at"] = current.isoformat(timespec="seconds")

        try:
            config = self.config_manager.get_config()
        except Exception as e:
            logger.warning(f"知识库调度器读取配置失败：{e}")
            with self._lock:
                self._state["last_error"] = f"读取配置失败：{e}"
            result["reason"] = "读取配置失败"
            return result

        if not config.get("enabled"):
            result["reason"] = "知识库总开关未启用"
            return result

        minute = current.strftime("%H:%M")
        date_key = current.date().isoformat()

        if minute == config.get("daily_brief_time") and self._last_daily_key != date_key:
            self._last_daily_key = date_key
            self._run_job("daily_brief", self._run_daily_brief, current)
            result["daily_brief"] = True

        if (
            current.weekday() == int(config.get("weekly_review_day", 6))
            and minute == config.get("weekly_review_time")
            and self._last_weekly_key != date_key
        ):
            self._last_weekly_key = date_key
            self._run_job("weekly_review", self._run_weekly_review, current)
            result["weekly_review"] = True

        return result

    def _run_job(self, job_name: str, job: Callable[[datetime], Any], now: datetime) -> None:
        """执行单个任务；异常只记录，不影响调度器与主服务。"""
        state_key = "last_daily_brief_at" if job_name == "daily_brief" else "last_weekly_review_at"
        try:
            job(now)
            with self._lock:
                self._state[state_key] = now.isoformat(timespec="seconds")
        except Exception as e:
            logger.exception(f"知识库调度任务 {job_name} 执行失败（已忽略）：{e}")
            with self._lock:
                self._state["last_error"] = f"{job_name} 失败：{type(e).__name__}: {e}"

    # ---------------- 占位任务 ----------------
    # 产品模板确定后在这里接入真实生成逻辑（读 daily/weekly 范围内的导出记录等）。

    def _run_daily_brief(self, now: datetime) -> Dict[str, Any]:
        logger.info(f"[知识库调度] 触发每日简报 @ {now.isoformat(timespec='seconds')}（生成逻辑待实现）")
        return {"job": "daily_brief", "status": "skipped_template_pending"}

    def _run_weekly_review(self, now: datetime) -> Dict[str, Any]:
        logger.info(f"[知识库调度] 触发每周回顾 @ {now.isoformat(timespec='seconds')}（生成逻辑待实现）")
        return {"job": "weekly_review", "status": "skipped_template_pending"}


knowledge_scheduler = KnowledgeScheduler()
