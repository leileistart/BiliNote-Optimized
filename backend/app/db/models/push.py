from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime

from app.db.engine import Base


class PushTarget(Base):
    """FR-30：推送目标（飞书自建应用 / Notion / Flomo Webhook）。

    config_json：非敏感配置（host、folder_token、database_id 等）。
    secret_json：凭据（app_secret / integration_token / webhook 地址），永不回显、不写日志。
    """

    __tablename__ = "push_targets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    type = Column(String(16), nullable=False, index=True)  # feishu | notion | flomo
    name = Column(String, nullable=False)
    config_json = Column(Text, nullable=False, default="{}")
    secret_json = Column(Text, nullable=False, default="{}")
    enabled = Column(Boolean, nullable=False, default=True)
    last_check_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False)
    updated_at = Column(DateTime, nullable=False)


class PushRecord(Base):
    """FR-30：推送流水（一篇笔记 × 一个目标一条；供「已推送」提示与去重）。"""

    __tablename__ = "push_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(String, nullable=False, index=True)
    target_id = Column(Integer, nullable=False, index=True)
    external_id = Column(String, nullable=True)
    external_url = Column(String, nullable=True)
    status = Column(String(16), nullable=False, default="ok")  # ok | failed
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False)
