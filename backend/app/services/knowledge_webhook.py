"""简报 webhook 推送。

目标：每日简报 / 每周回顾生成成功后，往用户配置的群机器人地址推一条短信。

通用 JSON 兼容三家：
  - 飞书自定义机器人：{"msg_type": "text", "content": {"text": "..."}}
  - 企业微信群机器人：{"msgtype": "text", "text": {"content": "..."}}
  - 钉钉自定义机器人：{"msgtype": "text", "text": {"content": "..."}}
三家都只读自己认识的字段、忽略多余字段，所以一份 body 同时带上
msg_type/msgtype 与 content/text 即可通用。

约束：
  - 任何失败（未启用 / 没地址 / 网络异常 / 非 2xx）都只记日志并返回结果字典，
    绝不向调用方抛异常，避免影响简报生成本身
  - 不读取、不写入任何模型 API Key
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.knowledge_config_manager import knowledge_config_manager
from app.utils.logger import get_logger

logger = get_logger(__name__)

EVENT_BRIEFING = "knowledge.briefing"
EVENT_TEST = "knowledge.webhook.test"
# 只有这两种状态代表简报文件真的写出来了，才值得推送
GENERATED_STATUSES = ("success", "partial_update")
MAX_POINTS = 3
MAX_MESSAGE_CHARS = 1200

# 优先取这些区块里的条目当「要点」：日报看「值得记住」，周报看「本周主题」
_POINT_SECTION_HINTS = ("值得记住", "本周主题", "主题", "要点")

_FRONTMATTER_RE = re.compile(r"^---\n.*?\n---\n", re.S)
_MARKER_RE = re.compile(r"<!--\s*(?:bili|agent):(?:begin|end)\s*-->")
_LIST_ITEM_RE = re.compile(r"^\s*(?:\d+\.|[-*])\s+(.+?)\s*$")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _text(value: Any, limit: int = 0) -> str:
    text = str(value or "").strip()
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _plain(text: str) -> str:
    """群消息是纯文本：去掉 Markdown 链接与加粗标记，避免显示原文符号。"""
    text = _MD_LINK_RE.sub(r"\1", text)
    text = text.replace("**", "").replace("[[", "").replace("]]", "")
    return " ".join(text.split())


def extract_briefing_points(content: str, limit: int = MAX_POINTS) -> List[str]:
    """从简报 Markdown 里抽最多 limit 条要点。

    优先挑「值得记住 / 本周主题」这类区块的列表项；抽不到再退回全文列表项。
    纯文本整理，不追求完美的 Markdown 解析。
    """
    if not content:
        return []

    text = _FRONTMATTER_RE.sub("", content)
    text = _MARKER_RE.sub("", text)

    sections: Dict[str, List[str]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            title = line.lstrip("#").strip()
            if level >= 3 and current:
                # 周报的主题是 ### 小标题 + 正文，小标题本身就是要点
                item = _plain(title)
                if item:
                    sections.setdefault(current, []).append(item)
                continue
            current = title
            sections.setdefault(current, [])
            continue
        match = _LIST_ITEM_RE.match(line)
        if not match:
            continue
        item = _plain(match.group(1))
        if item:
            sections.setdefault(current, []).append(item)

    ordered: List[str] = []
    for hint in _POINT_SECTION_HINTS:
        for title, items in sections.items():
            if hint in title:
                ordered.extend(items)
        if len(ordered) >= limit:
            break
    if not ordered:
        for items in sections.values():
            ordered.extend(items)

    points: List[str] = []
    for item in ordered:
        item = _text(item, 120)
        if item and item not in points:
            points.append(item)
        if len(points) >= limit:
            break
    return points


def briefing_title(result: Dict[str, Any]) -> str:
    kind = result.get("type") or "daily"
    date_text = result.get("date") or datetime.now().date().isoformat()
    if kind == "weekly":
        week = result.get("week") or ""
        return f"每周回顾 · {week}" if week else f"每周回顾 · {date_text}"
    return f"每日简报 · {date_text}"


def build_message_text(title: str, date_text: str, points: List[str], file_path: str) -> str:
    lines = [title, f"日期：{date_text}"]
    if points:
        lines.append("要点：")
        lines.extend(f"{index}. {item}" for index, item in enumerate(points, 1))
    else:
        lines.append("要点：本次没有可提炼的条目")
    lines.append(f"文件：{file_path or '（未生成文件）'}")
    return "\n".join(lines)[:MAX_MESSAGE_CHARS]


def build_briefing_payload(
    result: Dict[str, Any],
    points: Optional[List[str]] = None,
    message: Optional[str] = None,
) -> Dict[str, Any]:
    """组装通用群消息 JSON（飞书 / 企业微信 / 钉钉都能直接吃）。"""
    title = briefing_title(result)
    date_text = str(result.get("date") or "")
    file_path = str(result.get("file_path") or result.get("path") or "")
    point_list = list(points or [])[:MAX_POINTS]
    text = message or build_message_text(title, date_text, point_list, file_path)
    return {
        # 飞书
        "msg_type": "text",
        "content": {"text": text},
        # 企业微信 / 钉钉
        "msgtype": "text",
        "text": {"content": text},
        # 结构化字段：给自建 webhook 消费
        "event": EVENT_BRIEFING,
        "title": title,
        "date": date_text,
        "briefing_type": result.get("type") or "daily",
        "points": point_list,
        "file_path": file_path,
        "document_id": result.get("document_id") or "",
    }


def build_test_payload() -> Dict[str, Any]:
    now = datetime.now()
    text = (
        "BiliNote 简报推送测试\n"
        f"时间：{now.isoformat(sep=' ', timespec='seconds')}\n"
        "如果你看到这条消息，说明 webhook 地址可用。"
    )
    return {
        "msg_type": "text",
        "content": {"text": text},
        "msgtype": "text",
        "text": {"content": text},
        "event": EVENT_TEST,
        "title": "BiliNote 简报推送测试",
        "date": now.date().isoformat(),
        "points": [],
        "file_path": "",
        "document_id": "",
    }


def _post_json(url: str, payload: Dict[str, Any], timeout: float) -> Any:
    """单独抽出便于单测替换；返回 httpx.Response。"""
    import httpx

    return httpx.post(url, json=payload, timeout=timeout)


def post_payload(url: str, payload: Dict[str, Any], timeout: Optional[float] = None) -> Dict[str, Any]:
    """POST 一条消息，始终返回结果字典，不抛异常。"""
    target = _text(url)
    if not target:
        return {"pushed": False, "reason": "未配置 webhook 地址", "status_code": None}
    try:
        response = _post_json(target, payload, float(timeout or 5.0))
    except Exception as e:
        logger.warning(f"简报 webhook 调用失败（已忽略）：{e}")
        return {"pushed": False, "reason": f"调用失败：{e}", "status_code": None}

    status_code = getattr(response, "status_code", None)
    if status_code is not None and int(status_code) >= 400:
        logger.warning(f"简报 webhook 返回 {status_code}：{target}")
        return {
            "pushed": False,
            "reason": f"webhook 返回 HTTP {status_code}",
            "status_code": status_code,
        }
    return {"pushed": True, "reason": "", "status_code": status_code}


def _read_briefing_content(file_path: str) -> str:
    if not file_path:
        return ""
    try:
        path = Path(file_path)
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")
    except OSError as e:
        logger.warning(f"读取简报文件失败（要点会留空）：{file_path}（{e}）")
        return ""


def notify_briefing(
    result: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """简报生成成功后推送 webhook；未启用 / 失败都只返回原因，不影响简报。"""
    try:
        settings = config or knowledge_config_manager.get_config(db=db)
    except Exception as e:
        logger.warning(f"读取知识库配置失败，跳过简报推送：{e}")
        return {"pushed": False, "reason": f"读取配置失败：{e}", "status_code": None}

    if not settings.get("webhook_enabled"):
        return {"pushed": False, "reason": "webhook 未启用", "status_code": None}

    url = settings.get("webhook_url") or ""
    if not url:
        return {"pushed": False, "reason": "未配置 webhook 地址", "status_code": None}

    content = _read_briefing_content(str(result.get("file_path") or result.get("path") or ""))
    points = extract_briefing_points(content)
    payload = build_briefing_payload(result, points=points)
    outcome = post_payload(url, payload)
    if outcome["pushed"]:
        logger.info(f"简报已推送到 webhook（{result.get('document_id') or '-'}）")
    return outcome


def notify_if_generated(
    result: Dict[str, Any],
    config: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """简报生成成功才推送的共用入口。

    手动生成（/api/knowledge/briefing/run）与定时调度（knowledge_scheduler）
    都走这里，保证两条链路的推送规则完全一致：
      - 只有 success / partial_update（真的写出了文件）才推送
      - 任何异常都吞掉，只记日志，绝不影响简报生成结果
    """
    if not isinstance(result, dict) or result.get("status") not in GENERATED_STATUSES:
        return {"pushed": False, "reason": "简报未生成成功，跳过推送", "status_code": None}
    try:
        return notify_briefing(result, config=config, db=db)
    except Exception as e:
        logger.warning(f"简报 webhook 推送异常（已忽略）：{e}")
        return {"pushed": False, "reason": str(e), "status_code": None}



def send_test_message(
    url: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """发一条测试消息；地址优先用入参，其次用已保存配置。"""
    target = _text(url)
    if not target:
        try:
            settings = config or knowledge_config_manager.get_config(db=db)
        except Exception as e:
            return {"pushed": False, "reason": f"读取配置失败：{e}", "status_code": None}
        target = _text(settings.get("webhook_url"))
    if not target:
        return {"pushed": False, "reason": "请先填写 webhook 地址", "status_code": None}
    return post_payload(target, build_test_payload())
