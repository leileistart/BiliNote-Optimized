"""MCP 服务测试：协议握手 / 工具清单 / 提交立即返回 / 错误可读。

不启动真实进程、不访问网络：handle_message 是纯函数，注入假客户端。
"""

import json

from cli.client import PageboyError
from integrations import mcp_server


class FakeClient:
    def __init__(self):
        self.status_calls = 0
        self.note_kwargs = None
        self.cancelled = []

    def submit(self, url, **kwargs):
        return {
            "task_id": "task-1",
            "status": "PENDING",
            "status_label": "排队中",
            "terminal": False,
            "deduped": False,
            "poll_interval_seconds": 3,
        }

    def status(self, task_id):
        self.status_calls += 1
        if task_id == "missing":
            raise PageboyError("任务不存在：missing", code="task_not_found", http_status=404)
        return {
            "task_id": task_id,
            "status": "SUMMARIZING",
            "status_label": "总结中",
            "terminal": False,
            "success": False,
            "progress": 60,
        }

    def note(self, task_id, include_transcript=True, max_chars=None):
        self.note_kwargs = {"include_transcript": include_transcript, "max_chars": max_chars}
        return {
            "task_id": task_id,
            "markdown": "# 标题\n\n正文",
            "transcript": {"full_text": "原" * 30, "truncated": max_chars is not None},
            "document_id": task_id,
        }

    def list_tasks(self, limit=10, status=None):
        return {"total": 1, "items": [{"task_id": "task-1", "status": "SUCCESS"}]}

    def cancel(self, task_id):
        self.cancelled.append(task_id)
        return {"task_id": task_id, "status": "CANCELLED", "cancelled": True}


def _call(client, name, arguments=None, request_id=1):
    return mcp_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
        client,
    )


def _text(response):
    return json.loads(response["result"]["content"][0]["text"])


def test_initialize_returns_tools_capability():
    response = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}, FakeClient()
    )

    assert response["result"]["protocolVersion"] == mcp_server.PROTOCOL_VERSION
    assert "tools" in response["result"]["capabilities"]
    assert response["result"]["serverInfo"]["name"] == "pageboy"


def test_tools_list_covers_required_tools():
    response = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, FakeClient()
    )
    names = {tool["name"] for tool in response["result"]["tools"]}

    assert {"submit_video", "get_task_status", "get_note", "list_tasks", "cancel_task", "list_notes", "get_note_transcript"} <= names and len(names) >= 7
    for tool in response["result"]["tools"]:
        assert tool["inputSchema"]["type"] == "object"


def test_submit_video_returns_task_id_immediately():
    client = FakeClient()
    response = _call(client, "submit_video", {"url": "https://www.bilibili.com/video/BV1xx411c7mD"})

    assert response["result"]["isError"] is False
    payload = _text(response)
    assert payload["task_id"] == "task-1"
    assert payload["terminal"] is False
    assert payload["next"]
    # 关键：提交路径不能顺手去查一次状态（那等于在工具里等生成）
    assert client.status_calls == 0


def test_submit_video_requires_url():
    response = _call(FakeClient(), "submit_video", {})
    assert response["result"]["isError"] is True
    assert _text(response)["error_code"] == "invalid_arguments"


def test_get_task_status_unknown_task_is_readable_error():
    response = _call(FakeClient(), "get_task_status", {"task_id": "missing"})
    payload = _text(response)

    assert response["result"]["isError"] is True
    assert payload["error_code"] == "task_not_found"
    assert payload["http_status"] == 404


def test_get_note_returns_markdown_and_truncated_transcript():
    client = FakeClient()
    response = _call(client, "get_note", {"task_id": "task-1"})

    payload = _text(response)
    assert response["result"]["isError"] is False
    assert payload["markdown"].startswith("# 标题")
    assert payload["transcript"]["full_text"]
    # 默认带上书面原文并做长度限制，避免撑爆上下文
    assert client.note_kwargs == {
        "include_transcript": True,
        "max_chars": mcp_server.DEFAULT_TRANSCRIPT_MAX_CHARS,
    }


def test_get_note_can_skip_transcript():
    client = FakeClient()
    _call(client, "get_note", {"task_id": "task-1", "include_transcript": False})

    assert client.note_kwargs["include_transcript"] is False


def test_list_and_cancel_tools():
    client = FakeClient()
    listed = _text(_call(client, "list_tasks", {"limit": 5}))
    assert listed["total"] == 1

    cancelled = _text(_call(client, "cancel_task", {"task_id": "task-1"}))
    assert cancelled["status"] == "CANCELLED"
    assert client.cancelled == ["task-1"]


def test_unknown_tool_and_method_return_errors():
    unknown_tool = _call(FakeClient(), "no_such_tool")
    assert unknown_tool["result"]["isError"] is True

    unknown_method = mcp_server.handle_message(
        {"jsonrpc": "2.0", "id": 9, "method": "no/such"}, FakeClient()
    )
    assert unknown_method["error"]["code"] == -32601


def test_notifications_have_no_response():
    assert (
        mcp_server.handle_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}, FakeClient()
        )
        is None
    )


def test_stdio_loop_survives_bad_json(monkeypatch):
    """断网 / 脏输入时 stdio 进程不能崩：坏 JSON 只回一条错误，后续消息照常处理。"""
    import io

    lines = '{"jsonrpc":"2.0","id":1,"method":"ping"}\nnot-json\n{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n'
    stdout = io.StringIO()
    monkeypatch.setattr(mcp_server, "build_client", lambda api_base=None: FakeClient())
    monkeypatch.setattr(mcp_server.sys, "stdin", io.StringIO(lines))
    monkeypatch.setattr(mcp_server.sys, "stdout", stdout)

    assert mcp_server.main([]) == 0
    responses = [json.loads(line) for line in stdout.getvalue().splitlines()]

    assert responses[0]["result"] == {}
    assert responses[1]["error"]["code"] == -32700
    assert [tool["name"] for tool in responses[2]["result"]["tools"]][0] == "submit_video"
