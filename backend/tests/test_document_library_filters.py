"""笔记库服务端筛选：类型 / 深度 / 关键词 / 排序 / 分页 / 老数据兜底。

前端笔记库改为服务端筛选后，这些参数是接口契约的一部分：
- keyword 覆盖标题 / 来源（平台、原始链接）/ 标签
- note_style_type / note_depth 支持老数据（列为 NULL）按任务参数里的旧 style 映射兜底
- sort 支持创建时间与时长两个方向，空时长在所有方向下都排最后
- 不传任何筛选时行为与改造前一致
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import document_dao, task_dao
from app.db.engine import get_engine
from app.routers import library


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(library.router, prefix="/api")
    return TestClient(app)


def _create_doc(
    document_id: str,
    title: str,
    platform: str = "bilibili",
    created: datetime | None = None,
    duration: float | None = 120.0,
    note_style_type: str | None = "general",
    note_depth: str | None = "standard",
    tags: list | None = None,
):
    document_dao.upsert_document(
        document_id=document_id,
        task_id=document_id,
        video_id=f"v-{document_id}",
        platform=platform,
        title=title,
        duration=duration,
        source_url=f"https://example.com/{document_id}",
        content=f"# {title}\n\n正文内容",
        note_style_type=note_style_type,
        note_depth=note_depth,
        created_at=created,
    )
    if tags:
        document_dao.update_document(document_id, tags=tags)
    return document_dao.get_document(document_id)


def _insert_legacy_doc(document_id: str, title: str, task_id: str | None = None):
    """模拟老库：documents 的类型 / 深度列为 NULL（加列前写入的数据）。"""
    now = datetime(2025, 12, 1, 10, 0, 0)
    with get_engine().begin() as conn:
        conn.execute(
            text(
                "INSERT INTO documents "
                "(document_id, task_id, video_id, platform, title, duration, source_url, "
                "summary, content, favorite, key_points, quotes, status, note_style_type, "
                "note_depth, created_at, updated_at) "
                "VALUES (:document_id, :task_id, 'bv-old', 'bilibili', :title, 60.0, NULL, "
                "'摘要', '# 正文', 0, '[]', '[]', 'processed', NULL, NULL, :now, :now)"
            ),
            {
                "document_id": document_id,
                "task_id": task_id or document_id,
                "title": title,
                "now": now,
            },
        )


def _ids(result: dict) -> list:
    return [item["document_id"] for item in result["items"]]


# ---------------- 类型 / 深度 ----------------


def test_filter_by_note_style_and_depth():
    _create_doc("d-general", "通用", note_style_type="general", note_depth="standard")
    _create_doc("d-tutorial", "教程", note_style_type="tutorial", note_depth="deep")
    _create_doc("d-brief", "简报", note_style_type="decision", note_depth="brief")

    assert _ids(document_dao.list_documents(note_style_type="tutorial")) == ["d-tutorial"]
    assert _ids(document_dao.list_documents(note_depth="brief")) == ["d-brief"]
    # 组合筛选
    assert _ids(
        document_dao.list_documents(note_style_type="decision", note_depth="brief")
    ) == ["d-brief"]
    # 组合不命中
    assert document_dao.list_documents(
        note_style_type="decision", note_depth="deep"
    )["total"] == 0


def test_legacy_documents_filter_by_mapped_style():
    """老数据两列为 NULL 时，按任务参数里的旧 style 映射后仍可被筛出来。"""
    task_dao.create_task("legacy-xhs", "bv1", "bilibili", params={"style": "xiaohongshu"})
    _insert_legacy_doc("legacy-xhs", "旧小红书笔记")
    task_dao.create_task("legacy-tutorial", "bv2", "bilibili", params={"style": "tutorial"})
    _insert_legacy_doc("legacy-tutorial", "旧教程笔记")

    assert _ids(document_dao.list_documents(note_style_type="article")) == ["legacy-xhs"]
    assert _ids(document_dao.list_documents(note_depth="brief")) == ["legacy-xhs"]
    assert _ids(document_dao.list_documents(note_style_type="tutorial")) == [
        "legacy-tutorial"
    ]
    assert _ids(document_dao.list_documents(note_depth="deep")) == ["legacy-tutorial"]


def test_legacy_documents_without_style_fall_back_to_general_standard():
    """映射不到（未知 style / 没有任务）的老笔记按 general + standard 处理。"""
    task_dao.create_task("legacy-unknown", "bv1", "bilibili", params={"style": "简洁"})
    _insert_legacy_doc("legacy-unknown", "未知风格")
    _insert_legacy_doc("legacy-orphan", "没有任务")

    assert {item["document_id"] for item in document_dao.list_documents(note_style_type="general")["items"]} == {
        "legacy-unknown",
        "legacy-orphan",
    }
    assert {item["document_id"] for item in document_dao.list_documents(note_depth="standard")["items"]} == {
        "legacy-unknown",
        "legacy-orphan",
    }
    # 兜底不会把老数据塞进其它类型
    assert document_dao.list_documents(note_style_type="article")["total"] == 0
    # 原始列仍然返回 NULL，不在读接口里伪造数据
    legacy = document_dao.get_document("legacy-orphan")
    assert legacy["note_style_type"] is None
    assert legacy["note_depth"] is None


# ---------------- 关键词 ----------------


def test_keyword_matches_title_source_and_tags():
    _create_doc("d1", "Python 入门", platform="bilibili")
    _create_doc("d2", "Rust 实战", platform="youtube")
    _create_doc("d3", "数据库原理", platform="bilibili", tags=["后端"])
    document_dao.update_document("d2", tags=["系统编程"])

    assert _ids(document_dao.list_documents(keyword="Python")) == ["d1"]
    # 来源：平台
    assert _ids(document_dao.list_documents(keyword="youtube")) == ["d2"]
    # 来源：原始链接
    assert _ids(document_dao.list_documents(keyword="example.com/d3")) == ["d3"]
    # 标签
    assert _ids(document_dao.list_documents(keyword="系统编程")) == ["d2"]
    assert _ids(document_dao.list_documents(keyword="后端")) == ["d3"]
    # 关键词 + 平台组合
    assert document_dao.list_documents(keyword="Python", platform="youtube")["total"] == 0


# ---------------- 排序 ----------------


def test_sort_created_and_duration_directions():
    _create_doc("d1", "最早", created=datetime(2026, 1, 1, 10, 0, 0), duration=30.0)
    _create_doc("d2", "居中", created=datetime(2026, 1, 2, 10, 0, 0), duration=300.0)
    _create_doc("d3", "最新", created=datetime(2026, 1, 3, 10, 0, 0), duration=90.0)

    assert _ids(document_dao.list_documents(sort="created_desc")) == ["d3", "d2", "d1"]
    assert _ids(document_dao.list_documents(sort="created_asc")) == ["d1", "d2", "d3"]
    assert _ids(document_dao.list_documents(sort="duration_desc")) == ["d2", "d3", "d1"]
    assert _ids(document_dao.list_documents(sort="duration_asc")) == ["d1", "d3", "d2"]


def test_sort_keeps_documents_without_duration_last():
    _create_doc("d1", "有时长", created=datetime(2026, 1, 2, 10, 0, 0), duration=100.0)
    _create_doc("d-none", "无时长", created=datetime(2026, 1, 1, 10, 0, 0), duration=None)
    _create_doc("d-zero", "零时长", created=datetime(2026, 1, 3, 10, 0, 0), duration=0.0)

    for sort in ("duration_desc", "duration_asc"):
        ids = _ids(document_dao.list_documents(sort=sort))
        assert ids[0] == "d1"
        assert set(ids[1:]) == {"d-none", "d-zero"}


def test_unknown_sort_raises():
    with pytest.raises(ValueError):
        document_dao.list_documents(sort="hot")


# ---------------- 分页 / 总数 ----------------


def test_pagination_returns_total_and_current_page():
    for index in range(1, 8):
        _create_doc(
            f"d{index}",
            f"笔记 {index}",
            created=datetime(2026, 1, index, 10, 0, 0),
        )

    first = document_dao.list_documents(page=1, page_size=3, sort="created_desc")
    assert first["total"] == 7
    assert first["pages"] == 3
    assert first["page"] == 1
    assert first["page_size"] == 3
    assert _ids(first) == ["d7", "d6", "d5"]

    last = document_dao.list_documents(page=3, page_size=3, sort="created_desc")
    assert last["page"] == 3
    assert last["total"] == 7
    assert _ids(last) == ["d1"]

    # 筛选后分页的 total 是筛选后的总数
    filtered = document_dao.list_documents(
        note_style_type="general", page=2, page_size=3, sort="created_desc"
    )
    assert filtered["total"] == 7
    assert len(filtered["items"]) == 3


def test_filtered_pagination_and_total_with_tags_and_duration_sort():
    """标签 join 去重 + 时长排序 + 分页组合，不重复不丢行。"""
    tag = document_dao.create_tag("AI")
    for index in range(1, 5):
        _create_doc(
            f"d{index}",
            f"标签笔记 {index}",
            created=datetime(2026, 1, index, 10, 0, 0),
            duration=float(index * 10),
            tags=["AI"],
        )
    _create_doc("d-other", "无标签", duration=999.0)

    result = document_dao.list_documents(
        tag_id=tag["id"], sort="duration_desc", page=1, page_size=2
    )
    assert result["total"] == 4
    assert result["pages"] == 2
    assert _ids(result) == ["d4", "d3"]


# ---------------- 兼容性 ----------------


def test_no_filter_matches_legacy_behaviour():
    _create_doc("d1", "A", created=datetime(2026, 1, 1, 10, 0, 0))
    _create_doc("d2", "B", created=datetime(2026, 1, 2, 10, 0, 0))

    # 默认排序仍是创建时间倒序
    assert _ids(document_dao.list_documents()) == ["d2", "d1"]
    # 旧的 order_by 参数仍然生效
    assert _ids(document_dao.list_documents(order_by="title")) == ["d1", "d2"]

    result = document_dao.list_documents()
    assert set(result) == {"items", "total", "page", "page_size", "pages"}
    assert result["page"] == 1
    assert result["page_size"] == 20
    assert result["items"][0]["note_style_type"] == "general"


# ---------------- HTTP 路由 ----------------


def test_route_accepts_new_query_params():
    _create_doc("d1", "接口测试", note_style_type="tutorial", note_depth="deep")
    _create_doc("d2", "接口测试 2", platform="youtube")

    client = _client()
    body = client.get(
        "/api/documents",
        params={
            "keyword": "接口",
            "platform": "bilibili",
            "note_style_type": "tutorial",
            "note_depth": "deep",
            "sort": "duration_desc",
            "page": 1,
            "page_size": 10,
            "favorite": "false",
            "start_time": "2020-01-01",
            "end_time": "2030-01-01",
        },
    ).json()
    assert body["code"] == 0
    data = body["data"]
    assert data["total"] == 1
    assert [item["document_id"] for item in data["items"]] == ["d1"]


def test_route_rejects_unknown_sort_and_style():
    client = _client()
    assert client.get("/api/documents", params={"sort": "hot"}).json()["code"] == 400
    assert (
        client.get("/api/documents", params={"note_style_type": "unknown"}).json()["code"]
        == 400
    )
    assert (
        client.get("/api/documents", params={"note_depth": "unknown"}).json()["code"]
        == 400
    )
