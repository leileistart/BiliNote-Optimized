"""持久化任务队列表。

与旧的 video_tasks 表并存（旧表只有 video_id/platform/task_id，供既有删除流程使用）。
本表承担「任务参数快照 + 状态 + 错误码 + 重试次数 + 时间戳 + 队列位置」，
让任务在进程重启后仍然可查、可重试。
"""
from sqlalchemy import Column, DateTime, Index, Integer, String, Text

from app.db.engine import Base


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 与 note_results/{task_id}.json、SSE、前端轮询共用同一个 ID
    task_id = Column(String, nullable=False, unique=True, index=True)
    video_id = Column(String, nullable=True)
    platform = Column(String, nullable=True)
    video_url = Column(String, nullable=True)
    title = Column(String, nullable=True)

    # PENDING / PARSING / DOWNLOADING / TRANSCRIBING / SUMMARIZING / FORMATTING
    # / SAVING / SUCCESS / FAILED / INTERRUPTED / CANCELLED
    status = Column(String, nullable=False, default="PENDING", index=True)
    stage = Column(String, nullable=True)          # 阶段内子状态，对应状态文件的 sub
    progress = Column(Integer, nullable=True)      # 0-100
    error_code = Column(String, nullable=True)     # TaskErrorCode.value
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    # 当前执行实例 token：旧实例 token 不匹配时不能覆盖数据库状态
    run_id = Column(String, nullable=True)
    # 最近一次有进展的时间（心跳），用于区分「还在跑」和「卡住没进展」
    last_progress_at = Column(DateTime, nullable=True)

    # 1 起递增；0 表示已开始执行 / 已结束，不再排队
    queue_position = Column(Integer, nullable=False, default=0)
    # 生成参数快照（JSON），重试时直接回放；不包含任何 API Key
    params_json = Column(Text, nullable=True)

    # FR-34：批次归属（老库由 ensure_task_compat_columns 幂等补列）
    batch_id = Column(Integer, nullable=True, index=True)
    batch_seq = Column(Integer, nullable=True)  # 批内序号，1 起递增，决定执行顺序

    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("ix_tasks_video_platform", "video_id", "platform"),
        Index("ix_tasks_status_created", "status", "created_at"),
    )
