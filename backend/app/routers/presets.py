"""FR-21：生成预设 API + 自定义要求红线检测接口。

- GET    /api/presets            列表（含 4 个内置）
- POST   /api/presets            新建（另存为预设）
- PATCH  /api/presets/{id}       更新（内置拒改）
- DELETE /api/presets/{id}       删除（内置拒删）
- POST   /api/presets/import     JSON 批量导入（未知枚举报条目序号）
- GET    /api/presets/export     JSON 导出（schema_version）
- GET    /api/presets/recommend  规则版推荐（不调 LLM）
- POST   /api/extras/check       自定义要求红线检测（前端 400ms 防抖调用）
"""
import json
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import preset_dao
from app.gpt.extras_guard import check_extras, normalize_extras
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(tags=["presets"])


class PresetPayload(BaseModel):
    # PATCH 时 name 可不传（只改部分字段）；POST 前在 create_preset 里强校验
    name: Optional[str] = None
    description: Optional[str] = None
    model_name: Optional[str] = None
    provider_id: Optional[str] = None
    note_depth: Optional[str] = "standard"
    format: Optional[List[str]] = None
    extras: Optional[str] = None
    transcriber_type: Optional[str] = None
    whisper_model_size: Optional[str] = None
    whisper_device: Optional[str] = None
    language: Optional[str] = None
    default_collection_id: Optional[int] = None


class ImportRequest(BaseModel):
    presets: List[dict]


class ExtrasCheckRequest(BaseModel):
    extras: Optional[str] = None
    format: Optional[List[str]] = None
    note_depth: Optional[str] = "standard"


@router.get("/presets")
def list_presets():
    try:
        return R.success({"items": preset_dao.list_presets()})
    except Exception as e:
        logger.exception(f"获取预设列表失败: {e}")
        return R.error(f"获取预设列表失败: {e}")


@router.post("/presets")
def create_preset(payload: PresetPayload):
    try:
        preset = preset_dao.create_preset(payload.model_dump(exclude_none=True))
        return R.success(preset, msg="预设已保存")
    except ValueError as e:
        return R.error(str(e), code="PRESET_INVALID")
    except Exception as e:
        logger.exception(f"保存预设失败: {e}")
        return R.error(f"保存预设失败: {e}")


@router.patch("/presets/{preset_id}")
def update_preset(preset_id: int, payload: PresetPayload):
    try:
        preset = preset_dao.update_preset(preset_id, payload.model_dump(exclude_none=True))
        if not preset:
            return R.error("预设不存在", code="PRESET_NOT_FOUND")
        return R.success(preset, msg="预设已更新")
    except ValueError as e:
        return R.error(str(e), code="PRESET_INVALID")
    except Exception as e:
        logger.exception(f"更新预设失败: {e}")
        return R.error(f"更新预设失败: {e}")


@router.delete("/presets/{preset_id}")
def delete_preset(preset_id: int):
    try:
        if not preset_dao.delete_preset(preset_id):
            return R.error("预设不存在", code="PRESET_NOT_FOUND")
        return R.success({"deleted": True}, msg="预设已删除")
    except ValueError as e:
        return R.error(str(e), code="PRESET_BUILTIN")
    except Exception as e:
        logger.exception(f"删除预设失败: {e}")
        return R.error(f"删除预设失败: {e}")


@router.post("/presets/import")
def import_presets(payload: ImportRequest):
    try:
        result = preset_dao.import_presets(payload.presets)
        return R.success(result, msg=f"导入完成：成功 {result['imported']} 条，跳过 {result['skipped']} 条，拒绝 {len(result['rejected'])} 条")
    except Exception as e:
        logger.exception(f"导入预设失败: {e}")
        return R.error(f"导入预设失败: {e}")


@router.get("/presets/export")
def export_presets():
    try:
        return R.success(preset_dao.export_presets())
    except Exception as e:
        logger.exception(f"导出预设失败: {e}")
        return R.error(f"导出预设失败: {e}")


# ---------------- 规则版推荐（不调 LLM） ----------------

# 标题关键词 → 预设名（顺序即优先级）
_KEYWORD_RULES = [
    ("网课精讲", ("课程", "教程", "实战", "网课", "精讲", "入门", "从零", "手把手")),
    ("会议 / 播客", ("会议", "访谈", "播客", "复盘", "对谈", "圆桌", "纪要", "对话")),
    ("资讯速览", ("资讯", "快讯", "新闻", "日报", "评测", "速览", "简讯")),
]


@router.get("/presets/recommend")
def recommend_preset(
    platform: Optional[str] = None,
    duration: Optional[int] = None,
    title: Optional[str] = None,
    last_used: Optional[int] = None,
):
    """规则版智能推荐：标题关键词 → 长时长 → 上次使用 → 通用笔记。

    返回 {preset_id, preset_name, reason}；推荐只做「高亮 + 一键采用」，不自动替用户提交。
    """
    try:
        presets = preset_dao.list_presets()
        if not presets:
            return R.success({"preset_id": None, "preset_name": None, "reason": ""})
        by_name = {p["name"]: p for p in presets}
        title_text = title or ""

        # ① 标题关键词
        for name, keywords in _KEYWORD_RULES:
            if name in by_name and any(k in title_text for k in keywords):
                preset = by_name[name]
                return R.success({
                    "preset_id": preset["id"],
                    "preset_name": preset["name"],
                    "reason": f"标题提到{'/'.join(k for k in keywords if k in title_text)[:12]}，适合「{name}」",
                })

        # ② 时长 ≥ 45 分钟且无关键词：课程类/长内容按平台择一
        if duration and int(duration) >= 45 * 60:
            long_name = "网课精讲" if (platform or "").lower() in ("bilibili", "youtube") else "会议 / 播客"
            if long_name in by_name:
                preset = by_name[long_name]
                return R.success({
                    "preset_id": preset["id"],
                    "preset_name": preset["name"],
                    "reason": f"视频超过 45 分钟，适合「{long_name}」慢慢读",
                })

        # ③ 上次使用
        if last_used:
            preset = next((p for p in presets if p["id"] == int(last_used)), None)
            if preset:
                return R.success({
                    "preset_id": preset["id"],
                    "preset_name": preset["name"],
                    "reason": "你上次用的是这个",
                })

        # ④ 兜底：通用笔记
        preset = by_name.get("通用笔记") or presets[0]
        return R.success({
            "preset_id": preset["id"],
            "preset_name": preset["name"],
            "reason": "",
        })
    except Exception as e:
        logger.exception(f"预设推荐失败: {e}")
        return R.success({"preset_id": None, "preset_name": None, "reason": ""})


# ---------------- extras 红线检测 ----------------

@router.post("/extras/check")
def extras_check(payload: ExtrasCheckRequest):
    try:
        result = check_extras(
            payload.extras,
            fmt=payload.format or [],
            note_style_type="general",
            note_depth=payload.note_depth or "standard",
        )
        return R.success({
            "level": result.level,
            "normalized": result.normalized,
            "violations": result.violations,
            "conflicts": result.conflicts,
            "warnings": result.warnings,
        })
    except Exception as e:
        logger.exception(f"extras 检测失败: {e}")
        return R.error(f"检测失败: {e}")
