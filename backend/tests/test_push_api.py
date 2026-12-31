"""FR-30 推送 API 测试：secret 永不回显、CRUD、test 链路、推送流水。"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import document_dao, push_dao
from app.routers import push as push_router

SECRET = {"webhook": "https://flomo.app/ok/supersecret123456"}


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(push_router.router, prefix="/api")
    return TestClient(app)


@pytest.fixture()
def flomo_target():
    created = push_dao.create_target("flomo", "我的Flomo", {}, SECRET)
    yield created
    push_dao.delete_target(created["id"])


class TestTargetsCrud:
    def test_secret_never_echoed(self, client, flomo_target):
        """secret 只回「已配置 + 前 4 位摘要」，绝不回原文。"""
        resp = client.get("/api/push/targets")
        body = resp.text
        assert resp.json()["code"] == 0
        assert "supersecret123456" not in body
        assert "secret_json" not in body
        item = next(i for i in resp.json()["data"]["items"] if i["id"] == flomo_target["id"])
        assert item["secret_configured"] is True
        assert item["webhook_hint"] == "http"

    def test_invalid_type_rejected(self, client):
        resp = client.post("/api/push/targets", json={"type": "wechat", "name": "x"})
        assert resp.json()["code"] != 0

    def test_empty_name_rejected(self, client):
        resp = client.post("/api/push/targets", json={"type": "flomo", "name": "  "})
        assert resp.json()["code"] != 0

    def test_patch_without_secret_keeps_credentials(self, client, flomo_target):
        """设置页留空 secret = 不改凭据（原凭据仍生效）。"""
        resp = client.patch(f"/api/push/targets/{flomo_target['id']}", json={"name": "改名了"})
        data = resp.json()["data"]
        assert data["name"] == "改名了"
        assert data["secret_configured"] is True
        assert data["webhook_hint"] == "http"

    def test_patch_with_secret_overwrites(self, client, flomo_target):
        new_secret = {"webhook": "https://flomo.app/ok/brandnewtoken99"}
        resp = client.patch(f"/api/push/targets/{flomo_target['id']}", json={"secret": new_secret})
        data = resp.json()["data"]
        assert data["webhook_hint"] == "http"
        # 旧 secret 已被覆盖
        from app.db import push_dao as dao

        raw = dao.get_target(flomo_target["id"], with_secret=True)
        assert "supersecret123456" not in raw["secret_json"]
        assert "brandnewtoken99" in raw["secret_json"]

    def test_delete_missing_404(self, client):
        resp = client.delete("/api/push/targets/99999")
        assert resp.json()["code"] != 0


class TestTargetTest:
    def test_test_ok_marks_check(self, client, flomo_target, monkeypatch):
        import app.services.push_service as svc

        monkeypatch.setattr(
            svc, "flomo_push",
            lambda *a, **k: {"external_id": "mock-1", "external_url": ""},
        )
        resp = client.post(f"/api/push/targets/{flomo_target['id']}/test")
        assert resp.json()["code"] == 0
        raw = push_dao.get_target(flomo_target["id"], with_secret=True)
        assert raw["last_check_at"] is not None
        assert raw["last_error"] is None

    def test_test_failure_records_error(self, client, flomo_target, monkeypatch):
        import app.services.push_service as svc
        from app.services.push_service import PushError

        def boom(*a, **k):
            raise PushError(stage="auth", human_msg="Webhook 已失效")

        monkeypatch.setattr(svc, "flomo_push", boom)
        resp = client.post(f"/api/push/targets/{flomo_target['id']}/test")
        assert resp.json()["code"] == 502
        assert "Webhook 已失效" in resp.json()["msg"]
        detail = resp.json()["data"]
        assert detail["stage"] == "auth"
        raw = push_dao.get_target(flomo_target["id"], with_secret=True)
        assert "Webhook 已失效" in (raw["last_error"] or "")
        # 失败信息里也不能带 secret 原文
        assert "supersecret123456" not in (raw["last_error"] or "")


class TestPushDocument:
    @pytest.fixture()
    def doc(self):
        created = document_dao.upsert_document(
            document_id="doc_push", task_id="doc_push",
            title="推送测试笔记", content="# 推送测试笔记\n\n## 要点一\n正文A\n\n## 要点二\n正文B",
        )
        yield created
        document_dao.delete_document("doc_push")

    def test_push_success_records(self, client, doc, flomo_target, monkeypatch):
        import app.services.push_service as svc

        calls = {}

        def fake_flomo(target_id, config, secret, title, key_points, source_url):
            calls["title"] = title
            calls["key_points"] = key_points
            return {"external_id": "memo-1", "external_url": "https://v.flomoapp.com/m1"}

        monkeypatch.setattr(svc, "flomo_push", fake_flomo)
        resp = client.post(
            "/api/push/documents/doc_push",
            json={"target_id": flomo_target["id"]},
        )
        assert resp.json()["code"] == 0
        assert resp.json()["data"]["external_id"] == "memo-1"
        assert calls["title"] == "推送测试笔记"
        # key_points 缺失时退化取一级小节
        assert "要点一" in calls["key_points"] and "要点二" in calls["key_points"]
        records = push_dao.list_records(document_id="doc_push")
        assert records[0]["status"] == "ok"
        assert records[0]["external_id"] == "memo-1"

    def test_push_failure_records(self, client, doc, flomo_target, monkeypatch):
        import app.services.push_service as svc
        from app.services.push_service import PushError

        monkeypatch.setattr(
            svc, "flomo_push",
            lambda *a, **k: (_ for _ in ()).throw(PushError(stage="network", human_msg="网络超时")),
        )
        resp = client.post("/api/push/documents/doc_push", json={"target_id": flomo_target["id"]})
        assert resp.json()["code"] == 502
        records = push_dao.list_records(document_id="doc_push")
        assert records[0]["status"] == "failed"
        assert "网络超时" in records[0]["error"]

    def test_push_empty_content_rejected(self, client, flomo_target):
        document_dao.upsert_document(document_id="doc_empty", task_id="doc_empty", title="空", content="  ")
        try:
            resp = client.post("/api/push/documents/doc_empty", json={"target_id": flomo_target["id"]})
            assert resp.json()["code"] != 0
        finally:
            document_dao.delete_document("doc_empty")

    def test_push_missing_target_404(self, client, doc):
        resp = client.post("/api/push/documents/doc_push", json={"target_id": 99999})
        assert resp.json()["code"] != 0

    def test_push_missing_document_404(self, client, flomo_target):
        resp = client.post("/api/push/documents/no_such_doc", json={"target_id": flomo_target["id"]})
        assert resp.json()["code"] != 0

    def test_records_filter_by_target(self, client, doc, flomo_target, monkeypatch):
        import app.services.push_service as svc

        monkeypatch.setattr(svc, "flomo_push", lambda *a, **k: {"external_id": "m2"})
        client.post("/api/push/documents/doc_push", json={"target_id": flomo_target["id"]})
        resp = client.get(f"/api/push/records?target_id={flomo_target['id']}")
        items = resp.json()["data"]["items"]
        assert items and all(r["target_id"] == flomo_target["id"] for r in items)

class TestSecretParsing:
    @pytest.fixture()
    def doc(self):
        created = document_dao.upsert_document(
            document_id="doc_secret", task_id="doc_secret",
            title="secret解析测试", content="# secret解析测试\n\n正文",
        )
        yield created
        document_dao.delete_document("doc_secret")

    def test_push_parses_secret_json_to_dict(self, client, doc, flomo_target, monkeypatch):
        """回归：push 端点必须把 secret_json 字符串解析成 dict 再传服务层。

        曾经 bug：路由读 target["secret"]（不存在），secret 永远为空，
        真实凭据也会报「缺少 App ID 或 App Secret」。
        """
        import app.services.push_service as svc

        captured = {}

        def fake_flomo(target_id, config, secret, title, key_points, source_url):
            captured["secret"] = secret
            return {"external_id": "memo-9", "external_url": "https://v.flomoapp.com/m9"}

        monkeypatch.setattr(svc, "flomo_push", fake_flomo)
        resp = client.post("/api/push/documents/doc_secret", json={"target_id": flomo_target["id"]})
        assert resp.json()["code"] == 0
        assert captured["secret"].get("webhook")  # secret 已被解析成 dict

    def test_push_never_echoes_secret(self, client, doc, flomo_target, monkeypatch):
        import app.services.push_service as svc

        def boom(*a, **k):
            raise RuntimeError("boom")

        monkeypatch.setattr(svc, "flomo_push", boom)
        resp = client.post("/api/push/documents/doc_secret", json={"target_id": flomo_target["id"]})
        body = resp.text
        webhook = json.loads(flomo_target["secret_json"]).get("webhook") if isinstance(flomo_target.get("secret_json"), str) else (flomo_target.get("secret") or {}).get("webhook")
        if webhook:
            assert webhook not in body
