"""FR-28 Word 导出测试：结构映射 / 截图缺失标注 / 文件名清洗。"""

import pytest

from app.services import export_docx


@pytest.fixture()
def doc():
    return {
        "title": "测试/笔记：导出",
        "content": "\n".join([
            "# 第一章",
            "开头一段 **加粗** 和 `code_snippet` 文字。",
            "## 小节 A",
            "- 无序一",
            "- 无序二",
            "1. 有序一",
            "2. 有序二",
            "> 引用一句话",
            "![](/static/screenshots/task_x/screenshot_000.jpg)",
            "结尾。*Content-[01:23]* 应转为 [01:23]。",
        ]),
        "source_url": "https://www.bilibili.com/video/BV1xx",
        "platform": "bilibili",
        "duration": 754.0,
        "createdAt": "2026-12-31T12:00:00",
        "modelName": "deepseek-chat",
    }


class TestExportDocx:
    def test_basic_export(self, doc, tmp_path):
        if not export_docx.DOCX_AVAILABLE:
            pytest.skip("python-docx 未安装")
        result = export_docx.export_docx(doc, output_dir=tmp_path)
        path = result["file_path"]
        assert result["missing_screenshots"] == 1  # 本地无截图文件
        # 文件名已清洗非法字符
        import os

        name = os.path.basename(path)
        assert "/" not in name and ":" not in name
        assert name.endswith(".docx")
        assert os.path.exists(path)

        # 读回验证结构
        from docx import Document as DocxDocument

        d = DocxDocument(path)
        texts = [p.text for p in d.paragraphs]
        assert "第一章" in texts
        assert "[01:23] 应转为 [01:23]。" in " ".join(texts)
        assert any("来源：https://" in t for t in texts)
        assert any("缺失截图 1 张" in t for t in texts)
        # 标题层级
        styles = [p.style.name for p in d.paragraphs]
        assert "Heading 1" in styles
        assert "List Bullet" in styles
        assert "List Number" in styles

    def test_screenshot_embedded_when_file_exists(self, doc, tmp_path, monkeypatch):
        """本地截图存在 → 内嵌，不报缺失。"""
        if not export_docx.DOCX_AVAILABLE:
            pytest.skip("python-docx 未安装")
        img_dir = tmp_path / "static" / "screenshots" / "task_x"
        img_dir.mkdir(parents=True)
        # 1x1 PNG
        import base64

        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        (img_dir / "screenshot_000.jpg").write_bytes(png)
        monkeypatch.setattr(export_docx, "IMAGE_OUTPUT_DIR", str(tmp_path / "static" / "screenshots"))
        result = export_docx.export_docx(doc, output_dir=tmp_path / "out")
        assert result["missing_screenshots"] == 0

    def test_empty_content(self, tmp_path):
        result = export_docx.export_docx(
            {"title": "空笔记", "content": ""}, output_dir=tmp_path
        )
        import os

        assert os.path.exists(result["file_path"])
