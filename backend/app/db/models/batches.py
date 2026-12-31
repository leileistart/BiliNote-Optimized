"""FR-34：批量队列批次表。

一个批次 = 一次「多行粘贴 / 收藏夹整批」提交产生的 N 条任务。
批次只负责编排（谁先跑、暂停/继续/取消、进度统计），任务本体仍走 tasks 表。
"""
from sqlalchemy import Column, DateTime, Integer, String

from app.db.engine import Base


class Batch(Base):
    __tablename__ = "batches"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 批次名称：多行粘贴=用户输入或「粘贴批次」；收藏夹=「收藏夹：<标题>」
    name = Column(String, nullable=False)
    source = Column(String, nullable=False, default="paste")  # paste / playlist
    source_url = Column(String, nullable=True)  # playlist 时记录原始链接

    # pending / running / paused / done / cancelled
    status = Column(String, nullable=False, default="pending", index=True)

    total = Column(Integer, nullable=False, default=0)
    done = Column(Integer, nullable=False, default=0)
    failed = Column(Integer, nullable=False, default=0)
    skipped = Column(Integer, nullable=False, default=0)  # skipped_existing（已有笔记跳过）

    collection_id = Column(Integer, nullable=True)  # FR-35：整批归入的合集
    concurrency = Column(Integer, nullable=False, default=1)
    interval_min_ms = Column(Integer, nullable=False, default=2000)
    interval_max_ms = Column(Integer, nullable=False, default=5000)

    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
    finished_at = Column(DateTime, nullable=True)
