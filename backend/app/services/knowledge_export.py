"""Obsidian 知识库导出。

职责：
  1. 把一次 BiliNote 生成结果登记成 documents 记录（标签 / 合集 / 摘要等元信息）
  2. 把笔记渲染成带 YAML frontmatter 的 Markdown，写入
     <vault>/<folder>/<YYYY>/<MM>/<YYYY-MM-DD>-<slug>.md
  3. 处理幂等与「用户在 Obsidian 里改过」的冲突保护
  4. 记录每次导出流水，并按配置触发 webhook

设计约束：
  - 导出失败只返回结构化结果 / 写失败记录，不抛到生成链路里
  - 不依赖 LLM，元信息全部来自笔记结果文件与 documents 表
"""

import hashlib
import json
import os
import re
import threading
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from app.db import knowledge_dao
from app.db.models.knowledge import Document
from app.services.knowledge_config_manager import (
    KnowledgeConfigError,
    KnowledgeConfigManager,
    knowledge_config_manager,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_NOTE_OUTPUT_DIR = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))

PLATFORM_LABELS = {
    "bilibili": "B站",
    "youtube": "YouTube",
    "douyin": "抖音",
    "kuaishou": "快手",
    "local": "本地视频",
}

# 文件名里需要剔除的字符（Windows / Obsidian 双链都不友好）
_UNSAFE_FILENAME_CHARS = re.compile(r"[^\w\-]+", re.UNICODE)
_MULTI_DASH = re.compile(r"-{2,}")
_SLUG_MAX_LEN = 60

STATUS_SUCCESS = "success"
STATUS_CONFLICT = "conflict"
STATUS_FAILED = "failed"


class KnowledgeExportError(Exception):
    """导出前置条件不满足（文件缺失、vault 未配置等），message 为中文。"""


# ---------------- 纯函数：slug / 时间戳 / 元信息提取 ----------------


def slugify(title: str) -> str:
    """从标题生成安全文件名片段。

    - 保留中英文、数字、下划线（Obsidian 与各平台文件系统都安全）
    - 其余字符（标点、emoji、路径分隔符）统一折叠成单个 ``-``
    - 空标题回退到 ``untitled``，长度上限 60，避免超过文件系统限制
    """
    text = str(title or "").strip()
    text = _UNSAFE_FILENAME_CHARS.sub("-", text)
    text = _MULTI_DASH.sub("-", text).strip("-_ ")
    if not text:
        return "untitled"
    return text[:_SLUG_MAX_LEN].rstrip("-_") or "untitled"


def format_timestamp(seconds: Any) -> str:
    total = max(0, int(float(seconds or 0)))
    hours, remainder = divmod(total, 3600)
    minutes, sec = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes:02d}:{sec:02d}"


def _timestamp_url(platform: str, url: str, seconds: int) -> Optional[str]:
    """按平台生成带时间位置的链接；平台不支持时返回 None。"""
    if not url:
        return None
    if platform == "bilibili":
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}t={seconds}"
    if platform == "youtube":
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}t={seconds}s"
    return None


def extract_summary(markdown: str) -> str:
    """取「## AI 总结」小节作为默认摘要；没有则退回首段正文。"""
    text = markdown or ""
    match = re.search(
        r"^#{1,3}\s*(?:AI\s*总结|总结)\s*$\n(.*?)(?=^#{1,3}\s|\Z)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match:
        summary = _one_line(match.group(1))
        if summary:
            return summary

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ">", "!", "-", "*", "|", "```")):
            continue
        if re.match(r"^\d+\\?\.", stripped):
            continue
        return _one_line(stripped)
    return ""


def extract_key_points(markdown: str, limit: int = 15) -> List[str]:
    """把笔记的二级 / 三级标题提取成关键点列表。"""
    points: List[str] = []
    for line in (markdown or "").splitlines():
        match = re.match(r"^(#{2,3})\s+(.+?)\s*$", line)
        if not match:
            continue
        title = re.sub(r"\*?Content-\[?\d{1,2}:\d{2}\]?\*?", "", match.group(2)).strip()
        title = re.sub(r"\*?Screenshot-\[?\d{1,2}:\d{2}\]?\*?", "", title).strip()
        if not title:
            continue
        if title in ("AI 总结", "AI总结", "原片引用", "目录"):
            continue
        if title not in points:
            points.append(title)
        if len(points) >= limit:
            break
    return points


def extract_quotes(markdown: str, limit: int = 10) -> List[str]:
    """提取正文里的引用块，排除「来源链接」这类系统信息。"""
    quotes: List[str] = []
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith(">"):
            continue
        content = stripped.lstrip(">").strip()
        if not content or content.startswith("来源链接："):
            continue
        content = _one_line(content)
        if content and content not in quotes:
            quotes.append(content)
        if len(quotes) >= limit:
            break
    return quotes


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _truncate(text: str, limit: int = 80) -> str:
    text = _one_line(text)
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _extract_tags(raw_info: Dict[str, Any]) -> List[str]:
    raw = (raw_info or {}).get("tags") or (raw_info or {}).get("tag") or []
    if isinstance(raw, str):
        raw = re.split(r"[,，\s]+", raw)
    tags: List[str] = []
    if not isinstance(raw, list):
        return tags
    for item in raw:
        if isinstance(item, dict):
            value = item.get("tag_name") or item.get("name") or item.get("value")
        else:
            value = item
        value = _one_line(value)
        if value and value not in tags:
            tags.append(value)
    return tags


def _extract_collections(raw_info: Dict[str, Any]) -> List[str]:
    info = raw_info or {}
    candidates = []
    for key in ("collections", "collection", "series", "season", "ugc_season"):
        if key in info:
            candidates.append(info[key])
    collections: List[str] = []
    for item in candidates:
        if isinstance(item, dict):
            value = item.get("title") or item.get("name")
        elif isinstance(item, list):
            for sub in item:
                if isinstance(sub, dict):
                    sub = sub.get("title") or sub.get("name")
                sub = _one_line(sub)
                if sub and sub not in collections:
                    collections.append(sub)
            continue
        else:
            value = item
        value = _one_line(value)
        if value and value not in collections:
            collections.append(value)
    return collections


def _platform_url(platform: str, video_id: str, raw_info: Dict[str, Any]) -> str:
    info = raw_info or {}
    for key in ("webpage_url", "original_url", "url"):
        value = info.get(key)
        if value:
            return str(value)
    safe_id = str(video_id or "").strip()
    if not safe_id:
        return ""
    if platform == "bilibili":
        return f"https://www.bilibili.com/video/{safe_id.replace('_p', '?p=')}"
    if platform == "youtube":
        return f"https://www.youtube.com/watch?v={safe_id}"
    if platform == "douyin":
        return f"https://www.douyin.com/video/{safe_id}"
    return ""


# ---------------- 笔记结果读取 / 文档登记 ----------------


def _json_list(raw: Optional[str]) -> List[Any]:
    try:
        value = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _as_payload(note: Any) -> Dict[str, Any]:
    if note is None:
        return {}
    if is_dataclass(note):
        return asdict(note)
    if isinstance(note, dict):
        return note
    # 兼容对象式传入（NoteResult / 测试替身）
    return {
        "markdown": getattr(note, "markdown", ""),
        "transcript": getattr(note, "transcript", {}),
        "audio_meta": getattr(note, "audio_meta", {}),
    }


def load_note_payload(
    task_id: str,
    note_output_dir: Optional[Path] = None,
) -> Tuple[Dict[str, Any], datetime]:
    """读取 note_results/<task_id>.json，返回 (payload, 处理时间)。"""
    base = Path(note_output_dir) if note_output_dir else DEFAULT_NOTE_OUTPUT_DIR
    path = base / f"{task_id}.json"
    if not path.exists():
        raise KnowledgeExportError(f"未找到笔记结果文件：{path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        raise KnowledgeExportError(f"笔记结果文件无法解析：{path}（{e}）")
    processed_at = datetime.fromtimestamp(path.stat().st_mtime)
    return payload, processed_at


def _derive_metadata(payload: Dict[str, Any]) -> Dict[str, Any]:
    audio_meta = payload.get("audio_meta") or {}
    raw_info = audio_meta.get("raw_info")
    if not isinstance(raw_info, dict):
        raw_info = {}
    platform = str(audio_meta.get("platform") or "").strip()
    video_id = str(audio_meta.get("video_id") or "").strip()
    markdown = payload.get("markdown") or ""

    url = _platform_url(platform, video_id, raw_info)
    if not url:
        match = re.search(r"^>\s*来源链接：(\S+)", markdown, flags=re.MULTILINE)
        if match:
            url = match.group(1)

    return {
        "title": str(audio_meta.get("title") or "").strip() or "未命名笔记",
        "platform": platform,
        "url": url,
        "duration": float(audio_meta.get("duration") or 0),
        "tags": _extract_tags(raw_info),
        "collections": _extract_collections(raw_info),
        "summary": extract_summary(markdown),
        "key_points": extract_key_points(markdown),
        "quotes": extract_quotes(markdown),
    }


def register_document_from_note(
    task_id: str,
    note: Any = None,
    db=None,
    note_output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """把生成结果登记 / 更新到 documents 表，返回 document dict。

    已存在时保留用户后续维护的 tags / collections / status，只用新笔记补齐空字段。
    """
    payload = _as_payload(note)
    if not payload or not payload.get("audio_meta"):
        payload, _ = load_note_payload(task_id, note_output_dir)

    meta = _derive_metadata(payload)
    row = knowledge_dao.get_document_by_task_id(task_id, db=db)

    if row is None:
        row = Document(
            id=str(uuid.uuid4()),
            bili_task_id=task_id,
            title=meta["title"],
            platform=meta["platform"],
            url=meta["url"],
            duration=meta["duration"],
            summary=meta["summary"],
        )
        knowledge_dao.set_document_lists(row, tags=meta["tags"], collections=meta["collections"])
        row.key_points = json.dumps(meta["key_points"], ensure_ascii=False)
        row.quotes = json.dumps(meta["quotes"], ensure_ascii=False)
    else:
        row.title = meta["title"] or row.title
        row.platform = meta["platform"] or row.platform
        row.url = meta["url"] or row.url
        row.duration = meta["duration"] or row.duration
        row.summary = row.summary or meta["summary"]
        if not _json_list(row.key_points):
            row.key_points = json.dumps(meta["key_points"], ensure_ascii=False)
        if not _json_list(row.quotes):
            row.quotes = json.dumps(meta["quotes"], ensure_ascii=False)
        if not _json_list(row.tags) and meta["tags"]:
            knowledge_dao.set_document_lists(row, tags=meta["tags"])
        if not _json_list(row.collections) and meta["collections"]:
            knowledge_dao.set_document_lists(row, collections=meta["collections"])

    saved = knowledge_dao.save_document(row, db=db)
    return knowledge_dao.document_to_dict(saved)


# ---------------- Markdown 渲染 ----------------


def build_original_quotes_section(
    segments: List[Dict[str, Any]],
    platform: str,
    url: str,
    markdown: str = "",
) -> str:
    """末尾「原片引用」：逐段列出时间戳与跳转链接。"""
    lines: List[str] = ["## 原片引用", ""]

    items: List[str] = []
    for segment in segments or []:
        try:
            seconds = int(float(segment.get("start", 0)))
        except (TypeError, ValueError):
            continue
        stamp = format_timestamp(seconds)
        link = _timestamp_url(platform, url, seconds)
        text = _truncate(segment.get("text", ""))
        if link:
            items.append(f"- [{stamp}]({link}) {text}".rstrip())
        else:
            items.append(f"- [{stamp}] {text}".rstrip())

    if not items:
        # 没有转写分段时，退而使用正文里的时间标记，至少保留可跳转索引
        stamps = sorted({
            int(m.group(1)) * 60 + int(m.group(2))
            for m in re.finditer(r"(?:Content|Screenshot)-\[?(\d{1,2}):(\d{2})\]?", markdown or "")
        })
        for seconds in stamps:
            stamp = format_timestamp(seconds)
            link = _timestamp_url(platform, url, seconds)
            items.append(f"- [{stamp}]({link})" if link else f"- [{stamp}]")

    if not items:
        items.append("- 暂无可用时间戳。")

    lines.extend(items)
    return "\n".join(lines)


def render_markdown(
    document: Dict[str, Any],
    body: str,
    segments: List[Dict[str, Any]],
    processed_at: datetime,
) -> str:
    """生成最终写入 Obsidian 的 Markdown（YAML frontmatter + 原笔记正文 + 原片引用）。"""
    platform = document.get("platform") or ""
    frontmatter = {
        "title": document.get("title") or "",
        "source": PLATFORM_LABELS.get(platform, platform or "未知来源"),
        "platform": platform,
        "url": document.get("url") or "",
        "duration": int(document.get("duration") or 0),
        "processed_at": processed_at.strftime("%Y-%m-%dT%H:%M:%S"),
        "tags": document.get("tags") or [],
        "summary": _one_line(document.get("summary") or ""),
        "key_points": document.get("key_points") or [],
        "quotes": document.get("quotes") or [],
        "related": [f"[[{name}]]" for name in (document.get("collections") or [])],
        "bili_task_id": document.get("bili_task_id") or "",
        "status": document.get("status") or "processed",
    }
    yaml_text = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()

    quotes_section = build_original_quotes_section(
        segments=segments,
        platform=platform,
        url=document.get("url") or "",
        markdown=body,
    )

    return f"---\n{yaml_text}\n---\n\n{(body or '').strip()}\n\n{quotes_section}\n"


# ---------------- 路径 / 冲突 / 写入 ----------------


def build_target_path(
    vault_path: Path,
    folder: str,
    processed_at: datetime,
    slug: str,
) -> Path:
    year = processed_at.strftime("%Y")
    month = processed_at.strftime("%m")
    day = processed_at.strftime("%Y-%m-%d")
    return Path(vault_path) / folder / year / month / f"{day}-{slug}.md"


def _next_version_path(path: Path) -> Path:
    """在同一目录生成 -v2 / -v3 ... 形式的新文件名。"""
    match = re.search(r"-v(\d+)$", path.stem)
    if match:
        base = path.stem[: match.start()]
        version = int(match.group(1)) + 1
    else:
        base = path.stem
        version = 2
    while True:
        candidate = path.with_name(f"{base}-v{version}{path.suffix}")
        if not candidate.exists():
            return candidate
        version += 1


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _dispatch_webhook(config: Dict[str, Any], payload: Dict[str, Any]) -> None:
    """webhook 失败只记日志，绝不影响导出本身。"""
    if not (config.get("webhook_enabled") and config.get("webhook_url")):
        return

    url = config["webhook_url"]

    def _post():
        try:
            import httpx

            response = httpx.post(url, json=payload, timeout=5.0)
            if response.status_code >= 400:
                logger.warning(f"知识库导出 webhook 返回 {response.status_code}: {url}")
        except Exception as e:
            logger.warning(f"知识库导出 webhook 调用失败（已忽略）：{e}")

    threading.Thread(target=_post, daemon=True).start()


class ObsidianExporter:
    """把 documents 记录导出到 Obsidian vault。"""

    def __init__(
        self,
        config_manager: Optional[KnowledgeConfigManager] = None,
        note_output_dir: Optional[Path] = None,
    ):
        self.config_manager = config_manager or knowledge_config_manager
        self.note_output_dir = Path(note_output_dir) if note_output_dir else DEFAULT_NOTE_OUTPUT_DIR

    def _fail(self, document_id: str, message: str, db=None) -> Dict[str, Any]:
        try:
            knowledge_dao.add_export_record(
                document_id=document_id,
                file_path="",
                status=STATUS_FAILED,
                error=message,
                db=db,
            )
        except Exception as e:
            logger.error(f"写入导出失败记录时出错（已忽略）：{e}")
        logger.warning(f"知识库导出失败 (document_id={document_id})：{message}")
        return {
            "document_id": document_id,
            "bili_task_id": "",
            "status": STATUS_FAILED,
            "file_path": "",
            "message": message,
            "error": message,
            "content_hash": "",
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "conflict": False,
        }

    def _resolve_document(self, document_id: str, db=None) -> Optional[Dict[str, Any]]:
        row = knowledge_dao.get_document(document_id, db=db)
        if row is not None:
            return knowledge_dao.document_to_dict(row)
        # 兼容：传入的是历史 task_id，且还没有 documents 记录
        note_file = self.note_output_dir / f"{document_id}.json"
        if note_file.exists():
            try:
                return register_document_from_note(
                    document_id, note=None, db=db, note_output_dir=self.note_output_dir
                )
            except Exception as e:
                logger.warning(f"补登记文档失败 (task_id={document_id})：{e}")
        return None

    def export_document(
        self,
        document_id: str,
        db=None,
        now: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """导出一个文档。永远返回结构化结果，不向外抛异常。"""
        try:
            config = self.config_manager.get_config(db=db)
        except Exception as e:
            return self._fail(document_id, f"读取知识库配置失败：{e}", db=db)

        document = self._resolve_document(document_id, db=db)
        if document is None:
            return self._fail(document_id, f"未找到对应的笔记文档：{document_id}", db=db)

        task_id = document["bili_task_id"]
        try:
            payload, processed_at = load_note_payload(task_id, self.note_output_dir)
        except KnowledgeExportError as e:
            return self._fail(document["id"], str(e), db=db)

        body = payload.get("markdown") or ""
        transcript = payload.get("transcript") or {}
        segments = transcript.get("segments") or []

        # 摘要 / 关键点 / 引用缺失时从正文补齐，保证 frontmatter 不为空
        changed = False
        if not document.get("summary"):
            document["summary"] = extract_summary(body)
            changed = bool(document["summary"])
        if not document.get("key_points"):
            document["key_points"] = extract_key_points(body)
            changed = changed or bool(document["key_points"])
        if not document.get("quotes"):
            document["quotes"] = extract_quotes(body)
            changed = changed or bool(document["quotes"])
        if changed:
            self._persist_enrichment(document, db=db)

        try:
            vault_path = self.config_manager.resolve_vault_path(config)
        except KnowledgeConfigError as e:
            return self._fail(document["id"], str(e), db=db)

        folder = config.get("target_folder") or "BiliNote/Inbox"
        slug = slugify(document.get("title") or "")
        target = build_target_path(Path(vault_path), folder, processed_at, slug)

        content = render_markdown(document, body, segments, processed_at)
        content_hash = _sha256(content)

        last = knowledge_dao.get_last_export(document["id"], db=db)
        conflict = False
        message = ""

        last_path = Path(last.file_path) if last and last.file_path else None
        # 只有「上次导出的文件与当前配置落在同一目录」时才复用该文件：
        #   - 保持 -v2/-v3 的版本链，避免用户改过之后每次导出都新增版本
        #   - 标题变化时文件名保持稳定，Obsidian 双链不会断
        # 一旦用户改了 vault / 目标文件夹，就按新位置重新落盘。
        same_location = bool(last_path and last_path.parent == target.parent)

        if same_location and last_path.exists():
            try:
                last_actual_hash = _file_sha256(last_path)
            except OSError as e:
                return self._fail(document["id"], f"读取已有笔记失败：{last_path}（{e}）", db=db)

            if last_actual_hash != last.content_hash:
                # 上次导出的文件被用户改过：保留原文件，另存新版本
                target = _next_version_path(last_path)
                conflict = True
                message = (
                    f"目标文件已被手动修改，未覆盖原文件，已另存为 {target.name}"
                )
            else:
                target = last_path
                if last.content_hash == content_hash:
                    message = "内容未变化，已幂等跳过写入"
        else:
            if target.exists():
                try:
                    target_hash = _file_sha256(target)
                except OSError as e:
                    return self._fail(document["id"], f"读取目标文件失败：{target}（{e}）", db=db)
                if target_hash == content_hash:
                    message = "内容未变化，已幂等跳过写入"
                else:
                    # 没有导出记录的文件视为用户自己的内容，绝不覆盖
                    target = _next_version_path(target)
                    conflict = True
                    message = f"目标位置已有同名文件，未覆盖，已另存为 {target.name}"
            else:
                message = "导出成功"

        if not message:
            message = "导出成功"

        already_written = bool(
            last
            and last.file_path == str(target)
            and last.content_hash == content_hash
            and target.exists()
        )
        if not already_written:
            try:
                _atomic_write(target, content)
            except OSError as e:
                return self._fail(document["id"], f"写入 Obsidian vault 失败：{target}（{e}）", db=db)

        status = STATUS_CONFLICT if conflict else STATUS_SUCCESS
        try:
            knowledge_dao.add_export_record(
                document_id=document["id"],
                file_path=str(target),
                status=status,
                content_hash=content_hash,
                error=message if conflict else "",
                db=db,
            )
        except Exception as e:
            # 文件已经写入成功，记录失败不应让调用方误判为导出失败
            logger.error(f"写入导出记录失败（文件已写出）：{e}")

        exported_at = (now or datetime.now()).isoformat(timespec="seconds")
        result = {
            "document_id": document["id"],
            "bili_task_id": task_id,
            "status": status,
            "file_path": str(target),
            "message": message,
            "error": message if conflict else "",
            "content_hash": content_hash,
            "exported_at": exported_at,
            "conflict": conflict,
        }

        _dispatch_webhook(config, {
            "event": "knowledge.export",
            **{k: result[k] for k in ("document_id", "bili_task_id", "status", "file_path", "exported_at")},
            "title": document.get("title") or "",
            "url": document.get("url") or "",
            "conflict": conflict,
        })
        logger.info(f"知识库导出完成 (document_id={document['id']}, status={status}, path={target})")
        return result

    @staticmethod
    def _persist_enrichment(document: Dict[str, Any], db=None) -> None:
        """把从正文补齐的摘要 / 关键点 / 引用写回 documents。"""
        try:
            row = knowledge_dao.get_document(document["id"], db=db)
            if row is None:
                return
            row.summary = document.get("summary") or row.summary
            row.key_points = json.dumps(document.get("key_points") or [], ensure_ascii=False)
            row.quotes = json.dumps(document.get("quotes") or [], ensure_ascii=False)
            knowledge_dao.save_document(row, db=db)
        except Exception as e:
            logger.warning(f"回写文档元信息失败（不影响导出）: {e}")


def handle_note_generated(
    task_id: str,
    note: Any = None,
    db=None,
    exporter: Optional[ObsidianExporter] = None,
) -> Dict[str, Any]:
    """生成成功后的知识库钩子：登记文档 + 按配置自动导出。

    调用方（run_note_task）已用 try/except 包裹，这里再兜一层，
    保证知识库问题不会影响笔记生成主流程。
    """
    result: Dict[str, Any] = {"registered": False, "exported": False, "reason": ""}
    try:
        document = register_document_from_note(
            task_id, note=note, db=db,
            note_output_dir=(exporter.note_output_dir if exporter else None),
        )
        result["registered"] = True
        result["document_id"] = document["id"]
    except Exception as e:
        logger.warning(f"登记知识库文档失败（不影响笔记生成）: {e}")
        result["reason"] = f"登记文档失败：{e}"
        return result

    try:
        exp = exporter or ObsidianExporter()
        config = exp.config_manager.get_config(db=db)
        if not config.get("enabled"):
            result["reason"] = "知识库总开关未启用"
            return result
        if not config.get("auto_export"):
            result["reason"] = "未开启自动导出"
            return result
        export_result = exp.export_document(document["id"], db=db)
        result["exported"] = export_result["status"] in (STATUS_SUCCESS, STATUS_CONFLICT)
        result["export"] = export_result
        result["reason"] = export_result["message"]
    except Exception as e:
        logger.warning(f"自动导出到 Obsidian 失败（不影响笔记生成）: {e}")
        result["reason"] = f"自动导出失败：{e}"
    return result
