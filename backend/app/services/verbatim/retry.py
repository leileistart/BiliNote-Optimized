"""单独重跑书面原文（不重跑总结）。

读取 {task_id}.json 与转写缓存 / 结果内转写，复用总结得到的术语表，
重新生成 {task_id}.verbatim.md，并原子更新结果 JSON 与 documents 表。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from app.services.long_video.text_utils import extract_terms
from app.services.task_storage import atomic_write_json
from app.services.verbatim import VerbatimGenerator
from app.services.verbatim.store import write_block_artifacts, write_verbatim_file
from app.utils.logger import get_logger

logger = get_logger(__name__)


class VerbatimRetryError(Exception):
    """可映射成 HTTP 409 / 500 的业务错误。"""

    def __init__(self, message: str, code: int = 409):
        super().__init__(message)
        self.code = code


def note_output_dir() -> Path:
    return Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))


def _read_json(path: Path) -> Optional[dict]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _load_transcript(result: dict, task_id: str) -> Any:
    # 个别离线测试会替换 sys.modules 里的模型模块，取不到时回退到已加载的 note 模块
    try:
        from app.models.transcriber_model import TranscriptResult, TranscriptSegment
    except ImportError:  # pragma: no cover - 仅测试收集顺序下的兜底
        from app.services import note as note_service

        TranscriptResult = note_service.TranscriptResult
        TranscriptSegment = note_service.TranscriptSegment

    transcript = result.get("transcript") or {}
    full_text = str(transcript.get("full_text") or "")
    segments = [
        TranscriptSegment(
            start=float(segment.get("start") or 0),
            end=float(segment.get("end") or 0),
            text=str(segment.get("text") or ""),
        )
        for segment in transcript.get("segments") or []
        if isinstance(segment, dict) and str(segment.get("text") or "").strip()
    ]
    if not segments:
        cache = _read_json(note_output_dir() / f"{task_id}_transcript.json")
        if cache:
            full_text = str(cache.get("full_text") or full_text)
            segments = [
                TranscriptSegment(
                    start=float(segment.get("start") or 0),
                    end=float(segment.get("end") or 0),
                    text=str(segment.get("text") or ""),
                )
                for segment in cache.get("segments") or []
                if isinstance(segment, dict) and str(segment.get("text") or "").strip()
            ]
    if not segments:
        raise VerbatimRetryError("转写缓存已清理，无法只重跑原文；请重新生成整篇笔记")
    return TranscriptResult(language=transcript.get("language"), full_text=full_text, segments=segments)


def _load_chapters(task_id: str) -> list[dict]:
    path = note_output_dir() / "artifacts" / task_id / "outline.json"
    payload = _read_json(path) or {}
    chapters = payload.get("chapters") if isinstance(payload.get("chapters"), list) else []
    return [chapter for chapter in chapters if isinstance(chapter, dict)]


def _build_gpt(task_id: str, result: dict) -> Any:
    from app.db import task_dao
    from app.gpt.gpt_factory import GPTFactory
    from app.models.model_config import ModelConfig
    from app.services.provider import ProviderService

    task = task_dao.get_task(task_id, include_params=True) or {}
    params = task.get("params") or {}
    model_name = params.get("model_name") or (result.get("verbatim") or {}).get("model")
    provider_id = params.get("provider_id")
    if not model_name or not provider_id:
        raise VerbatimRetryError("任务缺少模型参数快照，无法重跑原文", code=409)
    provider = ProviderService.get_provider_by_id(provider_id)
    if not provider:
        raise VerbatimRetryError("模型供应商已被删除，请重新生成整篇笔记", code=409)
    config = ModelConfig(
        api_key=provider["api_key"],
        base_url=provider["base_url"],
        model_name=model_name,
        provider=provider["type"],
        name=provider["name"],
    )
    return GPTFactory.from_config(config)


def retry_verbatim(
    task_id: str,
    *,
    gpt: Any = None,
    adapter: Any = None,
    note_dir: Optional[Path] = None,
) -> dict:
    """重跑书面原文并返回新的 verbatim 对象。"""
    base = Path(note_dir) if note_dir else note_output_dir()
    result_path = base / f"{task_id}.json"
    result = _read_json(result_path)
    if not result:
        raise VerbatimRetryError("任务结果不存在，无法重跑原文", code=404)
    if not str(result.get("markdown") or "").strip():
        raise VerbatimRetryError("总结尚未成功，不能只重跑原文", code=409)

    transcript = _load_transcript(result, task_id)
    audio_meta = result.get("audio_meta") or {}
    llm = adapter
    model = getattr(gpt, "model", "") if gpt is not None else ""
    if llm is None:
        gpt = gpt or _build_gpt(task_id, result)
        model = getattr(gpt, "model", "") or model
        from app.services.long_video.llm import UniversalGPTTextAdapter

        llm = UniversalGPTTextAdapter(gpt)

    generator = VerbatimGenerator(
        llm=llm,
        transcript=transcript,
        title=str(audio_meta.get("title") or ""),
        media_type=str(audio_meta.get("media_type") or "video"),
        duration=float(audio_meta.get("duration") or 0),
        chapters=_load_chapters(task_id),
        glossary=extract_terms(str(result.get("markdown") or ""), limit=30),
        task_id=task_id,
    )
    generated = generator.run()
    file_path = write_verbatim_file(task_id, generated.markdown, root=base)
    payload = generated.to_dict(file_path=str(file_path))
    if not payload.get("model"):
        payload["model"] = model

    try:
        write_block_artifacts(
            task_id,
            blocks=generated.block_artifacts,
            manifest={
                "task_id": task_id,
                "model": payload.get("model"),
                "status": generated.status,
                "blocks": generated.blocks,
                "degraded_blocks": generated.degraded_blocks,
                "ratio": generated.ratio,
                "qa": generated.qa,
                "rerun": True,
            },
            root=base,
        )
    except Exception as exc:
        logger.warning(f"书面原文块产物落盘失败 (task_id={task_id})：{exc}")

    result["verbatim"] = payload
    atomic_write_json(result_path, result)

    try:
        from app.db import document_dao

        document_dao.upsert_document(
            document_id=task_id,
            verbatim_content=payload.get("markdown"),
            verbatim_status=payload.get("status"),
        )
    except Exception as exc:
        logger.warning(f"重跑原文后更新笔记库失败（文件已写好）(task_id={task_id})：{exc}")

    logger.info(
        f"书面原文重跑完成 (task_id={task_id}, status={payload.get('status')}, "
        f"ratio={payload.get('ratio')}, blocks={payload.get('blocks')})"
    )
    return payload
