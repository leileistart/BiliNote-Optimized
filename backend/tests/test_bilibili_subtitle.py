"""B 站字幕抓取离线测试（mock requests，不依赖外网 / Cookie）。

覆盖需求里的四种情况：
1. 人工字幕（subtitle.subtitles）
2. AI 字幕 JSON（ai_subtitle 字段 / aisubtitle.hdslb.com）
3. 需要登录才返回字幕（未配置 Cookie）
4. 视频确实没有字幕

另外断言 player/wbi/v2 请求带上了 WBI 签名参数（wts / w_rid）。
"""

from typing import Any, Dict, List, Optional, Tuple

import pytest

from app.downloaders import bilibili_subtitle as subtitle_module
from app.downloaders.bilibili_subtitle import BilibiliSubtitleFetcher

VIDEO_URL = "https://www.bilibili.com/video/BV1xx411c7mD"


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


WBI_PAYLOAD = {
    "code": 0,
    "data": {
        "wbi_img": {
            "img_url": "https://i0.hdslb.com/bfs/wbi/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.png",
            "sub_url": "https://i0.hdslb.com/bfs/wbi/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb.png",
        }
    },
}

VIEW_PAYLOAD = {"code": 0, "data": {"cid": 123456, "pages": [{"cid": 123456}]}}


def _install_fake_get(
    monkeypatch: pytest.MonkeyPatch,
    *,
    player: Dict[str, Any],
    body: Optional[Dict[str, Any]] = None,
    nav: Optional[Dict[str, Any]] = None,
) -> List[Tuple[str, Dict[str, Any], Dict[str, str]]]:
    calls: List[Tuple[str, Dict[str, Any], Dict[str, str]]] = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, dict(params or {}), dict(headers or {})))
        if "web-interface/nav" in url:
            return FakeResponse(nav if nav is not None else WBI_PAYLOAD)
        if "web-interface/view" in url:
            return FakeResponse(VIEW_PAYLOAD)
        if "player/wbi/v2" in url:
            return FakeResponse(player)
        if "manual.json" in url or "ai.json" in url:
            return FakeResponse(body if body is not None else {
                "body": [
                    {"from": 0.0, "to": 1.5, "content": "第一句"},
                    {"from": 1.5, "to": 3.0, "content": "第二句"},
                ]
            })
        raise AssertionError(f"未预期的请求：{url}")

    monkeypatch.setattr(subtitle_module.requests, "get", fake_get)
    return calls


def _player_calls(calls) -> list:
    return [item for item in calls if "player/wbi/v2" in item[0]]


def test_manual_subtitle_is_parsed(monkeypatch):
    player = {
        "code": 0,
        "data": {
            "need_login_subtitle": False,
            "subtitle": {
                "subtitles": [
                    {
                        "lan": "zh-CN",
                        "lan_doc": "中文（中国）",
                        "type": 0,
                        "subtitle_url": "//subtitle.hdslb.com/bfs/subtitle/manual.json",
                    }
                ]
            },
        },
    }
    calls = _install_fake_get(monkeypatch, player=player)

    result = BilibiliSubtitleFetcher(cookie="SESSDATA=abc").fetch_subtitles(VIDEO_URL)

    assert result is not None
    assert result.language == "zh-CN"
    assert [seg.text for seg in result.segments] == ["第一句", "第二句"]
    assert result.raw["track_type"] == "manual"
    player_call = _player_calls(calls)[0]
    # WBI 签名：player/wbi/v2 必须带 wts + w_rid
    assert "wts" in player_call[1] and "w_rid" in player_call[1]
    assert len(player_call[1]["w_rid"]) == 32


def test_ai_subtitle_json_is_parsed(monkeypatch):
    player = {
        "code": 0,
        "data": {
            "need_login_subtitle": False,
            "subtitle": {
                "subtitles": [],
                # 新版接口可能把 AI 字幕单独放在 ai_subtitle
                "ai_subtitle": {
                    "lan": "ai-zh",
                    "lan_doc": "中文（自动生成）",
                    "ai_type": 1,
                    "subtitle_url": "//aisubtitle.hdslb.com/bfs/ai_subtitle/prod/ai.json",
                },
            },
        },
    }
    _install_fake_get(monkeypatch, player=player)

    result = BilibiliSubtitleFetcher(cookie="SESSDATA=abc").fetch_subtitles(VIDEO_URL)

    assert result is not None
    assert result.language == "ai-zh"
    assert len(result.segments) == 2
    assert result.raw["track_type"] == "ai"
    assert result.raw["ai_type"] == 1


def test_ai_subtitle_inside_subtitles_is_parsed(monkeypatch):
    """兼容 AI 字幕仍挂在 subtitles 数组里的旧结构。"""
    player = {
        "code": 0,
        "data": {
            "subtitle": {
                "subtitles": [
                    {
                        "lan": "ai-zh",
                        "ai_type": 1,
                        "subtitle_url": "//aisubtitle.hdslb.com/bfs/ai_subtitle/prod/ai.json",
                    }
                ]
            }
        },
    }
    _install_fake_get(monkeypatch, player=player)

    result = BilibiliSubtitleFetcher(cookie="SESSDATA=abc").fetch_subtitles(VIDEO_URL)

    assert result is not None
    assert result.raw["track_type"] == "ai"
    assert result.segments[0].text == "第一句"


def test_login_required_when_cookie_missing(monkeypatch):
    player = {
        "code": 0,
        "data": {
            "need_login_subtitle": True,
            "subtitle": {"subtitles": []},
        },
    }
    _install_fake_get(monkeypatch, player=player)

    fetcher = BilibiliSubtitleFetcher(cookie="")
    result = fetcher.fetch_subtitles(VIDEO_URL)

    assert result is None
    assert fetcher.last_reason_code == "login_required"
    assert "登录" in fetcher.last_reason
    assert "SESSDATA" in fetcher.last_reason


def test_login_expired_when_cookie_present_but_still_empty(monkeypatch):
    player = {
        "code": 0,
        "data": {"need_login_subtitle": True, "subtitle": {"subtitles": []}},
    }
    _install_fake_get(monkeypatch, player=player)

    fetcher = BilibiliSubtitleFetcher(cookie="SESSDATA=expired")
    assert fetcher.fetch_subtitles(VIDEO_URL) is None
    assert fetcher.last_reason_code == "login_expired"
    assert "过期" in fetcher.last_reason


def test_video_without_subtitle_reports_no_subtitle(monkeypatch):
    player = {
        "code": 0,
        "data": {"need_login_subtitle": False, "subtitle": {"subtitles": []}},
    }
    _install_fake_get(monkeypatch, player=player)

    fetcher = BilibiliSubtitleFetcher(cookie="SESSDATA=abc")
    assert fetcher.fetch_subtitles(VIDEO_URL) is None
    assert fetcher.last_reason_code == "no_subtitle"
    assert "没有人工/AI 字幕" in fetcher.last_reason


def test_missing_subtitle_object_reports_structure_changed(monkeypatch):
    """接口结构变更（data 里没有 subtitle）要单独给出原因，而不是笼统说无字幕。"""
    player = {"code": 0, "data": {"need_login_subtitle": False}}
    _install_fake_get(monkeypatch, player=player)

    fetcher = BilibiliSubtitleFetcher(cookie="SESSDATA=abc")
    assert fetcher.fetch_subtitles(VIDEO_URL) is None
    assert fetcher.last_reason_code == "response_structure_changed"
    assert "结构变更" in fetcher.last_reason


def test_player_api_error_is_reported(monkeypatch):
    player = {"code": -403, "message": "访问权限不足", "data": None}
    _install_fake_get(monkeypatch, player=player)

    fetcher = BilibiliSubtitleFetcher(cookie="SESSDATA=abc")
    assert fetcher.fetch_subtitles(VIDEO_URL) is None
    assert fetcher.last_reason_code == "player_api_forbidden"
    assert "-403" in fetcher.last_reason


def test_wbi_sign_falls_back_when_nav_has_no_keys(monkeypatch):
    player = {
        "code": 0,
        "data": {
            "subtitle": {
                "subtitles": [
                    {
                        "lan": "zh-CN",
                        "subtitle_url": "//subtitle.hdslb.com/bfs/subtitle/manual.json",
                    }
                ]
            }
        },
    }
    calls = _install_fake_get(
        monkeypatch,
        player=player,
        nav={"code": -101, "data": {}},
    )

    result = BilibiliSubtitleFetcher(cookie="SESSDATA=abc").fetch_subtitles(VIDEO_URL)

    assert result is not None
    # 拿不到密钥时仍要发出请求（不因签名失败直接放弃），只是没有 w_rid
    player_params = _player_calls(calls)[0][1]
    assert "w_rid" not in player_params


def test_wbi_412_falls_back_to_legacy_player_and_merges_ai_segments(monkeypatch):
    """WBI player 遭风控 -412 时，自动回退 /x/player/v2 并合并分批 AI 字幕。"""
    legacy_player = {
        "code": 0,
        "data": {
            "need_login_subtitle": False,
            "subtitle": {
                "subtitles": [
                    {
                        "lan": "ai-zh",
                        "ai_type": 1,
                        "subtitle_url": "//aisubtitle.hdslb.com/bfs/ai_subtitle/ai.json",
                    }
                ]
            },
        },
    }
    calls: List[Tuple[str, Dict[str, Any], Dict[str, str]]] = []

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, dict(params or {}), dict(headers or {})))
        if "web-interface/nav" in url:
            return FakeResponse(WBI_PAYLOAD)
        if "web-interface/view" in url:
            return FakeResponse(VIEW_PAYLOAD)
        if "player/wbi/v2" in url:
            return FakeResponse({"code": -412, "message": "request was banned", "data": None})
        if "player/v2" in url:
            return FakeResponse(legacy_player)
        if "ai.json" in url:
            # 模拟 B 站分批下发：每次只返回部分片段
            nth = sum(1 for item in calls if "ai.json" in item[0])
            if nth == 1:
                return FakeResponse({"body": [{"from": 0.0, "to": 1.0, "content": "第一句"}]})
            if nth == 2:
                return FakeResponse({"body": [
                    {"from": 0.0, "to": 1.0, "content": "第一句"},
                    {"from": 1.0, "to": 2.0, "content": "第二句"},
                ]})
            return FakeResponse({"body": [{"from": 0.0, "to": 1.0, "content": "第一句"}]})
        raise AssertionError(f"未预期的请求：{url}")

    monkeypatch.setattr(subtitle_module.requests, "get", fake_get)
    result = BilibiliSubtitleFetcher(cookie="SESSDATA=abc").fetch_subtitles(VIDEO_URL)

    assert result is not None
    assert [seg.text for seg in result.segments] == ["第一句", "第二句"]
    assert result.raw["player_api"] == "legacy"
    assert any("player/v2" in item[0] for item in calls)
