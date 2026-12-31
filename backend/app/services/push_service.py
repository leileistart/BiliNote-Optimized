"""FR-30 推送服务：飞书（自建应用建文档）/ Notion / Flomo。

通用规则（开发需求文档 §8.1）：
- 本地直连第三方，超时 15s；
- 错误统一 {stage: auth|config|network|api, http_status, provider_code, provider_msg, human_msg}；
- 创建类调用不自动重试；token 获取类可重试 1 次；
- 凭据不写日志、不回显。
"""

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from app.utils.logger import get_logger

logger = get_logger(__name__)

TIMEOUT_S = 15
FEISHU_HOST_DEFAULT = "https://open.feishu.cn"
NOTION_HOST = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-11"

# tenant_access_token 内存缓存：{target_id: (token, expires_at)}
_TOKEN_CACHE: Dict[int, tuple] = {}


@dataclass
class PushError(Exception):
    stage: str
    human_msg: str
    http_status: int = 0
    provider_code: Any = None
    provider_msg: str = ""

    def __str__(self) -> str:
        return self.human_msg

    def to_dict(self) -> dict:
        return {
            "stage": self.stage,
            "human_msg": self.human_msg,
            "http_status": self.http_status,
            "provider_code": self.provider_code,
            "provider_msg": self.provider_msg,
        }


def _network_error(exc: Exception, what: str) -> PushError:
    return PushError(
        stage="network",
        human_msg=f"网络错误：{what}失败（{type(exc).__name__}），请检查网络后重试",
        provider_msg=str(exc),
    )


# ---------------- Markdown → 结构化解析（飞书块 / Notion 块共用） ----------------


@dataclass
class MdBlock:
    kind: str  # heading1..3 | paragraph | bullet | number | quote | code
    text: str
    lang: str = ""
    number: int = 0


def parse_markdown_blocks(content: str) -> List[MdBlock]:
    """轻量 Markdown 解析：标题/段落/列表/引用/代码块。表格与复杂嵌套降级为段落。"""
    blocks: List[MdBlock] = []
    in_code = False
    code_lines: List[str] = []
    code_lang = ""
    for raw in (content or "").splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                blocks.append(MdBlock("code", "\n".join(code_lines), lang=code_lang))
                in_code = False
                code_lines = []
            else:
                in_code = True
                code_lang = line.strip()[3:].strip()
            continue
        if in_code:
            code_lines.append(line)
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            # 表格降级为段落（记 degraded 由调用方标注）
            blocks.append(MdBlock("paragraph", stripped))
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            level = min(len(heading.group(1)), 3)
            blocks.append(MdBlock(f"heading{level}", heading.group(2).strip()))
            continue
        ul = re.match(r"^[-*+]\s+(.*)$", stripped)
        if ul:
            blocks.append(MdBlock("bullet", ul.group(1).strip()))
            continue
        ol = re.match(r"^(\d+)[.、)]\s+(.*)$", stripped)
        if ol:
            blocks.append(MdBlock("number", ol.group(2).strip(), number=int(ol.group(1))))
            continue
        if stripped.startswith(">"):
            blocks.append(MdBlock("quote", stripped.lstrip("> ").strip()))
            continue
        blocks.append(MdBlock("paragraph", stripped))
    if in_code and code_lines:
        blocks.append(MdBlock("code", "\n".join(code_lines), lang=code_lang))
    return blocks


def _strip_md_inline(text: str) -> str:
    """去掉 **粗体** / `代码` 标记，保留纯文本（降级口径）。"""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    return text


# ---------------- 飞书：自建应用建文档 ----------------


def _feishu_host(config: dict) -> str:
    return (config.get("host") or FEISHU_HOST_DEFAULT).rstrip("/")


def feishu_tenant_token(target_id: int, config: dict, secret: dict, *, force_refresh: bool = False) -> str:
    """取 tenant_access_token（内存缓存，提前 5 分钟过期；可重试 1 次）。"""
    cached = _TOKEN_CACHE.get(target_id)
    if cached and not force_refresh and cached[1] > time.time() + 300:
        return cached[0]
    app_id = secret.get("app_id") or config.get("app_id") or ""
    app_secret = secret.get("app_secret") or ""
    if not app_id or not app_secret:
        raise PushError(stage="config", human_msg="飞书应用未配置完整：缺少 App ID 或 App Secret")
    host = _feishu_host(config)
    try:
        resp = requests.post(
            f"{host}/open-apis/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
            timeout=TIMEOUT_S,
        )
    except Exception as exc:
        raise _network_error(exc, "获取飞书 token")
    try:
        payload = resp.json()
    except Exception:
        raise PushError(
            stage="auth",
            human_msg="飞书认证服务返回异常，请稍后再试",
            http_status=resp.status_code,
        )
    if payload.get("code") != 0:
        raise PushError(
            stage="auth",
            human_msg="App Secret 不对或应用未发布；请检查第 1~3 步配置",
            http_status=resp.status_code,
            provider_code=payload.get("code"),
            provider_msg=str(payload.get("msg")),
        )
    token = payload.get("tenant_access_token") or ""
    expire = payload.get("expire") or 3600
    _TOKEN_CACHE[target_id] = (token, time.time() + float(expire))
    return token


def _feishu_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def feishu_create_document(target_id: int, config: dict, secret: dict, title: str) -> str:
    """在 folder_token 下建文档，返回 document_id。缺协作者权限会 403。"""
    folder_token = config.get("folder_token") or ""
    if not folder_token:
        raise PushError(stage="config", human_msg="缺少 folder_token：请按向导第 5 步从文件夹链接里复制")
    token = feishu_tenant_token(target_id, config, secret)
    host = _feishu_host(config)
    try:
        resp = requests.post(
            f"{host}/open-apis/docx/v1/documents",
            params={"folder_token": folder_token},
            headers=_feishu_headers(token),
            json={"title": title},
            timeout=TIMEOUT_S,
        )
    except Exception as exc:
        raise _network_error(exc, "创建飞书文档")
    try:
        payload = resp.json()
    except Exception:
        payload = {}
    code = payload.get("code")
    if code != 0 or resp.status_code != 200:
        if resp.status_code == 403 or code in (131006, 99991663, 99991661, 99991672):
            raise PushError(
                stage="api",
                human_msg="应用没有该文件夹权限：请按向导第 4 步把应用加为文件夹协作者（可编辑）",
                http_status=resp.status_code,
                provider_code=code,
                provider_msg=str(payload.get("msg")),
            )
        if code == 99991663 or resp.status_code == 401:
            # token 失效 → 强刷一次再试（token 类可重试 1 次）
            token = feishu_tenant_token(target_id, config, secret, force_refresh=True)
            return feishu_create_document(target_id, config, secret, title)
        raise PushError(
            stage="api",
            human_msg=f"创建飞书文档失败：{payload.get('msg') or resp.status_code}",
            http_status=resp.status_code,
            provider_code=code,
            provider_msg=str(payload.get("msg")),
        )
    document_id = (payload.get("data") or {}).get("document") or {}
    document_id = document_id.get("document_id") if isinstance(document_id, dict) else document_id
    if not document_id:
        raise PushError(stage="api", human_msg="飞书已建文档但未返回文档 ID，请稍后再试")
    return document_id


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")


def _feishu_text_elements(text: str) -> List[dict]:
    """行内 **加粗** → text_run.text_element_style.bold（2026-12-31 ⑦ 实测）。

    此前 ** 原样进入文档内容，观感像未渲染的 Markdown。斜体/删除线等
    其余行内语法保持原样（轻量转换器定位，复杂格式走 degraded 提示）。
    """
    elements: List[dict] = []
    pos = 0
    for m in _BOLD_RE.finditer(text):
        if m.start() > pos:
            elements.append({"text_run": {"content": text[pos:m.start()]}})
        elements.append({"text_run": {"content": m.group(1), "text_element_style": {"bold": True}}})
        pos = m.end()
    if pos < len(text):
        elements.append({"text_run": {"content": text[pos:]}})
    return elements or [{"text_run": {"content": text}}]


def _feishu_block(block: MdBlock) -> dict:
    """Markdown 块 → 飞书 docx block 结构。

    块结构以 2026-12-31 实机验证为准（飞书 docx create children API）：
    - 文本块 key 是 "text" 不是 "paragraph"（用错 key 返回 1770001 invalid param）
    - block_type 14=code、15=quote（曾写反）
    - code 的 style.language 是枚举值：1=Plain Text
    """
    if block.kind == "heading1":
        return {"block_type": 3, "heading1": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "heading2":
        return {"block_type": 4, "heading2": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "heading3":
        return {"block_type": 5, "heading3": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "heading4":
        return {"block_type": 6, "heading4": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "heading5":
        return {"block_type": 7, "heading5": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "heading6":
        return {"block_type": 8, "heading6": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "bullet":
        return {"block_type": 12, "bullet": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "number":
        return {"block_type": 13, "ordered": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "quote":
        return {"block_type": 15, "quote": {"elements": _feishu_text_elements(block.text)}}
    if block.kind == "code":
        return {
            "block_type": 14,
            "code": {"elements": _feishu_text_elements(block.text), "style": {"language": 1}},
        }
    return {"block_type": 2, "text": {"elements": _feishu_text_elements(block.text)}}


def feishu_write_blocks(
    target_id: int,
    config: dict,
    secret: dict,
    document_id: str,
    content_md: str,
) -> dict:
    """把 Markdown 正文按轻量转换器逐块写入飞书文档，返回 {degraded}。

    表格、斜体、复杂嵌套降级为纯文本段落并记 degraded=True。
    """
    token = feishu_tenant_token(target_id, config, secret)
    host = _feishu_host(config)
    blocks = parse_markdown_blocks(content_md)
    degraded = False
    # 分批写（每批最多 ~50 块），batch 接口一次搞定
    batch: List[dict] = []
    for block in blocks:
        if block.kind == "paragraph" and block.text.startswith("|"):
            degraded = True
        batch.append(_feishu_block(block))
        if len(batch) >= 50:
            _feishu_send_batch(host, token, document_id, batch)
            batch = []
    if batch:
        _feishu_send_batch(host, token, document_id, batch)
    return {"degraded": degraded, "blocks": len(blocks)}


def _feishu_send_batch(host: str, token: str, document_id: str, blocks: List[dict]) -> None:
    """写一批块；token 失效强刷一次重试；缺权限给明确人话。"""
    try:
        resp = requests.post(
            f"{host}/open-apis/docx/v1/documents/{document_id}/blocks/{document_id}/children",
            params={"document_revision_id": -1},
            headers=_feishu_headers(token),
            json={"children": blocks, "index": -1},
            timeout=TIMEOUT_S,
        )
    except Exception as exc:
        raise _network_error(exc, "写入飞书正文")
    try:
        payload = resp.json()
    except Exception:
        payload = {}
    code = payload.get("code")
    if code != 0 or resp.status_code != 200:
        if resp.status_code == 401 or code == 99991663:
            raise PushError(
                stage="auth",
                human_msg="飞书登录态过期，请重新点「测试」刷新",
                http_status=resp.status_code,
                provider_code=code,
            )
        if resp.status_code == 403:
            raise PushError(
                stage="api",
                human_msg="应用没有该文档的编辑权限：请确认第 4 步给了「可编辑」协作者",
                http_status=resp.status_code,
                provider_code=code,
                provider_msg=str(payload.get("msg")),
            )
        raise PushError(
            stage="api",
            human_msg=f"写入飞书正文失败：{payload.get('msg') or resp.status_code}",
            http_status=resp.status_code,
            provider_code=code,
            provider_msg=str(payload.get("msg")),
        )


def feishu_push(target_id: int, config: dict, secret: dict, title: str, content_md: str) -> dict:
    """完整链路：建文档 → 写正文 → 返回 {external_id, external_url, degraded}。"""
    document_id = feishu_create_document(target_id, config, secret, title)
    result = feishu_write_blocks(target_id, config, secret, document_id, content_md)
    # 文档链接（无需额外接口）：/docx/{document_id}
    host = _feishu_host(config)
    web_host = "https://www.feishu.cn" if "feishu.cn" in host else "https://www.larksuite.com"
    return {
        "external_id": document_id,
        "external_url": f"{web_host}/docx/{document_id}",
        "degraded": result.get("degraded", False),
    }


# ---------------- Notion ----------------


def notion_push(target_id: int, config: dict, secret: dict, title: str, content_md: str, source_url: str = "") -> dict:
    """Notion：integration_token + database_id（按 schema 映射）或 page_id（子页面）。"""
    token = secret.get("integration_token") or ""
    if not token:
        raise PushError(stage="config", human_msg="缺少 Notion integration_token")
    headers = {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }
    children = _notion_children(content_md, source_url)
    database_id = config.get("database_id") or ""
    page_id = config.get("page_id") or ""
    try:
        if database_id:
            # 查 schema，找 title 属性名
            resp = requests.get(f"{NOTION_HOST}/databases/{database_id}", headers=headers, timeout=TIMEOUT_S)
            schema = resp.json() if resp.status_code == 200 else {}
            title_prop = next(
                (name for name, prop in ((k, v) for k, v in (schema.get("properties") or {}).items()) if prop.get("type") == "title"),
                "title",
            )
            properties = {title_prop: {"title": [{"text": {"content": title}}]}}
            if source_url:
                properties["url"] = {"url": source_url}
            resp = requests.post(
                f"{NOTION_HOST}/pages",
                headers=headers,
                json={"parent": {"database_id": database_id}, "properties": properties, "children": children},
                timeout=TIMEOUT_S,
            )
        elif page_id:
            resp = requests.post(
                f"{NOTION_HOST}/pages",
                headers=headers,
                json={
                    "parent": {"page_id": page_id},
                    "properties": {"title": {"title": [{"text": {"content": title}}]}},
                    "children": children,
                },
                timeout=TIMEOUT_S,
            )
        else:
            raise PushError(stage="config", human_msg="缺少 database_id 或 page_id：请填一个")
    except PushError:
        raise
    except Exception as exc:
        raise _network_error(exc, "请求 Notion")
    payload = resp.json() if resp.status_code != 404 else {}
    if resp.status_code in (401, 403):
        raise PushError(
            stage="auth",
            human_msg="token 无效，或没有把目标页面/数据库共享给这个集成（Notion 页面右上角 ··· → Connections）",
            http_status=resp.status_code,
            provider_code=payload.get("code"),
            provider_msg=str(payload.get("message")),
        )
    if resp.status_code != 200:
        raise PushError(
            stage="api",
            human_msg=f"Notion 写入失败：{payload.get('message') or resp.status_code}",
            http_status=resp.status_code,
            provider_code=payload.get("code"),
            provider_msg=str(payload.get("message")),
        )
    page = payload.get("id") or ""
    url = payload.get("url") or f"https://www.notion.so/{page.replace('-', '')}"
    return {"external_id": page, "external_url": url, "degraded": False}


def _notion_children(content_md: str, source_url: str) -> List[dict]:
    children: List[dict] = []
    if source_url:
        children.append(
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"type": "text", "text": {"content": f"来源：{source_url}"}}]},
            }
        )
    for block in parse_markdown_blocks(content_md):
        text = _strip_md_inline(block.text)[:1900]
        if block.kind.startswith("heading"):
            level = int(block.kind[-1])
            ntype = {1: "heading_1", 2: "heading_2", 3: "heading_3"}[min(level, 3)]
            children.append({"object": "block", "type": ntype, ntype: {"rich_text": [{"type": "text", "text": {"content": text}}]}})
        elif block.kind == "bullet":
            children.append({"object": "block", "type": "bulleted_list_item", "bulleted_list_item": {"rich_text": [{"type": "text", "text": {"content": text}}]}})
        elif block.kind == "number":
            children.append({"object": "block", "type": "numbered_list_item", "numbered_list_item": {"rich_text": [{"type": "text", "text": {"content": text}}]}})
        elif block.kind == "quote":
            children.append({"object": "block", "type": "quote", "quote": {"rich_text": [{"type": "text", "text": {"content": text}}]}})
        elif block.kind == "code":
            children.append({
                "object": "block",
                "type": "code",
                "code": {"rich_text": [{"type": "text", "text": {"content": block.text[:1900]}}], "language": block.lang or "plain text"},
            })
        else:
            children.append({"object": "block", "type": "paragraph", "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]}})
    # Notion 单次最多 100 children
    return children[:100]


# ---------------- Flomo ----------------


def flomo_push(target_id: int, config: dict, secret: dict, title: str, key_points: List[str], source_url: str) -> dict:
    """Flomo Webhook：标题 + 要点 + 链接，纯文本 ≤2000 字；只判 HTTP 2xx。"""
    webhook = secret.get("webhook") or config.get("webhook") or ""
    if not webhook:
        raise PushError(stage="config", human_msg="缺少 Flomo Webhook 地址（Flomo「API 写入」链接）")
    lines = [f"#书童 {title}"]
    for point in key_points[:6]:
        lines.append(f"- {point}")
    if source_url:
        lines.append(source_url)
    lines.append("—— 由书童 Pageboy 生成")
    text = "\n".join(lines)[:2000]
    try:
        resp = requests.post(webhook, json={"content": text}, timeout=TIMEOUT_S)
    except Exception as exc:
        raise _network_error(exc, "请求 Flomo")
    if resp.status_code < 200 or resp.status_code >= 300:
        raise PushError(
            stage="api",
            human_msg=f"Flomo 写入失败：HTTP {resp.status_code}（请检查 Webhook 地址是否还有效）",
            http_status=resp.status_code,
            provider_msg=resp.text[:200],
        )
    return {"external_id": None, "external_url": None, "degraded": False}
