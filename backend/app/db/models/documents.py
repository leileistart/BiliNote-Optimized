"""笔记库表：documents / tags / collections 及其关联表。

与「服务端笔记库地基」保持同一份 schema：
  - document_id 复用 task_id，note_results/{task_id}.json、旧 video_tasks 记录和笔记库一一对应
  - 标签、合集走关系表（tags/document_tags、collections/document_collections）
  - 知识库导出新增的 key_points / quotes / status 三列由 knowledge_migrations 负责给老库补列
"""
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)

from app.db.engine import Base


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, nullable=False, unique=True, index=True)
    task_id = Column(String, nullable=True, unique=True, index=True)
    video_id = Column(String, nullable=True, index=True)
    platform = Column(String, nullable=True, index=True)
    title = Column(String, nullable=True)
    duration = Column(Float, nullable=True)
    cover_url = Column(String, nullable=True)
    source_url = Column(String, nullable=True)
    language = Column(String, nullable=True)
    summary = Column(Text, nullable=True)
    content = Column(Text, nullable=True)        # Markdown 正文
    # 书面原文（第二份产物）：正文 + 状态（ok/partial/failed/skipped）
    verbatim_content = Column(Text, nullable=True)
    verbatim_status = Column(String(16), nullable=True)
    favorite = Column(Boolean, nullable=False, default=False, index=True)
    # ---- 笔记类型 / 深度（P1 收尾，老库由迁移补列；回填失败保留 NULL）----
    note_style_type = Column(String(32), nullable=True, default="general")
    note_depth = Column(String(32), nullable=True, default="standard")
    # ---- 知识库导出扩展列（老库由迁移补列）----
    key_points = Column(Text, nullable=False, default="[]")
    quotes = Column(Text, nullable=False, default="[]")
    status = Column(String(32), nullable=False, default="processed")
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)


class Tag(Base):
    __tablename__ = "tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True, index=True)
    created_at = Column(DateTime, nullable=False)


class DocumentTag(Base):
    __tablename__ = "document_tags"

    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id = Column(Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True)


class Collection(Base):
    __tablename__ = "collections"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)


class DocumentCollection(Base):
    __tablename__ = "document_collections"

    document_id = Column(
        Integer, ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    collection_id = Column(
        Integer, ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True
    )
