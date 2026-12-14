"""知识库调度器骨架测试：只用假配置，不启真实线程 / 不依赖数据库。"""

from datetime import datetime

from app.services.knowledge_scheduler import KnowledgeScheduler


class FakeConfigManager:
    def __init__(self, **overrides):
        self.config = {
            "enabled": True,
            "daily_brief_time": "21:30",
            "weekly_review_time": "20:00",
            "weekly_review_day": 6,  # 周日
        }
        self.config.update(overrides)

    def get_config(self, db=None):
        return dict(self.config)


def make_scheduler(**overrides):
    scheduler = KnowledgeScheduler(config_manager=FakeConfigManager(**overrides), tick_seconds=60)
    calls = {"daily": [], "weekly": []}
    scheduler._run_daily_brief = lambda now: calls["daily"].append(now)
    scheduler._run_weekly_review = lambda now: calls["weekly"].append(now)
    return scheduler, calls


def test_daily_brief_fires_only_at_configured_minute():
    scheduler, calls = make_scheduler()

    early = scheduler.tick(now=datetime(2026, 3, 5, 21, 29))
    on_time = scheduler.tick(now=datetime(2026, 3, 5, 21, 30))
    repeat = scheduler.tick(now=datetime(2026, 3, 5, 21, 30, 40))

    assert early["daily_brief"] is False
    assert on_time["daily_brief"] is True
    assert repeat["daily_brief"] is False  # 同一分钟内只触发一次
    assert len(calls["daily"]) == 1
    assert scheduler.state()["last_daily_brief_at"] == "2026-03-05T21:30:00"


def test_weekly_review_fires_on_sunday_only():
    scheduler, calls = make_scheduler()

    thursday = scheduler.tick(now=datetime(2026, 3, 5, 20, 0))
    sunday = scheduler.tick(now=datetime(2026, 3, 8, 20, 0))

    assert thursday["weekly_review"] is False
    assert sunday["weekly_review"] is True
    assert len(calls["weekly"]) == 1
    assert scheduler.state()["last_weekly_review_at"] == "2026-03-08T20:00:00"


def test_disabled_switch_blocks_all_jobs():
    scheduler, calls = make_scheduler(enabled=False)

    result = scheduler.tick(now=datetime(2026, 3, 8, 20, 0))

    assert result["daily_brief"] is False
    assert result["weekly_review"] is False
    assert "总开关" in result["reason"]
    assert calls == {"daily": [], "weekly": []}


def test_job_failure_does_not_break_tick():
    scheduler, _ = make_scheduler()

    def _boom(now):
        raise RuntimeError("模板未定义")

    scheduler._run_daily_brief = _boom

    result = scheduler.tick(now=datetime(2026, 3, 5, 21, 30))

    # tick 本身不抛异常，失败信息落到 last_error，且不会在同一分钟内反复重试
    assert result["daily_brief"] is True
    assert "模板未定义" in scheduler.state()["last_error"]
    retry = scheduler.tick(now=datetime(2026, 3, 5, 21, 30, 30))
    assert retry["daily_brief"] is False


def test_start_and_stop_are_safe():
    scheduler, _ = make_scheduler()

    assert scheduler.start() is True
    assert scheduler.start() is False  # 重复 start 不会起第二个线程
    assert scheduler.running is True
    scheduler.stop()
    assert scheduler.running is False


def test_default_config_values():
    from app.services.knowledge_config_manager import (
        DEFAULT_DAILY_BRIEF_TIME,
        DEFAULT_TARGET_FOLDER,
        DEFAULT_WEEKLY_REVIEW_DAY,
        DEFAULT_WEEKLY_REVIEW_TIME,
    )

    assert DEFAULT_TARGET_FOLDER == "BiliNote/Inbox"
    assert DEFAULT_DAILY_BRIEF_TIME == "21:30"
    assert DEFAULT_WEEKLY_REVIEW_TIME == "20:00"
    assert DEFAULT_WEEKLY_REVIEW_DAY == 6
