"""手机投递令牌 DAO。

只负责「读写单行 capture_token 表」，哈希与校验规则放在
app/services/capture_token.py，方便离线单测替换。

所有函数都支持可选 db 会话（与 knowledge_dao 一致），
便于路由注入与用例隔离；不传时使用全局 SQLite 会话。
"""

from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.db.engine import SessionLocal
from app.db.models.capture import CAPTURE_TOKEN_ROW_ID, CaptureToken
from app.utils.logger import get_logger

logger = get_logger(__name__)


@contextmanager
def _session_scope(db: Optional[Session] = None):
    if db is not None:
        yield db
        return
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _dt_iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _to_dict(row: Optional[CaptureToken]) -> Dict[str, Any]:
    if row is None or not (row.token_hash or ""):
        return {
            "exists": False,
            "token_hint": "",
            "created_at": None,
            "expires_at": None,
            "last_used_at": None,
        }
    return {
        "exists": True,
        "token_hint": row.token_hint or "",
        "created_at": _dt_iso(row.created_at),
        "expires_at": _dt_iso(row.expires_at),
        "last_used_at": _dt_iso(row.last_used_at),
    }


def get_token_row(db: Optional[Session] = None) -> Optional[CaptureToken]:
    with _session_scope(db) as session:
        return session.get(CaptureToken, CAPTURE_TOKEN_ROW_ID)


def get_token_state(db: Optional[Session] = None) -> Dict[str, Any]:
    """返回令牌状态（不含明文与哈希）。"""
    return _to_dict(get_token_row(db=db))


def save_token(
    token_hash: str,
    token_hint: str,
    created_at: datetime,
    expires_at: Optional[datetime] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """写入（轮换）令牌：单行覆盖，旧令牌立即失效。"""
    with _session_scope(db) as session:
        row = session.get(CaptureToken, CAPTURE_TOKEN_ROW_ID)
        if row is None:
            row = CaptureToken(id=CAPTURE_TOKEN_ROW_ID)
            session.add(row)
        row.token_hash = token_hash
        row.token_hint = token_hint
        row.created_at = created_at
        row.expires_at = expires_at
        # 轮换后旧的「最近使用」不再有意义
        row.last_used_at = None
        session.commit()
        session.refresh(row)
        return _to_dict(row)


def touch_last_used(when: datetime, db: Optional[Session] = None) -> None:
    with _session_scope(db) as session:
        row = session.get(CaptureToken, CAPTURE_TOKEN_ROW_ID)
        if row is None:
            return
        row.last_used_at = when
        session.commit()


def delete_token(db: Optional[Session] = None) -> bool:
    """作废令牌；返回是否真的删掉了一枚。"""
    with _session_scope(db) as session:
        row = session.get(CaptureToken, CAPTURE_TOKEN_ROW_ID)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
