"""长视频分层摘要流水线单元测试。

全部使用 FakeLLM，不依赖真实模型 API。
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install_app_stub():
    """测试环境可能没装 fastapi；用命名空间包绕过 app/__init__.py 的重依赖。"""
    try:
        import app  # noqa: F401
    except Exception:
        sys.modules.pop("app", None)
        for name in list(sys.modules):
            if name.startswith("app."):
                sys.modules.pop(name, None)
        stub = types.ModuleType("app")
        stub.__path__ = [str(ROOT / "app")]
        sys.modules["app"] = stub
    sys.path.insert(0, str(ROOT))


_install_app_stub()

from app.services.long_video.artifacts import ArtifactStore
from app.services.long_video.assembler import (  # noqa: E402
    SEVEN_SECTIONS,
    assemble_note,
    missing_sections,
)
from app.services.long_video.budget import (  # noqa: E402
    estimate_messages_bytes,
    split_text_by_budget,
)
from app.services.long_video.pipeline import LongVideoNotePipeline  # noqa: E402
from app.services.long_video.planner import (  # noqa: E402
    plan_chapters,
    validate_outline,
)
from app.services.long_video.quality import get_quality_profile  # noqa: E402
from app.services.long_video.structured import (  # noqa: E402
    extract_json,
    parse_compose,
    parse_chapter_card,
    parse_threads,
)
from app.services.long_video.text_utils import format_range  # noqa: E402
from app.services.long_video.types import (  # noqa: E402
    ChapterCard,
    ChapterOutline,
    ComposeResult,
    OutlinePlan,
    Thread,
)
from app.services.long_video.prompts import (  # noqa: E402
    LONG_VIDEO_SHARED_RULES,
    PROMPT_VERSION,
)
from app.gpt.prompt import NOTE_TYPE_SKELETONS  # noqa: E402


@dataclass
class FakeSegment:
    start: float
    end: float
    text: str


class FakeTranscript:
    def __init__(self, segments):
        self.segments = segments
        self.full_text = "\n".join(segment.text for segment in segments)
        self.language = "zh"


def make_segments(duration: float = 1800, count: int = 60, split_at: int | None = None) -> list[FakeSegment]:
    step = duration / count
    segments: list[FakeSegment] = []
    cursor = 0.0
    topics = [
        "机器学习模型训练与数据预处理",
        "美食烹饪菜谱与食材选择",
        "商业增长与用户运营",
        "芯片架构与算力成本",
    ]
    for index in range(count):
        if split_at is not None and index == split_at:
            cursor += 20.0  # 制造一次明显停顿
        start = cursor
        cursor += step
        end = cursor - 0.2
        topic = topics[0 if split_at is None or index < split_at else 1]
        text = f"{topic}，第{index}段讨论 Transformer 架构与 12% 的效率提升。"
        segments.append(FakeSegment(round(start, 3), round(end, 3), text))
    return segments


class FakeLLM:
    """按提示词类型返回结构化 JSON；可配置某些章持续失败。"""

    def __init__(self, fail_cards: set[int] | None = None):
        self.model_name = "mock-model"
        self.fail_cards = set(fail_cards or ())
        self.calls: list[tuple[str, int]] = []
        self.models: list[str | None] = []
        self.prompt_texts: list[str] = []

    @staticmethod
    def _content(messages) -> str:
        return "\n".join(str(message.get("content", "")) for message in messages)

    def complete(self, messages, model=None, temperature=None):
        text = self._content(messages)
        self.prompt_texts.append(text)
        self.models.append(model)

        if "写作要求" in text:
            index = int(re.search(r"章节序号：(\d+)", text).group(1))
            self.calls.append(("body", index))
            return f"第 {index} 章正文：围绕核心论点展开，并保留关键数据。"

        if "请输出以下 JSON 结构" in text:
            index = int(re.search(r"章节序号：(\d+)", text).group(1))
            self.calls.append(("card", index))
            if index in self.fail_cards:
                raise RuntimeError(f"mock card failure {index}")
            return json.dumps(
                {
                    "points": [
                        f"第{index}章论点一：Transformer 架构的取舍",
                        f"第{index}章论点二：训练数据预处理",
                        f"第{index}章论点三：推理成本核算",
                    ],
                    "evidence": [
                        f"第{index}章支撑例子：实验中提升 12% 的效率",
                        "对照实验里错误率下降 3%",
                    ],
                    "conclusion": f"第{index}章结论：该方案在当前数据规模下成立",
                    "open_questions": [f"第{index}章待确认问题：样本更大时是否仍成立"],
                    "terms": [{"term": f"Term{index}", "meaning": f"术语 {index}"}],
                    "numbers": [{"value": f"{index * 10}%", "context": f"第{index}章数据"}],
                },
                ensure_ascii=False,
            )

        if '"one_line_conclusion"' in text:
            self.calls.append(("compose", 0))
            return json.dumps(
                {
                    "one_line_conclusion": "一句话结论：分层摘要让长视频更可靠。",
                    "highlights": ["看点一", "看点二", "看点三"],
                    "actions": ["回看第一章并记录关键数据", "按章节复核存疑问题"],
                },
                ensure_ascii=False,
            )

        if '"threads"' in text:
            self.calls.append(("threads", 0))
            indexes = sorted({int(item) for item in re.findall(r'"index":\s*(\d+)', text)})
            chunks = [indexes[i::3] for i in range(3)] if indexes else [[1]]
            return json.dumps(
                {
                    "threads": [
                        {
                            "title": f"主线{position + 1}",
                            "summary": f"主线{position + 1}的演进与结论",
                            "chapters": chunk,
                        }
                        for position, chunk in enumerate(chunks)
                    ]
                },
                ensure_ascii=False,
            )

        raise AssertionError(f"未识别的提示词：{text[:120]}")


class TestChapterPlanner(unittest.TestCase):
    def test_outline_covers_full_timeline_without_gaps(self):
        segments = make_segments(duration=1800, count=60)
        plan = plan_chapters(segments, duration=1800, profile=get_quality_profile("standard"))
        report = validate_outline(plan, segments)

        self.assertGreaterEqual(len(plan.chapters), 5)
        self.assertLessEqual(len(plan.chapters), 15)
        self.assertEqual(plan.chapters[0].start, 0.0)
        self.assertAlmostEqual(plan.chapters[-1].end, 1800.0, places=2)
        self.assertEqual(report["gaps"], [])
        self.assertEqual(report["overlaps"], [])
        self.assertEqual(report["segment_coverage_ratio"], 1.0)
        self.assertTrue(report["valid"])
        self.assertTrue(all(chapter.title for chapter in plan.chapters))

    def test_chapter_split_uses_pause_and_topic_shift(self):
        segments = make_segments(duration=1800, count=60, split_at=30)
        plan = plan_chapters(segments, duration=1800, profile=get_quality_profile("standard"))
        starts = [chapter.start for chapter in plan.chapters[1:]]
        # 第 30 段之后有 20 秒停顿且话题从机器学习切到美食，边界应落在 900~960 附近
        self.assertTrue(
            any(880 <= start <= 960 for start in starts),
            f"未在话题切换/停顿附近切章：{starts}",
        )

    def test_validate_outline_detects_gap(self):
        plan = OutlinePlan(
            chapters=[
                ChapterOutline(index=1, title="A", start=0, end=100),
                ChapterOutline(index=2, title="B", start=110, end=200),
            ],
            duration=200,
        )
        report = validate_outline(plan, [])
        self.assertFalse(report["valid"])
        self.assertTrue(report["gaps"])


class TestStructuredParsing(unittest.TestCase):
    def test_extract_json_handles_fence_and_trailing_comma(self):
        self.assertEqual(extract_json('```json\n{"a": 1,}\n```'), {"a": 1})
        self.assertEqual(extract_json('前言 {"a": [1, 2,]} 后记'), {"a": [1, 2]})

    def test_card_parsing_backfills_timestamps_and_strips_model_time(self):
        outline = ChapterOutline(index=2, title="章节二", start=100.0, end=200.0)
        raw = json.dumps(
            {
                "start": 999,
                "end": 1000,
                "points": ["在 12:34 处提到关键点", "区间 [00:10-00:20] 的例子"],
                "evidence": ["*Content-[03:20] 的数据"],
                "conclusion": "结论见 99:99",
                "open_questions": ["05:00 之后是否成立？"],
                "terms": [{"term": "Transformer", "meaning": "模型结构"}],
                "numbers": [{"value": "12%", "context": "提升幅度"}],
            },
            ensure_ascii=False,
        )
        card = parse_chapter_card(raw, outline)

        self.assertEqual((card.start, card.end), (100.0, 200.0))
        joined = " ".join(card.points + card.evidence + [card.conclusion] + card.open_questions)
        for token in ("12:34", "00:10", "00:20", "03:20", "99:99", "05:00"):
            self.assertNotIn(token, joined)
        self.assertEqual(card.terms[0]["term"], "Transformer")
        self.assertEqual(card.numbers[0]["value"], "12%")

    def test_parse_threads_and_compose(self):
        threads = parse_threads(
            json.dumps(
                {
                    "threads": [
                        {"title": "主线A", "summary": "摘要A", "chapters": [1, 2, 99]},
                        {"title": "主线B", "summary": "摘要B", "chapters": [3]},
                        {"title": "主线C", "summary": "摘要C", "chapters": [4]},
                    ]
                },
                ensure_ascii=False,
            ),
            valid_chapters={1, 2, 3, 4},
        )
        self.assertEqual(len(threads), 3)
        self.assertEqual(threads[0].chapters, [1, 2])

        compose = parse_compose(
            json.dumps(
                {
                    "one_line_conclusion": "结论 0:30",
                    "highlights": ["看点 01:20"],
                    "actions": ["行动"],
                },
                ensure_ascii=False,
            )
        )
        self.assertNotIn("0:30", compose.one_line_conclusion)
        self.assertNotIn("01:20", compose.highlights[0])


class TestAssembler(unittest.TestCase):
    def _fixture(self):
        plan = OutlinePlan(
            chapters=[
                ChapterOutline(index=1, title="开场", start=0, end=300, gist="介绍背景"),
                ChapterOutline(index=2, title="核心", start=300, end=900, gist="核心方法"),
                ChapterOutline(index=3, title="收尾", start=900, end=1200, gist="总结"),
            ],
            duration=1200,
        )
        cards = [
            ChapterCard(
                index=1,
                title="开场",
                start=0,
                end=300,
                points=["背景论点"],
                evidence=["背景数据"],
                conclusion="背景结论",
                open_questions=["背景疑问"],
                terms=[{"term": "Transformer", "meaning": "模型结构"}],
                numbers=[{"value": "12%", "context": "提升"}],
            ),
            ChapterCard(
                index=2,
                title="核心",
                start=300,
                end=900,
                points=["核心论点"],
                evidence=["核心例子"],
                conclusion="核心结论",
            ),
            ChapterCard(
                index=3,
                title="收尾",
                start=900,
                end=1200,
                points=["收尾论点"],
                conclusion="收尾结论",
            ),
        ]
        threads = [
            Thread(title="主线一", summary="背景到方法", chapters=[1, 2]),
            Thread(title="主线二", summary="方法到结论", chapters=[2, 3]),
            Thread(title="主线三", summary="整体回顾", chapters=[1, 3]),
        ]
        compose = ComposeResult(
            one_line_conclusion="一句话结论",
            highlights=["看点一", "看点二"],
            actions=["执行动作一", "执行动作二"],
        )
        return plan, cards, threads, compose

    def test_seven_sections_and_programmatic_timestamps(self):
        plan, cards, threads, compose = self._fixture()
        markdown, blocks = assemble_note("测试视频", plan, cards, threads, compose, quality_label="标准")

        self.assertEqual(missing_sections(markdown), [])
        for name in SEVEN_SECTIONS:
            self.assertIn(f"## {name}", markdown)
        for chapter in plan.chapters:
            self.assertIn(format_range(chapter.start, chapter.end), markdown)
        self.assertIn("### 2. 核心 [05:00–15:00]", markdown)
        self.assertIn("[00:00–05:00]", markdown)
        self.assertGreater(len(blocks), 7)
        self.assertNotIn("99:99", markdown)


class TestBudget(unittest.TestCase):
    def test_split_text_by_budget_respects_request_limit(self):
        def builder(text: str):
            return [{"role": "user", "content": "固定提示词" * 40 + text}]

        text = "这是一个用于测试预算切分的句子，包含一些中文内容。" * 120
        parts = split_text_by_budget(text, builder, max_bytes=1600)

        self.assertGreater(len(parts), 1)
        self.assertTrue(all(estimate_messages_bytes(builder(part)) <= 1600 for part in parts))
        self.assertGreater(len("".join(parts)), 0)


class TestPipeline(unittest.TestCase):
    def _run(
        self,
        tmp_dir: str,
        tier: str,
        fake: FakeLLM,
        force: bool = False,
        note_style_type: str | None = None,
        note_depth: str | None = None,
    ):
        segments = make_segments(duration=2400, count=80)
        profile = get_quality_profile(tier)
        store = ArtifactStore(tmp_dir, "mock-task")
        pipeline = LongVideoNotePipeline(
            llm=fake,
            store=store,
            profile=profile,
            title="测试长视频",
            max_request_bytes=45 * 1024 * 1024,
            force=force,
            rerun_failed=True,
            note_style_type=note_style_type,
            note_depth=note_depth,
            # 离线测试不等退避时间
            retry_backoff=0,
        )
        return pipeline.run(FakeTranscript(segments), duration=2400), store

    def test_failed_chapter_rerun_only_regenerates_failed_chapter(self):
        fake = FakeLLM(fail_cards={2})
        with tempfile.TemporaryDirectory() as tmp_dir:
            first, store = self._run(tmp_dir, "standard", fake)
            self.assertEqual(first.failed_chapters, [2])
            self.assertEqual(store.load_card(2).status, "failed")
            self.assertTrue(store.path("outline.json").exists())
            self.assertTrue(store.path("note.md").exists())
            self.assertTrue(store.path("qa.json").exists())
            self.assertFalse(first.coverage["passed"])
            self.assertTrue(first.warnings)
            self.assertIn("本章摘要生成失败", first.markdown)

            first_card_calls = [call for call in fake.calls if call[0] == "card"]
            # 第 2 章：首次 + 2 次重试 = 3 次；其余章节各 1 次
            self.assertEqual(sorted({index for _kind, index in first_card_calls}), list(range(1, len(first.cards) + 1)))
            self.assertEqual(
                sum(1 for _kind, index in first_card_calls if index == 2), 3
            )

            # 模型恢复后重跑：只重跑失败章节，其余复用已成功产物
            fake.fail_cards.clear()
            fake.calls.clear()
            second, _store = self._run(tmp_dir, "standard", fake)

            self.assertEqual(second.failed_chapters, [])
            self.assertEqual(second.regenerated_chapters, [2])
            self.assertEqual(store.load_card(2).status, "ok")
            self.assertEqual(fake.calls, [("card", 2)])
            self.assertEqual(
                sorted(second.resumed_chapters),
                sorted(index for index in range(1, len(second.cards) + 1) if index != 2),
            )

    def test_quality_tiers_change_chapter_count_and_call_strategy(self):
        economy_fake = FakeLLM()
        fine_fake = FakeLLM()
        with tempfile.TemporaryDirectory() as economy_dir, tempfile.TemporaryDirectory() as fine_dir:
            economy, _ = self._run(economy_dir, "economy", economy_fake)
            fine, _ = self._run(fine_dir, "fine", fine_fake)

        self.assertGreaterEqual(len(economy.cards), 5)
        self.assertLessEqual(len(economy.cards), 7)
        self.assertGreaterEqual(len(fine.cards), 8)
        self.assertLessEqual(len(fine.cards), 15)
        self.assertGreater(len(fine.cards), len(economy.cards))

        economy_kinds = [kind for kind, _index in economy_fake.calls]
        fine_kinds = [kind for kind, _index in fine_fake.calls]
        self.assertNotIn("compose", economy_kinds)
        self.assertFalse(any(kind == "body" for kind in economy_kinds))
        self.assertIn("compose", fine_kinds)
        self.assertEqual(sum(1 for kind in fine_kinds if kind == "body"), len(fine.cards))
        self.assertEqual(
            sum(1 for kind in fine_kinds if kind == "body"),
            len(fine.cards),
        )
        self.assertGreater(fine.llm_calls, economy.llm_calls)
        self.assertTrue(fine.coverage["passed"])

    def test_quality_tier_can_override_model(self):
        fake = FakeLLM()
        previous = os.environ.get("LONG_VIDEO_ECONOMY_MODEL")
        os.environ["LONG_VIDEO_ECONOMY_MODEL"] = "economy-mock-model"
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                self._run(tmp_dir, "economy", fake)
        finally:
            if previous is None:
                os.environ.pop("LONG_VIDEO_ECONOMY_MODEL", None)
            else:
                os.environ["LONG_VIDEO_ECONOMY_MODEL"] = previous
        self.assertIn("economy-mock-model", fake.models)


class TestNoteStyleP1(unittest.TestCase):
    """P1：长视频按类型组装、切类型复用要点卡、改深度重合成。"""

    def test_tutorial_defaults_to_deep_and_uses_type_skeleton(self):
        fake = FakeLLM()
        with tempfile.TemporaryDirectory() as tmp_dir:
            result, store = TestPipeline()._run(
                tmp_dir, "standard", fake, note_style_type="tutorial"
            )
            markdown = result.markdown
            for title in ("目标", "前置条件", "步骤", "坑", "验证"):
                self.assertIn(f"## {title}", markdown)
            self.assertNotIn("## 一句话结论", markdown)

            qa = store.read_json("qa.json")
            manifest = store.read_manifest()
            self.assertEqual(qa["note_style_type"], "tutorial")
            self.assertEqual(qa["note_depth"], "deep")
            self.assertEqual(qa["prompt_version"], PROMPT_VERSION)
            self.assertEqual(manifest["note_style_type"], "tutorial")
            self.assertEqual(manifest["note_depth"], "deep")
            self.assertTrue(qa["passed"], qa.get("note", {}).get("missing_sections"))

    def test_switch_type_reuses_cards_and_recomposes(self):
        fake = FakeLLM()
        with tempfile.TemporaryDirectory() as tmp_dir:
            runner = TestPipeline()
            first, store = runner._run(tmp_dir, "standard", fake, note_style_type="general")
            self.assertTrue(first.cards)

            fake.calls.clear()
            second, _ = runner._run(tmp_dir, "standard", fake, note_style_type="article")

            self.assertEqual(
                [call for call in fake.calls if call[0] == "card"], [],
                "切换类型不应重新生成章节要点卡",
            )
            self.assertIn(("compose", 0), fake.calls, "切换类型必须重新合成全局文案")
            self.assertEqual(
                sorted(second.resumed_chapters),
                sorted(card.index for card in second.cards),
            )
            self.assertIn("## 观点标题", second.markdown)
            self.assertIn("## 道法术", second.markdown)
            self.assertEqual(store.load_card(1).status, "ok")

    def test_change_depth_recomposes_with_different_compose_key(self):
        fake = FakeLLM()
        with tempfile.TemporaryDirectory() as tmp_dir:
            runner = TestPipeline()
            _, store = runner._run(
                tmp_dir, "standard", fake, note_style_type="general", note_depth="standard"
            )
            standard_key = store.read_manifest()["compose_key"]

            fake.calls.clear()
            result, store = runner._run(
                tmp_dir, "standard", fake, note_style_type="general", note_depth="deep"
            )
            deep_key = store.read_manifest()["compose_key"]

            self.assertNotEqual(standard_key, deep_key)
            self.assertIn(("compose", 0), fake.calls, "改深度必须重新合成全局文案")
            self.assertEqual(
                [call for call in fake.calls if call[0] == "card"], [],
                "改深度不应重新生成章节要点卡",
            )
            self.assertEqual(result.resumed_chapters, [card.index for card in result.cards])

    def test_compose_prompt_only_carries_shared_rules_and_depth(self):
        fake = FakeLLM()
        with tempfile.TemporaryDirectory() as tmp_dir:
            TestPipeline()._run(
                tmp_dir, "standard", fake, note_style_type="tutorial", note_depth="deep"
            )

        compose_prompts = [
            text for text in fake.prompt_texts if '"one_line_conclusion"' in text
        ]
        self.assertTrue(compose_prompts)
        prompt = compose_prompts[0]
        self.assertIn(LONG_VIDEO_SHARED_RULES, prompt)
        self.assertIn("深度要求：详细（deep）", prompt)
        # 合并阶段不允许出现任何类型骨架，避免结构漂移
        for skeleton in NOTE_TYPE_SKELETONS.values():
            self.assertNotIn(skeleton, prompt)
        self.assertNotIn("笔记类型：教程指南", prompt)


if __name__ == "__main__":
    unittest.main()
