"""手机投递令牌表。

单行表（id=1）：投递令牌全局只有一枚，重新生成即轮换覆盖旧令牌，
不存在多枚令牌并存的情况，也就不需要按行区分归属。

安全约束：库里只存 sha256 摘要与展示用前缀（token_hint），
明文令牌只在生成时返回一次，任何读接口都不回显。
"""

from sqlalchemy import Column, DateTime, Integer, String

from app.db.engine import Base

CAPTURE_TOKEN_ROW_ID = 1


class CaptureToken(Base):
    __tablename__ = "capture_token"

    id = Column(Integer, primary_key=True)
    # sha256(明文令牌) 的十六进制串，长度固定 64
    token_hash = Column(String(64), nullable=False, default="")
    # 展示用前缀（如 blc_4f2a…），方便用户确认自己用的是哪一枚令牌
    token_hint = Column(String(24), nullable=False, default="")
    created_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
