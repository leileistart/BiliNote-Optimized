"""笔记库表：documents / tags / collections 及其关联表。

document_id 直接复用任务的 task_id，这样 note_results/{task_id}.json、
旧 video_tasks 记录和新笔记库天然一一对应，回填与去重都很简单。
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
    favorite = Column(Boolean, nullable=False, default=False, index=True)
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
