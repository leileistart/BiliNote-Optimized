"""bilinote 命令行测试：各子命令 / 等待超时 / 失败退出码 / 配置读写。

全部离线：用假的客户端替身，不发起任何 HTTP 请求。
"""

import json
import os

import pytest

from cli import bilinote
from cli.client import BiliNoteError


class FakeClient:
    def __init__(self, statuses=None, submit_payload=None, note_payload=None, error=None):
        self.statuses = list(statuses or [])
        self.submit_payload = submit_payload or {}
        self.note_payload = note_payload or {}
        self.error = error
        self.calls = []
        self.submitted = {}

    def submit(self, url, **kwargs):
        self.calls.append("submit")
        self.submitted = {"url": url, **kwargs}
        if self.error:
            raise self.error
        return self.submit_payload

    def status(self, task_id):
        self.calls.append(("status", task_id))
        if self.error:
            raise self.error
        if not self.statuses:
            raise AssertionError("没有更多可返回的状态")
        return self.statuses.pop(0)

    def note(self, task_id, include_transcript=True, max_chars=None):
        self.calls.append(("note", task_id, include_transcript, max_chars))
        if self.error:
            raise self.error
        return self.note_payload

    def list_tasks(self, limit=10, status=None):
        self.calls.append(("list", limit, status))
        if self.error:
            raise self.error
        return self.note_payload

    def cancel(self, task_id):
        self.calls.append(("cancel", task_id))
        return {"task_id": task_id, "status": "CANCELLED"}


def running(task_id="t1", status="TRANSCRIBING", progress=40):
    return {
        "task_id": task_id,
        "status": status,
        "status_label": "转写中",
        "terminal": False,
        "success": False,
        "progress": progress,
        "error": None,
    }


def finished(task_id="t1", success=True):
    return {
        "task_id": task_id,
        "status": "SUCCESS" if success else "FAILED",
        "status_label": "已完成" if success else "失败",
        "terminal": True,
        "success": success,
        "progress": 100,
        "title": "示例视频",
        "error": None
        if success
        else {
            "code": "llm_rate_limited",
            "title": "LLM 限流",
            "detail": "请求太快",
            "suggestion": "等 1 分钟重试",
        },
    }


# ---------------- submit ----------------


def test_submit_prints_task_id(capsys):
    client = FakeClient(submit_payload={"task_id": "abc", "platform": "bilibili", "status": "PENDING", "status_label": "排队中"})
    code = bilinote.main(
        ["submit", "https://www.bilibili.com/video/BV1xx411c7mD", "--type", "tutorial", "--depth", "deep"],
        client=client,
    )
    out = capsys.readouterr().out

    assert code == bilinote.EXIT_OK
    assert "abc" in out
    assert "bilinote status abc" in out
    assert client.submitted["note_style_type"] == "tutorial"
    assert client.submitted["note_depth"] == "deep"


def test_submit_json_is_machine_readable(capsys):
    payload = {"task_id": "abc", "platform": "bilibili", "status": "PENDING", "status_label": "排队中"}
    code = bilinote.main(
        ["submit", "https://www.bilibili.com/video/BV1xx411c7mD", "--json"],
        client=FakeClient(submit_payload=payload),
    )
    parsed = json.loads(capsys.readouterr().out)

    assert code == bilinote.EXIT_OK
    assert parsed["task_id"] == "abc"


# ---------------- status / 未知任务 ----------------


def test_status_prints_summary(capsys):
    code = bilinote.main(["status", "t1"], client=FakeClient(statuses=[running()]))
    out = capsys.readouterr().out

    assert code == bilinote.EXIT_OK
    assert "转写中" in out
    assert "40%" in out


def test_unknown_task_exits_with_not_found(capsys):
    client = FakeClient(error=BiliNoteError("任务不存在：x", code="task_not_found", http_status=404))
    code = bilinote.main(["status", "x"], client=client)

    assert code == bilinote.EXIT_NOT_FOUND
    assert "任务不存在" in capsys.readouterr().err


def test_network_error_exits_non_zero(capsys):
    client = FakeClient(error=BiliNoteError("连不上 BiliNote 后端", code="backend_unreachable"))
    code = bilinote.main(["status", "t1"], client=client)

    assert code == bilinote.EXIT_ERROR
    assert "backend_unreachable" in capsys.readouterr().err


# ---------------- wait ----------------


def test_wait_returns_zero_when_success(capsys):
    client = FakeClient(statuses=[running(), running(status="SUMMARIZING"), finished()])
    code = bilinote.main(["wait", "t1", "--timeout", "5", "--interval", "0.01"], client=client)

    assert code == bilinote.EXIT_OK
    assert "已完成" in capsys.readouterr().out


def test_wait_returns_two_when_task_failed(capsys):
    client = FakeClient(statuses=[running(), finished(success=False)])
    code = bilinote.main(["wait", "t1", "--timeout", "5", "--interval", "0.01"], client=client)
    captured = capsys.readouterr()

    assert code == bilinote.EXIT_TASK_FAILED
    assert "llm_rate_limited" in captured.err
    assert "LLM 限流" in captured.err


def test_wait_times_out(capsys):
    client = FakeClient(statuses=[running() for _ in range(1000)])
    code = bilinote.main(["wait", "t1", "--timeout", "0.1", "--interval", "0.02"], client=client)
    err = capsys.readouterr().err

    assert code == bilinote.EXIT_TIMEOUT
    assert "等待超时" in err


def test_wait_does_not_wait_on_missing_task(capsys):
    client = FakeClient(error=BiliNoteError("任务不存在：x", code="task_not_found", http_status=404))
    code = bilinote.main(["wait", "x", "--timeout", "60"], client=client)

    assert code == bilinote.EXIT_NOT_FOUND
    assert "任务不存在" in capsys.readouterr().err


# ---------------- get ----------------


def test_get_writes_markdown_file(tmp_path, capsys):
    note = {
        "task_id": "t1",
        "markdown": "# 标题\n\n正文",
        "transcript": {"full_text": "第一句。第二句。"},
    }
    target = tmp_path / "note.md"
    code = bilinote.main(["get", "t1", "--out", str(target)], client=FakeClient(note_payload=note))

    assert code == bilinote.EXIT_OK
    assert target.read_text(encoding="utf-8").startswith("# 标题")
    assert str(target) in capsys.readouterr().out


def test_get_prints_transcript_only(capsys):
    note = {"task_id": "t1", "markdown": "# 标题", "transcript": {"full_text": "第一句。第二句。"}}
    code = bilinote.main(["get", "t1", "--transcript"], client=FakeClient(note_payload=note))

    assert code == bilinote.EXIT_OK
    assert capsys.readouterr().out.strip() == "第一句。第二句。"


def test_get_json_contains_markdown_and_transcript(capsys):
    note = {"task_id": "t1", "markdown": "# 标题", "transcript": {"full_text": "原文"}}
    code = bilinote.main(["get", "t1", "--json"], client=FakeClient(note_payload=note))
    parsed = json.loads(capsys.readouterr().out)

    assert code == bilinote.EXIT_OK
    assert parsed["markdown"] == "# 标题"
    assert parsed["transcript"]["full_text"] == "原文"


def test_get_failed_task_exits_with_task_failed(capsys):
    client = FakeClient(
        error=BiliNoteError("任务未成功（失败）", code="llm_rate_limited", http_status=409)
    )
    code = bilinote.main(["get", "t1"], client=client)

    assert code == bilinote.EXIT_TASK_FAILED
    assert "llm_rate_limited" in capsys.readouterr().err


def test_get_running_task_is_generic_error(capsys):
    client = FakeClient(
        error=BiliNoteError("任务尚未完成", code="task_not_finished", http_status=409)
    )
    code = bilinote.main(["get", "t1"], client=client)

    assert code == bilinote.EXIT_ERROR
    assert "task_not_finished" in capsys.readouterr().err


# ---------------- list / config ----------------


def test_list_prints_items(capsys):
    payload = {
        "total": 1,
        "items": [
            {
                "task_id": "t1",
                "title": "示例视频",
                "status": "SUCCESS",
                "status_label": "已完成",
                "created_at": "2026-12-22 10:00",
            }
        ],
    }
    code = bilinote.main(["list", "--limit", "5"], client=FakeClient(note_payload=payload))
    out = capsys.readouterr().out

    assert code == bilinote.EXIT_OK
    assert "示例视频" in out
    assert "t1" in out


def test_config_saves_and_reads_server_and_token(tmp_path, monkeypatch, capsys):
    config_file = tmp_path / "config.json"
    monkeypatch.setenv("BILINOTE_CONFIG", str(config_file))
    monkeypatch.delenv("BILINOTE_SERVER", raising=False)
    monkeypatch.delenv("BILINOTE_TOKEN", raising=False)

    code = bilinote.main(
        ["config", "--server", "http://192.168.1.10:8483", "--token", "blc_test_token_value"],
        client=FakeClient(),
    )
    assert code == bilinote.EXIT_OK
    saved = json.loads(config_file.read_text(encoding="utf-8"))
    assert saved["server"] == "http://192.168.1.10:8483"
    assert saved["token"] == "blc_test_token_value"
    if os.name == "posix":
        assert (config_file.stat().st_mode & 0o777) == 0o600

    capsys.readouterr()
    code = bilinote.main(["config", "--json"], client=FakeClient())
    shown = json.loads(capsys.readouterr().out)

    assert code == bilinote.EXIT_OK
    assert shown["server"] == "http://192.168.1.10:8483"
    assert shown["token_configured"] is True
    assert shown["token_hint"].startswith("blc_test")


def test_config_clear_removes_file(tmp_path, monkeypatch, capsys):
    config_file = tmp_path / "config.json"
    config_file.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("BILINOTE_CONFIG", str(config_file))

    code = bilinote.main(["config", "--clear"], client=FakeClient())

    assert code == bilinote.EXIT_OK
    assert not config_file.exists()


@pytest.mark.parametrize("argv", [["submit"], ["unknown-command"]])
def test_bad_arguments_exit_non_zero(argv):
    with pytest.raises(SystemExit) as exc:
        bilinote.main(argv, client=FakeClient())
    assert exc.value.code != 0


# ---------------- HTTP 客户端契约 ----------------


def test_client_maps_error_body_and_status():
    import httpx

    from cli.client import BiliNoteClient

    def handler(request):
        assert request.headers["Authorization"] == "Bearer blc_t"
        return httpx.Response(404, json={"code": "task_not_found", "msg": "任务不存在", "data": None})

    client = BiliNoteClient(server="http://127.0.0.1:9", token="blc_t", transport=httpx.MockTransport(handler))
    with pytest.raises(BiliNoteError) as exc:
        client.status("nope")

    assert exc.value.code == "task_not_found"
    assert exc.value.http_status == 404
    assert "任务不存在" in str(exc.value)


def test_client_unwraps_success_data():
    import httpx

    from cli.client import BiliNoteClient

    def handler(request):
        assert request.url.path == "/api/agent/tasks/t1"
        return httpx.Response(200, json={"code": "ok", "msg": "ok", "data": {"task_id": "t1", "terminal": True}})

    client = BiliNoteClient(server="http://127.0.0.1:9", transport=httpx.MockTransport(handler))
    assert client.status("t1")["terminal"] is True


def test_server_address_without_scheme_gets_http(monkeypatch):
    from cli.client import resolve_server

    monkeypatch.delenv("BILINOTE_SERVER", raising=False)
    monkeypatch.setenv("BILINOTE_CONFIG", "/nonexistent/config.json")

    assert resolve_server("192.168.1.10:8483") == "http://192.168.1.10:8483"
    assert resolve_server("https://example.com/") == "https://example.com"
