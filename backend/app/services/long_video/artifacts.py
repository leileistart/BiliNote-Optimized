"""任务 artifacts 目录读写。

目录结构（NOTE_OUTPUT_DIR/artifacts/<task_id>/）：
  manifest.json        运行状态、签名、失败章节、调用次数
  transcript.json      转写快照，供工作台复用
  outline.json         章节提纲（含覆盖校验所需的时间轴）
  cards/chapter_XX.json 每章要点卡（断点续跑的最小粒度）
  threads.json         全局主线
  composition.json     一句话结论 / 看点 / 可执行清单
  bodies/chapter_XX.md 精细档的章节正文
  note.md              最终七段式成稿
  qa.json              覆盖率 / 结构 / 时间戳回填校验结果
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from app.services.long_video.types import ChapterCard, ComposeResult, OutlinePlan, Thread


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_name(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z._-]", "_", str(value or "task"))


class ArtifactStore:
    VERSION = 1

    def __init__(self, base_dir: str | os.PathLike, task_id: str):
        self.task_id = _safe_name(task_id)
        self.root = Path(base_dir) / "artifacts" / self.task_id
        (self.root / "cards").mkdir(parents=True, exist_ok=True)
        (self.root / "bodies").mkdir(parents=True, exist_ok=True)

    # ---------------- 基础 IO ----------------

    def path(self, *parts: str) -> Path:
        return self.root.joinpath(*parts)

    def write_json(self, relative_path: str, data: Any) -> Path:
        target = self.path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(target)
        return target

    def read_json(self, relative_path: str, default: Any = None) -> Any:
        target = self.path(relative_path)
        if not target.exists():
            return default
        try:
            return json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def write_text(self, relative_path: str, text: str) -> Path:
        target = self.path(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".tmp")
        temp.write_text(text or "", encoding="utf-8")
        temp.replace(target)
        return target

    def read_text(self, relative_path: str, default: str = "") -> str:
        target = self.path(relative_path)
        if not target.exists():
            return default
        try:
            return target.read_text(encoding="utf-8")
        except OSError:
            return default

    # ---------------- 转写 / 提纲 ----------------

    def save_transcript(self, transcript: Any, signature: str) -> None:
        segments = []
        for segment in getattr(transcript, "segments", None) or []:
            segments.append(
                {
                    "start": float(getattr(segment, "start", 0) or 0),
                    "end": float(getattr(segment, "end", 0) or 0),
                    "text": str(getattr(segment, "text", "") or ""),
                }
            )
        payload = {
            "version": self.VERSION,
            "signature": signature,
            "language": getattr(transcript, "language", None),
            "full_text": getattr(transcript, "full_text", "") or "",
            "segments": segments,
            "saved_at": _now_iso(),
        }
        self.write_json("transcript.json", payload)

    def save_outline(self, plan: OutlinePlan) -> None:
        self.write_json("outline.json", plan.to_dict())

    def load_outline(self, signature: str) -> Optional[OutlinePlan]:
        data = self.read_json("outline.json")
        if not isinstance(data, dict):
            return None
        if data.get("signature") != signature:
            return None
        plan = OutlinePlan.from_dict(data)
        if not plan.chapters:
            return None
        return plan

    # ---------------- 章节要点卡 ----------------

    def card_path(self, index: int) -> str:
        return f"cards/chapter_{int(index):02d}.json"

    def save_card(self, card: ChapterCard) -> None:
        self.write_json(self.card_path(card.index), card.to_dict())

    def load_card(self, index: int) -> Optional[ChapterCard]:
        data = self.read_json(self.card_path(index))
        if not isinstance(data, dict):
            return None
        card = ChapterCard.from_dict(data)
        if card.index != int(index):
            return None
        return card

    def list_cards(self) -> list[ChapterCard]:
        cards: list[ChapterCard] = []
        for path in sorted((self.root / "cards").glob("chapter_*.json")):
            data = self.read_json(str(path.relative_to(self.root)))
            if isinstance(data, dict):
                cards.append(ChapterCard.from_dict(data))
        return cards

    # ---------------- 主线 / 文案 / 正文 ----------------

    def save_threads(self, threads: list[Thread], signature: str, status: str = "ok") -> None:
        self.write_json(
            "threads.json",
            {
                "version": self.VERSION,
                "signature": signature,
                "status": status,
                "threads": [thread.to_dict() for thread in threads],
            },
        )

    def load_threads(self, signature: str) -> Optional[dict[str, Any]]:
        data = self.read_json("threads.json")
        if not isinstance(data, dict) or data.get("signature") != signature:
            return None
        items = data.get("threads")
        if not isinstance(items, list):
            return None
        return {
            "status": str(data.get("status") or "ok"),
            "threads": [Thread.from_dict(item) for item in items if isinstance(item, dict)],
        }

    def save_composition(self, compose: ComposeResult, signature: str, status: str = "ok") -> None:
        self.write_json(
            "composition.json",
            {
                "version": self.VERSION,
                "signature": signature,
                "status": status,
                "composition": compose.to_dict(),
            },
        )

    def load_composition(self, signature: str) -> Optional[dict[str, Any]]:
        data = self.read_json("composition.json")
        if not isinstance(data, dict) or data.get("signature") != signature:
            return None
        payload = data.get("composition")
        if not isinstance(payload, dict):
            return None
        return {
            "status": str(data.get("status") or "ok"),
            "composition": ComposeResult.from_dict(payload),
        }

    def body_path(self, index: int) -> str:
        return f"bodies/chapter_{int(index):02d}.md"

    def ensure_bodies_signature(self, signature: str) -> None:
        """转写/档位变化时清空旧正文，避免复用到错误的章节内容。"""
        current = self.read_text("bodies/.signature", "").strip()
        if current == signature:
            return
        for path in (self.root / "bodies").glob("chapter_*.md"):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue
        self.write_text("bodies/.signature", signature)

    def save_body(self, index: int, body: str) -> None:
        self.write_text(self.body_path(index), body)

    def load_body(self, index: int) -> str:
        return self.read_text(self.body_path(index), "")

    # ---------------- 成稿 / QA / manifest ----------------

    def save_note(self, markdown: str) -> None:
        self.write_text("note.md", markdown)

    def save_qa(self, report: dict[str, Any]) -> None:
        self.write_json("qa.json", report)

    def read_manifest(self) -> dict[str, Any]:
        data = self.read_json("manifest.json", {})
        return data if isinstance(data, dict) else {}

    def update_manifest(self, **fields: Any) -> dict[str, Any]:
        data = self.read_manifest()
        data.update(fields)
        data["version"] = self.VERSION
        data["task_id"] = self.task_id
        data["updated_at"] = _now_iso()
        self.write_json("manifest.json", data)
        return data

    def clear_cards(self, indexes: Iterable[int] | None = None) -> None:
        targets = (
            [self.path(self.card_path(index)) for index in indexes]
            if indexes is not None
            else list((self.root / "cards").glob("chapter_*.json"))
        )
        for target in targets:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                continue
