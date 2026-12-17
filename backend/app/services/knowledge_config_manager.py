"""知识库配置管理：默认值、校验与持久化。

配置只有一行（knowledge_config id=1）。校验失败统一抛 KnowledgeConfigError，
message 是可直接展示给用户的中文文案。
"""

import re
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.db import knowledge_dao
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_TARGET_FOLDER = "BiliNote/Inbox"
DEFAULT_DAILY_BRIEF_TIME = "21:30"
DEFAULT_WEEKLY_REVIEW_TIME = "20:00"
DEFAULT_WEEKLY_REVIEW_DAY = 6  # 周日

WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

_TIME_PATTERN = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class KnowledgeConfigError(ValueError):
    """配置非法；message 为中文提示。"""


def _normalize_time(value: Any, field_label: str) -> str:
    text = str(value or "").strip()
    match = _TIME_PATTERN.match(text)
    if not match:
        raise KnowledgeConfigError(f"{field_label}格式应为 HH:MM（24 小时制），例如 {DEFAULT_DAILY_BRIEF_TIME}")
    hour, minute = int(match.group(1)), int(match.group(2))
    return f"{hour:02d}:{minute:02d}"


def _normalize_folder(value: Any) -> str:
    raw = str(value or "").replace("\\", "/").strip()
    if not raw:
        return DEFAULT_TARGET_FOLDER
    if re.match(r"^[A-Za-z]:", raw) or raw.startswith("/"):
        raise KnowledgeConfigError("目标文件夹必须是 vault 内的相对路径，不能填绝对路径")
    parts = [p for p in raw.strip("/").split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise KnowledgeConfigError("目标文件夹不能包含「..」，请填写 vault 内的相对路径")
    return "/".join(parts) or DEFAULT_TARGET_FOLDER


def _normalize_weekday(value: Any) -> int:
    try:
        day = int(value)
    except (TypeError, ValueError):
        raise KnowledgeConfigError("每周回顾的星期取值必须是 0（周一）到 6（周日）")
    if day < 0 or day > 6:
        raise KnowledgeConfigError("每周回顾的星期取值必须是 0（周一）到 6（周日）")
    return day


def _normalize_webhook_url(value: Any) -> str:
    text = str(value or "").strip()
    if text and not (text.startswith("http://") or text.startswith("https://")):
        raise KnowledgeConfigError("webhook 地址必须以 http:// 或 https:// 开头")
    return text


def validate_vault_path(raw_path: Any) -> Path:
    """校验 vault 路径存在、是目录且可写；失败抛中文 KnowledgeConfigError。"""
    text = str(raw_path or "").strip()
    if not text:
        raise KnowledgeConfigError(
            "还没有配置知识库目录，去「设置 → 知识库」填一下 Obsidian vault 路径"
        )
    path = Path(text).expanduser()
    if not path.exists():
        raise KnowledgeConfigError(f"Obsidian vault 路径不存在：{text}")
    if not path.is_dir():
        raise KnowledgeConfigError(f"Obsidian vault 路径不是文件夹：{text}")
    # 不使用 os.access 单独判断：root / 只读挂载等场景下它可能给出错误结论，
    # 真实写一个临时文件最能代表后续导出时的情况。
    try:
        with tempfile.NamedTemporaryFile(dir=str(path), prefix=".bilinote_write_test_", delete=True):
            pass
    except OSError as e:
        raise KnowledgeConfigError(f"Obsidian vault 路径不可写：{text}（请检查目录权限，{e.strerror or e}）")
    return path


class KnowledgeConfigManager:
    """知识库配置的读写入口。db 为空时使用全局 SQLite 会话。"""

    def get_config(self, db: Optional[Session] = None) -> Dict[str, Any]:
        row = knowledge_dao.get_config_row(db=db)
        data = knowledge_dao.config_to_dict(row)
        data["weekly_review_day_label"] = WEEKDAY_LABELS[data["weekly_review_day"]]
        return data

    def update_config(self, values: Dict[str, Any], db: Optional[Session] = None) -> Dict[str, Any]:
        current = self.get_config(db=db)
        merged = dict(current)
        changes: Dict[str, Any] = {}

        if "vault_path" in values:
            vault_path = str(values.get("vault_path") or "").strip()
            if vault_path:
                validate_vault_path(vault_path)
                # 保存规范化后的绝对路径，避免相对路径随后端 cwd 漂移
                vault_path = str(Path(vault_path).expanduser().resolve())
            merged["vault_path"] = vault_path
            changes["vault_path"] = vault_path

        if "target_folder" in values:
            folder = _normalize_folder(values.get("target_folder"))
            merged["target_folder"] = folder
            changes["target_folder"] = folder

        if "daily_brief_time" in values:
            daily = _normalize_time(values.get("daily_brief_time"), "每日简报时间")
            merged["daily_brief_time"] = daily
            changes["daily_brief_time"] = daily

        if "weekly_review_time" in values:
            weekly = _normalize_time(values.get("weekly_review_time"), "每周回顾时间")
            merged["weekly_review_time"] = weekly
            changes["weekly_review_time"] = weekly

        if "weekly_review_day" in values:
            day = _normalize_weekday(values.get("weekly_review_day"))
            merged["weekly_review_day"] = day
            changes["weekly_review_day"] = day

        if "webhook_url" in values:
            url = _normalize_webhook_url(values.get("webhook_url"))
            merged["webhook_url"] = url
            changes["webhook_url"] = url

        for flag in ("auto_export", "webhook_enabled", "enabled"):
            if flag in values:
                merged[flag] = bool(values.get(flag))
                changes[flag] = merged[flag]

        # 跨字段约束：本次「开启」知识库 / 自动导出 / webhook 时才强制校验前置条件。
        # 不在本次改动范围内的开关不重复校验，避免 vault 被移走后连关掉自动导出都失败。
        enabling = (
            ("enabled" in changes and changes["enabled"])
            or ("auto_export" in changes and changes["auto_export"])
        )
        if enabling:
            if not merged["vault_path"]:
                raise KnowledgeConfigError("启用知识库或自动导出前，请先填写 Obsidian vault 路径")
            if "vault_path" not in changes:
                validate_vault_path(merged["vault_path"])
        if merged["webhook_enabled"] and not merged["webhook_url"]:
            raise KnowledgeConfigError("已开启导出 webhook，请填写回调地址")

        if changes:
            knowledge_dao.update_config_row(changes, db=db)

        result = self.get_config(db=db)
        result["weekly_review_day_label"] = WEEKDAY_LABELS[result["weekly_review_day"]]
        return result

    @staticmethod
    def resolve_vault_path(config: Dict[str, Any]) -> Path:
        """导出前取 vault 路径，并再校验一次（配置保存后目录可能被移动/改权限）。"""
        return validate_vault_path(config.get("vault_path"))

    @staticmethod
    def test_config(vault_path: Any, target_folder: Any = None) -> Dict[str, Any]:
        """只校验不保存：给设置页「测试路径」用，返回 {ok, message}。"""
        try:
            path = validate_vault_path(vault_path)
            folder = _normalize_folder(target_folder)
        except KnowledgeConfigError as e:
            return {"ok": False, "message": str(e)}
        except Exception as e:
            return {"ok": False, "message": f"路径校验失败：{e}"}
        return {
            "ok": True,
            "message": f"路径可用：{path}（目标文件夹：{folder}）",
        }


knowledge_config_manager = KnowledgeConfigManager()
