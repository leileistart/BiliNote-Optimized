"""FR-30：推送 API。

- GET    /api/push/targets           目标列表（secret 永不回显）
- POST   /api/push/targets           新建（凭据只在创建时写入）
- PATCH  /api/push/targets/{id}      更新（secret 留空 = 不改凭据）
- DELETE /api/push/targets/{id}      删除（连带流水）
- POST   /api/push/targets/{id}/test 推一条测试文本
- POST   /api/push/documents/{document_id}  推送一篇笔记 {target_id}
- GET    /api/push/records?document_id=     推送流水
"""
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.db import document_dao, push_dao
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(tags=["push"])


class TargetPayload(BaseModel):
    type: str
    name: str
    config: Optional[dict] = None
    secret: Optional[dict] = None


class TargetPatchPayload(BaseModel):
    name: Optional[str] = None
    config: Optional[dict] = None
    secret: Optional[dict] = None
    enabled: Optional[bool] = None


class PushDocumentPayload(BaseModel):
    target_id: int


def _push_markdown_to_target(target: dict, title: str, content_md: str, source_url: str, key_points: list) -> dict:
    from app.services.push_service import flomo_push, feishu_bot_push, feishu_push, notion_push

    ttype = target["type"]
    config = target.get("config") or {}
    # get_target(with_secret=True) 返回 secret_json 字符串；解析成 dict 供服务层使用
    import json as _json

    secret_raw = target.get("secret_json")
    if isinstance(secret_raw, str) and secret_raw.strip():
        try:
            secret = _json.loads(secret_raw)
        except ValueError:
            secret = {}
    else:
        secret = secret_raw if isinstance(secret_raw, dict) else {}
    if ttype == "feishu":
        return feishu_push(target["id"], config, secret, title, content_md)
    if ttype == "feishu_bot":
        return feishu_bot_push(target["id"], config, secret, title, content_md, source_url, key_points)
    if ttype == "notion":
        return notion_push(target["id"], config, secret, title, content_md, source_url)
    if ttype == "flomo":
        return flomo_push(target["id"], config, secret, title, key_points, source_url)
    raise ValueError(f"不支持的推送类型：{ttype}")


@router.get("/push/targets")
def list_targets():
    try:
        return R.success({"items": push_dao.list_targets()})
    except Exception as e:
        logger.exception("获取推送目标失败")
        return R.error(msg=f"获取推送目标失败：{e}", code=500)


@router.post("/push/targets")
def create_target(payload: TargetPayload):
    try:
        target = push_dao.create_target(
            payload.type, payload.name, payload.config or {}, payload.secret or {}
        )
        return R.success(target, msg="推送目标已保存")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("保存推送目标失败")
        return R.error(msg=f"保存失败：{e}", code=500)


@router.patch("/push/targets/{target_id}")
def update_target(target_id: int, payload: TargetPatchPayload):
    try:
        target = push_dao.update_target(
            target_id,
            name=payload.name,
            config=payload.config,
            secret=payload.secret,
            enabled=payload.enabled,
        )
        if not target:
            return R.error(msg="目标不存在", code=404)
        return R.success(target, msg="推送目标已更新")
    except Exception as e:
        logger.exception(f"更新推送目标失败 (target_id={target_id})")
        return R.error(msg=f"更新失败：{e}", code=500)


@router.delete("/push/targets/{target_id}")
def delete_target(target_id: int):
    try:
        if not push_dao.delete_target(target_id):
            return R.error(msg="目标不存在", code=404)
        return R.success({"deleted": True}, msg="推送目标已删除")
    except Exception as e:
        logger.exception(f"删除推送目标失败 (target_id={target_id})")
        return R.error(msg=f"删除失败：{e}", code=500)


@router.post("/push/targets/{target_id}/test")
def test_target(target_id: int):
    """推一条测试文本（飞书=建测试文档；Notion=建测试页；Flomo=发测试便签）。"""
    target = push_dao.get_target(target_id, with_secret=True)
    if not target:
        return R.error(msg="目标不存在", code=404)
    title = "书童推送测试"
    content_md = "# 书童推送测试\n\n这是一条测试内容。如果你能看到它，说明推送链路已通。\n\n- 标题层级正常\n- 列表正常\n- 时间戳示例 [01:23]"
    try:
        result = _push_markdown_to_target(target, title, content_md, "", [])
        push_dao.mark_check(target_id, ok=True)
        return R.success(result, msg="测试通过")
    except Exception as e:
        detail = getattr(e, "to_dict", lambda: {})()
        push_dao.mark_check(target_id, ok=False, error=str(e))
        return R.error(msg=str(e), code=502, data=detail)


@router.post("/push/documents/{document_id}")
def push_document(document_id: str, payload: PushDocumentPayload):
    """推送一篇笔记。创建类调用不自动重试；重复推送由前端提示「新建一份」。"""
    target = push_dao.get_target(payload.target_id, with_secret=True)
    if not target:
        return R.error(msg="目标不存在", code=404)
    document = document_dao.get_document(document_id)
    if not document:
        return R.error(msg="笔记不存在", code=404)
    content = document.get("content") or ""
    if not content.strip():
        return R.error(msg="这篇笔记还没有正文，无法推送", code=400)
    # 要点：优先 key_points，退化取正文一级小节首句
    key_points = []
    try:
        import json as _json

        key_points = _json.loads(document.get("key_points") or "[]")
    except Exception:
        key_points = []
    if not key_points:
        for line in content.splitlines():
            s = line.strip()
            if s.startswith("## "):
                key_points.append(s[3:].strip())
            if len(key_points) >= 3:
                break
    title = document.get("title") or "笔记"
    source_url = document.get("source_url") or document.get("videoUrl") or ""
    try:
        result = _push_markdown_to_target(target, title, content, source_url, key_points)
        push_dao.record_push(
            document_id,
            payload.target_id,
            external_id=result.get("external_id"),
            external_url=result.get("external_url"),
            status="ok",
        )
        return R.success({**result, "target_type": target["type"]}, msg="推送成功")
    except Exception as e:
        detail = getattr(e, "to_dict", lambda: {})()
        push_dao.record_push(
            document_id, payload.target_id, status="failed", error=str(e)
        )
        return R.error(msg=str(e), code=502, data=detail)


@router.get("/push/records")
def list_records(document_id: Optional[str] = None, target_id: Optional[int] = None):
    try:
        return R.success({"items": push_dao.list_records(document_id=document_id, target_id=target_id)})
    except Exception as e:
        logger.exception("获取推送流水失败")
        return R.error(msg=f"获取推送流水失败：{e}", code=500)
