"""知识库（Obsidian 导出）路由。

接口：
  GET  /api/knowledge/config            读取配置（含调度器状态）
  PUT  /api/knowledge/config            局部更新配置
  POST /api/knowledge/export/{document_id}  手动导出（document_id 也兼容历史 task_id）
  GET  /api/knowledge/exports?document_id=  查询导出记录
"""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.engine import get_db
from app.db import knowledge_dao
from app.services.knowledge_config_manager import (
    KnowledgeConfigError,
    knowledge_config_manager,
)
from app.services.knowledge_export import ObsidianExporter
from app.services.knowledge_scheduler import knowledge_scheduler
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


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
