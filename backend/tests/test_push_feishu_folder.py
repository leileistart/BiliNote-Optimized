"""回归：飞书推送 folder_token 必须放 body + 推送后回读校验（2027-01-01 实机验收）。

实机对照实验（同一应用、同一 folder_token）：
- POST /docx/v1/documents?folder_token=xxx（旧写法，query 参数）→ code 0，
  但列文件夹为空：飞书静默把文档建到应用空间；
- POST /docx/v1/documents body {folder_token, title} → 文档真的出现在文件夹里
  （parent_token == 目标文件夹）。
"""

import pytest

from app.services import push_service


class TestNormalizeFolderToken:
    def test_full_link_with_query(self):
        url = "https://my.feishu.cn/drive/folder/LhOXfiqszlY9pndLS3FcMpvxnEd?from=from_copylink"
        assert push_service.normalize_feishu_folder_token(url) == "LhOXfiqszlY9pndLS3FcMpvxnEd"

    def test_plain_token(self):
        assert push_service.normalize_feishu_folder_token(" LhOXfiqszlY9pndLS3FcMpvxnEd ") == "LhOXfiqszlY9pndLS3FcMpvxnEd"

    def test_empty_or_invalid(self):
        assert push_service.normalize_feishu_folder_token("") == ""
        assert push_service.normalize_feishu_folder_token(None) == ""
        assert push_service.normalize_feishu_folder_token("https://my.feishu.cn/drive/home/") == ""
        assert push_service.normalize_feishu_folder_token("有 空 格") == ""


class _Resp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


def _patch_network(monkeypatch, *, post_payload=None, get_payload=None):
    calls = []

    def fake_post(url, **kwargs):
        calls.append(("POST", url, kwargs))
        return _Resp(post_payload or {"code": 0, "data": {"document": {"document_id": "doc123"}}})

    def fake_get(url, **kwargs):
        calls.append(("GET", url, kwargs))
        payload = get_payload(url, kwargs) if callable(get_payload) else (get_payload or {"code": 0, "data": {"files": []}})
        return _Resp(payload)

    monkeypatch.setattr(push_service.requests, "post", fake_post)
    monkeypatch.setattr(push_service.requests, "get", fake_get)
    monkeypatch.setattr(push_service, "feishu_tenant_token", lambda *a, **k: "tok")
    return calls


class TestCreateDocumentFolderToken:
    def test_folder_token_goes_in_body_not_query(self, monkeypatch):
        calls = _patch_network(monkeypatch)
        cfg = {"folder_token": "LhOXfiqszlY9pndLS3FcMpvxnEd"}
        doc_id = push_service.feishu_create_document(1, cfg, {}, "标题")
        assert doc_id == "doc123"
        _, url, kwargs = calls[0]
        assert kwargs["json"]["folder_token"] == "LhOXfiqszlY9pndLS3FcMpvxnEd"
        assert kwargs["json"]["title"] == "标题"
        assert "params" not in kwargs, "folder_token 放 query 会被飞书静默忽略"

    def test_full_link_is_normalized_before_send(self, monkeypatch):
        calls = _patch_network(monkeypatch)
        cfg = {"folder_token": "https://my.feishu.cn/drive/folder/LhOXfiqszlY9pndLS3FcMpvxnEd?from=a"}
        push_service.feishu_create_document(1, cfg, {}, "标题")
        assert calls[0][2]["json"]["folder_token"] == "LhOXfiqszlY9pndLS3FcMpvxnEd"

    def test_empty_folder_token_creates_in_app_root(self, monkeypatch):
        calls = _patch_network(monkeypatch)
        push_service.feishu_create_document(1, {}, {}, "标题")
        assert "folder_token" not in calls[0][2]["json"]


class TestPushVerifyInFolder:
    def _patch_push(self, monkeypatch, list_payload):
        calls = []

        def fake_post(url, **kwargs):
            calls.append(("POST", url, kwargs))
            if "/documents" in url and "children" not in url:
                return _Resp({"code": 0, "data": {"document": {"document_id": "doc123"}}})
            return _Resp({"code": 0, "data": {}})

        def fake_get(url, **kwargs):
            calls.append(("GET", url, kwargs))
            return _Resp(list_payload)

        monkeypatch.setattr(push_service.requests, "post", fake_post)
        monkeypatch.setattr(push_service.requests, "get", fake_get)
        monkeypatch.setattr(push_service, "feishu_tenant_token", lambda *a, **k: "tok")
        monkeypatch.setattr(push_service.time, "sleep", lambda *_a: None)
        return calls

    def test_doc_in_folder_no_warning(self, monkeypatch):
        self._patch_push(
            monkeypatch,
            {"code": 0, "data": {"files": [{"token": "doc123", "type": "docx"}], "has_more": False}},
        )
        out = push_service.feishu_push(1, {"folder_token": "LhOXfiqszlY9pndLS3FcMpvxnEd"}, {}, "标题", "# 正文")
        assert out["in_folder"] is True
        assert "warning" not in out

    def test_doc_missing_from_folder_warns(self, monkeypatch):
        self._patch_push(monkeypatch, {"code": 0, "data": {"files": [], "has_more": False}})
        out = push_service.feishu_push(1, {"folder_token": "LhOXfiqszlY9pndLS3FcMpvxnEd"}, {}, "标题", "# 正文")
        assert out["in_folder"] is False
        assert "文档已创建" in out["warning"]

    def test_listing_without_drive_scope_skips_verification(self, monkeypatch):
        self._patch_push(
            monkeypatch,
            {"code": 99991672, "msg": "Access denied. One of the following scopes is required: [drive:drive]"},
        )
        out = push_service.feishu_push(1, {"folder_token": "LhOXfiqszlY9pndLS3FcMpvxnEd"}, {}, "标题", "# 正文")
        assert out.get("in_folder") is None
        assert "warning" not in out

    def test_no_folder_token_skips_listing(self, monkeypatch):
        calls = self._patch_push(monkeypatch, {"code": 0, "data": {"files": [], "has_more": False}})
        out = push_service.feishu_push(1, {}, {}, "标题", "# 正文")
        assert "in_folder" not in out
        assert not any(c[0] == "GET" for c in calls)
