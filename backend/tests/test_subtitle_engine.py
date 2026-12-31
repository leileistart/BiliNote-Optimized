"""FR-20 统一字幕引擎测试：刹车规则 / 缓存 / 元数据透出。"""

import json
import time
from types import SimpleNamespace

import pytest

from app.downloaders import subtitle_engine
from app.downloaders.bilibili_subtitle import BilibiliSubtitleFetcher
from app.models.transcriber_model import TranscriptResult, TranscriptSegment


def _seg(start: float, end: float, text: str) -> TranscriptSegment:
    return TranscriptSegment(start=start, end=end, text=text)


class TestRefineAiSegments:
    def _fetcher(self) -> BilibiliSubtitleFetcher:
        return BilibiliSubtitleFetcher(cookie="SESSDATA=abc")

    def test_tail_reached_stops_immediately(self):
        """末段结束时间 ≥ 时长 - 5s → 视为到片尾，0 轮补拉。"""
        f = self._fetcher()
        bodies = iter([{"body": [{"from": 700, "to": 712, "content": "再补一段"}]}])
        fetched = []

        def fake_fetch(url, referer=None, user_agent=None):
            fetched.append(url)
            return next(bodies, None)

        f._fetch_body = fake_fetch
        segments, rounds = f._refine_ai_segments(
            [_seg(690, 710, "接近结尾")],
            "https://aisubtitle.hdslb.com/x.json",
            "https://www.bilibili.com/video/BV1/",
            max_rounds=3,
            tail_margin_s=5,
            stop_on_no_new=True,
            duration=712,
        )
        assert rounds == 0
        assert len(fetched) == 0
        assert segments[0].text == "接近结尾"

    def test_refill_merges_and_counts_rounds(self):
        """首轮未到片尾 → 继续补拉；补到上限即停，段数合并、轮数如实计。"""
        f = self._fetcher()
        bodies = iter([
            {"body": [{"from": 600, "to": 640, "content": "第二批"}]},
            {"body": [{"from": 640, "to": 680, "content": "第三批"}]},
        ])

        def fake_fetch(url, referer=None, user_agent=None):
            return next(bodies, None)

        f._fetch_body = fake_fetch
        segments, rounds = f._refine_ai_segments(
            [_seg(0, 600, "第一段")],
            "https://aisubtitle.hdslb.com/x.json",
            "https://www.bilibili.com/video/BV1/",
            max_rounds=2,
            tail_margin_s=5,
            stop_on_no_new=True,
            duration=720,
        )
        assert rounds == 2
        assert [s.text for s in segments] == ["第一段", "第二批", "第三批"]

    def test_no_new_round_stops(self):
        """补拉一轮无新增段 → 立即停。"""
        f = self._fetcher()
        bodies = iter([
            {"body": [{"from": 600, "to": 640, "content": "重复段"}]},  # 与 initial 完全重复
        ])

        def fake_fetch(url, referer=None, user_agent=None):
            return next(bodies, None)

        f._fetch_body = fake_fetch
        initial = [_seg(0, 600, "第一段"), _seg(600, 640, "重复段")]
        segments, rounds = f._refine_ai_segments(
            initial,
            "https://aisubtitle.hdslb.com/x.json",
            "https://www.bilibili.com/video/BV1/",
            max_rounds=3,
            tail_margin_s=5,
            stop_on_no_new=True,
            duration=720,
        )
        assert rounds == 1
        assert len(segments) == 2

    def test_no_duration_uses_max_rounds(self):
        """拿不到时长时，只按轮数上限刹车。"""
        f = self._fetcher()
        counter = {"n": 0}

        def fake_fetch(url, referer=None, user_agent=None):
            counter["n"] += 1
            return {"body": [{"from": 100 * counter["n"], "to": 100 * counter["n"] + 10, "content": f"段{counter['n']}"}]}

        f._fetch_body = fake_fetch
        segments, rounds = f._refine_ai_segments(
            [],
            "https://aisubtitle.hdslb.com/x.json",
            "https://www.bilibili.com/video/BV1/",
            max_rounds=3,
            tail_margin_s=5,
            stop_on_no_new=False,
            duration=None,
        )
        assert rounds == 3
        assert len(segments) == 3


class TestSubtitleEngine:
    def test_downloader_path_and_cache_roundtrip(self, monkeypatch, tmp_path):
        """非 B 站平台走 downloader 适配器；结果写缓存；第二次命中缓存不调 downloader。"""
        monkeypatch.setattr(subtitle_engine, "_CACHE_ROOT", tmp_path / "cache")

        calls = {"n": 0}

        def fake_download(url):
            calls["n"] += 1
            return TranscriptResult(
                language="zh",
                full_text="你好 世界",
                segments=[TranscriptSegment(start=0, end=1, text="你好"), TranscriptSegment(start=1, end=2, text="世界")],
                raw={"source": "stub"},
            )

        stub = SimpleNamespace(download_subtitles=fake_download)
        outcome = subtitle_engine.resolve_subtitle("douyin", "https://www.douyin.com/video/7441234567890123456", downloader=stub)
        assert outcome.ok
        assert outcome.source == "douyin_subtitle"
        assert outcome.cached is False
        assert outcome.meta()["segments"] == 2

        outcome2 = subtitle_engine.resolve_subtitle("douyin", "https://www.douyin.com/video/7441234567890123456", downloader=stub)
        assert outcome2.cached is True
        assert calls["n"] == 1
        assert outcome2.meta()["segments"] == 2

    def test_fresh_bypasses_cache(self, monkeypatch, tmp_path):
        """fresh=True 绕过缓存并重新拉取。"""
        monkeypatch.setattr(subtitle_engine, "_CACHE_ROOT", tmp_path / "cache")
        calls = {"n": 0}

        def fake_download(url):
            calls["n"] += 1
            return TranscriptResult(language="zh", full_text="x", segments=[TranscriptSegment(0, 1, "x")])

        stub = SimpleNamespace(download_subtitles=fake_download)
        subtitle_engine.resolve_subtitle("douyin", "https://www.douyin.com/video/999", downloader=stub)
        outcome = subtitle_engine.resolve_subtitle(
            "douyin", "https://www.douyin.com/video/999", fresh=True, downloader=stub
        )
        assert calls["n"] == 2
        assert outcome.cached is False

    def test_cache_expires(self, monkeypatch, tmp_path):
        """缓存超过 TTL 后重新拉取。"""
        monkeypatch.setattr(subtitle_engine, "_CACHE_ROOT", tmp_path / "cache")
        calls = {"n": 0}

        def fake_download(url):
            calls["n"] += 1
            return TranscriptResult(language="zh", full_text="x", segments=[TranscriptSegment(0, 1, "x")])

        stub = SimpleNamespace(download_subtitles=fake_download)
        subtitle_engine.resolve_subtitle("douyin", "https://www.douyin.com/video/42", downloader=stub)
        # 把缓存时间改到 25 小时前
        cache_file = subtitle_engine._cache_path("douyin", "42")
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
        payload["created_at"] = time.time() - 25 * 3600
        cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        outcome = subtitle_engine.resolve_subtitle("douyin", "https://www.douyin.com/video/42", downloader=stub)
        assert calls["n"] == 2
        assert outcome.cached is False

    def test_atomic_write_no_tmp_leftover(self, monkeypatch, tmp_path):
        """缓存写入后不留 .tmp 残留。"""
        monkeypatch.setattr(subtitle_engine, "_CACHE_ROOT", tmp_path / "cache")

        def fake_download(url):
            return TranscriptResult(language="zh", full_text="x", segments=[TranscriptSegment(0, 1, "x")])

        subtitle_engine.resolve_subtitle(
            "douyin", "https://www.douyin.com/video/7441234567890123457", downloader=SimpleNamespace(download_subtitles=fake_download)
        )
        cache_dir = tmp_path / "cache" / "douyin"
        files = [p.name for p in cache_dir.iterdir()]
        assert len(files) == 1
        assert files[0].endswith(".json")

    def test_downloader_failure_returns_reason(self, monkeypatch, tmp_path):
        """下载器抛异常时返回未命中 + 结构化原因，不向上抛。"""
        monkeypatch.setattr(subtitle_engine, "_CACHE_ROOT", tmp_path / "cache")

        def boom(url):
            raise RuntimeError("network down")

        outcome = subtitle_engine.resolve_subtitle(
            "douyin", "https://www.douyin.com/video/7", downloader=SimpleNamespace(download_subtitles=boom)
        )
        assert not outcome.ok
        assert outcome.reason_code == "download_subtitles_failed"


class TestFetchSubtitlesCompat:
    def test_fetch_subtitles_legacy_signature(self, monkeypatch):
        """旧签名 fetch_subtitles(url) 仍然可用（tests/test_bilibili_subtitle.py 兼容）。"""
        f = BilibiliSubtitleFetcher(cookie="SESSDATA=abc")
        track = {"lan": "ai-zh", "ai_type": 1, "subtitle_url": "https://aisubtitle.hdslb.com/x.json"}
        body = {"body": [{"from": 0, "to": 2, "content": "hello"}, {"from": 2, "to": 4, "content": "world"}]}
        monkeypatch.setattr(f, "_get_cid", lambda bvid, p=None: 111)
        monkeypatch.setattr(f, "_list_subtitles", lambda bvid, cid: [track])
        monkeypatch.setattr(f, "_fetch_body", lambda url, referer=None, user_agent=None: body)
        monkeypatch.setattr(subtitle_engine.time, "sleep", lambda s: None)

        result = f.fetch_subtitles("https://www.bilibili.com/video/BV1xx")
        assert result is not None
        assert len(result.segments) == 2

    def test_ex_meta_reports_source_and_rounds(self, monkeypatch):
        from types import SimpleNamespace

        from app.downloaders import bilibili_subtitle

        f = BilibiliSubtitleFetcher(cookie="SESSDATA=abc")
        track = {"lan": "ai-zh", "ai_type": 1, "subtitle_url": "https://aisubtitle.hdslb.com/x.json"}
        # 首轮给 1 段（未到片尾），补拉 1 轮给重复段（无新增 → 停）
        bodies = iter([
            {"body": [{"from": 0, "to": 2, "content": "hello"}]},
            {"body": [{"from": 0, "to": 2, "content": "hello"}]},
        ])
        monkeypatch.setattr(f, "_get_cid", lambda bvid, p=None: 111)
        monkeypatch.setattr(f, "_list_subtitles", lambda bvid, cid: [track])
        monkeypatch.setattr(f, "_fetch_body", lambda url, referer=None, user_agent=None: next(bodies, None))
        # 只替换本模块引用的 time，不污染全局 time.sleep
        monkeypatch.setattr(
            bilibili_subtitle, "time",
            SimpleNamespace(sleep=lambda s: None, monotonic=__import__("time").monotonic),
        )

        result, meta = f.fetch_subtitles_ex(
            "https://www.bilibili.com/video/BV1xx", duration=600, max_rounds=3
        )
        assert result is not None
        assert meta["source"] == "bilibili_ai"
        assert meta["rounds"] == 1
        assert "elapsed_ms" in meta
