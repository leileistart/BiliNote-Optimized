"""Obsidian 知识库导出。

职责：
  1. 把一次 BiliNote 生成结果登记到「服务端笔记库地基」的 documents 表
  2. 渲染带 YAML frontmatter + 系统/Agent 区块的 Markdown，写入
     <vault>/<folder>/<YYYY>/<MM>/<YYYY-MM-DD>-<slug>.md
  3. 重导出只替换 `<!-- bili:begin -->...<!-- bili:end -->` 系统区块，
     保留 Agent 区块与用户在区块外写的内容
  4. 记录每次导出流水，并按配置触发 webhook

文件契约：
  - frontmatter 含 pageboy_schema / pageboy_id / pageboy_task_id（旧文件为 bili_*）
  - 系统内容包在 bili 区块内
  - `<!-- agent:begin -->...<!-- agent:end -->` 留给维护 Agent
"""

import hashlib
import json
import os
import re
import threading
from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from app.db import knowledge_dao
from app.services.knowledge_config_manager import (
    KnowledgeConfigError,
    KnowledgeConfigManager,
    knowledge_config_manager,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_NOTE_OUTPUT_DIR = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results"))

# 文件契约版本；后续结构变更时升级这个值，维护 Agent 可据此分支处理
BILI_SCHEMA = "pageboy.note/v1"
BILI_BEGIN = "<!-- pageboy:begin -->"
BILI_END = "<!-- pageboy:end -->"
# 旧版标记：只用于「读」已有文件，新写一律用上面的新标记。
# 改名后老笔记里的系统区块仍要能被找到并原地更新，否则会追加出第二份内容。
LEGACY_BILI_BEGIN = "<!-- bili:begin -->"
LEGACY_BILI_END = "<!-- bili:end -->"
AGENT_BEGIN = "<!-- agent:begin -->"
AGENT_END = "<!-- agent:end -->"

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
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---[ \t]*(?:\r?\n|$)", re.DOTALL)

STATUS_SUCCESS = "success"
STATUS_PARTIAL = "partial_update"
STATUS_CONFLICT = "conflict"
STATUS_FAILED = "failed"

# 视为「真正落盘」的状态
_WRITTEN_STATUSES = (STATUS_SUCCESS, STATUS_PARTIAL, STATUS_CONFLICT)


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
    transcript = payload.get("transcript") or {}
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
        "video_id": video_id,
        "url": url,
        "duration": float(audio_meta.get("duration") or 0),
        "cover_url": audio_meta.get("cover_url") or "",
        "language": str(transcript.get("language") or "").strip(),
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
    """把生成结果 upsert 到笔记库 documents 表，返回 document dict。

    已存在时保留 favorite / 标签 / 合集等用户维护字段，只更新笔记内容与元信息。
    """
    payload = _as_payload(note)
    processed_at: Optional[datetime] = None
    if not payload or not payload.get("audio_meta"):
        payload, processed_at = load_note_payload(task_id, note_output_dir)

    meta = _derive_metadata(payload)
    existing = knowledge_dao.get_document(task_id, db=db)
    # 已有记录时保留用户/Agent 维护过的摘要、关键点、引用，只补空值
    summary = (existing or {}).get("summary") or meta["summary"]
    key_points = (existing or {}).get("key_points") or meta["key_points"]
    quotes = (existing or {}).get("quotes") or meta["quotes"]

    document = knowledge_dao.upsert_document(
        document_id=task_id,
        task_id=task_id,
        video_id=meta["video_id"],
        platform=meta["platform"],
        title=meta["title"],
        duration=meta["duration"],
        cover_url=meta["cover_url"],
        source_url=meta["url"],
        language=meta["language"],
        summary=summary,
        content=payload.get("markdown") or None,
        verbatim_content=(payload.get("verbatim") or {}).get("markdown"),
        verbatim_status=(payload.get("verbatim") or {}).get("status"),
        key_points=key_points,
        quotes=quotes,
        status="processed",
        created_at=processed_at,
        db=db,
    )
    if document is None:
        raise KnowledgeExportError(f"写入笔记库失败：{task_id}")

    # 关系表 / JSON 列都为空时，用生成时的平台标签兜底（不落库，避免污染用户标签体系）
    if not document.get("tags") and meta["tags"]:
        document["tags"] = meta["tags"]
    if not document.get("collections") and meta["collections"]:
        document["collections"] = meta["collections"]
    return document


# ---------------- 文件契约：frontmatter / 系统区块 / Agent 区块 ----------------


def split_frontmatter(text: str) -> Tuple[str, str]:
    """拆出 YAML frontmatter（含 --- 分隔符）与其余内容。"""
    match = _FRONTMATTER_RE.match(text or "")
    if not match:
        return "", text or ""
    return match.group(0), (text or "")[match.end():]


def _frontmatter_data(raw: str) -> Dict[str, Any]:
    if not raw:
        return {}
    inner = raw.split("\n", 1)[1] if "\n" in raw else ""
    inner = inner.rsplit("---", 1)[0]
    try:
        data = yaml.safe_load(inner) or {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def find_system_block(text: str) -> Optional[Tuple[int, int]]:
    """返回最后一个系统区块的 (start, end)；标记不完整时返回 None。

    新旧两套标记都认：老笔记用 `<!-- bili:begin -->`，改名后新写用
    `<!-- pageboy:begin -->`。两套都存在时取位置最靠后的那个完整区块。
    """
    best: Optional[Tuple[int, int]] = None
    for begin, end_marker in ((BILI_BEGIN, BILI_END), (LEGACY_BILI_BEGIN, LEGACY_BILI_END)):
        start = text.rfind(begin)
        if start == -1:
            continue
        end = text.find(end_marker, start + len(begin))
        if end == -1:
            continue
        span = (start, end + len(end_marker))
        if best is None or span[0] > best[0]:
            best = span
    return best


def has_agent_block(text: str) -> bool:
    return AGENT_BEGIN in text and AGENT_END in text


def render_frontmatter(
    document: Dict[str, Any],
    processed_at: datetime,
    extra: Optional[Dict[str, Any]] = None,
) -> str:
    platform = document.get("platform") or ""
    frontmatter = {
        "title": document.get("title") or "",
        "source": PLATFORM_LABELS.get(platform, platform or "未知来源"),
        "platform": platform,
        "url": document.get("source_url") or "",
        "duration": int(document.get("duration") or 0),
        "processed_at": processed_at.strftime("%Y-%m-%dT%H:%M:%S"),
        "tags": document.get("tags") or [],
        "summary": _one_line(document.get("summary") or ""),
        "key_points": document.get("key_points") or [],
        "quotes": document.get("quotes") or [],
        "related": [f"[[{name}]]" for name in (document.get("collections") or [])],
        "pageboy_schema": BILI_SCHEMA,
        "pageboy_id": document.get("document_id") or "",
        "pageboy_task_id": document.get("task_id") or document.get("document_id") or "",
        "pageboy_kind": "summary",
        "status": document.get("status") or "processed",
    }
    if extra:
        frontmatter.update({key: value for key, value in extra.items() if value is not None})
    yaml_text = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    ).strip()
    return f"---\n{yaml_text}\n---\n"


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


def render_system_content(
    document: Dict[str, Any],
    body: str,
    segments: List[Dict[str, Any]],
) -> str:
    """系统生成内容：原笔记正文 + 原片引用。"""
    quotes_section = build_original_quotes_section(
        segments=segments,
        platform=document.get("platform") or "",
        url=document.get("source_url") or "",
        markdown=body,
    )
    return f"{(body or '').strip()}\n\n{quotes_section}"


def render_agent_block() -> str:
    return f"{AGENT_BEGIN}\n\n{AGENT_END}"


def render_new_file(frontmatter: str, system_content: str) -> str:
    """首次导出 / 冲突另存时使用的完整文件内容。"""
    return (
        f"{frontmatter}\n"
        f"{BILI_BEGIN}\n\n{system_content}\n\n{BILI_END}\n\n"
        f"{render_agent_block()}\n"
    )


def apply_system_update(
    existing_text: str,
    frontmatter: str,
    system_content: str,
    document: Dict[str, Any],
) -> Tuple[str, str]:
    """在已有文件上更新系统内容。

    - 有完整 bili 标记：只替换系统区块，Agent 区块与区块外内容原样保留
    - 标记被删除 / 不完整：不整篇覆盖，追加一个新的系统区块（必要时补 Agent 区块），
      返回 partial_update
    """
    fm_raw, rest = split_frontmatter(existing_text)
    span = find_system_block(rest)

    if span is not None:
        block = f"{BILI_BEGIN}\n\n{system_content}\n\n{BILI_END}"
        new_rest = rest[: span[0]] + block + rest[span[1]:]
        return f"{frontmatter}{new_rest}", "updated"

    # 标记缺失：只在 frontmatter 确认是本系统生成时替换头部，否则保持原文不动
    fm_data = _frontmatter_data(fm_raw)
    # 新旧键名都认：老笔记里是 bili_id / bili_task_id
    fm_id = fm_data.get("pageboy_id") or fm_data.get("bili_id") or ""
    fm_task_id = fm_data.get("pageboy_task_id") or fm_data.get("bili_task_id") or ""
    ours = bool(fm_data) and (
        str(fm_id) == str(document.get("document_id") or "")
        or str(fm_task_id) == str(document.get("task_id") or "")
    )
    if ours:
        prefix = f"{frontmatter}{rest}"
    else:
        prefix = existing_text

    if not prefix.endswith("\n"):
        prefix += "\n"
    appended = f"\n{BILI_BEGIN}\n\n{system_content}\n\n{BILI_END}\n"
    if not has_agent_block(prefix):
        appended += f"\n{render_agent_block()}\n"
    return prefix + appended, STATUS_PARTIAL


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


def _parse_dt(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(raw), fmt)
        except ValueError:
            continue
    return None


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
    """把笔记库 documents 记录导出到 Obsidian vault。"""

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
            "pageboy_id": document_id,
            "pageboy_task_id": "",
            "status": STATUS_FAILED,
            "file_path": "",
            "message": message,
            "error": message,
            "content_hash": "",
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "conflict": False,
        }

    def _resolve_document(self, document_id: str, db=None) -> Optional[Dict[str, Any]]:
        document = knowledge_dao.get_document(document_id, db=db)
        if document is not None:
            return document
        # 兼容：传入历史 task_id，且笔记库还没有这条记录
        note_file = self.note_output_dir / f"{document_id}.json"
        if note_file.exists():
            try:
                return register_document_from_note(
                    document_id, note=None, db=db, note_output_dir=self.note_output_dir
                )
            except Exception as e:
                logger.warning(f"补登记文档失败 (task_id={document_id})：{e}")
        return None

    def _load_document_body(
        self,
        document: Dict[str, Any],
    ) -> Tuple[str, List[Dict[str, Any]], datetime, Dict[str, Any]]:
        """优先读 note_results JSON（含转写分段），缺失时回退 documents.content。"""
        document_id = document.get("document_id") or ""
        task_id = document.get("task_id") or document_id
        for candidate in dict.fromkeys([task_id, document_id]):
            if not candidate:
                continue
            try:
                payload, processed_at = load_note_payload(candidate, self.note_output_dir)
            except KnowledgeExportError:
                continue
            body = payload.get("markdown") or document.get("content") or ""
            transcript = payload.get("transcript") or {}
            segments = transcript.get("segments") or []
            return body, segments, processed_at, payload

        body = document.get("content") or ""
        processed_at = _parse_dt(document.get("created_at")) or datetime.now()
        return body, [], processed_at, {}

    @staticmethod
    def _refresh_document_from_payload(
        document: Dict[str, Any],
        payload: Dict[str, Any],
        db=None,
    ) -> Dict[str, Any]:
        """note_results 比 documents 新时（手动重生成），用 JSON 刷新元信息与正文。"""
        if not payload:
            return document
        meta = _derive_metadata(payload)
        updated = knowledge_dao.upsert_document(
            document_id=document["document_id"],
            task_id=document.get("task_id") or document["document_id"],
            video_id=meta["video_id"] or None,
            platform=meta["platform"] or None,
            title=meta["title"] or None,
            duration=meta["duration"] if meta["duration"] else None,
            cover_url=meta["cover_url"] or None,
            source_url=meta["url"] or None,
            language=meta["language"] or None,
            content=payload.get("markdown") or None,
            verbatim_content=(payload.get("verbatim") or {}).get("markdown"),
            verbatim_status=(payload.get("verbatim") or {}).get("status"),
            db=db,
        )
        return updated or document

    @staticmethod
    def _enrich_from_payload(
        document: Dict[str, Any],
        payload: Dict[str, Any],
        db=None,
    ) -> Dict[str, Any]:
        """摘要 / 关键点 / 引用 / 标签兜底：数据库优先，缺失时用正文与 note JSON 补。"""
        body = payload.get("markdown") or document.get("content") or ""
        meta = _derive_metadata(payload) if payload else {}

        changed = False
        if not document.get("summary") and body:
            document["summary"] = extract_summary(body)
            changed = changed or bool(document["summary"])
        if not document.get("key_points") and body:
            document["key_points"] = extract_key_points(body)
            changed = changed or bool(document["key_points"])
        if not document.get("quotes") and body:
            document["quotes"] = extract_quotes(body)
            changed = changed or bool(document["quotes"])

        # 标签 / 合集：关系表 > 旧 JSON 列 > note JSON（raw_info）
        if not document.get("tags") and meta.get("tags"):
            document["tags"] = meta["tags"]
        if not document.get("collections") and meta.get("collections"):
            document["collections"] = meta["collections"]

        if changed:
            try:
                knowledge_dao.update_document_meta(
                    document_id=document["document_id"],
                    summary=document.get("summary"),
                    key_points=document.get("key_points"),
                    quotes=document.get("quotes"),
                    db=db,
                )
            except Exception as e:
                logger.warning(f"回写文档元信息失败（不影响导出）: {e}")
        return document

    def _write_verbatim_file(
        self,
        *,
        target: Path,
        document: Dict[str, Any],
        markdown: str,
        processed_at: datetime,
        verbatim: Dict[str, Any],
        summary_stem: str,
    ) -> Tuple[Optional[Path], str, str]:
        """写同目录的 `{summary_stem}-原文.md`，失败只返回状态不抛异常。"""
        verbatim_target = target.with_name(f"{target.stem}-原文.md")
        extra = {
            "pageboy_schema": "pageboy.verbatim/v1",
            "pageboy_kind": "verbatim",
            "pageboy_companion": f"[[{summary_stem}]]",
            "verbatim_ratio": verbatim.get("ratio"),
            "verbatim_status": verbatim.get("status") or "ok",
        }
        frontmatter = render_frontmatter(document, processed_at, extra)
        new_file = render_new_file(frontmatter, markdown.strip())
        status = STATUS_SUCCESS
        message = ""
        needs_write = True

        if verbatim_target.exists():
            try:
                existing = verbatim_target.read_text(encoding="utf-8")
            except OSError as exc:
                return None, STATUS_FAILED, f"读取已有原文失败：{exc}"
            if find_system_block(existing) is not None:
                final_text, mode = apply_system_update(
                    existing, frontmatter, markdown.strip(), document
                )
                if mode == STATUS_PARTIAL:
                    status = STATUS_PARTIAL
                    message = "原文系统标记缺失，已追加新区块"
                elif final_text == existing:
                    needs_write = False
                    message = "原文内容未变化，已幂等保留"
                else:
                    final_text = final_text
                    message = "已原地更新原文系统区块"
            elif _sha256(existing) == _sha256(new_file):
                final_text = existing
                needs_write = False
                message = "原文内容未变化，已幂等跳过写入"
            else:
                verbatim_target = _next_version_path(verbatim_target)
                final_text = new_file
                status = STATUS_CONFLICT
                message = f"原文目标文件没有系统标记且内容不同，已另存为 {verbatim_target.name}"
        else:
            final_text = new_file

        if needs_write:
            try:
                _atomic_write(verbatim_target, final_text)
            except OSError as exc:
                return None, STATUS_FAILED, f"写入原文文件失败：{exc}"
        return verbatim_target, status, message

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

        body, segments, processed_at, payload = self._load_document_body(document)
        if not body.strip():
            return self._fail(document["document_id"], "笔记正文为空，无法导出", db=db)

        verbatim = payload.get("verbatim") if isinstance(payload.get("verbatim"), dict) else {}
        verbatim_markdown = str(verbatim.get("markdown") or "").strip()
        verbatim_status = str(
            verbatim.get("status") or document.get("verbatim_status") or ""
        ).strip()
        if not verbatim_markdown:
            verbatim_markdown = str(document.get("verbatim_content") or "").strip()
        if not verbatim_markdown and verbatim.get("file"):
            try:
                candidate = Path(str(verbatim["file"]))
                if not candidate.is_absolute():
                    candidate = self.note_output_dir / candidate.name
                if candidate.is_file():
                    verbatim_markdown = candidate.read_text(encoding="utf-8").strip()
            except OSError:
                verbatim_markdown = ""
        if not verbatim_status and verbatim_markdown:
            verbatim_status = "ok"
        verbatim_available = bool(verbatim_markdown) and verbatim_status in ("ok", "partial")

        try:
            document = self._refresh_document_from_payload(document, payload, db=db)
        except Exception as e:
            logger.warning(f"用笔记结果刷新 documents 失败（继续使用库内数据）：{e}")
        document = self._enrich_from_payload(document, payload, db=db)

        try:
            vault_path = self.config_manager.resolve_vault_path(config)
        except KnowledgeConfigError as e:
            return self._fail(document["document_id"], str(e), db=db)

        folder = config.get("target_folder") or "Pageboy/Inbox"
        slug = slugify(document.get("title") or "")
        target = build_target_path(Path(vault_path), folder, processed_at, slug)

        companion_name = f"{target.stem}-原文"
        summary_extra = {"pageboy_companion": f"[[{companion_name}]]"} if verbatim_available else {}
        frontmatter = render_frontmatter(document, processed_at, summary_extra)
        system_content = render_system_content(document, body, segments)
        new_file = render_new_file(frontmatter, system_content)

        last = knowledge_dao.get_last_export(document["document_id"], db=db)
        last_path = Path(last.file_path) if last and last.file_path else None
        same_location = bool(last_path and last_path.parent == target.parent)

        status = STATUS_SUCCESS
        message = ""
        final_text = new_file
        conflict = False
        needs_write = True

        if same_location and last_path.exists():
            target = last_path
            try:
                existing_text = last_path.read_text(encoding="utf-8")
            except OSError as e:
                return self._fail(
                    document["document_id"],
                    f"读取已有笔记失败：{last_path}（{e}）",
                    db=db,
                )
            existing_hash = _sha256(existing_text)
            has_block = find_system_block(existing_text) is not None

            if has_block:
                # 正常契约文件：无论用户是否改过，都只替换系统区块
                final_text, mode = apply_system_update(
                    existing_text, frontmatter, system_content, document
                )
                if mode == STATUS_PARTIAL:
                    status = STATUS_PARTIAL
                    message = "检测到系统标记缺失，未整篇覆盖，已追加新的系统区块（partial_update）"
                elif final_text == existing_text:
                    needs_write = False
                    message = "内容未变化，已幂等保留现有文件"
                else:
                    message = "已原地更新系统区块"
            elif existing_hash != (last.content_hash or ""):
                # 标记被手删且内容被改过：追加新区块，partial_update
                final_text, mode = apply_system_update(
                    existing_text, frontmatter, system_content, document
                )
                status = STATUS_PARTIAL
                message = "检测到系统标记缺失，未整篇覆盖，已追加新的系统区块（partial_update）"
            elif existing_hash == _sha256(new_file):
                final_text = existing_text
                needs_write = False
                message = "内容未变化，已幂等跳过写入"
            else:
                # 文件未被改过（可能是旧版无标记格式）：安全整篇升级
                final_text = new_file
                message = "导出成功"
        elif target.exists():
            try:
                existing_text = target.read_text(encoding="utf-8")
            except OSError as e:
                return self._fail(
                    document["document_id"],
                    f"读取目标文件失败：{target}（{e}）",
                    db=db,
                )

            if find_system_block(existing_text) is not None:
                final_text, mode = apply_system_update(
                    existing_text, frontmatter, system_content, document
                )
                if mode == STATUS_PARTIAL:
                    status = STATUS_PARTIAL
                    message = "目标文件系统标记不完整，已追加新的系统区块（partial_update）"
                elif final_text == existing_text:
                    needs_write = False
                    message = "内容未变化，已幂等保留现有文件"
                else:
                    message = "已原地更新系统区块"
            elif _sha256(existing_text) == _sha256(new_file):
                final_text = existing_text
                needs_write = False
                message = "内容未变化，已幂等跳过写入"
            else:
                # 没有系统标记、内容也不同：视为用户文件，另存版本
                target = _next_version_path(target)
                final_text = new_file
                status = STATUS_CONFLICT
                conflict = True
                message = f"目标文件没有系统标记且内容不同，未覆盖，已另存为 {target.name}"
        else:
            message = "导出成功"

        if not message:
            message = "导出成功"

        if needs_write:
            try:
                _atomic_write(target, final_text)
            except OSError as e:
                return self._fail(
                    document["document_id"],
                    f"写入 Obsidian vault 失败：{target}（{e}）",
                    db=db,
                )

        content_hash = _sha256(final_text)

        # ---- 书面原文：同目录第二份文件，与总结互相链接 ----
        verbatim_file_path = ""
        verbatim_status_result = ""
        verbatim_error = ""
        if verbatim_available:
            verbatim_target, verbatim_status_result, verbatim_error = self._write_verbatim_file(
                target=target,
                document=document,
                markdown=verbatim_markdown,
                processed_at=processed_at,
                verbatim=verbatim,
                summary_stem=target.stem,
            )
            if verbatim_target is not None:
                verbatim_file_path = str(verbatim_target)
                if verbatim_status_result == STATUS_CONFLICT:
                    status = STATUS_CONFLICT
                    conflict = True
                    message = (
                        f"{message}；原文目标文件没有系统标记且内容不同，"
                        f"已另存为 {verbatim_target.name}"
                    )
                elif verbatim_status_result == STATUS_PARTIAL:
                    if status == STATUS_SUCCESS:
                        status = STATUS_PARTIAL
                    message = f"{message}；原文系统标记缺失，已追加新区块"
        else:
            reason = verbatim.get("reason") or verbatim_status or "未生成"
            verbatim_error = f"书面原文不可用（{reason}）"
            message = f"{message}；书面原文未生成，仅导出总结"

        try:
            knowledge_dao.add_export_record(
                document_id=document["document_id"],
                file_path=str(target),
                status=status,
                content_hash=content_hash,
                error=message if status in (STATUS_CONFLICT, STATUS_PARTIAL) else "",
                verbatim_file_path=verbatim_file_path,
                db=db,
            )
        except Exception as e:
            # 文件已经写入成功，记录失败不应让调用方误判为导出失败
            logger.error(f"写入导出记录失败（文件已写出）：{e}")

        exported_at = (now or datetime.now()).isoformat(timespec="seconds")
        result = {
            "document_id": document["document_id"],
            "pageboy_id": document["document_id"],
            "pageboy_task_id": document.get("task_id") or document["document_id"],
            "status": status,
            "file_path": str(target),
            "verbatim_file_path": verbatim_file_path,
            "verbatim_status": verbatim_status_result or (verbatim_status if verbatim_available else ""),
            "message": message,
            "error": message if status in (STATUS_CONFLICT, STATUS_PARTIAL) else "",
            "verbatim_error": verbatim_error,
            "content_hash": content_hash,
            "exported_at": exported_at,
            "conflict": conflict,
        }

        _dispatch_webhook(config, {
            "event": "knowledge.export",
            **{k: result[k] for k in (
                "document_id", "pageboy_id", "pageboy_task_id", "status", "file_path", "exported_at"
            )},
            "title": document.get("title") or "",
            "url": document.get("source_url") or "",
            "conflict": conflict,
        })
        logger.info(
            f"知识库导出完成 (document_id={document['document_id']}, status={status}, path={target})"
        )
        return result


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
        # 笔记库地基可能已经在生成链路里 upsert 过 documents，这里只在缺失时补登记，
        # 避免两条写入路径互相覆盖。
        document = knowledge_dao.get_document(task_id, db=db)
        if document is None:
            document = register_document_from_note(
                task_id, note=note, db=db,
                note_output_dir=(exporter.note_output_dir if exporter else None),
            )
        result["registered"] = True
        result["document_id"] = document["document_id"]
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
        export_result = exp.export_document(document["document_id"], db=db)
        result["exported"] = export_result["status"] in _WRITTEN_STATUSES
        result["export"] = export_result
        result["reason"] = export_result["message"]
    except Exception as e:
        logger.warning(f"自动导出到 Obsidian 失败（不影响笔记生成）: {e}")
        result["reason"] = f"自动导出失败：{e}"
    return result
