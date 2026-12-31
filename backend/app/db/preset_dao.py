"""FR-21：生成预设 DAO（presets 表）。

- 预设 = 一次生成的全部可调参数的命名快照（不含笔记类型，D-11）；
- 首次建表写入 4 个内置预设（builtin=true，不可删、可复制）；
- 所有对外返回都是 dict。
"""
import json
from datetime import datetime
from typing import Optional

from sqlalchemy import func

from app.db.engine import get_db
from app.db.models.presets import Preset
from app.utils.logger import get_logger

logger = get_logger(__name__)

# 内置预设（D-11：无类型骨架，只有详略/输出项/模型/extras 的差别）
BUILTIN_PRESETS = [
    {
        "key": "p_general",
        "name": "通用笔记",
        "description": "什么视频都能用，先看结构",
        "payload": {
            "note_depth": "standard",
            "format": ["toc", "link"],
            "extras": "",
        },
    },
    {
        "key": "p_lesson",
        "name": "网课精讲",
        "description": "课程、教程、实操演示",
        "payload": {
            "note_depth": "standard",
            "format": ["toc", "link", "screenshot"],
            "extras": "重点保留代码片段、命令与操作步骤，术语首次出现时用一句话解释",
        },
    },
    {
        "key": "p_minutes",
        "name": "会议 / 播客",
        "description": "访谈、复盘、多人对话",
        "payload": {
            "note_depth": "standard",
            "format": ["toc", "link"],
            "extras": "按议题分段，提炼决议、责任人与待办时间点",
        },
    },
    {
        "key": "p_brief",
        "name": "资讯速览",
        "description": "新闻、快讯、短评测",
        "payload": {
            "note_depth": "brief",
            "format": ["link"],
            "extras": "先给结论，突出关键数据与时间点",
        },
    },
]

# 允许进入快照的字段（导入校验：未知字段丢弃）
ALLOWED_PAYLOAD_FIELDS = {
    "name",
    "description",
    "model_name",
    "provider_id",
    "note_depth",
    "format",
    "extras",
    "transcriber_type",
    "whisper_model_size",
    "whisper_device",
    "language",
    "default_collection_id",
}

VALID_DEPTHS = {"brief", "standard"}
VALID_FORMATS = {"toc", "link", "screenshot", "summary"}


def _now() -> datetime:
    return datetime.now()


def _to_dict(row: Preset) -> dict:
    try:
        payload = json.loads(row.payload_json or "{}")
    except Exception:
        payload = {}
    return {
        "id": row.id,
        "name": row.name,
        "builtin": bool(row.builtin),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        **payload,
    }


def _normalize_payload(raw: dict) -> tuple:
    """清洗 payload：未知字段丢弃；非法枚举报 ValueError（带条目序号由调用方补）。

    返回 (clean_payload, rejected: list[{"field","reason"}])
    """
    rejected = []
    clean = {}
    for key, value in (raw or {}).items():
        if key not in ALLOWED_PAYLOAD_FIELDS:
            rejected.append({"field": key, "reason": "未知字段已丢弃"})
            continue
        if key == "note_depth" and value not in (None, "", *VALID_DEPTHS):
            rejected.append({"field": key, "reason": f"非法详略档位：{value}（可选 brief/standard）"})
            continue
        if key == "format":
            if not isinstance(value, list):
                rejected.append({"field": key, "reason": "format 必须是数组"})
                continue
            bad = [f for f in value if f not in VALID_FORMATS]
            if bad:
                rejected.append({"field": key, "reason": f"非法输出项：{','.join(map(str, bad))}"})
                continue
        if key == "extras":
            text = str(value or "")
            if len(text) > 500:
                rejected.append({"field": key, "reason": "自定义要求超过 500 字"})
                continue
        if key == "name":
            value = str(value or "").strip()[:20]
        if key == "description":
            value = str(value or "").strip()[:60]
        clean[key] = value
    return clean, rejected


def seed_builtin_presets() -> int:
    """首次建表写入 4 个内置预设；已存在（按名字）则跳过。返回新写入条数。"""
    inserted = 0
    try:
        with _session() as db:
            for item in BUILTIN_PRESETS:
                exists = (
                    db.query(Preset)
                    .filter(func.lower(Preset.name) == item["name"].lower())
                    .first()
                )
                if exists:
                    continue
                payload = dict(item["payload"])
                payload["name"] = item["name"]
                payload["description"] = item["description"]
                now = _now()
                db.add(
                    Preset(
                        name=item["name"],
                        payload_json=json.dumps(payload, ensure_ascii=False),
                        builtin=True,
                        created_at=now,
                        updated_at=now,
                    )
                )
                inserted += 1
            db.commit()
    except Exception as e:
        logger.warning(f"写入内置预设失败（下次启动重试）：{e}")
    return inserted


def list_presets() -> list:
    with _session() as db:
        rows = db.query(Preset).order_by(Preset.builtin.desc(), Preset.id.asc()).all()
        return [_to_dict(r) for r in rows]


def get_preset(preset_id: int) -> Optional[dict]:
    with _session() as db:
        row = db.query(Preset).filter(Preset.id == preset_id).first()
        return _to_dict(row) if row else None


def create_preset(payload: dict) -> dict:
    clean, rejected = _normalize_payload(payload)
    if rejected:
        raise ValueError(rejected[0]["reason"])
    name = str(clean.get("name") or "").strip()
    if not name:
        raise ValueError("预设名称不能为空")
    with _session() as db:
        exists = db.query(Preset).filter(func.lower(Preset.name) == name.lower()).first()
        if exists:
            raise ValueError(f"预设已存在：{exists.name}")
        now = _now()
        row = Preset(
            name=name,
            payload_json=json.dumps(clean, ensure_ascii=False),
            builtin=False,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def update_preset(preset_id: int, payload: dict) -> Optional[dict]:
    clean, rejected = _normalize_payload(payload)
    if rejected:
        raise ValueError(rejected[0]["reason"])
    with _session() as db:
        row = db.query(Preset).filter(Preset.id == preset_id).first()
        if not row:
            return None
        if row.builtin:
            raise ValueError("内置预设不可修改，可复制后改")
        current = json.loads(row.payload_json or "{}")
        current.update(clean)
        if "name" in clean:
            row.name = str(clean["name"]).strip() or row.name
        row.payload_json = json.dumps(current, ensure_ascii=False)
        row.updated_at = _now()
        db.commit()
        db.refresh(row)
        return _to_dict(row)


def delete_preset(preset_id: int) -> bool:
    with _session() as db:
        row = db.query(Preset).filter(Preset.id == preset_id).first()
        if not row:
            return False
        if row.builtin:
            raise ValueError("内置预设不可删除")
        db.delete(row)
        db.commit()
        return True


def import_presets(items: list) -> dict:
    """批量导入：同 id/同名校验、未知枚举拒绝并报条目序号。

    返回 {imported, skipped, rejected:[{index, reason}], renamed}
    """
    imported = skipped = renamed = 0
    rejected = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            rejected.append({"index": index, "reason": "条目必须是对象"})
            continue
        try:
            clean, rejected_fields = _normalize_payload(item)
            if rejected_fields:
                rejected.append({"index": index, "reason": rejected_fields[0]["reason"]})
                continue
            name = str(clean.get("name") or "").strip()
            if not name:
                rejected.append({"index": index, "reason": "缺少预设名称"})
                continue
            with _session() as db:
                exists = db.query(Preset).filter(func.lower(Preset.name) == name.lower()).first()
                if exists:
                    skipped += 1
                    continue
                now = _now()
                db.add(
                    Preset(
                        name=name,
                        payload_json=json.dumps(clean, ensure_ascii=False),
                        builtin=False,
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.commit()
            imported += 1
        except Exception as e:
            rejected.append({"index": index, "reason": str(e)})
    return {"imported": imported, "skipped": skipped, "rejected": rejected, "renamed": renamed}


def export_presets() -> dict:
    return {
        "schema_version": 1,
        "exported_at": _now().isoformat(),
        "presets": [
            {k: v for k, v in p.items() if k not in ("id", "builtin", "created_at", "updated_at")}
            for p in list_presets()
        ],
    }


# 复用 document_dao 的 session 上下文（同一引擎）
from contextlib import contextmanager

from app.db.engine import get_engine


@contextmanager
def _session():
    db = next(get_db())
    try:
        yield db
    finally:
        db.close()
