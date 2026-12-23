"""知识库调度器：到点触发每日简报 / 每周回顾。

  - 每日简报（默认 21:30）→ <vault>/Pageboy/Daily/YYYY-MM-DD.md（旧 vault 沿用 BiliNote/Daily）
  - 每周回顾（默认周日 20:00）→ <vault>/Pageboy/Weekly/YYYY-Www.md（旧 vault 沿用 BiliNote/Weekly）
  - 真正的生成逻辑在 app.services.knowledge_briefing.BriefingService，本类只负责
    读配置、判断到点、调用服务与隔离异常
  - 生成成功后按 knowledge_config 的 webhook 配置推送，与手动生成共用
    knowledge_webhook.notify_if_generated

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
        briefing_service: Any = None,
    ):
        self.config_manager = config_manager or knowledge_config_manager
        self.tick_seconds = tick_seconds
        self.briefing_service = briefing_service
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
        logger.info("知识库调度器已启动（每日简报 / 每周回顾）")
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

    # ---------------- 具体任务 ----------------

    def _service(self):
        if self.briefing_service is not None:
            return self.briefing_service
        # 延迟导入，避免调度器模块在应用启动时拉起 LLM / 服务依赖
        from app.services.knowledge_briefing import BriefingService

        return BriefingService()

    def _run_daily_brief(self, now: datetime) -> Dict[str, Any]:
        result = self._service().generate_daily(now.date())
        logger.info(
            f"[知识库调度] 每日简报 @ {now.date()} -> {result.get('status')}"
            f"（{result.get('message', '')}）"
        )
        self._push_webhook(result)
        return result

    def _run_weekly_review(self, now: datetime) -> Dict[str, Any]:
        result = self._service().generate_weekly(now.date())
        logger.info(
            f"[知识库调度] 每周回顾 @ {now.date()} -> {result.get('status')}"
            f"（{result.get('message', '')}）"
        )
        self._push_webhook(result)
        return result

    @staticmethod
    def _push_webhook(result: Dict[str, Any]) -> None:
        """生成成功后推送 webhook；与手动生成共用 knowledge_webhook.notify_if_generated。

        推送结果只写回 result["webhook"]，异常已在被调方内吞掉，
        所以定时简报不会因为 webhook 出问题而失败。
        """
        if not isinstance(result, dict):
            return
        # 延迟导入：调度器模块本身保持轻量，不在应用启动时拉起网络相关依赖
        from app.services.knowledge_webhook import notify_if_generated

        result["webhook"] = notify_if_generated(result)


knowledge_scheduler = KnowledgeScheduler()
