"""FR-30：推送目标 / 推送流水 DAO。

- secret_json 只落本地、永不回显（接口只回 configured + 前 4 位摘要 + updated_at）；
- 不写日志（logger 一律不碰 secret 字段）。
"""
import json
from datetime import datetime
from typing import Optional

from app.db.engine import get_db
from app.db.models.push import PushRecord, PushTarget
from app.utils.logger import get_logger

logger = get_logger(__name__)

VALID_TYPES = {"feishu", "feishu_bot", "notion", "flomo"}


def _now() -> datetime:
    return datetime.now()


def _to_dict(row: PushTarget, *, with_secret: bool = False) -> dict:
    try:
        config = json.loads(row.config_json or "{}")
    except Exception:
        config = {}
    data = {
        "id": row.id,
        "type": row.type,
        "name": row.name,
        "config": config,
        "enabled": bool(row.enabled),
        "last_check_at": row.last_check_at.isoformat() if row.last_check_at else None,
        "last_error": row.last_error,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if with_secret:
        data["secret_json"] = row.secret_json or "{}"
    else:
        # 永不回显：只给「已配置」与摘要（前 4 位）
        try:
            secret = json.loads(row.secret_json or "{}")
        except Exception:
            secret = {}
        hints = {}
        for key, value in (secret or {}).items():
            text = str(value or "")
            hints[f"{key}_hint"] = text[:4] if text else ""
        data["secret_configured"] = bool(any(str(v or "").strip() for v in (secret or {}).values()))
        data.update(hints)
    return data


def _load_secret(row: PushTarget) -> dict:
    try:
        value = json.loads(row.secret_json or "{}")
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def list_targets() -> list:
    with _session() as db:
        rows = db.query(PushTarget).order_by(PushTarget.id.asc()).all()
        return [_to_dict(r) for r in rows]


def get_target(target_id: int, *, with_secret: bool = True) -> Optional[dict]:
    with _session() as db:
        row = db.query(PushTarget).filter(PushTarget.id == target_id).first()
        return _to_dict(row, with_secret=with_secret) if row else None


def _get_row(db, target_id: int) -> Optional[PushTarget]:
    return db.query(PushTarget).filter(PushTarget.id == target_id).first()


def create_target(
    type: str,
    name: str,
    config: Optional[dict] = None,
    secret: Optional[dict] = None,
) -> dict:
    if type not in VALID_TYPES:
        raise ValueError(f"不支持的推送类型：{type}（可选 {'/'.join(sorted(VALID_TYPES))}）")
    if not (name or "").strip():
        raise ValueError("名称不能为空")
    with _session() as db:
        now = _now()
        row = PushTarget(
            type=type,
            name=name.strip(),
            config_json=json.dumps(config or {}, ensure_ascii=False),
            secret_json=json.dumps(secret or {}, ensure_ascii=False),
            enabled=True,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def update_target(
    target_id: int,
    *,
    name: Optional[str] = None,
    config: Optional[dict] = None,
    secret: Optional[dict] = None,
    enabled: Optional[bool] = None,
) -> Optional[dict]:
    """secret 传了才覆盖（设置页留空 = 不改凭据）。"""
    with _session() as db:
        row = _get_row(db, target_id)
        if not row:
            return None
        if name is not None and name.strip():
            row.name = name.strip()
        if config is not None:
            row.config_json = json.dumps(config, ensure_ascii=False)
        if secret is not None:
            row.secret_json = json.dumps(secret, ensure_ascii=False)
        if enabled is not None:
            row.enabled = bool(enabled)
        row.updated_at = _now()
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def delete_target(target_id: int) -> bool:
    with _session() as db:
        row = _get_row(db, target_id)
        if not row:
            return False
        db.query(PushRecord).filter(PushRecord.target_id == target_id).delete()
        db.delete(row)
        db.commit()
        return True


def mark_check(target_id: int, ok: bool, error: Optional[str] = None) -> None:
    with _session() as db:
        row = _get_row(db, target_id)
        if not row:
            return
        row.last_check_at = _now()
        row.last_error = None if ok else (error or "未知错误")
        row.updated_at = _now()
        db.commit()


def record_push(
    document_id: str,
    target_id: int,
    *,
    external_id: Optional[str] = None,
    external_url: Optional[str] = None,
    status: str = "ok",
    error: Optional[str] = None,
) -> None:
    with _session() as db:
        db.add(
            PushRecord(
                document_id=document_id,
                target_id=target_id,
                external_id=external_id,
                external_url=external_url,
                status=status,
                error=error,
                created_at=_now(),
            )
        )
        db.commit()


def list_records(document_id: Optional[str] = None, target_id: Optional[int] = None) -> list:
    with _session() as db:
        query = db.query(PushRecord).order_by(PushRecord.id.desc())
        if document_id:
            query = query.filter(PushRecord.document_id == document_id)
        if target_id:
            query = query.filter(PushRecord.target_id == target_id)
        return [
            {
                "id": r.id,
                "document_id": r.document_id,
                "target_id": r.target_id,
                "external_id": r.external_id,
                "external_url": r.external_url,
                "status": r.status,
                "error": r.error,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in query.limit(200).all()
        ]


from contextlib import contextmanager


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()
