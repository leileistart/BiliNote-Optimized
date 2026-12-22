#!/usr/bin/env python3
"""密度校验脚本：对一篇已生成的笔记跑机器判定并输出结构化 JSON。

用法：
  python scripts/density_check.py --task-id <task_id>
  python scripts/density_check.py --note note_results/task.md --transcript note_results/task_transcript.json
  python scripts/density_check.py --note note_results/task.md --duration 900 --transcript-text-file ...
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 允许从 backend/ 根目录直接运行
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services.note_density import check_note_density, density_warnings  # noqa: E402


def _read_json(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _load_from_task(task_id: str, note_dir: Path) -> tuple[str, str, float]:
    result = _read_json(note_dir / f"{task_id}.json")
    markdown = str(result.get("markdown") or "")
    if not markdown:
        path = note_dir / f"{task_id}_markdown.md"
        markdown = path.read_text(encoding="utf-8") if path.exists() else ""
    transcript = result.get("transcript") or {}
    text = transcript.get("full_text") or "\n".join(
        str(segment.get("text") or "")
        for segment in transcript.get("segments") or []
        if isinstance(segment, dict)
    )
    duration = float((result.get("audio_meta") or {}).get("duration") or 0)
    return markdown, text, duration


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="BiliNote 笔记密度校验")
    parser.add_argument("--task-id", help="读取 note_results/{task_id}.json")
    parser.add_argument("--note", help="Markdown 文件路径")
    parser.add_argument("--transcript", help="转写 JSON 路径（读取 full_text / segments）")
    parser.add_argument("--transcript-text", help="直接传入转写纯文本")
    parser.add_argument("--duration", type=float, default=0, help="视频时长（秒）")
    parser.add_argument("--note-dir", default="note_results", help="note_results 目录")
    parser.add_argument(
        "--depth",
        choices=("brief", "standard", "deep"),
        default="standard",
        help="笔记深度，决定评分卡密度下限（精简 60 / 标准 90 / 详细 120）",
    )
    parser.add_argument("--min-cpm", type=float, default=None, help="覆盖每章最低字数/分钟")
    parser.add_argument("--max-cpm", type=float, default=None, help="覆盖每章最高字数/分钟")
    parser.add_argument("--max-topics", type=int, default=None, help="单章并列主题上限，默认 2")
    parser.add_argument("--no-quotes", action="store_true", help="跳过直引定位校验")
    parser.add_argument("--strict", action="store_true", help="未通过时以非 0 退出码结束")
    args = parser.parse_args(argv)

    note_dir = Path(args.note_dir)
    markdown = ""
    transcript_text = args.transcript_text or ""
    duration = args.duration

    if args.task_id:
        markdown, task_text, task_duration = _load_from_task(args.task_id, note_dir)
        transcript_text = transcript_text or task_text
        duration = duration or task_duration
    if args.note:
        markdown = Path(args.note).read_text(encoding="utf-8")
    if args.transcript:
        payload = _read_json(Path(args.transcript))
        transcript_text = (
            str(payload.get("full_text") or "")
            or "\n".join(
                str(segment.get("text") or "")
                for segment in payload.get("segments") or []
                if isinstance(segment, dict)
            )
        )
    if not markdown:
        parser.error("必须提供 --task-id 或 --note，且内容不为空")

    result = check_note_density(
        markdown,
        transcript_text=transcript_text,
        duration_seconds=duration,
        note_depth=args.depth,
        min_cpm=args.min_cpm,
        max_cpm=args.max_cpm,
        max_topics=args.max_topics,
        require_quotes=not args.no_quotes,
    )
    result["warnings"] = density_warnings(result, limit=50)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] or not args.strict else 1


if __name__ == "__main__":
    raise SystemExit(main())
