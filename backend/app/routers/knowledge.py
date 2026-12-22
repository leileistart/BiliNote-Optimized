"""知识库（Obsidian 导出 / 简报）路由。

接口：
  GET  /api/knowledge/config            读取配置（含调度器状态）
  PUT  /api/knowledge/config            局部更新配置
  POST /api/knowledge/config/test       只校验 vault 路径，不保存
  POST /api/knowledge/export/{document_id}  手动导出（document_id 也兼容历史 task_id）
  GET  /api/knowledge/exports?document_id=  查询导出记录
  POST /api/knowledge/briefing/run?type=daily|weekly&date=  手动生成简报 / 周报
  GET  /api/knowledge/briefing?type=&date=                  读取简报 / 周报
  POST /api/knowledge/webhook/test                          发送 webhook 测试消息
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.engine import get_db
from app.db import knowledge_dao
from app.services.knowledge_briefing import (
    BriefingError,
    BriefingService,
    parse_briefing_date,
)
from app.services.knowledge_config_manager import (
    KnowledgeConfigError,
    knowledge_config_manager,
)
from app.services.knowledge_export import ObsidianExporter
from app.services.knowledge_scheduler import knowledge_scheduler
from app.services.knowledge_webhook import notify_if_generated, send_test_message
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

BRIEFING_TYPES = ("daily", "weekly")


def _validate_briefing_type(value: Optional[str]):
    """校验简报类型；不合法时返回可直接展示的中文错误，而不是 FastAPI 的 422。"""
    if not value:
        return None, R.error(
            msg="缺少 type 参数：type 只能是 daily（日报）或 weekly（周报）", code=400
        )
    if value not in BRIEFING_TYPES:
        return None, R.error(msg="type 只能是 daily 或 weekly（日报 / 周报）", code=400)
    return value, None


class KnowledgeConfigRequest(BaseModel):
    """PUT 采用局部更新：只传需要改的字段。"""

    vault_path: Optional[str] = None
    target_folder: Optional[str] = None
    auto_export: Optional[bool] = None
    webhook_enabled: Optional[bool] = None
    webhook_url: Optional[str] = None
    daily_brief_time: Optional[str] = None
    weekly_review_time: Optional[str] = None
    weekly_review_day: Optional[int] = None
    enabled: Optional[bool] = None


class KnowledgePathTestRequest(BaseModel):
    """设置页「测试路径」：只校验，不保存。"""

    vault_path: Optional[str] = None
    target_folder: Optional[str] = None


class WebhookTestRequest(BaseModel):
    """「发送测试消息」：传了地址就用它，否则用已保存的 webhook_url。"""

    webhook_url: Optional[str] = None


def _config_payload(db: Session) -> dict:
    data = knowledge_config_manager.get_config(db=db)
    data["scheduler"] = knowledge_scheduler.state()
    return data


@router.get("/config")
def get_knowledge_config(db: Session = Depends(get_db)):
    try:
        return R.success(data=_config_payload(db))
    except Exception as e:
        logger.error(f"读取知识库配置失败：{e}", exc_info=True)
        return R.error(msg=f"读取知识库配置失败：{e}")


@router.put("/config")
def update_knowledge_config(data: KnowledgeConfigRequest, db: Session = Depends(get_db)):
    # exclude_none：未传 / 传 null 的字段不参与更新，避免误清空已有配置
    values = {k: v for k, v in data.model_dump().items() if v is not None}
    try:
        updated = knowledge_config_manager.update_config(values, db=db)
    except KnowledgeConfigError as e:
        return R.error(msg=str(e))
    except Exception as e:
        logger.error(f"保存知识库配置失败：{e}", exc_info=True)
        return R.error(msg=f"保存知识库配置失败：{e}")

    payload = dict(updated)
    payload["scheduler"] = knowledge_scheduler.state()
    return R.success(data=payload, msg="知识库配置已保存")


@router.post("/config/test")
def test_knowledge_config(data: KnowledgePathTestRequest):
    """只校验 vault 路径与目标文件夹，不写入配置。"""
    try:
        result = knowledge_config_manager.test_config(data.vault_path, data.target_folder)
    except Exception as e:
        logger.error(f"校验知识库路径失败：{e}", exc_info=True)
        result = {"ok": False, "message": f"路径校验失败：{e}"}
    return R.success(data=result, msg=result["message"])


@router.post("/export/{document_id}")
def export_document(document_id: str, db: Session = Depends(get_db)):
    try:
        result = ObsidianExporter().export_document(document_id, db=db)
    except Exception as e:
        logger.error(f"知识库导出异常 (document_id={document_id})：{e}", exc_info=True)
        return R.error(msg=f"导出失败：{e}")
    if result["status"] == "failed":
        return R.error(msg=result["message"], data=result)
    return R.success(data=result, msg=result["message"])


@router.get("/exports")
def list_exports(
    document_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    try:
        # document_id 优先按 documents.id 查；传入历史 task_id 时先解析成文档主键，
        # 保证导出接口和记录查询接口都能接受同一个标识。
        if document_id:
            document = knowledge_dao.get_document(document_id, db=db)
            if document is not None:
                document_id = document["document_id"]
        items = knowledge_dao.list_export_records(document_id=document_id, limit=limit, db=db)
    except Exception as e:
        logger.error(f"查询导出记录失败：{e}", exc_info=True)
        return R.error(msg=f"查询导出记录失败：{e}")
    return R.success(data={"items": items, "count": len(items)})


@router.post("/briefing/run")
def run_briefing(
    briefing_type: Optional[str] = Query(
        default=None, alias="type", description="daily 或 weekly"
    ),
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD，默认今天"),
    db: Session = Depends(get_db),
):
    """手动生成每日简报 / 每周回顾；与调度器走同一个服务。"""
    briefing_type, error = _validate_briefing_type(briefing_type)
    if error is not None:
        return error
    try:
        target = parse_briefing_date(date)
        if briefing_type == "daily":
            result = BriefingService().generate_daily(target, db=db)
        else:
            result = BriefingService().generate_weekly(target, db=db)
    except BriefingError as e:
        return R.error(msg=str(e), code=400)
    except KnowledgeConfigError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.error(f"生成 {briefing_type} 简报失败：{e}", exc_info=True)
        return R.error(msg=f"生成简报失败：{e}")

    if result["status"] == "failed":
        return R.error(msg=result["message"], data=result)

    # 简报推送：只在真正产出文件后触发；未启用 / 失败都只记日志，不影响生成结果。
    # 与定时调度器共用同一个入口，保证两条链路规则一致。
    result["webhook"] = notify_if_generated(result, db=db)

    return R.success(data=result, msg=result["message"])


@router.post("/webhook/test")
def test_webhook(
    data: Optional[WebhookTestRequest] = None,
    db: Session = Depends(get_db),
):
    """发一条测试消息，验证群机器人地址可用。"""
    url = data.webhook_url if data else None
    try:
        outcome = send_test_message(url=url, db=db)
    except Exception as e:
        logger.error(f"发送 webhook 测试消息失败：{e}", exc_info=True)
        return R.error(msg=f"发送测试消息失败：{e}")

    if not outcome.get("pushed"):
        return R.error(msg=outcome.get("reason") or "发送测试消息失败", data=outcome)
    return R.success(data=outcome, msg="测试消息已发送")


@router.get("/briefing")
def get_briefing(
    briefing_type: Optional[str] = Query(
        default=None, alias="type", description="daily 或 weekly"
    ),
    date: Optional[str] = Query(default=None, description="YYYY-MM-DD，默认今天"),
    db: Session = Depends(get_db),
):
    """读取已生成的简报 / 周报（文件不存在时 exists=false，不报错）。"""
    briefing_type, error = _validate_briefing_type(briefing_type)
    if error is not None:
        return error
    try:
        target = parse_briefing_date(date)
        result = BriefingService().read_briefing(briefing_type, target, db=db)
    except BriefingError as e:
        return R.error(msg=str(e), code=400)
    except KnowledgeConfigError as e:
        # 还没配 vault：给能直接照做的中文提示，不要抛 500
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.error(f"读取 {briefing_type} 简报失败：{e}", exc_info=True)
        return R.error(msg=f"读取简报失败：{e}")
    return R.success(data=result)
