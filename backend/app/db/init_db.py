from app.db.models.models import Model
from app.db.models.providers import Provider
from app.db.models.video_tasks import VideoTask
# 新增表必须在这里 import，create_all 才能感知到
from app.db.models.tasks import Task  # noqa: F401
from app.db.models.documents import (  # noqa: F401
    Collection,
    Document,
    DocumentCollection,
    DocumentTag,
    Tag,
)
from app.db.models.app_meta import AppMeta  # noqa: F401
from app.db.engine import get_engine, Base


def init_db():
    engine = get_engine()

    # 只做“新增表”，不会改动已有表结构；老库升级后旧表/旧数据保持原样
    Base.metadata.create_all(bind=engine)

    # schema 版本登记 + 首次启动回填历史笔记（幂等）
    from app.db.migrations import run_migrations
    return run_migrations()
