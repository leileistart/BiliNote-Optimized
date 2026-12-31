"""FR-35 收藏夹整批测试：resolve 错误映射 / submit 建批 / verbatim_only / 归集。

外部请求全部 mock（不发外网，r6 教训：以 mock 响应结构为准做容错读取）。
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import batch_dao, document_dao, task_dao
from app.routers import playlist as playlist_router


@pytest.fixture()
def client():
    app = FastAPI()
    app.include_router(playlist_router.router, prefix="/api")
    return TestClient(app)


class TestResolveBilibili:
    def _mock_api(self, monkeypatch, pages: list):
        """pages: 每页响应 dict，按调用顺序返回。

        同时把 fid→media_id 换算桩成原值返回（换算本身在 TestBilibiliMediaId 单测），
        让这些用例聚焦在分页 / 错误映射 / 失效标注上。
        """
        from app.services import playlist_service

        monkeypatch.setattr(
            playlist_service, "_resolve_bilibili_media_id", lambda fid, headers: fid
        )
        calls = {"n": 0}

        class FakeResp:
            status_code = 200

            def json(self):
                page = pages[min(calls["n"], len(pages) - 1)]
                calls["n"] += 1
                return page

        monkeypatch.setattr(
            playlist_service.httpx, "get", lambda *a, **k: FakeResp()
        )

    def test_resolve_public_favlist(self, client, monkeypatch):
        self._mock_api(monkeypatch, [
            {
                "code": 0,
                "data": {
                    "info": {"title": "测试收藏夹", "upper": {"name": "UP主"}},
                    "medias": [
                        {"bvid": "BV1a", "title": "视频A", "duration": 100, "attr": 0,
                         "cover": "c1", "upper": {"name": "UP主"}},
                        {"bvid": "BV1b", "title": "视频B", "duration": 200, "attr": 1,
                         "cover": "", "upper": {"name": "UP主"}},
                    ],
                    "has_more": False,
                },
            }
        ])
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://space.bilibili.com/123/favlist?fid=456&ftype=create",
        })
        data = resp.json()["data"]
        assert data["platform"] == "bilibili"
        assert data["title"] == "测试收藏夹"
        assert data["total"] == 2
        items = data["items"]
        assert items[0]["invalid"] is False
        assert items[1]["invalid"] is True  # attr bit0 → 失效灰显
        assert items[0]["url"].endswith("/video/BV1a")

    def test_resolve_private_without_cookie(self, client, monkeypatch):
        self._mock_api(monkeypatch, [{"code": -101, "message": "账号未登录"}])
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://space.bilibili.com/123/favlist?fid=456",
        })
        assert resp.json()["code"] != 0
        data = resp.json()["data"] or {}
        assert data.get("need_cookie") is True

    def test_resolve_risk_control(self, client, monkeypatch):
        self._mock_api(monkeypatch, [{"code": -412, "message": "请求被拦截"}])
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://space.bilibili.com/123/favlist?fid=456",
        })
        assert resp.json()["code"] != 0
        assert "风控" in resp.json()["msg"]

    def test_resolve_pagination(self, client, monkeypatch):
        """两页数据 + has_more → 逐页取完。"""
        page1 = {
            "code": 0,
            "data": {
                "info": {"title": "长收藏夹", "upper": {"name": "u"}},
                "medias": [{"bvid": f"BV{i}", "title": f"视频{i}", "duration": 1, "attr": 0} for i in range(2)],
                "has_more": True,
            },
        }
        page2 = {
            "code": 0,
            "data": {
                "info": {"title": "长收藏夹", "upper": {"name": "u"}},
                "medias": [{"bvid": "BV9", "title": "视频9", "duration": 1, "attr": 0}],
                "has_more": False,
            },
        }
        self._mock_api(monkeypatch, [page1, page2])
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://space.bilibili.com/1/favlist?fid=2",
        })
        data = resp.json()["data"]
        assert data["total"] == 3

    def test_resolve_marks_existing_documents(self, client, monkeypatch):
        self._mock_api(monkeypatch, [{
            "code": 0,
            "data": {
                "info": {"title": "t", "upper": {"name": "u"}},
                "medias": [{"bvid": "BV1a", "title": "A", "duration": 1, "attr": 0}],
                "has_more": False,
            },
        }])
        document_dao.upsert_document(
            document_id="doc_exist", task_id="doc_exist",
            title="A", content="# A\n正文", video_id="BV1a", platform="bilibili",
        )
        try:
            resp = client.post("/api/playlist/resolve", json={
                "url": "https://space.bilibili.com/1/favlist?fid=2",
            })
            item = resp.json()["data"]["items"][0]
            assert item["existing_document_id"] == "doc_exist"
        finally:
            document_dao.delete_document("doc_exist")


class TestResolveYoutube:
    def test_youtube_parse_and_flat_entries(self, client, monkeypatch):
        from app.services import playlist_service

        class FakeProc:
            returncode = 0
            stdout = """
            {"title": "My List", "uploader": "ch",
             "entries": [
               {"id": "vid1", "title": "E1", "duration": 60, "uploader": "ch"},
               {"id": "vid2", "title": "E2", "duration": 90}
             ]}
            """
            stderr = ""

        monkeypatch.setattr(
            playlist_service.subprocess, "run",
            lambda *a, **k: FakeProc(),
        )
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://www.youtube.com/playlist?list=PL12345",
        })
        data = resp.json()["data"]
        assert data["platform"] == "youtube"
        assert data["total"] == 2
        assert data["items"][0]["url"].endswith("watch?v=vid1")

    def test_youtube_private_rejected_honestly(self, client, monkeypatch):
        from app.services import playlist_service

        class FakeProc:
            returncode = 1
            stdout = ""
            stderr = "ERROR: This playlist is private. Sign in to view"

        monkeypatch.setattr(
            playlist_service.subprocess, "run", lambda *a, **k: FakeProc()
        )
        resp = client.post("/api/playlist/resolve", json={
            "url": "https://www.youtube.com/playlist?list=PL12345",
        })
        assert resp.json()["code"] != 0
        assert "私密" in resp.json()["msg"]


class TestSubmit:
    def test_submit_creates_batch_and_tasks(self, client):
        resp = client.post("/api/playlist/submit", json={
            "platform": "bilibili",
            "source_url": "https://space.bilibili.com/1/favlist?fid=2",
            "title": "收藏夹：测试",
            "items": [
                {"video_id": "BV1a", "title": "A", "mode": "full"},
                {"video_id": "BV1b", "title": "B", "mode": "verbatim_only"},
                {"video_id": "BV1c", "title": "C", "mode": "skip"},
            ],
            "collection_name": "收藏夹：测试",
        })
        data = resp.json()["data"]
        assert resp.json()["code"] == 0
        assert data["source"] == "playlist"
        # skip 条目不建任务
        assert len(data["entries"]) == 2
        # verbatim_only 写进 params 快照
        from app.db.task_dao import get_task

        t_b = get_task(data["entries"][1]["task_id"], include_params=True)
        assert t_b["params"]["output_mode"] == "verbatim_only"
        t_a = get_task(data["entries"][0]["task_id"], include_params=True)
        assert not t_a["params"].get("output_mode")

    def test_submit_creates_and_reuses_collection(self, client):
        payload = {
            "platform": "bilibili",
            "source_url": "u",
            "title": "收藏夹：归集测试",
            "items": [{"video_id": "BVz", "title": "z", "mode": "full"}],
            "collection_name": "收藏夹：归集测试",
        }
        r1 = client.post("/api/playlist/submit", json=payload).json()["data"]
        r2 = client.post("/api/playlist/submit", json=payload).json()["data"]
        assert r1["collection_id"] == r2["collection_id"]

    def test_submit_skip_existing(self, client):
        document_dao.upsert_document(
            document_id="doc_s1", task_id="doc_s1",
            title="已生成", content="# 已生成", video_id="BVok", platform="bilibili",
        )
        try:
            resp = client.post("/api/playlist/submit", json={
                "platform": "bilibili",
                "source_url": "u",
                "title": "收藏夹：跳过",
                "items": [
                    {"video_id": "BVok", "title": "已有", "mode": "full"},
                    {"video_id": "BVnew", "title": "新", "mode": "full"},
                ],
                "skip_existing": True,
            })
            data = resp.json()["data"]
            assert len(data["created"]) == 1
            assert data["skipped_existing"][0]["document_id"] == "doc_s1"
        finally:
            document_dao.delete_document("doc_s1")

    def test_over_limit(self, client):
        items = [{"video_id": f"BV{i}", "mode": "full"} for i in range(501)]
        resp = client.post("/api/playlist/submit", json={
            "platform": "bilibili", "source_url": "u", "items": items,
        })
        assert resp.json()["code"] != 0


class TestCollect:
    def test_batch_done_collects_documents(self):
        """批次全部完成后，成功条目的笔记归入批次合集。"""
        doc = document_dao.upsert_document(
            document_id="doc_col", task_id="doc_col",
            title="批次产物", content="# 产物", video_id="BVcol", platform="bilibili",
        )
        try:
            batch = batch_dao.create_batch("归集批次", collection_id=None, total=1)
            from app.enmus.task_status_enums import TaskStatus

            task_dao.create_task(
                task_id="doc_col", video_id="BVcol", platform="bilibili",
                video_url="https://www.bilibili.com/video/BVcol", params={}, dedupe=False,
            )
            batch_dao.attach_task(batch["id"], "doc_col", 1)
            coll = document_dao.create_collection("收藏夹：归集验证")
            # 直接更新批次的 collection_id（模拟 submit 带 collection）
            batch_dao._set_status(batch["id"], "running")
            task_dao.sync_task_status("doc_col", TaskStatus.SUCCESS)
            _update_batch_collection(batch["id"], coll["id"])
            assert batch_dao.mark_done_if_finished(batch["id"]) is True
            collections = document_dao.list_collections()
            target = next(c for c in collections if c["id"] == coll["id"])
            assert target["document_count"] >= 1
        finally:
            document_dao.delete_document("doc_col")
            document_dao.delete_collection(coll["id"])


def _update_batch_collection(batch_id: int, collection_id: int):
    from sqlalchemy import text

    from app.db.engine import get_engine

    with get_engine().begin() as conn:
        conn.execute(
            text("UPDATE batches SET collection_id = :c WHERE id = :b"),
            {"c": collection_id, "b": batch_id},
        )


class TestBilibiliNullData:
    def test_resolve_raises_need_login_when_data_null(self, monkeypatch):
        """回归：B站对无权/私密收藏夹匿名请求返回 code=0 + data=null，
        不得当成空文件夹，要引导去配 Cookie。"""
        import app.services.playlist_service as svc

        class FakeResp:
            status_code = 200

            def json(self):
                return {"code": 0, "message": "OK", "data": None}

        monkeypatch.setattr(svc.httpx, "get", lambda *a, **k: FakeResp())
        monkeypatch.setattr(svc, "_resolve_bilibili_media_id", lambda fid, headers: fid)
        try:
            svc.resolve_bilibili_favlist("999999999999")
            raised = False
        except svc.PlaylistError as e:
            raised = True
            assert e.code == "NEED_LOGIN"
            assert "Cookie" in e.message
            assert e.need_cookie is True
        assert raised, "data=null 必须抛 NEED_LOGIN，而不是返回空清单"


class TestBilibiliMediaId:
    """回归：收藏夹链接里的 fid ≠ 列表接口的 media_id（media_id = fid×100+12）。

    B站对 fid 直查不报错，而是静默解析成「另一个恰好同 id 的真实收藏夹」
    （实测返回默认收藏夹 0 条）——用户看到假空清单。必须校验式换算。
    """

    FID = 34363903
    MEDIA_ID = 3436390312  # = fid×100+12

    def _make_fake_httpx(self, monkeypatch, seen_params: list, *, info_resp=None, pages=None):
        """按 URL 分流：folder/info 回 info_resp；resource/list 逐页回 pages。"""
        import app.services.playlist_service as svc

        info_resp = info_resp if info_resp is not None else {
            "code": 0, "message": "OK",
            "data": {"id": self.MEDIA_ID, "fid": self.FID, "title": "AI",
                     "media_count": 101, "upper": {"name": "u"}},
        }
        pages = pages if pages is not None else [{
            "code": 0, "message": "OK",
            "data": {"info": {"title": "AI", "upper": {"name": "u"}},
                     "medias": [{"bvid": "BVai1", "title": "视频1", "duration": 60, "attr": 0}],
                     "has_more": False},
        }]
        state = {"page": 0}

        class FakeResp:
            status_code = 200

            def json(self):
                return self._body

        def fake_get(url, params=None, headers=None, timeout=None, **kw):
            seen_params.append({"url": url, "media_id": str((params or {}).get("media_id"))})
            r = FakeResp()
            if "folder/info" in url:
                r._body = info_resp
            else:
                r._body = pages[min(state["page"], len(pages) - 1)]
                state["page"] += 1
            return r

        monkeypatch.setattr(svc.httpx, "get", fake_get)

    def test_fid_converted_to_media_id(self, monkeypatch):
        import app.services.playlist_service as svc

        seen = []
        self._make_fake_httpx(monkeypatch, seen)
        result = svc.resolve_bilibili_favlist(str(self.FID), limit=10)
        # resource/list 必须用换算后的 media_id，而不是链接里的 fid
        list_calls = [c for c in seen if "resource/list" in c["url"]]
        assert list_calls, "必须调用 resource/list"
        assert all(c["media_id"] == str(self.MEDIA_ID) for c in list_calls)
        assert result["title"] == "AI"
        assert result["items"][0]["video_id"] == "BVai1"

    def test_raw_id_link_fallback(self, monkeypatch):
        """直接粘 id 形式的老链接：首选候选（id×100+12）查不到 → 兜底原值。"""
        import app.services.playlist_service as svc

        seen = []

        def info_for(media_id):
            # 只有原值（id 本身）能查到，且返回的 fid 与 id 不同
            if media_id == str(self.MEDIA_ID):
                return {"code": 0, "message": "OK",
                        "data": {"id": self.MEDIA_ID, "fid": self.FID,
                                 "title": "AI", "media_count": 101}}
            return {"code": -400, "message": "请求错误"}

        class FakeResp:
            status_code = 200

            def __init__(self, body):
                self._body = body

            def json(self):
                return self._body

        def fake_get(url, params=None, headers=None, timeout=None, **kw):
            media_id = str((params or {}).get("media_id"))
            seen.append({"url": url, "media_id": media_id})
            if "folder/info" in url:
                return FakeResp(info_for(media_id))
            return FakeResp({
                "code": 0, "message": "OK",
                "data": {"info": {"title": "AI", "upper": {"name": "u"}},
                         "medias": [{"bvid": "BVai1", "title": "视频1", "duration": 60, "attr": 0}],
                         "has_more": False},
            })

        monkeypatch.setattr(svc.httpx, "get", fake_get)
        result = svc.resolve_bilibili_favlist(str(self.MEDIA_ID), limit=10)
        list_calls = [c for c in seen if "resource/list" in c["url"]]
        assert all(c["media_id"] == str(self.MEDIA_ID) for c in list_calls)
        assert result["title"] == "AI"

    def test_bogus_folder_rejected(self, monkeypatch):
        """两个候选都校验不过 → 人话报错，绝不拿「恰好同 id 的陌生文件夹」当结果。"""
        import app.services.playlist_service as svc

        # folder/info 返回的是别的文件夹（fid/id 都对不上链接 fid）
        bogus_info = {"code": 0, "message": "OK",
                      "data": {"id": 999, "fid": 888, "title": "别人的收藏夹", "media_count": 5}}
        self._make_fake_httpx(monkeypatch, [], info_resp=bogus_info)
        with pytest.raises(svc.PlaylistError) as ei:
            svc.resolve_bilibili_favlist(str(self.FID), limit=10)
        assert ei.value.code == "BAD_REQUEST"
        assert "不存在" in ei.value.message

    def test_folder_info_risk_control_propagates(self, monkeypatch):
        import app.services.playlist_service as svc

        self._make_fake_httpx(
            monkeypatch, [],
            info_resp={"code": -412, "message": "请求被拦截"},
        )
        with pytest.raises(svc.PlaylistError) as ei:
            svc.resolve_bilibili_favlist(str(self.FID), limit=10)
        assert ei.value.code == "RISK_CONTROL"
