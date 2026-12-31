"""FR-23 MCP stdio 冒烟测试（CI 门禁同款）。

1. 真子进程跑 `python -m integrations.mcp_server`：
   initialize → tools/list，断言 ≥ 7 个工具（含 list_notes / get_note_transcript）；
2. 进程内验证新工具 handler：list_tasks / list_notes / get_note_transcript
   用 monkeypatch 的假后端响应（不打外网、不需要后端在跑）。
"""

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _send_lines(proc, lines):
    payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in lines) + "\n"
    stdout, stderr = proc.communicate(input=payload, timeout=30)
    responses = []
    for line in stdout.strip().splitlines():
        try:
            responses.append(json.loads(line))
        except ValueError:
            pass
    return responses


class TestStdioSmoke:
    @pytest.mark.skipif(sys.platform == "win32" and False, reason="noop")
    def test_initialize_and_tools_list(self):
        """stdio 子进程冒烟：initialize → tools/list → ≥ 7 个工具。"""
        proc = subprocess.Popen(
            [sys.executable, "-m", "integrations.mcp_server"],
            cwd=str(BACKEND_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            responses = _send_lines(
                proc,
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                ],
            )
        finally:
            if proc.poll() is None:
                proc.kill()
        by_id = {r.get("id"): r for r in responses if isinstance(r, dict)}
        init = by_id.get(1)
        assert init and "result" in init, f"initialize 无响应：{responses}"
        assert init["result"]["serverInfo"]["name"] == "pageboy"
        tools = by_id.get(2)
        assert tools and "result" in tools, f"tools/list 无响应：{responses}"
        names = [t["name"] for t in tools["result"]["tools"]]
        assert len(names) >= 7, f"工具数不足 7：{names}"
        assert "list_notes" in names
        assert "get_note_transcript" in names

    def test_api_base_arg_accepted(self):
        """--api-base 参数可正常解析（不联网，只验证进程不因参数崩）。"""
        proc = subprocess.Popen(
            [sys.executable, "-m", "integrations.mcp_server", "--api-base", "http://127.0.0.1:1"],
            cwd=str(BACKEND_ROOT),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        try:
            responses = _send_lines(
                proc,
                [{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}],
            )
        finally:
            if proc.poll() is None:
                proc.kill()
        assert any(r.get("id") == 1 and r.get("result") == {} for r in responses)


class TestToolHandlers:
    """进程内 handler 测试：假后端响应，不打网络。"""

    @pytest.fixture()
    def client(self, monkeypatch):
        from cli.client import PageboyClient

        calls = []

        def fake_request(self, method, path, **kwargs):
            calls.append(path)
            if path == "/api/agent/tasks":
                return {"items": [], "total": 0}
            if path == "/api/agent/notes":
                return {
                    "items": [
                        {"document_id": "doc1", "task_id": "t1", "title": "笔记一",
                         "platform": "bilibili", "has_verbatim": True}
                    ],
                    "total": 1,
                }
            if path.startswith("/api/agent/notes/") and path.endswith("/transcript"):
                return {
                    "document_id": "doc1", "title": "笔记一", "platform": "bilibili",
                    "verbatim": "原文内容", "truncated": False, "total_chars": 4,
                }
            return {}

        monkeypatch.setattr(PageboyClient, "_request", fake_request)
        client = PageboyClient(server="http://127.0.0.1:1")
        return {"client": client, "calls": calls}

    def test_list_tasks_mocked(self, client):
        from integrations.mcp_server import call_tool

        result = call_tool("list_tasks", {"limit": 5}, client["client"])
        assert result["isError"] is not True
        data = json.loads(result["content"][0]["text"])
        assert "items" in data

    def test_list_notes_mocked(self, client):
        from integrations.mcp_server import call_tool

        result = call_tool(
            "list_notes", {"platform": "bilibili", "keyword": "笔记"}, client["client"]
        )
        assert result["isError"] is not True
        data = json.loads(result["content"][0]["text"])
        assert data["items"][0]["document_id"] == "doc1"

    def test_get_note_transcript_mocked(self, client):
        from integrations.mcp_server import call_tool

        result = call_tool(
            "get_note_transcript", {"document_id": "doc1", "max_chars": 100}, client["client"]
        )
        assert result["isError"] is not True
        data = json.loads(result["content"][0]["text"])
        assert data["verbatim"] == "原文内容"

    def test_missing_document_id_is_error(self, client):
        from integrations.mcp_server import call_tool

        result = call_tool("get_note_transcript", {}, client["client"])
        assert result["isError"] is True

    def test_unknown_tool_is_error(self, client):
        from integrations.mcp_server import call_tool

        result = call_tool("no_such_tool", {}, client["client"])
        assert result["isError"] is True

    def test_runtime_port_fallback(self, tmp_path, monkeypatch):
        """端口文件兜底：PAGEBOY_API_BASE 未设时读 runtime/port。"""
        from cli import client as cli_client

        port_file = tmp_path / "runtime" / "port"
        port_file.parent.mkdir()
        port_file.write_text("8999", encoding="utf-8")
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("PAGEBOY_API_BASE", raising=False)
        monkeypatch.delenv("PAGEBOY_SERVER", raising=False)
        monkeypatch.delenv("BILINOTE_SERVER", raising=False)
        monkeypatch.setattr(cli_client, "load_config", lambda: {})
        assert cli_client.resolve_server(None) == "http://127.0.0.1:8999"

    def test_api_base_env_priority(self, monkeypatch):
        from cli import client as cli_client

        monkeypatch.setenv("PAGEBOY_API_BASE", "http://127.0.0.1:7001")
        monkeypatch.setenv("PAGEBOY_SERVER", "http://127.0.0.1:7002")
        assert cli_client.resolve_server(None) == "http://127.0.0.1:7001"


class TestAnsiCodepageStdout:
    """回归（installer-v2.0.0 冒烟 #2）：Windows 管道 stdout 默认跟随 ANSI 代码页，
    CI 英文 runner 是 cp1252，中文工具描述写出时 UnicodeEncodeError 崩掉进程 →
    tools/list 无响应。修复：main() 显式 reconfigure stdio 为 UTF-8。"""

    def test_tools_list_survives_cp1252_stdout(self, monkeypatch):
        import io
        import json as _json

        from integrations import mcp_server

        stdin_buf = io.BytesIO(
            (
                '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
                '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}\n'
                '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
            ).encode("utf-8")
        )
        out_buf = io.BytesIO()
        fake_in = io.TextIOWrapper(stdin_buf, encoding="cp1252")
        fake_out = io.TextIOWrapper(out_buf, encoding="cp1252")
        monkeypatch.setattr(mcp_server.sys, "stdin", fake_in)
        monkeypatch.setattr(mcp_server.sys, "stdout", fake_out)

        rc = mcp_server.main(["--api-base", "http://127.0.0.1:8483"])
        assert rc == 0
        fake_out.flush()
        data = out_buf.getvalue().decode("utf-8")
        responses = [_json.loads(line) for line in data.strip().splitlines() if line.strip()]
        ids = sorted(r.get("id") for r in responses if r.get("id") is not None)
        assert ids == [1, 2], f"两条请求都应有响应，实际 {ids}"
        tools = [r for r in responses if r.get("id") == 2][0]["result"]["tools"]
        assert len(tools) == 7


class TestAnsiCodepageStdout:
    """回归（installer-v2.0.0 冒烟 #2）：Windows 管道 stdout 默认跟随 ANSI 代码页，
    CI 英文 runner 是 cp1252，中文工具描述写出时 UnicodeEncodeError 崩掉进程 →
    tools/list 无响应。修复：main() 显式 reconfigure stdio 为 UTF-8。"""

    def test_tools_list_survives_cp1252_stdout(self, monkeypatch):
        import io
        import json as _json

        from integrations import mcp_server

        stdin_buf = io.BytesIO(
            (
                '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}\n'
                '{"jsonrpc":"2.0","method":"notifications/initialized","params":{}}\n'
                '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}\n'
            ).encode("utf-8")
        )
        out_buf = io.BytesIO()
        fake_in = io.TextIOWrapper(stdin_buf, encoding="cp1252")
        fake_out = io.TextIOWrapper(out_buf, encoding="cp1252")
        monkeypatch.setattr(mcp_server.sys, "stdin", fake_in)
        monkeypatch.setattr(mcp_server.sys, "stdout", fake_out)

        rc = mcp_server.main(["--api-base", "http://127.0.0.1:8483"])
        assert rc == 0
        fake_out.flush()
        data = out_buf.getvalue().decode("utf-8")
        responses = [_json.loads(line) for line in data.strip().splitlines() if line.strip()]
        ids = sorted(r.get("id") for r in responses if r.get("id") is not None)
        assert ids == [1, 2], f"两条请求都应有响应，实际 {ids}"
        tools = [r for r in responses if r.get("id") == 2][0]["result"]["tools"]
        assert len(tools) == 7
