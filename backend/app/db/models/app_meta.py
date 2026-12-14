"""键值型元信息表：记录 schema 版本与一次性迁移/回填是否完成。"""
from sqlalchemy import Column, DateTime, String, Text

from app.db.engine import Base


class AppMeta(Base):
    __tablename__ = "app_meta"

    key = Column(String, primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, nullable=True)
