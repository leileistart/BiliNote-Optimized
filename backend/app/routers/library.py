"""笔记库 API：文档（笔记）列表/详情/更新/删除，以及标签、合集增删改查。"""
from typing import List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.db import document_dao
from app.gpt.note_style import validate_note_depth, validate_note_type
from app.utils.logger import get_logger
from app.utils.response import ResponseWrapper as R

logger = get_logger(__name__)

router = APIRouter(tags=["library"])


class DocumentUpdateRequest(BaseModel):
    title: Optional[str] = None
    summary: Optional[str] = None
    favorite: Optional[bool] = None
    # 传了就整表替换：[] 表示清空
    tags: Optional[List[str]] = None
    collection_ids: Optional[List[int]] = None


class TagCreateRequest(BaseModel):
    name: str


class TagUpdateRequest(BaseModel):
    name: Optional[str] = None


class CollectionCreateRequest(BaseModel):
    name: str
    description: Optional[str] = None


class CollectionUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


# ---------------- 文档 ----------------

@router.get("/documents")
def list_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: Optional[str] = Query(None, description="标题 / 来源 / 标签关键词"),
    platform: Optional[str] = None,
    favorite: Optional[bool] = None,
    tag_id: Optional[int] = None,
    tag: Optional[str] = Query(None, description="按标签名筛选"),
    collection_id: Optional[int] = None,
    start_time: Optional[str] = Query(None, description="创建时间下界"),
    end_time: Optional[str] = Query(None, description="创建时间上界，纯日期包含当天"),
    note_style_type: Optional[str] = Query(None, description="笔记类型，老数据按旧 style 映射兜底"),
    note_depth: Optional[str] = Query(None, description="笔记深度，老数据按旧 style 映射兜底"),
    sort: Optional[str] = Query(
        None,
        description="排序：created_desc / created_asc / duration_desc / duration_asc",
    ),
    order_by: str = Query("-created_at", description="兼容旧参数：排序字段，前缀 - 表示倒序"),
):
    try:
        data = document_dao.list_documents(
            keyword=keyword,
            platform=platform,
            favorite=favorite,
            tag_id=tag_id,
            tag=tag,
            collection_id=collection_id,
            start_time=start_time,
            end_time=end_time,
            note_style_type=validate_note_type(note_style_type),
            note_depth=validate_note_depth(note_depth),
            sort=sort,
            page=page,
            page_size=page_size,
            order_by=order_by,
        )
        return R.success(data)
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("查询笔记库失败")
        return R.error(msg=f"查询笔记库失败：{e}", code=500)


@router.get("/documents/{document_id}")
def get_document(document_id: str):
    try:
        document = document_dao.get_document(document_id)
        if not document:
            return R.error(msg="笔记不存在", code=404)
        # 详情页要展示书面原文的 warnings / 降级信息；这些只在结果 JSON 里，
        # 缺失时静默跳过，不影响详情本身。
        try:
            from app.services.verbatim.store import read_verbatim_meta

            meta = read_verbatim_meta(document.get("task_id") or document_id)
            document.update(
                {key: value for key, value in meta.items() if value not in (None, [], "")}
            )
        except Exception as exc:  # pragma: no cover - 元信息缺失不影响主流程
            logger.warning(f"读取书面原文元信息失败 (document_id={document_id})：{exc}")
        return R.success(document)
    except Exception as e:
        logger.exception(f"查询笔记详情失败 (document_id={document_id})")
        return R.error(msg=f"查询笔记详情失败：{e}", code=500)


@router.patch("/documents/{document_id}")
def update_document(document_id: str, payload: DocumentUpdateRequest):
    try:
        document = document_dao.update_document(
            document_id,
            title=payload.title,
            summary=payload.summary,
            favorite=payload.favorite,
            tags=payload.tags,
            collection_ids=payload.collection_ids,
        )
        if not document:
            return R.error(msg="笔记不存在", code=404)
        return R.success(document, msg="更新成功")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception(f"更新笔记失败 (document_id={document_id})")
        return R.error(msg=f"更新笔记失败：{e}", code=500)


@router.delete("/documents/{document_id}")
def delete_document(document_id: str):
    try:
        if not document_dao.delete_document(document_id):
            return R.error(msg="笔记不存在", code=404)
        return R.success({"document_id": document_id, "deleted": True}, msg="笔记已删除")
    except Exception as e:
        logger.exception(f"删除笔记失败 (document_id={document_id})")
        return R.error(msg=f"删除笔记失败：{e}", code=500)


# ---------------- 标签 ----------------

@router.get("/tags")
def list_tags(keyword: Optional[str] = None):
    try:
        return R.success({"items": document_dao.list_tags(keyword=keyword)})
    except Exception as e:
        logger.exception("查询标签失败")
        return R.error(msg=f"查询标签失败：{e}", code=500)


@router.post("/tags")
def create_tag(payload: TagCreateRequest):
    try:
        return R.success(document_dao.create_tag(payload.name), msg="标签已创建")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("创建标签失败")
        return R.error(msg=f"创建标签失败：{e}", code=500)


@router.patch("/tags/{tag_id}")
def update_tag(tag_id: int, payload: TagUpdateRequest):
    try:
        tag = document_dao.update_tag(tag_id, name=payload.name)
        if not tag:
            return R.error(msg="标签不存在", code=404)
        return R.success(tag, msg="标签已更新")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception(f"更新标签失败 (tag_id={tag_id})")
        return R.error(msg=f"更新标签失败：{e}", code=500)


@router.delete("/tags/{tag_id}")
def delete_tag(tag_id: int):
    try:
        if not document_dao.delete_tag(tag_id):
            return R.error(msg="标签不存在", code=404)
        return R.success({"tag_id": tag_id, "deleted": True}, msg="标签已删除")
    except Exception as e:
        logger.exception(f"删除标签失败 (tag_id={tag_id})")
        return R.error(msg=f"删除标签失败：{e}", code=500)


# ---------------- 合集 ----------------

@router.get("/collections")
def list_collections(keyword: Optional[str] = None):
    try:
        return R.success({"items": document_dao.list_collections(keyword=keyword)})
    except Exception as e:
        logger.exception("查询合集失败")
        return R.error(msg=f"查询合集失败：{e}", code=500)


@router.post("/collections")
def create_collection(payload: CollectionCreateRequest):
    try:
        return R.success(
            document_dao.create_collection(payload.name, payload.description),
            msg="合集已创建",
        )
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception("创建合集失败")
        return R.error(msg=f"创建合集失败：{e}", code=500)


@router.patch("/collections/{collection_id}")
def update_collection(collection_id: int, payload: CollectionUpdateRequest):
    try:
        collection = document_dao.update_collection(
            collection_id,
            name=payload.name,
            description=payload.description,
        )
        if not collection:
            return R.error(msg="合集不存在", code=404)
        return R.success(collection, msg="合集已更新")
    except ValueError as e:
        return R.error(msg=str(e), code=400)
    except Exception as e:
        logger.exception(f"更新合集失败 (collection_id={collection_id})")
        return R.error(msg=f"更新合集失败：{e}", code=500)


@router.delete("/collections/{collection_id}")
def delete_collection(collection_id: int):
    try:
        if not document_dao.delete_collection(collection_id):
            return R.error(msg="合集不存在", code=404)
        return R.success(
            {"collection_id": collection_id, "deleted": True}, msg="合集已删除"
        )
    except Exception as e:
        logger.exception(f"删除合集失败 (collection_id={collection_id})")
        return R.error(msg=f"删除合集失败：{e}", code=500)


# ---------------- FR-29：版本历史 ----------------


@router.get("/documents/{document_id}/versions")
def list_document_versions(document_id: str):
    """版本列表（不含正文）：version_no + 元信息 + 时间，倒序。"""
    try:
        from app.db import version_dao

        return R.success({"items": version_dao.list_versions(document_id)})
    except Exception as e:
        logger.exception(f"获取版本列表失败 (document_id={document_id})")
        return R.error(msg=f"获取版本列表失败：{e}", code=500)


@router.get("/documents/{document_id}/versions/{version_no}")
def get_document_version(document_id: str, version_no: int):
    try:
        from app.db import version_dao

        version = version_dao.get_version(document_id, version_no)
        if not version:
            return R.error(msg="版本不存在", code=404)
        return R.success(version)
    except Exception as e:
        logger.exception(f"获取版本失败 (document_id={document_id}, version_no={version_no})")
        return R.error(msg=f"获取版本失败：{e}", code=500)


@router.post("/documents/{document_id}/versions/{version_no}/activate")
def activate_document_version(document_id: str, version_no: int):
    """回滚：把旧版内容写为当前并新增一个版本（不删任何旧版）。"""
    try:
        from app.db import version_dao

        result = version_dao.activate_version(document_id, version_no)
        if not result:
            return R.error(msg="版本不存在", code=404)
        return R.success(result, msg=f"已回滚到 v{version_no}（存为 v{result.get('version_no')}）")
    except Exception as e:
        logger.exception(f"回滚版本失败 (document_id={document_id}, version_no={version_no})")
        return R.error(msg=f"回滚失败：{e}", code=500)


# ---------------- FR-28：Word 导出 ----------------

# 导出落盘（保存对话框选路径）安全闸：只允许这些后缀 + 单文件上限
_EXPORT_SAVE_SUFFIXES = {".md", ".png"}
_EXPORT_MAX_BYTES = 60 * 1024 * 1024  # 60 MB，海报 2x PNG 远小于此


def _validate_target_path(raw: object, allowed_suffixes: set) -> tuple:
    """校验用户通过保存对话框选定的目标路径，返回 (Path, 错误消息)。"""
    from pathlib import Path

    text = str(raw or "").strip()
    if not text:
        return None, "缺少保存路径"
    try:
        path = Path(text).expanduser()
    except Exception:
        return None, "保存路径不合法"
    if not path.is_absolute():
        return None, "保存路径必须是绝对路径"
    if path.suffix.lower() not in allowed_suffixes:
        allowed = " / ".join(sorted(allowed_suffixes))
        return None, f"不支持的文件类型：{path.suffix or '无后缀'}（仅支持 {allowed}）"
    parent = path.parent
    if not parent.exists() or not parent.is_dir():
        return None, f"保存目录不存在：{parent}"
    return path, None


@router.post("/export/docx")
def export_document_docx(payload: dict):
    """导出 Word：{document_id, target_path?} → {file_path, missing_screenshots}。

    - 带 target_path（桌面端保存对话框选的位置）：直接写到该路径
    - 不带：写到 {数据目录}/exports/{标题}_{时间戳}.docx（老行为，Web 端兜底）
    """
    document_id = str((payload or {}).get("document_id") or "").strip()
    if not document_id:
        return R.error(msg="缺少 document_id", code=400)
    target_raw = (payload or {}).get("target_path")
    target_path = None
    if target_raw:
        target_path, err = _validate_target_path(target_raw, {".docx"})
        if err:
            return R.error(msg=err, code=400)
    try:
        from app.db.document_dao import get_document
        from app.services.export_docx import export_docx

        document = get_document(document_id)
        if not document:
            return R.error(msg="笔记不存在", code=404)
        result = export_docx(document, target_path=target_path)
        return R.success(result, msg="Word 已导出")
    except ImportError as e:
        return R.error(msg=f"导出组件未就绪：{e}", code=500)
    except Exception as e:
        logger.exception(f"Word 导出失败 (document_id={document_id})")
        return R.error(msg=f"导出失败：{e}", code=500)


@router.post("/export/save-file")
def save_export_file(payload: dict):
    """把前端生成的产物（Markdown / 海报 PNG）写到用户选定的保存路径。

    请求体：
      {target_path, content}            → 纯文本（UTF-8，如 .md）
      {target_path, data_url}           → data:image/png;base64,...（海报 PNG）
    返回 {file_path, bytes}。仅允许写 .md / .png，单文件 ≤ 60MB。
    """
    import base64
    import binascii

    body = payload or {}
    path, err = _validate_target_path(body.get("target_path"), _EXPORT_SAVE_SUFFIXES)
    if err:
        return R.error(msg=err, code=400)

    try:
        data_url = body.get("data_url")
        if isinstance(data_url, str) and data_url:
            if not data_url.startswith("data:") or ";base64," not in data_url:
                return R.error(msg="data_url 格式不正确（需以 data:image/png;base64, 开头）", code=400)
            b64 = data_url.split(";base64,", 1)[1]
            try:
                data = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                return R.error(msg="图片数据损坏，无法解码", code=400)
        elif "content" in body:
            data = str(body.get("content") or "").encode("utf-8")
        else:
            return R.error(msg="缺少导出内容", code=400)

        if len(data) > _EXPORT_MAX_BYTES:
            return R.error(msg=f"文件过大（{len(data) // 1024 // 1024} MB），超过 60MB 上限", code=413)

        path.write_bytes(data)
        logger.info(f"导出文件已保存：{path}（{len(data)} 字节）")
        return R.success({"file_path": str(path), "bytes": len(data)}, msg="已保存")
    except PermissionError:
        return R.error(msg="没有写入权限，或被其它程序占用（检查是否已打开该文件）", code=403)
    except OSError as e:
        logger.exception(f"导出文件写入失败：{path}")
        return R.error(msg=f"写入失败：{e}", code=500)
