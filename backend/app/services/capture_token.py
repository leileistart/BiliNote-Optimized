"""手机投递令牌：生成 / 校验 / 作废。

设计要点：
  - 明文令牌只在生成（含轮换）时返回一次，数据库只存 sha256 摘要 + 展示前缀
  - 校验用 hmac.compare_digest 做常量时间比较，避免逐字节比较泄漏信息
  - 过期时间为可选项：CAPTURE_TOKEN_TTL_DAYS <= 0 表示长期有效
"""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.db import capture_dao
from app.utils.logger import get_logger

logger = get_logger(__name__)

TOKEN_PREFIX = "blc_"
TOKEN_BYTES = 32
DEFAULT_TTL_DAYS = 180
TOKEN_HINT_LENGTH = 8


def _now() -> datetime:
    return datetime.now()


def _ttl_days() -> int:
    try:
        return int(os.getenv("CAPTURE_TOKEN_TTL_DAYS", str(DEFAULT_TTL_DAYS)))
    except (TypeError, ValueError):
        return DEFAULT_TTL_DAYS


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token_value() -> str:
    return f"{TOKEN_PREFIX}{secrets.token_urlsafe(TOKEN_BYTES)}"


def token_hint(token: str) -> str:
    """展示用前缀：不泄漏足够猜解的熵，只够用户辨认。"""
    return f"{token[:TOKEN_HINT_LENGTH]}…"


def issue_token(db: Optional[Session] = None) -> Dict[str, Any]:
    """生成（或轮换）令牌，返回明文与过期时间；明文不落库。"""
    token = new_token_value()
    now = _now()
    ttl = _ttl_days()
    expires_at = now + timedelta(days=ttl) if ttl > 0 else None
    state = capture_dao.save_token(
        token_hash=hash_token(token),
        token_hint=token_hint(token),
        created_at=now,
        expires_at=expires_at,
        db=db,
    )
    logger.info(f"手机投递令牌已生成/轮换（前缀 {state['token_hint']}）")
    return {
        "token": token,
        "token_hint": state["token_hint"],
        "created_at": state["created_at"],
        "expires_at": state["expires_at"],
    }


def revoke_token(db: Optional[Session] = None) -> bool:
    removed = capture_dao.delete_token(db=db)
    if removed:
        logger.info("手机投递令牌已作废")
    return removed


def token_state(db: Optional[Session] = None) -> Dict[str, Any]:
    """令牌状态：是否存在、创建时间、最近使用、是否已过期；不返回明文。"""
    state = capture_dao.get_token_state(db=db)
    state["expired"] = _is_expired(state.get("expires_at"))
    return state


def _is_expired(expires_at: Optional[str]) -> bool:
    if not expires_at:
        return False
    try:
        return datetime.fromisoformat(str(expires_at)) <= _now()
    except ValueError:
        return False


def verify_token(token: Optional[str], db: Optional[Session] = None, touch: bool = True) -> bool:
    """校验明文令牌；命中时刷新最近使用时间。"""
    text = str(token or "").strip()
    if not text:
        return False
    row = capture_dao.get_token_row(db=db)
    if row is None or not (row.token_hash or ""):
        return False
    if row.expires_at is not None and row.expires_at <= _now():
        return False
    if not hmac.compare_digest(hash_token(text), row.token_hash):
        return False
    if touch:
        try:
            capture_dao.touch_last_used(_now(), db=db)
        except Exception as e:
            # 记录「最近使用」失败不应让投递失败
            logger.warning(f"更新投递令牌最近使用时间失败（已忽略）：{e}")
    return True
