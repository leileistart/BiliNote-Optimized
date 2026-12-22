"""书面原文落盘：全文 Markdown + 块级审计产物。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from app.services.verbatim.prompts import PROMPT_VERSION


def note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def verbatim_path(task_id: str, root: Optional[Path] = None) -> Path:
    base = Path(root) if root else note_output_dir()
    return base / f"{task_id}.verbatim.md"


def write_verbatim_file(task_id: str, markdown: str, root: Optional[Path] = None) -> Path:
    """原子写 {task_id}.verbatim.md。"""
    target = verbatim_path(task_id, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(markdown, encoding="utf-8")
    os.replace(temp, target)
    return target


def read_verbatim_meta(task_id: str, root: Optional[Path] = None) -> dict:
    """读取 {task_id}.json 里书面原文的轻量元信息，供笔记库详情页展示 warnings。"""
    path = (Path(root) if root else note_output_dir()) / f"{task_id}.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    verbatim = payload.get("verbatim") if isinstance(payload, dict) else None
    if not isinstance(verbatim, dict):
        return {}

    qa = verbatim.get("qa") if isinstance(verbatim.get("qa"), dict) else {}
    warnings = qa.get("warnings") if isinstance(qa.get("warnings"), list) else []
    degraded = verbatim.get("degraded_blocks")
    return {
        "verbatim_warnings": [str(item) for item in warnings][:60],
        "verbatim_ratio": verbatim.get("ratio"),
        "verbatim_degraded_blocks": degraded if isinstance(degraded, list) else [],
        "verbatim_file_path": str(verbatim.get("file") or ""),
    }


def write_block_artifacts(    task_id: str,
    *,
    blocks: list[dict],
    manifest: dict,
    root: Optional[Path] = None,
) -> Path:
    """块输入 / 输出 / QA 落到 artifacts/{task_id}/verbatim/，便于只重跑失败块。"""
    base = Path(root) if root else note_output_dir()
    folder = base / "artifacts" / task_id / "verbatim"
    folder.mkdir(parents=True, exist_ok=True)

    for index, block in enumerate(blocks):
        path = folder / f"block_{index + 1:03d}.json"
        _atomic_json(path, block)

    manifest = {
        "prompt_version": PROMPT_VERSION,
        **manifest,
    }
    target = folder / "manifest.json"
    _atomic_json(target, manifest)
    return target


def _atomic_json(path: Path, payload: Any) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, path)
