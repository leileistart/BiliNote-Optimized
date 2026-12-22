"""章节摘要降级路径测试：校验 + 重试 + 显式标注失败。

四个场景全部离线 mock 模型：
  1. 首次返回空、第二次成功
  2. 连续返回空
  3. 返回过短
  4. 返回完全跑题
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _install_app_stub():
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

from app.services.long_video.artifacts import ArtifactStore  # noqa: E402
from app.services.long_video.pipeline import LongVideoNotePipeline  # noqa: E402
from app.services.long_video.quality import get_quality_profile  # noqa: E402
from app.services.long_video.text_utils import format_range  # noqa: E402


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


def make_segments(duration: float = 1800, count: int = 60) -> list[FakeSegment]:
    step = duration / count
    segments: list[FakeSegment] = []
    for index in range(count):
        start = index * step
        end = start + step - 0.2
        text = (
            f"机器学习模型训练与数据预处理，第{index}段讨论 Transformer 架构与 12% 的效率提升，"
            "并给出对照实验里错误率下降的细节。"
        )
        segments.append(FakeSegment(round(start, 3), round(end, 3), text))
    return segments


GOOD_CARD_TEMPLATE = {
    "title": "模型训练与推理成本",
    "points": [
        "Transformer 架构在训练吞吐上的取舍：更宽的注意力头换来更稳定的收敛",
        "数据预处理阶段的样本清洗决定了最终 12% 的效率提升能否复现",
        "推理成本核算显示该方案在单机多卡下仍然划算",
    ],
    "evidence": [
        "对照实验里，清洗后的样本让错误率下降 3%",
        "同一批数据上，长序列推理耗时下降 12%",
    ],
    "conclusion": "在当前数据规模下，这套流程值得按章节逐步推广",
    "quotes": [{"ts": "00:00", "text": "Transformer 架构与 12% 的效率提升"}],
    "open_questions": ["样本规模继续放大时，Transformer 的显存开销是否仍可控"],
    "terms": [{"term": "Transformer", "meaning": "注意力模型结构"}],
    "numbers": [{"value": "12%", "context": "效率提升幅度"}],
}


def good_card(prompt_text: str) -> str:
    """按提示里的第一个可用时间码生成合格卡片，保证直引时间码对齐分段起点。"""
    card = dict(GOOD_CARD_TEMPLATE)
    timecode = re.search(r"可用时间码：\s*(\d{1,2}:\d{2})", prompt_text)
    stamp = timecode.group(1) if timecode else "00:00"
    card["quotes"] = [{"ts": stamp, "text": "Transformer 架构与 12% 的效率提升"}]
    return json.dumps(card, ensure_ascii=False)

# 明显跑题：既没有 Transformer 也没有 12%，只是在讲做菜
OFF_TOPIC_CARD = {
    "points": [
        "红烧肉要选带皮五花肉，冷水下锅焯出血水再捞出冲洗干净",
        "炒糖色要用小火慢慢化开冰糖，避免焦糊发苦影响整体口感",
        "炖煮阶段保持小火四十分钟，最后大火收汁让酱汁均匀裹住肉块",
        "配菜可以选鹌鹑蛋或百叶结，提前处理好再一起下锅入味",
    ],
    "evidence": ["多次试做后发现冰糖与生抽的比例以 1:2 最稳定", "收汁时不断翻动可以避免粘锅"],
    "conclusion": "掌握火候与糖色两个关键点，家常红烧肉就能稳定复现",
    "open_questions": ["用砂锅替代铁锅是否会更容易控制温度"],
    "terms": [{"term": "糖色", "meaning": "冰糖炒出的焦糖色"}],
    "numbers": [{"value": "40 分钟", "context": "小火炖煮时长"}],
}


class ScriptedLLM:
    """按章节脚本返回要点卡；脚本用尽后返回合格卡片。"""

    model_name = "mock-model"

    def __init__(self, card_script: dict[int, list[str]] | None = None):
        self.card_script = {index: list(items) for index, items in (card_script or {}).items()}
        self.card_calls: dict[int, int] = {}

    @staticmethod
    def _content(messages) -> str:
        return "\n".join(str(message.get("content", "")) for message in messages)

    def complete(self, messages, model=None, temperature=None):
        text = self._content(messages)
        if "请输出以下 JSON 结构" in text:
            index = int(re.search(r"章节序号：(\d+)", text).group(1))
            self.card_calls[index] = self.card_calls.get(index, 0) + 1
            queue = self.card_script.get(index) or []
            if queue:
                return queue.pop(0)
            return good_card(text)

        if "写作要求" in text:  # 正文（standard 档不走这里，留作兜底）
            return "正文：围绕要点卡展开，保留关键术语与数字。"

        if '"one_line_conclusion"' in text:
            return json.dumps(
                {
                    "one_line_conclusion": "分层摘要让长视频的关键信息可追溯。",
                    "highlights": ["要点一", "要点二", "要点三"],
                    "actions": ["回看失败章节并记录关键数据"],
                },
                ensure_ascii=False,
            )

        if '"threads"' in text:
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


class TestChapterDegrade(unittest.TestCase):
    def _run(self, tmp_dir: str, llm: ScriptedLLM, sleep_log=None):
        segments = make_segments()
        pipeline = LongVideoNotePipeline(
            llm=llm,
            store=ArtifactStore(tmp_dir, "degrade-task"),
            profile=get_quality_profile("standard"),
            title="降级测试长视频",
            card_retries=2,
            retry_backoff=1.0,
            sleep=(sleep_log.append if sleep_log is not None else (lambda _s: None)),
        )
        return pipeline.run(FakeTranscript(segments), duration=1800)

    def test_first_empty_then_success_is_retried(self):
        llm = ScriptedLLM({3: [""]})
        sleep_log: list[float] = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = self._run(tmp_dir, llm, sleep_log)

        self.assertEqual(llm.card_calls[3], 2, "首次为空必须重试一次")
        self.assertEqual(result.failed_chapters, [])
        self.assertEqual(result.warnings, [])
        self.assertNotIn("本章摘要生成失败", result.markdown)
        self.assertEqual(sleep_log, [1.0], "第一次重试只等一个退避基数")

    def test_retry_uses_exponential_backoff(self):
        llm = ScriptedLLM({2: ["", "", ""]})
        sleep_log: list[float] = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            self._run(tmp_dir, llm, sleep_log)

        self.assertEqual(sleep_log, [1.0, 2.0])

    def test_consecutive_empty_marks_chapter_failed(self):
        llm = ScriptedLLM({2: ["", "", ""]})
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = self._run(tmp_dir, llm)
            store = ArtifactStore(tmp_dir, "degrade-task")
            card = store.load_card(2)

        self.assertEqual(llm.card_calls[2], 3, "1 次 + 2 次重试")
        self.assertEqual(result.failed_chapters, [2])
        self.assertEqual(card.status, "failed")
        self.assertEqual(card.points, [], "失败章节不能再塞兜底句")
        self.assertIn("本章摘要生成失败", result.markdown)
        chapter = next(item for item in result.outline.chapters if item.index == 2)
        self.assertIn(format_range(chapter.start, chapter.end), result.markdown)
        self.assertTrue(any("第 2 章" in warning for warning in result.warnings))
        self.assertTrue(any("未生成完整" in warning for warning in result.warnings))
        self.assertFalse(result.coverage["passed"])
        self.assertEqual(result.coverage["cards"]["failed_ratio"], round(1 / len(result.cards), 4))

    def test_too_short_output_is_rejected_and_retried(self):
        short = json.dumps({"points": ["太短"], "conclusion": ""}, ensure_ascii=False)
        llm = ScriptedLLM({2: [short, short, short]})
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = self._run(tmp_dir, llm)
            card = ArtifactStore(tmp_dir, "degrade-task").load_card(2)

        self.assertEqual(llm.card_calls[2], 3)
        self.assertEqual(result.failed_chapters, [2])
        self.assertIn("过短", card.error or "")
        self.assertIn("本章摘要生成失败", result.markdown)

    def test_off_topic_output_is_rejected_and_retried(self):
        off_topic = json.dumps(OFF_TOPIC_CARD, ensure_ascii=False)
        llm = ScriptedLLM({2: [off_topic, off_topic, off_topic]})
        with tempfile.TemporaryDirectory() as tmp_dir:
            result = self._run(tmp_dir, llm)
            card = ArtifactStore(tmp_dir, "degrade-task").load_card(2)

        self.assertEqual(llm.card_calls[2], 3)
        self.assertEqual(result.failed_chapters, [2])
        self.assertIn("关键实体", card.error or "")
        self.assertIn("本章摘要生成失败", result.markdown)


class TestDegradationStatusDecision(unittest.TestCase):
    def test_threshold_decides_failed_or_success(self):
        from app.services.note import (
            LONG_VIDEO_FAILED_CHAPTER_RATIO,
            should_fail_for_degradation,
        )

        self.assertFalse(should_fail_for_degradation(None))
        self.assertFalse(
            should_fail_for_degradation({"failed_ratio": LONG_VIDEO_FAILED_CHAPTER_RATIO})
        )
        self.assertFalse(should_fail_for_degradation({"failed_ratio": 0.2}))
        self.assertTrue(should_fail_for_degradation({"failed_ratio": 0.31}))


if __name__ == "__main__":
    unittest.main()
