"""成稿装配四类缺陷的回归用例。

样本来自 round9 的真实产物：
  1. 299 条内嵌引文全部在句中截断（其中 41 条恰好 14 字，紧跟「他的原话是」）；
  2. 18 行表尾都多出「，他的原话是「编程语言其实有点像智能体的运」」这类散文；
  3. 章节导航 14 条、正文 15 章，第 12 条区间横跨 §12 与 §13；
  4. 9 种「引文框架」句式各重复 10~15 次，共约 118 处。

四类的根因归属不同（前两类是模型输出习惯 + 代码缺断言，第三类是导航没有
按实际章标题生成，第四类是提示词没写禁用清单），用例按「修在哪一层」分组。
"""

from __future__ import annotations

import pytest

from app.services.long_video.assembler import (
    _assert_table_rows,
    _glossary_block,
    assemble_note,
    chapter_heading,
    chapter_title,
)
from app.services.long_video.prompts import (
    FORBIDDEN_STYLE_RULES,
    PROMPT_VERSION,
    body_messages,
    compose_messages,
)
from app.services.long_video.quality import get_quality_profile
from app.services.long_video.text_utils import (
    TEMPLATE_FRAMES,
    cut_at_boundary,
    format_range,
    repair_assembly_lines,
    truncate,
)
from app.services.long_video.types import (
    ChapterCard,
    ChapterOutline,
    ComposeResult,
    OutlinePlan,
)
from app.services.long_video.validation import (
    assembly_issues,
    detect_template_sentences,
    nav_entries,
    nav_issues,
    numbered_chapter_headings,
    quote_ends_mid_sentence,
    table_row_issues,
    truncated_inline_quotes,
)

# 样本里被截断的原话：后面还有「，靠引擎把性能…」，模型只截到「人」就收口了
SAMPLE_SENTENCE = (
    "因为现在像XQC这样的人，靠引擎把性能、库和语言都接过去之后，只需要决定内容长什么样。"
)
SAMPLE_HALF_QUOTE = "因为现在像XQC这样的人"
# 样本表格里那 18 行共用的行尾散文
TABLE_TAIL = "，他的原话是「编程语言其实有点像智能体的运」。"
TABLE_TAIL_QUOTE = "编程语言其实有点像智能体的运"


def make_plan(count: int = 15, total: float = 5400.0) -> OutlinePlan:
    step = total / count
    chapters = [
        ChapterOutline(
            index=index,
            title=f"第{index}章 主题{index}",
            start=round((index - 1) * step, 3),
            end=round(index * step, 3),
        )
        for index in range(1, count + 1)
    ]
    return OutlinePlan(chapters=chapters, duration=total)


def make_cards(plan: OutlinePlan) -> list[ChapterCard]:
    return [
        ChapterCard(
            index=chapter.index,
            title=f"章标题{chapter.index}",
            start=chapter.start,
            end=chapter.end,
            points=[f"第{chapter.index}章论点"],
            conclusion=f"第{chapter.index}章结论",
            quotes=[{"ts": "00:01", "text": f"第{chapter.index}章原话完整一句。"}],
            terms=[{"term": f"术语{chapter.index}", "meaning": f"释义{chapter.index}"}],
            numbers=[{"value": f"{chapter.index * 10}%", "context": f"第{chapter.index}章口径"}],
        )
        for chapter in plan.chapters
    ]


def assemble(plan: OutlinePlan, cards: list[ChapterCard]) -> str:
    markdown, _ = assemble_note(
        "软件工厂：触发器、循环与信任",
        plan,
        cards,
        threads=[],
        compose=ComposeResult(
            one_line_conclusion="软件工厂就是触发器加循环。",
            highlights=["看点一", "看点二"],
            actions=["先修循环再谈自动化"],
        ),
        note_depth="standard",
    )
    return markdown


# ---------------------------------------------------------------------------
# 1. 引文截断：代码不按字数切，改成句读边界收口
# ---------------------------------------------------------------------------


class TestCitationTruncation:
    def test_half_quote_is_detected_against_source(self):
        """样本式的半句（引号内停在「人」、原文后面还有成分）必须被判成截断。"""
        assert quote_ends_mid_sentence(SAMPLE_HALF_QUOTE, SAMPLE_SENTENCE) is True
        # 补到分句边界就是完整的，不再报
        assert quote_ends_mid_sentence(SAMPLE_HALF_QUOTE + "，", SAMPLE_SENTENCE) is False

    def test_cut_at_boundary_never_returns_half_sentence(self):
        # 前 12 字里没有任何句读 → 宁可不裁，也不返回半句
        assert cut_at_boundary(SAMPLE_SENTENCE, 12) == ""
        # 有分句时在分句处收口（第 13 字的位置），而不是从第 N 个字符硬切
        assert cut_at_boundary(SAMPLE_SENTENCE, 14) == SAMPLE_HALF_QUOTE + "，"
        cut = cut_at_boundary(SAMPLE_SENTENCE, 20)
        assert cut and cut[-1] in "，,、。！？；;：:…"
        assert cut in SAMPLE_SENTENCE
        assert quote_ends_mid_sentence(cut, SAMPLE_SENTENCE) is False

    def test_truncate_does_not_slice_quote_in_half(self):
        text = "他说「编程语言其实有点像智能体的运行框架，所以要先做确定性验证」之后继续讲别的"
        result = truncate(text, 20)
        assert result.count("「") == result.count("」"), result

    def test_inline_quote_issues_flag_truncated_quote(self):
        body = f"他补充「{SAMPLE_HALF_QUOTE}」，把话题拉回判断。"
        issues = truncated_inline_quotes(body, SAMPLE_SENTENCE)
        assert any("句中截断" in issue for issue in issues)

        whole = f"他补充「{SAMPLE_HALF_QUOTE}，」，把话题拉回判断。"
        assert not truncated_inline_quotes(whole, SAMPLE_SENTENCE)


# ---------------------------------------------------------------------------
# 2. 表格行污染：渲染前断言 + 行尾散文清理
# ---------------------------------------------------------------------------


class TestTableRowPollution:
    POLLUTED_ROW = f"| 软件工厂 | 触发器加循环的外壳 | §4 |{TABLE_TAIL}"

    def test_polluted_row_is_detected(self):
        issues = table_row_issues(self.POLLUTED_ROW)
        assert any("表尾多出正文" in issue for issue in issues), issues

    def test_render_assertion_rejects_polluted_row(self):
        with pytest.raises(AssertionError):
            _assert_table_rows([self.POLLUTED_ROW])
        # 干净的行不触发断言
        _assert_table_rows(["| 软件工厂 | 触发器加循环的外壳 | §4 |"])

    def test_repair_strips_tail_and_collapses_blank_lines(self):
        broken = (
            "## 关键数据与名词表" + TABLE_TAIL + "\n\n"
            "| 名称 | 含义 | 出现章 |" + TABLE_TAIL + "\n\n"
            "| --- | --- | --- |\n\n"
            f"| 软件工厂 | 触发器加循环的外壳 | §4 |{TABLE_TAIL}"
        )
        repaired = repair_assembly_lines(broken)
        assert TABLE_TAIL not in repaired
        assert TABLE_TAIL_QUOTE not in repaired
        assert "## 关键数据与名词表" in repaired
        # 表格三行必须连续（中间不再被空行打断）
        table_lines = [line for line in repaired.splitlines() if line.startswith("|")]
        assert len(table_lines) == 3
        assert "\n\n| --- |" not in repaired
        assert "\n\n| 软件工厂" not in repaired
        assert not table_row_issues(repaired)

    def test_glossary_block_never_emits_tail_prose(self):
        plan = make_plan(count=2, total=600)
        cards = make_cards(plan)
        cards[0].terms = [
            {"term": "软件工厂", "meaning": f"触发器加循环的外壳{TABLE_TAIL}"}
        ]
        block = _glossary_block("关键数据与名词表", plan, cards, 20)
        assert "他的原话是" not in block
        assert not table_row_issues(block)
        # 单元格该有的内容还在
        assert "软件工厂" in block


# ---------------------------------------------------------------------------
# 3. 章节导航：由实际章标题生成，并校验条数 / 区间
# ---------------------------------------------------------------------------


class TestChapterNavAlignment:
    def test_nav_uses_same_title_source_as_headings(self):
        plan = make_plan(count=3, total=600)
        cards = make_cards(plan)
        chapter, card = plan.chapters[0], cards[0]
        assert chapter_title(chapter, card) == "章标题1"
        heading = chapter_heading(chapter, card, number=1)
        assert heading.startswith("### 1. 章标题1 ")
        assert f"[{format_range(chapter.start, chapter.end)}]" in heading

    def test_assembled_nav_matches_body(self):
        plan = make_plan()
        cards = make_cards(plan)
        markdown = assemble(plan, cards)

        entries = nav_entries(markdown)
        headings = numbered_chapter_headings(markdown)
        assert len(entries) == len(headings) == 15
        for entry, chapter in zip(entries, plan.chapters):
            assert entry["range"] == format_range(chapter.start, chapter.end)
            assert entry["title"] == f"章标题{chapter.index}"
        assert nav_issues(markdown, plan) == []

    def _sample_style_nav(self, plan: OutlinePlan, cards: list[ChapterCard]) -> str:
        """复刻样本：导航少一条，第 12 条区间横跨 §12 与 §13。"""
        headings = [
            chapter_heading(chapter, card, number=chapter.index)
            for chapter, card in zip(plan.chapters, cards)
        ]
        nav = []
        for position, chapter in enumerate(plan.chapters, start=1):
            start = chapter.start
            end = (
                plan.chapters[position].end
                if position == 12 and position < len(plan.chapters)
                else chapter.end
            )
            nav.append(
                f"{position}. [{format_range(start, end)}] 章标题{chapter.index}"
            )
        nav = nav[:-1]  # 条数少一条
        return "## 章节导航\n\n" + "\n".join(nav) + "\n\n" + "\n\n".join(headings)

    def test_nav_issues_detect_count_mismatch_and_cross_chapter_span(self):
        plan = make_plan()
        cards = make_cards(plan)
        markdown = self._sample_style_nav(plan, cards)

        issues = nav_issues(markdown, plan)
        assert any("条数不一致" in issue for issue in issues), issues
        assert any("跨章" in issue for issue in issues), issues


# ---------------------------------------------------------------------------
# 4. 模板骨架：提示词禁用清单 + 校验层模板句检测
# ---------------------------------------------------------------------------


class TestTemplateSentences:
    def test_repeated_frames_are_detected(self):
        text = "".join(f"往下他提到「片段{index}」。他顺手补了「片段{index}」。" for index in range(6))
        found = dict(detect_template_sentences(text, repeat_limit=3))
        assert found.get("往下他提到") == 6
        assert found.get("他顺手补了") == 6
        # 只出现一次的不算模板句
        assert detect_template_sentences("往下他提到「一次」。", repeat_limit=3) == []

    def test_forbidden_list_is_in_prompts(self):
        plan = make_plan(count=1, total=600)
        card = make_cards(plan)[0]
        body_prompt = body_messages(
            "标题", plan.chapters[0], card, get_quality_profile("fine")
        )[-1]["content"]
        compose_prompt = compose_messages("标题", [card], [], "standard")[-1]["content"]

        for prompt in (body_prompt, compose_prompt):
            assert "禁用清单" in prompt
        assert FORBIDDEN_STYLE_RULES in body_prompt
        assert FORBIDDEN_STYLE_RULES in compose_prompt
        assert "不得只截半句" in FORBIDDEN_STYLE_RULES
        assert PROMPT_VERSION.endswith("v4")

    def test_assembly_issues_summarises_all_four(self):
        plan = make_plan()
        cards = make_cards(plan)
        markdown = assemble(plan, cards)

        issues = assembly_issues(markdown, plan, source_text="")
        assert issues["tables"] == []
        assert issues["nav"] == []
        assert issues["templates"] == []
        assert set(issues) == {"quotes", "tables", "nav", "templates"}
        assert len(TEMPLATE_FRAMES) >= 9
