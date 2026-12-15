"""小红书链接解析 / 预检 / 图文解析的离线测试。

全部打桩：不联网、不写真实 Cookie、不调用 yt-dlp。
"""
import importlib.util
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOTE_ID = "65f0a1b2c3d4e5f60718293a"


def _load_module(name, relative_path):
    module_path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{name} module spec not found")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


url_parser = _load_module("url_parser_xhs", pathlib.Path("app") / "utils" / "url_parser.py")
validator = _load_module(
    "video_url_validator_xhs", pathlib.Path("app") / "validators" / "video_url_validator.py"
)

from app.downloaders import xiaohongshu_downloader as xhs_module  # noqa: E402
from app.downloaders.xiaohongshu_helper import preflight as preflight_module  # noqa: E402
from app.enmus.error_code import TaskErrorCode  # noqa: E402


class _Response:
    def __init__(self, url, text="", status_code=200):
        self.url = url
        self.text = text
        self.status_code = status_code


class _Session:
    def __init__(self, response):
        self.response = response
        self.calls = 0

    def get(self, *args, **kwargs):
        self.calls += 1
        return self.response


def _note_html(images=2, note_type="normal", desc="第一行\n第二行"):
    state = {
        "note": {
            "noteDetailMap": {
                NOTE_ID: {
                    "note": {
                        "noteId": NOTE_ID,
                        "title": "一篇图文笔记",
                        "desc": desc,
                        "type": note_type,
                        "imageList": [
                            {"urlDefault": f"https://sns-img.xhscdn.com/{i}.jpg"}
                            for i in range(images)
                        ],
                    }
                }
            }
        }
    }
    return (
        "<html><body><script>window.__INITIAL_STATE__="
        + json.dumps(state, ensure_ascii=False)
        + ";</script></body></html>"
    )


# ---------------- 链接识别 / 短链 ----------------


def test_detect_platform_xiaohongshu():
    assert url_parser.detect_platform(f"https://www.xiaohongshu.com/explore/{NOTE_ID}") == "xiaohongshu"
    assert url_parser.detect_platform("https://xhslink.com/a/abcdef") == "xiaohongshu"
    assert url_parser.detect_platform("https://xhslink.cn/a/abcdef") == "xiaohongshu"
    assert url_parser.detect_platform("https://example.com/explore/abc") is None


def test_extract_note_id_from_supported_shapes():
    cases = [
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=AB",
        f"https://www.xiaohongshu.com/discovery/item/{NOTE_ID}",
        f"https://www.xiaohongshu.com/user/profile/5f0a/{NOTE_ID}",
    ]
    for url in cases:
        assert url_parser.extract_xiaohongshu_note_id(url) == NOTE_ID


def test_resolve_short_url_keeps_xsec_token_and_source(monkeypatch):
    final = (
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}"
        "?xsec_token=FINAL_TOKEN&xsec_source=pc_feed"
    )
    monkeypatch.setattr(url_parser.requests, "get", lambda *a, **k: _Response(final))

    resolved = url_parser.resolve_short_url(
        "https://xhslink.com/a/abc?xsec_token=SHORT_TOKEN&xsec_source=pc_share"
    )

    assert "xsec_token=FINAL_TOKEN" in resolved
    assert "xsec_source=pc_feed" in resolved


def test_resolve_short_url_fills_missing_xsec_token(monkeypatch):
    final = f"https://www.xiaohongshu.com/explore/{NOTE_ID}"
    monkeypatch.setattr(url_parser.requests, "get", lambda *a, **k: _Response(final))

    resolved = url_parser.resolve_short_url(
        "https://xhslink.com/a/abc?xsec_token=SHORT_TOKEN&xsec_source=pc_share"
    )

    assert "xsec_token=SHORT_TOKEN" in resolved
    assert "xsec_source=pc_share" in resolved


def test_extract_note_id_through_short_link(monkeypatch):
    final = f"https://www.xiaohongshu.com/explore/{NOTE_ID}?xsec_token=TOKEN"
    monkeypatch.setattr(url_parser.requests, "get", lambda *a, **k: _Response(final))

    assert url_parser.extract_xiaohongshu_note_id("https://xhslink.com/a/abcdef") == NOTE_ID
    assert url_parser.extract_video_id("https://xhslink.com/a/abcdef", "xiaohongshu") == NOTE_ID


def test_whitelist_accepts_xhs_links():
    assert validator.is_supported_video_url(f"https://www.xiaohongshu.com/explore/{NOTE_ID}")
    assert validator.is_supported_video_url("https://xhslink.com/a/abcdef")
    assert validator.is_supported_video_url("https://xhslink.cn/a/abcdef")
    assert not validator.is_supported_video_url("https://www.xiaohongshu.com/user/profile/abc")


# ---------------- 下载前预检 ----------------


def test_preflight_returns_xhs_cookie_required_before_any_request():
    session = _Session(_Response("https://www.xiaohongshu.com/explore/x"))
    with pytest.raises(preflight_module.XhsPreflightError) as exc:
        preflight_module.preflight(f"https://www.xiaohongshu.com/explore/{NOTE_ID}", None, session=session)

    assert exc.value.task_error_code == TaskErrorCode.XHS_COOKIE_REQUIRED
    assert session.calls == 0  # 未配置 Cookie 不应该发任何请求


def test_preflight_returns_xhs_risk_control_on_redirect():
    page = _Response(
        "https://www.xiaohongshu.com/404?error_code=300031&error_msg=risk",
        "<html>404</html>",
    )
    with pytest.raises(preflight_module.XhsPreflightError) as exc:
        preflight_module.preflight(
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}", "a=b", session=_Session(page)
        )

    assert exc.value.task_error_code == TaskErrorCode.XHS_RISK_CONTROL


def test_preflight_returns_xhs_cookie_expired_by_empty_note_map():
    page = _Response(
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}",
        '<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{}}}</script>',
    )
    with pytest.raises(preflight_module.XhsPreflightError) as exc:
        preflight_module.preflight(
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}", "a=b", session=_Session(page)
        )

    assert exc.value.task_error_code == TaskErrorCode.XHS_COOKIE_EXPIRED


def test_preflight_passes_with_valid_page():
    page = _Response(
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}",
        '<script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{"x":{"note":{}}}}}</script>',
    )
    final_url = preflight_module.preflight(
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}", "a=b", session=_Session(page)
    )
    assert final_url == page.url


# ---------------- 图文解析 ----------------


def _downloader():
    # 直接构造实例：不触发任何网络请求
    return xhs_module.XiaohongshuDownloader()


def test_build_image_source_parses_and_truncates(monkeypatch):
    monkeypatch.setattr(
        xhs_module, "fetch_note_page", lambda url, cookie, **kwargs: (url, _note_html(images=12))
    )
    monkeypatch.setattr(xhs_module, "XHS_MAX_IMAGES", 9)

    source = _downloader().build_image_source(
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}", explicit=True
    )

    assert source is not None
    assert source.media_type == "images"
    assert source.video_id == NOTE_ID
    assert source.title == "一篇图文笔记"
    assert len(source.images) == 9
    assert source.raw_info["images_truncated"] == 3
    assert source.raw_info["description"].startswith("第一行")


def test_build_image_source_returns_none_for_video_note_in_auto_mode(monkeypatch):
    monkeypatch.setattr(
        xhs_module,
        "fetch_note_page",
        lambda url, cookie, **kwargs: (url, _note_html(images=1, note_type="video")),
    )

    assert _downloader().build_image_source(
        f"https://www.xiaohongshu.com/explore/{NOTE_ID}", explicit=False
    ) is None


def test_build_image_source_video_note_in_explicit_mode_fails(monkeypatch):
    monkeypatch.setattr(
        xhs_module,
        "fetch_note_page",
        lambda url, cookie, **kwargs: (url, _note_html(images=1, note_type="video")),
    )

    with pytest.raises(xhs_module.XiaohongshuDownloadError) as exc:
        _downloader().build_image_source(
            f"https://www.xiaohongshu.com/explore/{NOTE_ID}", explicit=True
        )
    assert exc.value.task_error_code == TaskErrorCode.XHS_PARSE_FAILED
