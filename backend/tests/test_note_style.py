"""笔记类型 / 深度 P0 的离线单测：映射、回退、400 校验与提示词拼装。"""
import logging

import pytest

from app.gpt.note_style import (
    DEFAULT_NOTE_DEPTH,
    DEFAULT_NOTE_TYPE,
    LEGACY_STYLE_MAP,
    NOTE_DEPTHS,
    NOTE_TYPES,
    note_style_v2_enabled,
    resolve_note_style,
)
from app.gpt.prompt import NOTE_DEPTH_MODIFIERS, NOTE_TYPE_SKELETONS
from app.gpt.prompt_builder import generate_base_prompt
from app.gpt.universal_gpt import UniversalGPT
from app.models.gpt_model import GPTSource
from app.models.transcriber_model import TranscriptSegment
from app.routers import note as note_router


# 旧 9 个 style 的期望映射（需求原文，逐条固化，防止后续改动悄悄漂移）
EXPECTED_LEGACY_MAP = {
    "minimal": ("general", "brief"),
    "detailed": ("general", "deep"),
    "tutorial": ("tutorial", "deep"),
    "academic": ("academic", "standard"),
    "xiaohongshu": ("article", "brief"),
    "life_journal": ("journal", "standard"),
    "task_oriented": ("decision", "brief"),
    "business": ("decision", "standard"),
    "meeting_minutes": ("minutes", "standard"),
}


def test_note_types_and_depths_are_exactly_p0_sets():
    assert NOTE_TYPES == (
        "general",
        "article",
        "decision",
        "tutorial",
        "academic",
        "minutes",
        "journal",
    )
    assert NOTE_DEPTHS == ("brief", "standard", "deep")
    # 7 类型 × 3 深度用骨架 + 修饰拼装，而不是 21 份完整 prompt
    assert len(NOTE_TYPE_SKELETONS) == 7
    assert len(NOTE_DEPTH_MODIFIERS) == 3


def test_legacy_style_map_matches_requirement_100_percent():
    assert LEGACY_STYLE_MAP == EXPECTED_LEGACY_MAP
    for style, expected in EXPECTED_LEGACY_MAP.items():
        assert resolve_note_style(style=style) == expected


def test_unknown_legacy_style_falls_back_with_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="app.gpt.note_style"):
        resolved = resolve_note_style(style="some_removed_style")

    assert resolved == (DEFAULT_NOTE_TYPE, DEFAULT_NOTE_DEPTH)
    assert "未识别的旧笔记风格" in caplog.text
    assert "some_removed_style" in caplog.text


def test_defaults_without_any_style():
    assert resolve_note_style() == ("general", "standard")
    assert resolve_note_style(note_type="tutorial") == ("tutorial", "deep")
    assert resolve_note_style(note_type="academic") == ("academic", "standard")


def test_explicit_type_depth_override_legacy_style():
    assert resolve_note_style(note_type="minutes", note_depth="deep", style="minimal") == (
        "minutes",
        "deep",
    )
    # 只传深度时，类型仍按旧 style 映射
    assert resolve_note_style(note_depth="brief", style="business") == ("decision", "brief")


def test_unknown_type_raises_value_error_with_chinese_message():
    with pytest.raises(ValueError) as exc:
        resolve_note_style(note_type="podcast")
    assert "不支持的笔记类型" in str(exc.value)
    assert "podcast" in str(exc.value)


def test_unknown_depth_raises_value_error_with_chinese_message():
    with pytest.raises(ValueError) as exc:
        resolve_note_style(note_depth="super_deep")
    assert "不支持的笔记深度" in str(exc.value)
    assert "super_deep" in str(exc.value)


def test_prompt_contains_type_skeleton_and_depth_modifier():
    note_type, note_depth = resolve_note_style(style="task_oriented")

    prompt = generate_base_prompt(
        title="如何做决策",
        segment_text="00:00 - 内容",
        tags=None,
        _format=["link"],
        extras="请突出风险",
        note_style_type=note_type,
        note_depth=note_depth,
    )

    assert NOTE_TYPE_SKELETONS["decision"] in prompt
    assert NOTE_DEPTH_MODIFIERS["brief"] in prompt
    # 用户格式与备注最后施加
    assert prompt.index("共享规则") < prompt.index("笔记类型：决策简报")
    assert prompt.index("笔记类型：决策简报") < prompt.index("深度要求：精简")
    assert prompt.index("深度要求：精简") < prompt.index("用户格式要求")
    assert prompt.index("用户格式要求") < prompt.index("请突出风险")


def test_old_client_style_only_still_builds_v2_prompt():
    """旧客户端不改代码：只传 style，也能映射成类型骨架 + 深度修饰。"""
    note_type, note_depth = resolve_note_style(style="xiaohongshu")

    prompt = generate_base_prompt(
        title="标题",
        segment_text="00:00 - 内容",
        tags="",
        style="xiaohongshu",
        note_style_type=note_type,
        note_depth=note_depth,
    )

    assert NOTE_TYPE_SKELETONS["article"] in prompt
    assert NOTE_DEPTH_MODIFIERS["brief"] in prompt


def test_depth_modifier_controls_limits():
    assert "300~600 字" in NOTE_DEPTH_MODIFIERS["brief"]
    assert "800~1800 字" in NOTE_DEPTH_MODIFIERS["standard"]
    assert "2000~4000 字" in NOTE_DEPTH_MODIFIERS["deep"]
    # 没有画面字段，截图上限的实际生效口径是 0 张，不再写 6 / 12 张这类无法兑现的数字
    for depth in ("brief", "standard", "deep"):
        assert "本轮生效上限 0 张" in NOTE_DEPTH_MODIFIERS[depth]
        assert "最多 6 张" not in NOTE_DEPTH_MODIFIERS[depth]
        assert "最多 12 张" not in NOTE_DEPTH_MODIFIERS[depth]


def _pristine_prompt_module():
    """从源码文件重新加载 prompt 模块。

    其他用例在 import 阶段就把 app.gpt.prompt.BASE_PROMPT 改成了空串，
    这里读源码副本，避免断言被测试间污染影响。
    """
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "app" / "gpt" / "prompt.py"
    spec = importlib.util.spec_from_file_location("prompt_v3_source", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_shared_rules_carry_prompt_v3_rules():
    """第二轮验证通过的规则必须落在共享规则里，而不是只存在于文档。"""
    base_prompt = _pristine_prompt_module().BASE_PROMPT

    assert "前 6 个字不得相同" in base_prompt
    assert "逐字直引" in base_prompt
    assert '> "原话" *Content-[mm:ss]*' in base_prompt
    assert "清单式支撑" in base_prompt
    assert "同名" in base_prompt and "限定语" in base_prompt
    assert "连续 20 个字相同" in base_prompt


def test_merge_prompt_forbids_padding_with_reused_content():
    merge_prompt = _pristine_prompt_module().MERGE_PROMPT

    assert "连续 20 个字相同" in merge_prompt
    assert "不得用已经写过的数字、例子或原句加长篇幅" in merge_prompt
    assert "编者注" in merge_prompt
    assert "限定语" in merge_prompt


def test_feature_flag_default_on_and_can_be_disabled(monkeypatch):
    monkeypatch.delenv("NOTE_STYLE_V2_ENABLED", raising=False)
    assert note_style_v2_enabled() is True

    monkeypatch.setenv("NOTE_STYLE_V2_ENABLED", "false")
    assert note_style_v2_enabled() is False

    monkeypatch.setenv("NOTE_STYLE_V2_ENABLED", "0")
    assert note_style_v2_enabled() is False


def test_flag_off_keeps_legacy_style_prompt(monkeypatch):
    """关闭 V2 时（note_type/depth 不传）仍走旧 style 路径。"""
    monkeypatch.setenv("NOTE_STYLE_V2_ENABLED", "false")

    prompt = generate_base_prompt(
        title="标题",
        segment_text="00:00 - 内容",
        tags="",
        style="minimal",
        _format=["link"],
    )

    assert "**精简信息**" in prompt
    assert "笔记类型：" not in prompt
    assert "深度要求：" not in prompt


def _api_payload(**overrides):
    payload = {
        "video_url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "platform": "bilibili",
        "quality": "medium",
        "model_name": "test-model",
        "provider_id": "p1",
        "format": ["link"],
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def note_client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(note_router.router, prefix="/api")
    return TestClient(app)


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("note_style_type", "podcast", "不支持的笔记类型"),
        ("note_depth", "super_deep", "不支持的笔记深度"),
    ],
)
def test_generate_note_rejects_unknown_style_with_400(note_client, field, value, expected):
    """未知类型/深度必须 400 + 中文 message，不能落成 500。"""
    response = note_client.post("/api/generate_note", json=_api_payload(**{field: value}))

    assert response.status_code == 400
    assert expected in response.json()["detail"]
    assert value in response.json()["detail"]


def test_v2_prompt_reaches_llm_without_extra_calls(monkeypatch):
    """P0 只改提示词拼装：一次分段仍然只调用一次 LLM。"""
    monkeypatch.setenv("LLM_COVERAGE_ENABLED", "0")

    class _Message:
        content = "# 笔记\n\n*Content-[00:00]"

    class _Choice:
        message = _Message()
        finish_reason = "stop"

    class _Response:
        choices = [_Choice()]

    gpt = UniversalGPT(object(), model="mock-model")
    calls = []

    def fake_create(messages):
        calls.append(messages)
        return _Response()

    monkeypatch.setattr(gpt, "_chat_completion_create", fake_create)

    source = GPTSource(
        segment=[TranscriptSegment(start=0, end=1, text="这是一段转写内容")],
        title="测试视频",
        tags=[],
        style="minimal",
        note_style_type="general",
        note_depth="brief",
    )
    markdown = gpt.summarize(source)

    assert markdown.startswith("# 笔记")
    assert len(calls) == 1
    prompt = calls[0][0]["content"]
    assert NOTE_TYPE_SKELETONS["general"] in prompt
    assert NOTE_DEPTH_MODIFIERS["brief"] in prompt

