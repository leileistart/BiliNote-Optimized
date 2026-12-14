"""知识库（Obsidian 导出）相关的数据表。

三张表分工：
  - knowledge_config：单行配置（id 固定为 1），存 vault 路径、导出开关、调度时间等
  - documents：BiliNote 已加工文档的索引，document_id 是知识库侧主键，
    bili_task_id 对应生成笔记时的 task_id；标签 / 合集 / 摘要等元信息从这里读取
  - knowledge_exports：每次导出尝试的流水（成功 / 冲突 / 失败），用于幂等与冲突判定
"""

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text, func, Index

from app.db.engine import Base

# 单行配置的主键，避免出现多行互相覆盖
KNOWLEDGE_CONFIG_ROW_ID = 1


class KnowledgeConfig(Base):
    __tablename__ = "knowledge_config"

    id = Column(Integer, primary_key=True)
    # Obsidian vault 的绝对路径；未配置时为空字符串
    vault_path = Column(String, nullable=False, default="")
    # vault 内的目标文件夹，支持多级（如 BiliNote/Inbox）
    target_folder = Column(String, nullable=False, default="BiliNote/Inbox")
    auto_export = Column(Boolean, nullable=False, default=False)
    webhook_enabled = Column(Boolean, nullable=False, default=False)
    webhook_url = Column(String, nullable=False, default="")
    # HH:MM 24 小时制
    daily_brief_time = Column(String, nullable=False, default="21:30")
    weekly_review_time = Column(String, nullable=False, default="20:00")
    # Python weekday 语义：0=周一 ... 6=周日
    weekly_review_day = Column(Integer, nullable=False, default=6)
    # 知识库总开关（同时控制自动导出与调度器）
    enabled = Column(Boolean, nullable=False, default=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class Document(Base):
    __tablename__ = "documents"

    # 知识库文档 ID（UUID），与 BiliNote 生成任务解耦
    id = Column(String, primary_key=True)
    bili_task_id = Column(String, nullable=False, unique=True)
    title = Column(String, nullable=False, default="")
    platform = Column(String, nullable=False, default="")
    url = Column(String, nullable=False, default="")
    duration = Column(Float, nullable=False, default=0)
    # JSON 字符串数组，保持与现有项目「SQLite + Text」的简单风格一致
    tags = Column(Text, nullable=False, default="[]")
    collections = Column(Text, nullable=False, default="[]")
    summary = Column(Text, nullable=False, default="")
    key_points = Column(Text, nullable=False, default="[]")
    quotes = Column(Text, nullable=False, default="[]")
    # 文档生命周期：processed（已加工）/ inbox（待归并）等，由后续 Agent 维护
    status = Column(String, nullable=False, default="processed")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class KnowledgeExport(Base):
    __tablename__ = "knowledge_exports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, nullable=False)
    file_path = Column(String, nullable=False, default="")
    exported_at = Column(DateTime, server_default=func.now())
    # success / conflict / failed
    status = Column(String, nullable=False)
    # 失败原因或冲突提示（成功时为空）
    error = Column(Text, nullable=False, default="")
    # 写入文件的 sha256，用于判断用户是否在 Obsidian 里改过
    content_hash = Column(String(64), nullable=False, default="")

    __table_args__ = (
        Index("ix_knowledge_exports_document_id", "document_id"),
    )
