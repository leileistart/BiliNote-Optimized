from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime

from app.db.engine import Base


class Preset(Base):
    """FR-21：生成预设 = 一次生成的全部可调参数的命名快照。

    payload_json 结构（不含笔记类型，D-11）：
      {
        "name": str,
        "description": str ≤ 60 字,
        "model_name": str | null,      # null=跟随全局默认
        "provider_id": str | null,
        "note_depth": "brief" | "standard",
        "format": ["toc", "link", "screenshot"],
        "extras": str ≤ 500 字,
        "transcriber_type": str | null,
        "whisper_model_size": str | null,
        "whisper_device": str | null,
        "language": str | null,
        "default_collection_id": int | null
      }
    """

    __tablename__ = "presets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, index=True)
    payload_json = Column(Text, nullable=False, default="{}")
    builtin = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)
