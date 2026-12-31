from sqlalchemy import Column, Integer, String, Text, DateTime, Index, UniqueConstraint

from app.db.engine import Base


class DocumentVersion(Base):
    """FR-29：笔记版本历史。

    - document_id 复用 documents.document_id（String，即 task_id 风格 id）；
    - 唯一约束 (document_id, version_no)；
    - meta_json：{model, note_style_type, note_depth, preset_id, preset_name,
      extras, source: generate|regenerate|edit|rollback}；
    - 回滚 = 把旧版内容写为当前并新增一个版本（不删除任何旧版）。
    """

    __tablename__ = "document_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    content_md = Column(Text, nullable=False)
    meta_json = Column(Text, nullable=True, default="{}")
    created_at = Column(DateTime, nullable=False)

    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_doc_version"),
        Index("ix_doc_versions_doc_created", "document_id", "created_at"),
    )
