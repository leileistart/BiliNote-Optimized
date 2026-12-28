"""两级串行统一链路的回归测试。

护住定稿契约：
1. 原始转写只进模型一遍，第 2 级总结读的是书面原文还原的干净文本；
2. 切块按模型上下文窗口动态放大，不再固定 3000 字；
3. 提示词薄且带结构自适应，不塞逐字直引 / 连续 20 字不重复等弱模型家规；
4. 统一链路不做覆盖率补写重跑，失败块单次尝试即降级。
"""

from __future__ import annotations

import pytest

from app.gpt.prompt import UNIFIED_MERGE_PROMPT, UNIFIED_NOTE_PROMPT
from app.gpt.prompt_builder import generate_unified_prompt
from app.models.gpt_model import GPTSource
from app.services import note as note_service
from app.services.verbatim.blocks import block_max_chars, split_into_blocks
from app.services.verbatim.generator import VerbatimGenerator

TranscriptResult = note_service.TranscriptResult
TranscriptSegment = note_service.TranscriptSegment


def _make_transcript(chars: int = 30000) -> TranscriptResult:
    sentence = "我们先用 Docker 部署 FastAPI 项目，关键是依赖缓存的顺序不能弄反。"
    segments = []
    total = 0
    index = 0
    while total < chars:
        segments.append(TranscriptSegment(start=index * 5.0, end=(index + 1) * 5.0, text=sentence))
        total += len(sentence)
        index += 1
    return TranscriptResult(language="zh", full_text="\n".join(s.text for s in segments), segments=segments)


def _clean_budget_env(monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path

    # 全量测试里有用例把 sys.modules["app.gpt.token_budget"] 换成固定 100k 的 stub，
    # 这里按源码恢复真实模块，保证切块比例断言验证的是真实预算逻辑。
    real_path = Path(__file__).resolve().parents[1] / "app" / "gpt" / "token_budget.py"
    spec = importlib.util.spec_from_file_location("app.gpt.token_budget", real_path)
    real_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real_mod)
    monkeypatch.setitem(sys.modules, "app.gpt.token_budget", real_mod)

    for key in (
        "VERBATIM_BLOCK_CHARS",
        "LLM_CONTEXT_WINDOW",
        "LLM_MODEL_CONTEXT_WINDOWS",
        "LLM_INPUT_RATIO",
        "LLM_OUTPUT_RATIO",
        "LLM_RESERVE_RATIO",
    ):
        monkeypatch.delenv(key, raising=False)


def test_block_max_chars_scales_with_model_window(monkeypatch):
    _clean_budget_env(monkeypatch)
    small = block_max_chars("moonshot-v1-8k")
    large = block_max_chars("deepseek-flash")
    assert large > small * 4
    assert large >= 15000
    monkeypatch.setenv("VERBATIM_BLOCK_CHARS", "2500")
    assert block_max_chars("deepseek-flash") == 2500


def test_30k_chars_transcript_fits_in_two_blocks_on_64k_model(monkeypatch):
    _clean_budget_env(monkeypatch)
    segments = _make_transcript(30000).segments
    blocks = split_into_blocks(segments, max_chars=block_max_chars("deepseek-flash"))
    assert len(blocks) <= 2
    assert sum(b.source_chars for b in blocks) >= 30000


def test_build_summary_transcript_uses_verbatim_and_keeps_timecodes():
    source = _make_transcript(100)
    verbatim = {
        "status": "ok",
        "markdown": (
            "## 部署要点\n"
            "*Content-[01:30]*\n"
            "我们先用 Docker 部署 FastAPI 项目，关键是依赖缓存顺序不能弄反。\n"
            "*Content-[03:00]*\n"
            "第二步把日志接到中央收集器，方便后续排查尾延迟。\n"
        ),
    }
    cleaned = note_service.NoteGenerator._build_summary_transcript(source, verbatim)
    assert len(cleaned.segments) == 2
    assert cleaned.segments[0].start == 90
    assert cleaned.segments[1].start == 180
    assert "依赖缓存顺序" in cleaned.full_text
    assert "部署要点" not in cleaned.full_text  # 标题行不进正文分段


@pytest.mark.parametrize("status", ["failed", "skipped", None])
def test_build_summary_transcript_falls_back_on_failed_verbatim(status):
    source = _make_transcript(100)
    verbatim = {"status": status, "markdown": "不应被使用"} if status else None
    assert note_service.NoteGenerator._build_summary_transcript(source, verbatim) is source


def test_unified_prompt_is_thin_and_adapts_to_content_shape():
    prompt = generate_unified_prompt("测试标题", "00:00 - 内容", [], note_depth="standard")
    assert "操作流程" in prompt and "先后步骤" in prompt
    assert "讲解课程" in prompt and "知识点" in prompt
    assert "访谈或多人对话" in prompt and "是谁说的" in prompt
    assert "逐字直引" not in prompt
    assert "连续 20 个字相同" not in prompt
    assert "标题主题化" not in prompt
    assert len(UNIFIED_NOTE_PROMPT) < 600
    assert "不丢信息" in UNIFIED_MERGE_PROMPT

    brief = generate_unified_prompt("测试标题", "内容", [], note_depth="brief")
    assert "篇幅从简" in brief


def test_gpt_source_has_unified_flag():
    source = GPTSource(segment=[], title="t", tags=[], unified=True)
    assert source.unified is True


class _CountingLLM:
    def __init__(self, response: str):
        self.response = response
        self.calls = 0

    def complete(self, _messages, **_kwargs):
        self.calls += 1
        return self.response


def test_verbatim_block_does_not_retry_on_bad_output():
    transcript = _make_transcript(300)
    # 输出几乎丢光全部内容，应触发降级而不是重试
    llm = _CountingLLM("我们做了测试，效果不错。")
    result = VerbatimGenerator(llm=llm, transcript=transcript, duration=60).run()
    assert llm.calls == 1
    assert result.status == "partial"
    assert result.degraded_blocks
