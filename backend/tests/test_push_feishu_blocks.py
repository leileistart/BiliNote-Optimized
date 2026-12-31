"""回归：飞书 docx 块结构（2026-12-31 ⑦ 实机验收发现）。

飞书 docx create children API 实测：
- 文本块 key 是 "text"，写成 "paragraph" 返回 1770001 invalid param（此前
  所有笔记推送都会在写正文这步失败——段落是最常见的块）
- block_type 14=code、15=quote（曾写反）
"""

from app.services.push_service import MdBlock, _feishu_block


class TestFeishuBlockStructure:
    def test_paragraph_uses_text_key(self):
        blk = _feishu_block(MdBlock("paragraph", "普通段落"))
        assert blk["block_type"] == 2
        assert "text" in blk, "文本块 key 必须是 text（paragraph 会 1770001 invalid param）"
        assert "paragraph" not in blk
        assert blk["text"]["elements"][0]["text_run"]["content"] == "普通段落"

    def test_quote_is_type_15(self):
        blk = _feishu_block(MdBlock("quote", "引用文字"))
        assert blk["block_type"] == 15
        assert "quote" in blk

    def test_code_is_type_14_with_plain_text_language(self):
        blk = _feishu_block(MdBlock("code", "print(1)", lang="python"))
        assert blk["block_type"] == 14
        assert "code" in blk
        assert blk["code"]["style"]["language"] == 1

    def test_headings_types_3_to_8(self):
        for i in range(1, 7):
            blk = _feishu_block(MdBlock(f"heading{i}", f"标题{i}"))
            assert blk["block_type"] == 2 + i
            assert f"heading{i}" in blk

    def test_list_types(self):
        assert _feishu_block(MdBlock("bullet", "无序"))["block_type"] == 12
        assert _feishu_block(MdBlock("number", "有序", number=1))["block_type"] == 13


class TestInlineBold:
    def test_bold_segments_get_bold_style(self):
        from app.services.push_service import _feishu_text_elements

        els = _feishu_text_elements("前缀**加粗**后缀")
        assert len(els) == 3
        assert els[0]["text_run"]["content"] == "前缀"
        assert els[1]["text_run"]["content"] == "加粗"
        assert els[1]["text_run"]["text_element_style"]["bold"] is True
        assert els[2]["text_run"]["content"] == "后缀"

    def test_plain_text_unchanged(self):
        from app.services.push_service import _feishu_text_elements

        els = _feishu_text_elements("普通文本")
        assert els == [{"text_run": {"content": "普通文本"}}]

    def test_block_uses_bold_elements(self):
        blk = _feishu_block(MdBlock("paragraph", "**小标题**：正文"))
        runs = blk["text"]["elements"]
        assert any(r.get("text_run", {}).get("text_element_style", {}).get("bold") for r in runs)
        assert "**" not in "".join(r["text_run"]["content"] for r in runs)


class TestInlineBold:
    def test_bold_segments_get_bold_style(self):
        from app.services.push_service import _feishu_text_elements

        els = _feishu_text_elements("前缀**加粗**后缀")
        assert len(els) == 3
        assert els[0]["text_run"]["content"] == "前缀"
        assert els[1]["text_run"]["content"] == "加粗"
        assert els[1]["text_run"]["text_element_style"]["bold"] is True
        assert els[2]["text_run"]["content"] == "后缀"

    def test_plain_text_unchanged(self):
        from app.services.push_service import _feishu_text_elements

        els = _feishu_text_elements("普通文本")
        assert els == [{"text_run": {"content": "普通文本"}}]

    def test_block_uses_bold_elements(self):
        blk = _feishu_block(MdBlock("paragraph", "**小标题**：正文"))
        runs = blk["text"]["elements"]
        assert any(r.get("text_run", {}).get("text_element_style", {}).get("bold") for r in runs)
        assert "**" not in "".join(r["text_run"]["content"] for r in runs)
