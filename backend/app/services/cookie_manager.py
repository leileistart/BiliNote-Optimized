import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


class CookieConfigManager:
    def __init__(self, filepath: str = "config/downloader.json"):
        self.path = Path(filepath)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({})

    def _read(self) -> Dict[str, Dict[str, str]]:
        try:
            with self.path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _write(self, data: Dict[str, Dict[str, str]]):
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def get(self, platform: str) -> Optional[str]:
        data = self._read()
        return data.get(platform, {}).get("cookie")

    def set(self, platform: str, cookie: str):
        data = self._read()
        entry = data.get(platform)
        if not isinstance(entry, dict):
            entry = {}
        entry["cookie"] = cookie
        entry["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        data[platform] = entry
        self._write(data)

    def meta(self, platform: str, required_fields: Optional[List[str]] = None) -> Dict[str, Any]:
        """只返回配置状态元数据，绝不回传 Cookie 值。

        兼容旧版直接存字符串 `{"platform": "cookie_str"}` 的配置格式。
        """
        data = self._read()
        raw_entry = data.get(platform)
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        raw = raw_entry.get("cookie") if isinstance(raw_entry, dict) else raw_entry
        if not isinstance(raw, str):
            raw = ""
        pairs = [p.strip() for p in raw.split(";") if p.strip()]
        names = {p.split("=", 1)[0].strip() for p in pairs if "=" in p}
        required = list(required_fields or [])
        return {
            "platform": platform,
            "configured": bool(pairs),
            "entry_count": len(pairs),
            "required_fields": required,
            "missing_required": [name for name in required if name not in names],
            "updated_at": entry.get("updated_at") if isinstance(entry, dict) else None,
        }

    def delete(self, platform: str):
        data = self._read()
        if platform in data:
            del data[platform]
            self._write(data)

    def list_all(self) -> Dict[str, str]:
        data = self._read()
        return {k: v.get("cookie", "") for k, v in data.items()}

    def exists(self, platform: str) -> bool:
        return self.get(platform) is not None
