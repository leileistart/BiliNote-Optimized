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


_FOLDER_URL_RE = re.compile(r"/folder/([A-Za-z0-9]+)")
_FOLDER_TOKEN_RE = re.compile(r"^[A-Za-z0-9]{10,64}$")


def normalize_feishu_folder_token(raw: Any) -> str:
    """把用户填的文件夹值归一化成纯 token。

    2027-01-01 实机：用户常整条链接粘进来（https://xxx.feishu.cn/drive/folder/<token>?from=...）。
    支持：整条链接 / 带 query 的链接 / 纯 token；截不出来返回 ""。
    """
    value = str(raw or "").strip()
    if not value:
        return ""
    m = _FOLDER_URL_RE.search(value)
    if m:
        return m.group(1)
    token = value.split("?")[0].split("#")[0].strip().strip("/")
    return token if _FOLDER_TOKEN_RE.match(token) else ""


def feishu_create_document(
    target_id: int, config: dict, secret: dict, title: str, *, _retry: bool = True
) -> str:
    """在 folder_token 下建文档，返回 document_id。

    2027-01-01 实机关键结论：飞书 POST /docx/v1/documents 的 folder_token 必须放
    JSON **body**；放 query 参数时飞书返回 code=0 但静默把文档建到应用空间
    （既不报错也不落文件夹）——这正是"推送成功但文件夹里看不到"的根因。
    folder_token 留空 = 建在应用根目录（合法用法）。

    错误分支顺序：token 失效（401/99991663/99991661）要先于权限错误判断并强刷重试 1 次；
    旧代码把 99991663 写进权限分支，token 过期会被误报成"没有文件夹权限"。
    """
    folder_token = normalize_feishu_folder_token(config.get("folder_token"))
    token = feishu_tenant_token(target_id, config, secret)
    host = _feishu_host(config)
    body: Dict[str, Any] = {"title": title}
    if folder_token:
        body["folder_token"] = folder_token
    try:
        resp = requests.post(
            f"{host}/open-apis/docx/v1/documents",
            headers=_feishu_headers(token),
            json=body,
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
        if resp.status_code == 401 or code in (99991663, 99991661):
            # token 失效 → 强刷一次再试（token 类可重试 1 次）
            if _retry:
                feishu_tenant_token(target_id, config, secret, force_refresh=True)
                return feishu_create_document(target_id, config, secret, title, _retry=False)
            raise PushError(
                stage="auth",
                human_msg="飞书登录态校验失败（token 无效），请稍后重新点「测试」",
                http_status=resp.status_code,
                provider_code=code,
                provider_msg=str(payload.get("msg")),
            )
        if resp.status_code == 403 or code in (131006, 99991672):
            raise PushError(
                stage="api",
                human_msg="应用没有该文件夹的编辑权限：请在飞书文件夹「分享」里把应用加为可编辑协作者，或检查应用是否开通 drive:drive 权限",
                http_status=resp.status_code,
                provider_code=code,
                provider_msg=str(payload.get("msg")),
            )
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
            _feishu_send_batch(host, token, document_id, batch, refresh=lambda: feishu_tenant_token(target_id, config, secret, force_refresh=True))
            batch = []
    if batch:
        _feishu_send_batch(host, token, document_id, batch, refresh=lambda: feishu_tenant_token(target_id, config, secret, force_refresh=True))
    return {"degraded": degraded, "blocks": len(blocks)}


def _feishu_send_batch(host: str, token: str, document_id: str, blocks: List[dict], refresh=None) -> None:
    """写一批块；token 失效（401/99991663/99991661）时强刷一次重试，缺权限给明确人话。"""
    tok = token
    resp = None
    payload: dict = {}
    for attempt in range(2):
        try:
            resp = requests.post(
                f"{host}/open-apis/docx/v1/documents/{document_id}/blocks/{document_id}/children",
                params={"document_revision_id": -1},
                headers=_feishu_headers(tok),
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
        if code == 0 and resp.status_code == 200:
            return
        token_invalid = resp.status_code == 401 or code in (99991663, 99991661)
        if attempt == 0 and refresh is not None and token_invalid:
            tok = refresh()
            continue
        break
    code = payload.get("code")
    if resp.status_code == 401 or code in (99991663, 99991661):
        raise PushError(
            stage="auth",
            human_msg="飞书登录态过期，请重新点「测试」刷新",
            http_status=resp.status_code,
            provider_code=code,
            provider_msg=str(payload.get("msg")),
        )
    if resp.status_code == 403:
        raise PushError(
            stage="api",
            human_msg="应用没有该文档的编辑权限：请确认应用已拿到该文件夹/文档的「可编辑」权限",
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


def feishu_folder_check(target_id: int, config: dict, secret: dict, document_id: str) -> dict:
    """推送后回读校验：文档是否真的落在目标文件夹里。

    返回 {"state": "in"|"out"|"unknown", "reason": ""|"no_token"|"missing_scope"|"error"}。
    校验只是保险，失败不影响"文档已建"的事实。
    """
    folder_token = normalize_feishu_folder_token(config.get("folder_token"))
    if not folder_token or not document_id:
        return {"state": "unknown", "reason": "no_token"}
    try:
        token = feishu_tenant_token(target_id, config, secret)
    except PushError:
        return {"state": "unknown", "reason": "error"}
    host = _feishu_host(config)
    page_token = ""
    for _ in range(10):
        params: Dict[str, Any] = {"folder_token": folder_token, "page_size": 50}
        if page_token:
            params["page_token"] = page_token
        try:
            resp = requests.get(
                f"{host}/open-apis/drive/v1/files",
                params=params,
                headers=_feishu_headers(token),
                timeout=TIMEOUT_S,
            )
            payload = resp.json()
        except Exception:
            return {"state": "unknown", "reason": "error"}
        if payload.get("code") != 0:
            if payload.get("code") == 99991672:
                return {"state": "unknown", "reason": "missing_scope"}
            return {"state": "unknown", "reason": "error"}
        data = payload.get("data") or {}
        if any((f.get("token") or "") == document_id for f in (data.get("files") or [])):
            return {"state": "in", "reason": ""}
        if not data.get("has_more"):
            return {"state": "out", "reason": ""}
        page_token = data.get("next_page_token") or data.get("page_token") or ""
        if not page_token:
            return {"state": "out", "reason": ""}
    return {"state": "out", "reason": ""}


def feishu_document_in_folder(target_id: int, config: dict, secret: dict, document_id: str) -> Optional[bool]:
    """兼容旧调用（返回三态）：True=在文件夹里 / False=不在 / None=无法判断。"""
    state = feishu_folder_check(target_id, config, secret, document_id).get("state")
    if state == "in":
        return True
    if state == "out":
        return False
    return None


def feishu_push(target_id: int, config: dict, secret: dict, title: str, content_md: str) -> dict:
    """完整链路：建文档 → 写正文 →（填了 folder_token 时）回读校验落位。"""
    folder_token = normalize_feishu_folder_token(config.get("folder_token"))
    document_id = feishu_create_document(target_id, config, secret, title)
    result = feishu_write_blocks(target_id, config, secret, document_id, content_md)
    # 文档链接（无需额外接口）：/docx/{document_id}
    host = _feishu_host(config)
    web_host = "https://www.feishu.cn" if "feishu.cn" in host else "https://www.larksuite.com"
    out: Dict[str, Any] = {
        "external_id": document_id,
        "external_url": f"{web_host}/docx/{document_id}",
        "degraded": result.get("degraded", False),
    }
    if folder_token:
        check = feishu_folder_check(target_id, config, secret, document_id)
        # 新建后列表可能有秒级延迟：不在时再等 1 秒复核一次
        if check.get("state") == "out":
            time.sleep(1.0)
            check = feishu_folder_check(target_id, config, secret, document_id)
        state = check.get("state")
        if state in ("in", "out"):
            out["in_folder"] = state == "in"
        if state == "out":
            out["warning"] = (
                "文档已创建，但没有出现在指定文件夹里（落到应用空间了）。"
                "请确认应用已开通 drive:drive 权限并发布新版本。"
            )
        elif state == "unknown" and check.get("reason") == "missing_scope":
            out["warning"] = (
                "文档已创建，但无法核对是否进了文件夹：应用还没有 drive:drive 权限，"
                "请到开放平台「权限管理」开通并重新发布版本（否则文档可能落在应用空间）。"
            )
    return out


# ---------------- 飞书群机器人（自定义机器人 Webhook） ----------------


def _feishu_bot_text(title: str, content_md: str, source_url: str = "", key_points: Optional[List[str]] = None) -> str:
    """群消息文本：标题 + 最多 3 条要点（优先 key_points，其次正文前几行）+ 来源。"""
    lines = [f"【书童】{title}"]
    points = [str(p).strip() for p in (key_points or []) if str(p).strip()][:3]
    if not points:
        for block in parse_markdown_blocks(content_md):
            text = _strip_md_inline(block.text).strip()
            if not text or text.startswith("|") or text == title:
                continue
            points.append(text)
            if len(points) >= 3:
                break
    for i, p in enumerate(points, 1):
        lines.append(f"{i}. {p[:90]}")
    if source_url:
        lines.append(f"来源：{source_url}")
    lines.append("—— 由书童 Pageboy 推送")
    return "\n".join(lines)[:1800]


def feishu_bot_push(
    target_id: int,
    config: dict,
    secret: dict,
    title: str,
    content_md: str,
    source_url: str = "",
    key_points: Optional[List[str]] = None,
) -> dict:
    """飞书群自定义机器人：粘贴一个 Webhook 地址即可推送（轻量通道，发的是群消息不是云文档）。"""
    webhook = str(secret.get("webhook") or config.get("webhook") or "").strip()
    if not webhook:
        raise PushError(stage="config", human_msg="缺少飞书群机器人 Webhook 地址（群设置 → 群机器人 → 添加自定义机器人）")
    if not webhook.startswith("https://"):
        raise PushError(stage="config", human_msg="Webhook 地址应以 https:// 开头，请从群机器人设置里整条复制")
    text = _feishu_bot_text(title, content_md, source_url, key_points)
    try:
        resp = requests.post(webhook, json={"msg_type": "text", "content": {"text": text}}, timeout=TIMEOUT_S)
    except Exception as exc:
        raise _network_error(exc, "发送飞书群消息")
    try:
        payload = resp.json()
    except Exception:
        payload = {}
    # 新版返回 {code, msg}，旧版返回 {StatusCode, StatusMessage}
    ok = resp.status_code == 200 and (payload.get("code") == 0 or payload.get("StatusCode") == 0)
    if not ok:
        code = payload.get("code", payload.get("StatusCode"))
        msg = str(payload.get("msg") or payload.get("StatusMessage") or "")
        if code == 19024:
            human = "群机器人设置了「自定义关键词」，请把「书童」加进关键词，或关闭关键词校验后再试"
        elif code == 19021:
            human = "群机器人开启了「签名校验」，自定义机器人未配置签名，请关闭签名校验后再试"
        elif code == 19022:
            human = "群机器人开启了「IP 白名单」，本机出口 IP 不在名单里，请关闭 IP 白名单后再试"
        else:
            human = f"发送飞书群消息失败：{msg or resp.status_code}"
        raise PushError(
            stage="api",
            human_msg=human,
            http_status=resp.status_code,
            provider_code=code,
            provider_msg=msg,
        )
    return {"external_id": None, "external_url": None, "degraded": False}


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
