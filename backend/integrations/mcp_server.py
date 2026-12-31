"""书童 Pageboy MCP 服务（本地 stdio，不监听任何端口）。

实现 MCP 的 stdio 传输：一行一个 JSON-RPC 2.0 消息，读 stdin、写 stdout。
工具通过 HTTP 调后端的 /api/agent/*，与 CLI 共用 cli.client。

启动：python -m integrations.mcp_server（或在 MCP 客户端里配置同样的命令）
后端地址优先级（FR-23）：
  1. 命令行参数 --api-base http://127.0.0.1:<port>
  2. 环境变量 PAGEBOY_API_BASE（旧名 PAGEBOY_SERVER 仍读）
  3. 配置文件 ~/.pageboy/config.json
  4. 安装目录运行期端口文件 runtime/port（后端启动时写入）
  5. 默认 http://127.0.0.1:8483
令牌：PAGEBOY_TOKEN（本机回环可省略；旧名 BILINOTE_TOKEN 仍读）

关键约束：submit_video 必须**立即返回 task_id**。任何 MCP 客户端都有单次
工具调用超时，在工具里等生成完成一定会被判定为超时。
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# 允许 `python integrations/mcp_server.py` 直接运行（不要求先设置 PYTHONPATH）
_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from cli.client import PageboyClient, PageboyError  # noqa: E402

SERVER_NAME = "pageboy"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"

# 书面原文默认截断长度：全文动辄几万字，直接塞给模型会撑爆上下文
DEFAULT_TRANSCRIPT_MAX_CHARS = 20000


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "submit_video",
        "description": (
            "提交一条视频 / 播客链接给书童生成笔记。立即返回 task_id，不会等待生成完成。"
            "之后用 get_task_status 轮询，terminal=true 时再用 get_note 取回结果。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "视频链接（B站 / YouTube / 抖音 / 快手 / 小红书 / 小宇宙）"},
                "note_style_type": {
                    "type": "string",
                    "description": "笔记类型：general/article/decision/tutorial/academic/minutes/journal",
                },
                "note_depth": {"type": "string", "description": "笔记深度：brief/standard/deep"},
                "transcriber_type": {
                    "type": "string",
                    "description": "转写引擎：fast-whisper/mlx-whisper/bcut/kuaishou/groq",
                },
                "whisper_model_size": {"type": "string", "description": "Whisper 模型档位，如 tiny/base/small/medium/large-v3"},
                "whisper_device": {"type": "string", "description": "推理设备：auto/cpu/cuda"},
                "language": {"type": "string", "description": "转写语言：auto/zh/en/..."},
            },
            "required": ["url"],
        },
    },
    {
        "name": "get_task_status",
        "description": "查询任务状态。返回 status / terminal / progress / error；未知 task_id 返回错误而不是一直 PENDING。",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string", "description": "提交时返回的任务 ID"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "get_note",
        "description": "取回已完成的笔记：Markdown 总结 + 书面原文（转写全文）。任务未完成或失败时返回明确错误。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "提交时返回的任务 ID"},
                "include_transcript": {"type": "boolean", "description": "是否返回书面原文，默认 true"},
                "transcript_max_chars": {
                    "type": "integer",
                    "description": f"书面原文最大字符数，默认 {DEFAULT_TRANSCRIPT_MAX_CHARS}",
                },
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "list_tasks",
        "description": "列出最近任务（按创建时间倒序），用于找回 task_id。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "返回条数，默认 10，最大 50"},
                "status": {"type": "string", "description": "状态筛选，逗号分隔，如 FAILED,SUCCESS"},
            },
        },
    },
    {
        "name": "cancel_task",
        "description": "取消排队中的任务。任务已开始执行时会返回明确拒绝原因（当前版本不支持中止运行中任务）。",
        "inputSchema": {
            "type": "object",
            "properties": {"task_id": {"type": "string"}},
            "required": ["task_id"],
        },
    },
    {
        "name": "list_notes",
        "description": (
            "列出笔记库里已生成的笔记（不含正文），支持平台 / 关键词 / 合集筛选，"
            "用于找到 document_id 后再用 get_note_transcript 取原文。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "标题关键词"},
                "platform": {"type": "string", "description": "平台，如 bilibili / youtube / xiaohongshu"},
                "collection_id": {"type": "integer", "description": "合集 ID"},
                "limit": {"type": "integer", "description": "返回条数，默认 10，最大 50"},
            },
        },
    },
    {
        "name": "get_note_transcript",
        "description": "取回某篇笔记的书面原文 / 转写全文（默认截断 20000 字）。需要先用 list_notes 找到 document_id。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "string", "description": "笔记 ID（list_notes 返回的 document_id）"},
                "max_chars": {
                    "type": "integer",
                    "description": f"原文最大字符数，默认 {DEFAULT_TRANSCRIPT_MAX_CHARS}，0 表示不截断",
                },
            },
            "required": ["document_id"],
        },
    },
]


def _text_result(payload: Any, is_error: bool = False) -> Dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _require(arguments: Dict[str, Any], key: str) -> str:
    value = str(arguments.get(key) or "").strip()
    if not value:
        raise PageboyError(f"缺少必填参数：{key}", code="invalid_arguments")
    return value


# ---------------- 工具实现 ----------------


def _tool_submit(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    data = client.submit(
        _require(arguments, "url"),
        note_style_type=arguments.get("note_style_type"),
        note_depth=arguments.get("note_depth"),
        transcriber_type=arguments.get("transcriber_type"),
        whisper_model_size=arguments.get("whisper_model_size"),
        whisper_device=arguments.get("whisper_device"),
        language=arguments.get("language"),
    )
    return {
        "task_id": data.get("task_id"),
        "status": data.get("status"),
        "terminal": False,
        "deduped": bool(data.get("deduped")),
        "next": (
            "任务已入队，不会在这里等待。请每隔几秒调用 get_task_status 轮询，"
            "terminal=true 且 success=true 时调用 get_note。"
        ),
        "poll_interval_seconds": data.get("poll_interval_seconds") or 3,
    }


def _tool_status(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    return client.status(_require(arguments, "task_id"))


def _tool_note(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    include_transcript = arguments.get("include_transcript", True)
    if isinstance(include_transcript, str):
        include_transcript = include_transcript.strip().lower() not in ("0", "false", "no")
    max_chars = arguments.get("transcript_max_chars") or DEFAULT_TRANSCRIPT_MAX_CHARS
    try:
        max_chars = max(0, int(max_chars))
    except (TypeError, ValueError):
        max_chars = DEFAULT_TRANSCRIPT_MAX_CHARS
    return client.note(
        _require(arguments, "task_id"),
        include_transcript=bool(include_transcript),
        max_chars=max_chars or None,
    )


def _tool_list(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    try:
        limit = int(arguments.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    return client.list_tasks(limit=max(1, min(limit, 50)), status=arguments.get("status"))


def _tool_cancel(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    return client.cancel(_require(arguments, "task_id"))


def _tool_list_notes(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    try:
        limit = int(arguments.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    collection_id = arguments.get("collection_id")
    try:
        collection_id = int(collection_id) if collection_id else None
    except (TypeError, ValueError):
        collection_id = None
    return client.list_notes(
        keyword=arguments.get("keyword"),
        platform=arguments.get("platform"),
        collection_id=collection_id,
        limit=max(1, min(limit, 50)),
    )


def _tool_note_transcript(client: PageboyClient, arguments: Dict[str, Any]) -> Dict[str, Any]:
    try:
        max_chars = int(arguments.get("max_chars") or DEFAULT_TRANSCRIPT_MAX_CHARS)
    except (TypeError, ValueError):
        max_chars = DEFAULT_TRANSCRIPT_MAX_CHARS
    return client.get_note_transcript(_require(arguments, "document_id"), max_chars=max_chars)


_TOOL_HANDLERS: Dict[str, Callable[[PageboyClient, Dict[str, Any]], Dict[str, Any]]] = {
    "submit_video": _tool_submit,
    "get_task_status": _tool_status,
    "get_note": _tool_note,
    "list_tasks": _tool_list,
    "cancel_task": _tool_cancel,
    "list_notes": _tool_list_notes,
    "get_note_transcript": _tool_note_transcript,
}


def call_tool(name: str, arguments: Optional[Dict[str, Any]], client: PageboyClient) -> Dict[str, Any]:
    """执行一个工具，永远返回 MCP 的 content 结构（错误也走 isError，不抛到传输层）。"""
    handler = _TOOL_HANDLERS.get(name)
    if handler is None:
        return _text_result(f"未知工具：{name}", is_error=True)
    try:
        return _text_result(handler(client, arguments or {}))
    except PageboyError as e:
        payload = {"error_code": e.code, "message": e.message}
        if e.http_status:
            payload["http_status"] = e.http_status
        return _text_result(payload, is_error=True)
    except Exception as e:  # 任何意外都要变成可读错误，不能让 MCP 进程崩掉
        return _text_result({"error_code": "internal_error", "message": str(e)}, is_error=True)


# ---------------- JSON-RPC ----------------


def _error_response(request_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _result_response(request_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def handle_message(message: Dict[str, Any], client: PageboyClient) -> Optional[Dict[str, Any]]:
    """处理一条 MCP 消息；通知（无 id）返回 None。"""
    if not isinstance(message, dict):
        return _error_response(None, -32600, "无效请求：需要 JSON 对象")

    method = str(message.get("method") or "")
    request_id = message.get("id")
    params = message.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    is_notification = "id" not in message

    if method == "initialize":
        return _result_response(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        )
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return _result_response(request_id, {})
    if method == "tools/list":
        return _result_response(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _result_response(request_id, _text_result("arguments 必须是 JSON 对象", is_error=True))
        return _result_response(request_id, call_tool(name, arguments, client))
    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return _result_response(request_id, {key: []})

    if is_notification:
        return None
    return _error_response(request_id, -32601, f"不支持的方法：{method}")


def build_client(api_base: Optional[str] = None) -> PageboyClient:
    """--api-base 参数 > PAGEBOY_API_BASE > 环境变量 > 配置 > 端口文件（client 内部解析）。"""
    return PageboyClient(server=api_base)


def _force_utf8_stdio() -> None:
    """JSON-RPC over stdio 约定 UTF-8；显式重配置三个标准流。

    2026-12-31 installer-v2.0.0 冒烟根因：Windows 管道下 stdout 编码默认跟随
    ANSI 代码页（CI 英文 runner = cp1252），而工具描述是中文 → tools/list
    响应写出时 UnicodeEncodeError 直接把进程带走，客户端只见全 ASCII 的
    initialize（工具数 1<7）。中文系统（GBK）能兼容中文所以本地测不出来。
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except Exception:
            pass  # 已是 UTF-8 或不支持重配置的流，忽略


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="书童 Pageboy 本地 MCP 服务（stdio）")
    parser.add_argument(
        "--api-base",
        default=None,
        help="后端地址，如 http://127.0.0.1:8483（缺省按环境变量 / 配置 / 端口文件解析）",
    )
    args = parser.parse_args(argv)
    _force_utf8_stdio()
    client = build_client(args.api_base)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            response = _error_response(None, -32700, "无法解析的 JSON")
        else:
            try:
                response = handle_message(message, client)
            except Exception as e:
                # 任何意外都只影响这一条消息：stdio 进程必须活着，否则客户端整个会话失效
                response = _error_response(
                    message.get("id") if isinstance(message, dict) else None,
                    -32603,
                    f"服务内部错误：{e}",
                )
        if response is None:
            continue
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
