"""Cookie 元数据接口：只回配置状态，不回明文。"""

import json

from app.services.cookie_manager import CookieConfigManager


def test_meta_returns_status_without_plaintext(tmp_path):
    path = tmp_path / "downloader.json"
    mgr = CookieConfigManager(str(path))
    mgr.set("bilibili", "SESSDATA=secret-value; bili_jct=token-value")

    meta = mgr.meta("bilibili", ["SESSDATA"])
    assert meta["platform"] == "bilibili"
    assert meta["configured"] is True
    assert meta["entry_count"] == 2
    assert meta["required_fields"] == ["SESSDATA"]
    assert meta["missing_required"] == []
    assert meta["updated_at"]
    serialized = json.dumps(meta, ensure_ascii=False)
    assert "secret-value" not in serialized
    assert "token-value" not in serialized
    assert "cookie" not in meta


def test_meta_handles_missing_required_and_clear(tmp_path):
    mgr = CookieConfigManager(str(tmp_path / "downloader.json"))
    mgr.set("bilibili", "bili_jct=only")
    meta = mgr.meta("bilibili", ["SESSDATA"])
    assert meta["configured"] is True
    assert meta["missing_required"] == ["SESSDATA"]

    mgr.set("bilibili", "")
    cleared = mgr.meta("bilibili", ["SESSDATA"])
    assert cleared["configured"] is False
    assert cleared["entry_count"] == 0
    assert cleared["missing_required"] == ["SESSDATA"]


def test_meta_compatible_with_legacy_string_entry(tmp_path):
    path = tmp_path / "downloader.json"
    path.write_text(json.dumps({"bilibili": "SESSDATA=legacy"}), encoding="utf-8")
    mgr = CookieConfigManager(str(path))
    meta = mgr.meta("bilibili", ["SESSDATA"])
    assert meta["configured"] is True
    assert meta["entry_count"] == 1
    assert meta["missing_required"] == []
    assert meta["updated_at"] is None
