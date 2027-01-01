"""导出落盘 API：保存对话框选路径（target_path）与前端产物写盘（/export/save-file）。

覆盖 2027-01-01 实机问题的修复面：
- Word 导出支持 target_path 直接写到用户选定位置，且正文开头与首部元信息去重
- save-file 只放行 .md / .png，校验绝对路径 / 目录存在 / 后缀 / data_url 格式
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import document_dao
from app.routers import library

PNG_1X1_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(library.router, prefix="/api")
    return TestClient(app)


def _seed_doc(document_id: str = "doc-export-1") -> None:
    document_dao.upsert_document(
        document_id=document_id,
        task_id=document_id,
        video_id="BV1test",
        platform="bilibili",
        title="导出测试笔记",
        duration=90.0,
        source_url="https://www.bilibili.com/video/BV1test",
        content=(
            "来源链接：https://www.bilibili.com/video/BV1test\n"
            "# 导出测试笔记\n\n"
            "## 一、第一步\n\n这是第一步的说明。\n"
            "## 二、step：第二步\n\n- 要点甲\n- 要点乙\n"
        ),
    )


class TestSaveFile:
    def test_save_markdown_text(self, tmp_path):
        target = tmp_path / "我的笔记.md"
        r = _client().post(
            "/api/export/save-file",
            json={"target_path": str(target), "content": "# 标题\n\n正文"},
        )
        body = r.json()
        assert body["code"] == 0, body
        assert body["data"]["bytes"] > 0
        assert target.read_text(encoding="utf-8") == "# 标题\n\n正文"

    def test_save_png_data_url(self, tmp_path):
        target = tmp_path / "海报.png"
        data_url = f"data:image/png;base64,{PNG_1X1_B64}"
        r = _client().post(
            "/api/export/save-file",
            json={"target_path": str(target), "data_url": data_url},
        )
        body = r.json()
        assert body["code"] == 0, body
        assert target.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    def test_rejects_bad_inputs(self, tmp_path):
        client = _client()
        cases = [
            {"content": "x"},  # 缺 target_path
            {"target_path": "相对路径.md", "content": "x"},  # 非绝对路径
            {"target_path": str(tmp_path / "evil.exe"), "content": "x"},  # 后缀不在白名单
            {"target_path": str(tmp_path / "no_such_dir" / "a.md"), "content": "x"},  # 目录不存在
            {"target_path": str(tmp_path / "a.png"), "data_url": "not-a-data-url"},  # data_url 格式错
            {"target_path": str(tmp_path / "a.md")},  # 既无 content 也无 data_url
        ]
        for payload in cases:
            body = client.post("/api/export/save-file", json=payload).json()
            assert body["code"] != 0, payload


class TestExportDocxTargetPath:
    def test_writes_to_chosen_path_and_dedupes_header(self, tmp_path):
        _seed_doc()
        target = tmp_path / "我选的位置" / "导出测试.docx"
        target.parent.mkdir()
        r = _client().post(
            "/api/export/docx",
            json={"document_id": "doc-export-1", "target_path": str(target)},
        )
        body = r.json()
        assert body["code"] == 0, body
        assert target.exists() and target.stat().st_size > 0
        assert body["data"]["file_path"] == str(target)

        from docx import Document

        texts = [p.text for p in Document(str(target)).paragraphs if p.text.strip()]
        # 标题只出现一次，来源链接行不再重复
        assert texts.count("导出测试笔记") == 1
        assert sum(1 for t in texts if t.startswith("来源链接：")) == 0
        # 正文内容完整
        assert "一、第一步" in texts
        assert "这是第一步的说明。" in texts

    def test_rejects_non_docx_target(self, tmp_path):
        _seed_doc()
        r = _client().post(
            "/api/export/docx",
            json={"document_id": "doc-export-1", "target_path": str(tmp_path / "out.txt")},
        )
        body = r.json()
        assert body["code"] == 400
        assert "docx" in body["msg"]
