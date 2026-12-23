"""每日简报 / 每周回顾生成。

文件位置（固定路径，不跟随手记的 Inbox 目录走）：
  <vault>/Pageboy/Daily/YYYY-MM-DD.md
  <vault>/Pageboy/Weekly/YYYY-Www.md
  旧版写在 <vault>/BiliNote/... 下；vault 里已有旧目录时继续写旧目录，不打断已有数据。

契约与单篇笔记一致：系统内容包在 `<!-- pageboy:begin -->...<!-- pageboy:end -->`，
`<!-- agent:begin -->...<!-- agent:end -->` 留给维护 Agent；重跑只替换系统区块。

数据来源：
  - 收录清单 / 最值得回看：documents 表，确定性规则
  - 值得记住、连接、问题、种子、主题、重复观点、缺口、建议、选题：LLM
  - LLM 给出的 document_id 一律用当天/当周文档集合校验，编造的引用直接丢弃
"""

import json
import os
import re
from collections import Counter
from datetime import date as date_cls
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

import yaml
from sqlalchemy.orm import Session

from app.db import knowledge_dao
from app.services.knowledge_config_manager import (
    KnowledgeConfigError,
    KnowledgeConfigManager,
    knowledge_config_manager,
)
from app.services.knowledge_export import (
    STATUS_FAILED,
    STATUS_PARTIAL,
    STATUS_SUCCESS,
    _atomic_write,
    _sha256,
    apply_system_update,
    render_new_file,
)
from app.utils.logger import get_logger

logger = get_logger(__name__)

BRIEFING_SCHEMA = "pageboy.briefing/v1"
DAILY_DIR = "Pageboy/Daily"
WEEKLY_DIR = "Pageboy/Weekly"
# 旧版目录：vault 里已经有 BiliNote/Daily 时继续写在那里，避免历史简报被切成两处
LEGACY_DAILY_DIR = "BiliNote/Daily"
LEGACY_WEEKLY_DIR = "BiliNote/Weekly"
STATUS_SKIPPED = "skipped"

BRIEFING_TYPES = ("daily", "weekly")

# LLM 接口：输入完整 prompt，返回 JSON 对象
LLMCall = Callable[[str], Dict[str, Any]]

DAILY_PROMPT = """你是个人知识流水线的编辑。下面是 {date} 收录的笔记（JSON 数组）。
请只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释。

要求：
1. highlights：最值得记住的要点，最多 3 条；每条必须引用一个已有 document_id，不要编造。
2. connections：两篇笔记之间的连接，最多 2 条；from_document_id / to_document_id 必须来自列表且不相同。
3. question：读完这些笔记后最值得追问的一个问题。
4. content_seed：一个可以发展成内容选题的想法，包含 title 和 angle。
5. 信息不足时宁可少给，不要凑数；不要输出 URL、文件名或列表里不存在的标题。

输出结构：
{{"highlights":[{{"document_id":"...","reason":"..."}}],
  "connections":[{{"from_document_id":"...","to_document_id":"...","insight":"..."}}],
  "question":"...",
  "content_seed":{{"title":"...","angle":"..."}}}}

笔记：
{documents}
"""

WEEKLY_PROMPT = """你是个人知识流水线的编辑。下面是 {period} 收录的笔记（JSON 数组）。
请只输出一个 JSON 对象，不要 Markdown 代码块，不要额外解释。

要求：
1. themes：本周主题，最多 5 条；每条用 document_ids（数组）引用已有笔记，引用必须真实存在。
2. repeated_viewpoints：重复出现的观点，最多 5 条；每条用 document_ids 至少引用 2 篇不同笔记。
   没有就返回空数组，不要硬凑。
3. knowledge_gaps：知识缺口，最多 5 条，用 gap/why 两个字段说明。
4. next_week_suggestions：下周建议，字符串数组，最多 5 条。
5. content_ideas：可发展选题，最多 5 条，用 title/angle 两个字段。
6. 不要输出 URL、文件名或列表里不存在的 document_id。

输出结构：
{{"themes":[{{"title":"...","summary":"...","document_ids":["..."]}}],
  "repeated_viewpoints":[{{"viewpoint":"...","document_ids":["...","..."]}}],
  "knowledge_gaps":[{{"gap":"...","why":"..."}}],
  "next_week_suggestions":["..."],
  "content_ideas":[{{"title":"...","angle":"..."}}]}}

笔记：
{documents}
"""


class BriefingError(Exception):
    """简报前置条件不满足，message 为中文。"""


# ---------------- 纯函数 ----------------


def parse_briefing_date(value: Optional[str], default: Optional[date_cls] = None) -> date_cls:
    text = str(value or "").strip()
    if not text:
        return default or datetime.now().date()
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise BriefingError(f"日期格式应为 YYYY-MM-DD，例如 {datetime.now().date().isoformat()}")


def daily_key(target: date_cls) -> str:
    return f"briefing:daily:{target.isoformat()}"


def week_label(target: date_cls) -> str:
    iso = target.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def weekly_key(target: date_cls) -> str:
    return f"briefing:weekly:{week_label(target)}"


def week_range(target: date_cls) -> Tuple[date_cls, date_cls]:
    start = target - timedelta(days=target.weekday())
    return start, start + timedelta(days=6)


def _briefing_dir(vault: Path, new_dir: str, legacy_dir: str) -> str:
    """新目录不存在而旧目录已存在时沿用旧目录，保证升级后简报仍写回原处。"""
    if not (vault / new_dir).exists() and (vault / legacy_dir).exists():
        return legacy_dir
    return new_dir


def briefing_path(vault: Path, kind: str, target: date_cls) -> Path:
    if kind == "daily":
        folder = _briefing_dir(vault, DAILY_DIR, LEGACY_DAILY_DIR)
        return vault / folder / f"{target.isoformat()}.md"
    folder = _briefing_dir(vault, WEEKLY_DIR, LEGACY_WEEKLY_DIR)
    return vault / folder / f"{week_label(target)}.md"


def build_obsidian_uri(vault: Path, path: Path) -> str:
    """生成 obsidian://open 链接；vault 名与 vault 内相对路径都做 URL 编码。"""
    try:
        relative = path.relative_to(vault).as_posix()
    except ValueError:
        relative = path.name
    return (
        "obsidian://open?"
        f"vault={quote(vault.name or 'vault', safe='')}"
        f"&file={quote(relative, safe='')}"
    )


def _frontmatter(data: Dict[str, Any]) -> str:
    yaml_text = yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, default_flow_style=False
    ).strip()
    return f"---\n{yaml_text}\n---\n"


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any, limit: int = 0) -> str:
    text = str(value or "").strip()
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\((?:https?://|www\.)[^)]*\)")
_URL_RE = re.compile(r"https?://\S+")
_WIKILINK_RE = re.compile(r"\[\[[^\]]+\]\]")


def _safe_text(value: Any, limit: int = 0) -> str:
    """LLM 文本里只允许纯文字：剔除它自己编的链接 / 双链，引用统一由我们按 ID 生成。"""
    text = _text(value, limit)
    text = _MD_LINK_RE.sub(r"\1", text)
    text = _WIKILINK_RE.sub("", text)
    text = _URL_RE.sub("", text)
    return " ".join(text.split())


def _doc_date(document: Dict[str, Any]) -> Optional[date_cls]:
    raw = document.get("created_at") or ""
    try:
        return datetime.fromisoformat(str(raw)).date()
    except ValueError:
        return None


def _doc_link(document: Dict[str, Any], vault: Path, db=None) -> str:
    """只使用库内信息生成引用：优先指向已导出的 Obsidian 文件，否则回退原链接。"""
    title = _text(document.get("title")) or document.get("document_id") or "未命名笔记"
    try:
        record = knowledge_dao.get_last_export(document.get("document_id") or "", db=db)
        file_path = record.file_path if record else ""
    except Exception:
        file_path = ""
    if file_path:
        try:
            relative = Path(file_path).resolve().relative_to(vault.resolve())
            return f"[[{relative.with_suffix('').as_posix()}|{title}]]"
        except (ValueError, OSError):
            pass
    url = _text(document.get("source_url"))
    if url:
        return f"[{title}]({url})"
    return title


def _doc_brief(document: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "document_id": document.get("document_id"),
        "title": _text(document.get("title")),
        "platform": document.get("platform") or "",
        "summary": _text(document.get("summary"), 300),
        "tags": document.get("tags") or [],
        "favorite": bool(document.get("favorite")),
        "url": document.get("source_url") or "",
        "created_at": document.get("created_at") or "",
    }


def parse_llm_json(content: Any) -> Dict[str, Any]:
    """兼容 ```json 代码块与前后杂文本。"""
    if isinstance(content, dict):
        return content
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise BriefingError("LLM 返回内容不是有效 JSON")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError as e:
        raise BriefingError(f"LLM 返回 JSON 解析失败：{e}")
    if not isinstance(data, dict):
        raise BriefingError("LLM 返回内容不是 JSON 对象")
    return data


def default_llm_json(prompt: str) -> Dict[str, Any]:
    """默认 LLM：取第一个启用供应商下的第一个模型，不读取/写入任何密钥。"""
    from app.db.engine import SessionLocal
    from app.db.models.models import Model
    from app.db.models.providers import Provider

    db = SessionLocal()
    try:
        provider = (
            db.query(Provider)
            .filter(Provider.enabled == 1)
            .order_by(Provider.created_at.asc(), Provider.id.asc())
            .first()
        )
        if provider is None or not str(provider.api_key or "").strip():
            raise BriefingError("未配置可用的模型供应商，请先在「模型供应商」页填写 API Key")
        model = (
            db.query(Model)
            .filter(Model.provider_id == provider.id)
            .order_by(Model.id.asc())
            .first()
        )
        if model is None:
            raise BriefingError("当前模型供应商下没有可用模型，请先在「模型供应商」页添加模型")
        api_key, base_url, model_name = provider.api_key, provider.base_url, model.model_name
    finally:
        db.close()

    from app.utils.openai_client import build_openai_client

    timeout = float(os.getenv("KNOWLEDGE_LLM_TIMEOUT", "120"))
    client = build_openai_client(
        api_key, base_url, key_label="模型供应商的 API Key", timeout=timeout
    )
    response = client.chat.completions.create(
        model=model_name,
        messages=[
            {"role": "system", "content": "你是严谨的中文知识编辑，只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
    )
    content = response.choices[0].message.content if response.choices else ""
    return parse_llm_json(content)


# ---------------- 服务 ----------------


class BriefingService:
    def __init__(
        self,
        config_manager: Optional[KnowledgeConfigManager] = None,
        llm_call: Optional[LLMCall] = None,
        vault_path: Optional[Path] = None,
    ):
        self.config_manager = config_manager or knowledge_config_manager
        self._llm_call = llm_call
        self._vault_override = Path(vault_path) if vault_path else None

    # -------- 对外入口 --------

    def generate_daily(self, on_date: Optional[date_cls] = None, db: Optional[Session] = None) -> Dict[str, Any]:
        target = on_date or datetime.now().date()
        key = daily_key(target)
        start = datetime.combine(target, time.min)
        documents = knowledge_dao.list_documents_between(
            start, start + timedelta(days=1), db=db
        )
        period = {"start": target.isoformat(), "end": target.isoformat()}
        if not documents:
            return self._skip(key, "daily", target, period, "当天没有新增笔记，未生成简报", db=db)

        try:
            config = self.config_manager.get_config(db=db)
            vault = self._vault(config)
            data = self._llm(
                DAILY_PROMPT.format(
                    date=target.isoformat(),
                    documents=json.dumps([_doc_brief(d) for d in documents], ensure_ascii=False, indent=2),
                )
            )
        except KnowledgeConfigError:
            # 路径类前置条件交给路由返回 400 + 可照做的提示；不记「生成失败」导出记录
            raise
        except Exception as e:
            return self._fail(key, "daily", target, period, f"每日简报生成失败：{e}", db=db)

        validated = self._validate_daily(data, documents)
        system = self._render_daily(target, documents, validated, vault, db)
        return self._write(
            key,
            "daily",
            target,
            period,
            documents,
            system,
            config,
            vault,
            db,
        )

    def generate_weekly(self, on_date: Optional[date_cls] = None, db: Optional[Session] = None) -> Dict[str, Any]:
        target = on_date or datetime.now().date()
        key = weekly_key(target)
        start_date, end_date = week_range(target)
        start = datetime.combine(start_date, time.min)
        documents = knowledge_dao.list_documents_between(
            start, start + timedelta(days=7), db=db
        )
        period = {"start": start_date.isoformat(), "end": end_date.isoformat()}
        if not documents:
            return self._skip(key, "weekly", target, period, "本周没有新增笔记，未生成周报", db=db)

        try:
            config = self.config_manager.get_config(db=db)
            vault = self._vault(config)
            data = self._llm(
                WEEKLY_PROMPT.format(
                    period=f"{period['start']} ~ {period['end']}",
                    documents=json.dumps([_doc_brief(d) for d in documents], ensure_ascii=False, indent=2),
                )
            )
        except KnowledgeConfigError:
            raise
        except Exception as e:
            return self._fail(key, "weekly", target, period, f"每周回顾生成失败：{e}", db=db)

        validated = self._validate_weekly(data, documents, target)
        system = self._render_weekly(target, documents, validated, vault, db)
        return self._write(
            key,
            "weekly",
            target,
            period,
            documents,
            system,
            config,
            vault,
            db,
        )

    def read_briefing(
        self, kind: str, on_date: Optional[date_cls] = None, db: Optional[Session] = None
    ) -> Dict[str, Any]:
        if kind not in BRIEFING_TYPES:
            raise BriefingError("type 只能是 daily 或 weekly")
        target = on_date or datetime.now().date()
        config = self.config_manager.get_config(db=db)
        vault = self._vault(config)
        path = briefing_path(vault, kind, target)
        content = ""
        exists = path.exists()
        if exists:
            try:
                content = path.read_text(encoding="utf-8")
            except OSError as e:
                raise BriefingError(f"读取简报文件失败：{path}（{e}）")
        key = daily_key(target) if kind == "daily" else weekly_key(target)
        records = knowledge_dao.list_export_records(document_id=key, limit=10, db=db)
        generated_at = None
        try:
            last = knowledge_dao.get_last_export(
                key, statuses=(STATUS_SUCCESS, STATUS_PARTIAL), db=db
            )
            if last is not None and last.exported_at:
                generated_at = last.exported_at.isoformat(sep=" ", timespec="seconds")
        except Exception as e:
            logger.warning(f"读取简报生成时间失败（{key}）：{e}")

        return {
            "type": kind,
            "date": target.isoformat(),
            "week": week_label(target) if kind == "weekly" else "",
            "document_id": key,
            "path": str(path),
            "exists": exists,
            "content": content,
            "records": records,
            "obsidian_uri": build_obsidian_uri(vault, path),
            "generated_at": generated_at,
        }

    # -------- LLM 与校验 --------

    def _llm(self, prompt: str) -> Dict[str, Any]:
        data = self._llm_call(prompt) if self._llm_call else default_llm_json(prompt)
        if isinstance(data, str):
            return parse_llm_json(data)
        if not isinstance(data, dict):
            raise BriefingError("LLM 返回内容不是 JSON 对象")
        return data

    def _validate_daily(self, data: Dict[str, Any], documents: List[Dict[str, Any]]) -> Dict[str, Any]:
        allowed = {str(d.get("document_id")) for d in documents if d.get("document_id")}
        limit = min(3, len(documents))

        highlights: List[Dict[str, str]] = []
        seen = set()
        for item in _as_list(data.get("highlights")):
            if not isinstance(item, dict):
                continue
            document_id = _text(item.get("document_id") or item.get("id"))
            if document_id not in allowed or document_id in seen:
                continue
            seen.add(document_id)
            highlights.append(
                {"document_id": document_id, "reason": _safe_text(item.get("reason") or item.get("why"), 160)}
            )
            if len(highlights) >= limit:
                break

        connections: List[Dict[str, str]] = []
        for item in _as_list(data.get("connections")):
            if not isinstance(item, dict):
                continue
            left = _text(item.get("from_document_id") or item.get("from") or item.get("source"))
            right = _text(item.get("to_document_id") or item.get("to") or item.get("target"))
            if left not in allowed or right not in allowed or left == right:
                continue
            if any(c["from"] == left and c["to"] == right for c in connections):
                continue
            connections.append(
                {"from": left, "to": right, "insight": _safe_text(item.get("insight"), 160)}
            )
            if len(connections) >= 2:
                break

        seed = data.get("content_seed")
        seed_data = {}
        if isinstance(seed, dict):
            seed_data = {
                "title": _safe_text(seed.get("title"), 80),
                "angle": _safe_text(seed.get("angle"), 200),
            }
            if not seed_data["title"] and not seed_data["angle"]:
                seed_data = {}

        return {
            "highlights": highlights,
            "connections": connections,
            "question": _safe_text(data.get("question"), 300),
            "content_seed": seed_data,
        }

    def _validate_weekly(
        self, data: Dict[str, Any], documents: List[Dict[str, Any]], target: date_cls
    ) -> Dict[str, Any]:
        allowed = {str(d.get("document_id")) for d in documents if d.get("document_id")}

        def _refs(values: Any) -> List[str]:
            result: List[str] = []
            for value in _as_list(values):
                document_id = _text(value)
                if document_id in allowed and document_id not in result:
                    result.append(document_id)
            return result

        themes = []
        for item in _as_list(data.get("themes")):
            if not isinstance(item, dict):
                continue
            refs = _refs(item.get("document_ids") or item.get("documents"))
            title = _safe_text(item.get("title"), 80)
            if not title or not refs:
                continue
            themes.append({"title": title, "summary": _safe_text(item.get("summary"), 240), "refs": refs})
            if len(themes) >= 5:
                break

        repeated = []
        for item in _as_list(data.get("repeated_viewpoints") or data.get("repeated")):
            if not isinstance(item, dict):
                continue
            refs = _refs(item.get("document_ids") or item.get("documents"))
            viewpoint = _safe_text(item.get("viewpoint"), 200)
            # 重复观点必须至少有两篇真实笔记支撑，否则视为编造
            if not viewpoint or len(refs) < 2:
                continue
            repeated.append({"viewpoint": viewpoint, "refs": refs})
            if len(repeated) >= 5:
                break

        gaps = []
        for item in _as_list(data.get("knowledge_gaps") or data.get("gaps")):
            if isinstance(item, dict):
                gap = _safe_text(item.get("gap") or item.get("title"), 160)
                why = _safe_text(item.get("why") or item.get("detail"), 240)
            else:
                gap, why = _safe_text(item, 160), ""
            if gap:
                gaps.append({"gap": gap, "why": why})
            if len(gaps) >= 5:
                break

        suggestions = []
        for item in _as_list(data.get("next_week_suggestions") or data.get("suggestions")):
            text = _safe_text(item.get("suggestion") if isinstance(item, dict) else item, 200)
            if text:
                suggestions.append(text)
            if len(suggestions) >= 5:
                break

        ideas = []
        for item in _as_list(data.get("content_ideas") or data.get("ideas")):
            if not isinstance(item, dict):
                continue
            title = _safe_text(item.get("title"), 80)
            angle = _safe_text(item.get("angle"), 200)
            if title or angle:
                ideas.append({"title": title, "angle": angle})
            if len(ideas) >= 5:
                break

        return {
            "themes": themes,
            "repeated": repeated,
            "gaps": gaps,
            "suggestions": suggestions,
            "ideas": ideas,
            "top_documents": self._top_documents(documents, target, 5),
        }

    @staticmethod
    def _top_documents(
        documents: List[Dict[str, Any]], reference_date: date_cls, limit: int = 5
    ) -> List[Dict[str, Any]]:
        """最值得回看的 N 篇：收藏优先，其次最近，再按标签覆盖度。"""
        tag_frequency = Counter()
        for document in documents:
            for tag in document.get("tags") or []:
                tag_frequency[tag] += 1

        scored = []
        for index, document in enumerate(documents):
            tag_score = sum(10.0 / max(1, tag_frequency[tag]) for tag in document.get("tags") or [])
            reasons = []
            score = 0.0
            if document.get("favorite"):
                score += 100
                reasons.append("收藏")
            document_date = _doc_date(document)
            if document_date:
                days_ago = max(0, (reference_date - document_date).days)
                recency = max(0, 7 - days_ago) * 2
                score += recency
                if days_ago <= 2:
                    reasons.append("最近收录")
            else:
                recency = 0
            if document.get("tags"):
                reasons.append(f"覆盖 {len(document.get('tags') or [])} 个标签")
            score += tag_score
            scored.append((score, recency, -index, document, reasons))

        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        result = []
        for _, _, _, document, reasons in scored[:limit]:
            result.append(
                {
                    "document": document,
                    "reason": " / ".join(reasons) if reasons else "本周收录",
                }
            )
        return result

    # -------- 渲染 --------

    def _render_daily(
        self,
        target: date_cls,
        documents: List[Dict[str, Any]],
        data: Dict[str, Any],
        vault: Path,
        db=None,
    ) -> str:
        by_id = {d["document_id"]: d for d in documents}
        lines = [f"# 每日简报 · {target.isoformat()}", ""]
        lines.append(f"> 今日收录 {len(documents)} 篇。")
        lines.extend(["", "## 今日收录", ""])
        for document in documents:
            summary = _text(document.get("summary"), 120)
            link = _doc_link(document, vault, db)
            lines.append(f"- {link}" + (f" — {summary}" if summary else ""))

        lines.extend(["", "## 三条值得记住", ""])
        if data["highlights"]:
            for index, item in enumerate(data["highlights"], 1):
                document = by_id[item["document_id"]]
                title = _text(document.get("title")) or item["document_id"]
                reason = item["reason"] or "值得回看"
                lines.append(f"{index}. **{title}** — {reason}")
        else:
            lines.append("- 本次没有可确认的要点。")

        lines.extend(["", "## 两个连接", ""])
        if data["connections"]:
            for item in data["connections"]:
                left = _doc_link(by_id[item["from"]], vault, db)
                right = _doc_link(by_id[item["to"]], vault, db)
                insight = item["insight"] or "主题相关"
                lines.append(f"- {left} ↔ {right}：{insight}")
        else:
            lines.append("- 暂无可确认的连接。")

        lines.extend(["", "## 一个问题", "", data["question"] or "本次没有生成问题。"])
        seed = data["content_seed"]
        lines.extend(["", "## 一个内容种子", ""])
        if seed:
            lines.append(f"**{seed['title'] or '未命名选题'}**：{seed['angle'] or '暂无展开角度'}")
        else:
            lines.append("本次没有生成内容种子。")
        return "\n".join(lines).strip()

    def _render_weekly(
        self,
        target: date_cls,
        documents: List[Dict[str, Any]],
        data: Dict[str, Any],
        vault: Path,
        db=None,
    ) -> str:
        by_id = {d["document_id"]: d for d in documents}
        start, end = week_range(target)
        lines = [f"# 每周回顾 · {week_label(target)}", ""]
        lines.append(f"> {start.isoformat()} ~ {end.isoformat()} · 本周收录 {len(documents)} 篇。")

        lines.extend(["", "## 本周主题", ""])
        if data["themes"]:
            for theme in data["themes"]:
                refs = "、".join(_doc_link(by_id[doc_id], vault, db) for doc_id in theme["refs"])
                lines.append(f"### {theme['title']}")
                lines.append("")
                if theme["summary"]:
                    lines.append(theme["summary"])
                    lines.append("")
                lines.append(f"引用：{refs}")
                lines.append("")
        else:
            lines.extend(["本周暂无足够素材归纳主题。", ""])

        lines.extend(["## 重复观点", ""])
        if data["repeated"]:
            for item in data["repeated"]:
                refs = "、".join(_doc_link(by_id[doc_id], vault, db) for doc_id in item["refs"])
                lines.append(f"- {item['viewpoint']}（{refs}）")
        else:
            lines.append("- 本周没有明显重复观点。")
        lines.append("")

        lines.extend(["## 知识缺口", ""])
        if data["gaps"]:
            for item in data["gaps"]:
                lines.append(f"- {item['gap']}" + (f"：{item['why']}" if item["why"] else ""))
        else:
            lines.append("- 暂无明显知识缺口。")
        lines.append("")

        lines.extend(["## 下周建议", ""])
        if data["suggestions"]:
            lines.extend(f"- {item}" for item in data["suggestions"])
        else:
            lines.append("- 暂无建议。")
        lines.append("")

        lines.extend(["## 可发展选题", ""])
        if data["ideas"]:
            for item in data["ideas"]:
                lines.append(f"- **{item['title'] or '未命名选题'}**：{item['angle'] or '暂无展开角度'}")
        else:
            lines.append("- 暂无选题。")
        lines.append("")

        lines.extend(["## 最值得回看的 5 篇", ""])
        for index, item in enumerate(data["top_documents"], 1):
            link = _doc_link(item["document"], vault, db)
            lines.append(f"{index}. {link} — {item['reason']}")
        return "\n".join(lines).strip()

    # -------- 写盘与记录 --------

    def _vault(self, config: Dict[str, Any]) -> Path:
        if self._vault_override is not None:
            return self._vault_override
        return self.config_manager.resolve_vault_path(config)

    def _render_frontmatter(self, kind: str, target: date_cls, key: str, count: int) -> str:
        data: Dict[str, Any] = {
            "title": f"每日简报 · {target.isoformat()}" if kind == "daily" else f"每周回顾 · {week_label(target)}",
            "pageboy_schema": BRIEFING_SCHEMA,
            "pageboy_id": key,
            "pageboy_task_id": key,
            "type": kind,
            "date": target.isoformat(),
            "documents": count,
            "status": "generated",
        }
        if kind == "weekly":
            start, end = week_range(target)
            data["week"] = week_label(target)
            data["period_start"] = start.isoformat()
            data["period_end"] = end.isoformat()
        return _frontmatter(data)

    def _write(
        self,
        key: str,
        kind: str,
        target: date_cls,
        period: Dict[str, str],
        documents: List[Dict[str, Any]],
        system_content: str,
        config: Dict[str, Any],
        vault: Path,
        db=None,
    ) -> Dict[str, Any]:
        path = briefing_path(vault, kind, target)
        frontmatter = self._render_frontmatter(kind, target, key, len(documents))
        owner = {"document_id": key, "task_id": key}
        status = STATUS_SUCCESS
        message = "生成成功"
        needs_write = True

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                existing = path.read_text(encoding="utf-8")
                final_text, mode = apply_system_update(existing, frontmatter, system_content, owner)
                if mode == STATUS_PARTIAL:
                    status = STATUS_PARTIAL
                    message = "系统标记缺失，已追加新的系统区块（partial_update）"
                elif final_text == existing:
                    needs_write = False
                    message = "内容未变化，已幂等保留现有文件"
                else:
                    message = "已更新系统区块"
                if needs_write:
                    _atomic_write(path, final_text)
                final_text = final_text if needs_write else existing
            else:
                final_text = render_new_file(frontmatter, system_content)
                _atomic_write(path, final_text)
        except OSError as e:
            return self._fail(
                key, kind, target, period,
                f"写入简报文件失败：{path}（{e}）", db=db, status=STATUS_FAILED,
            )

        content_hash = _sha256(final_text)
        knowledge_dao.add_export_record(
            document_id=key,
            file_path=str(path),
            status=status,
            content_hash=content_hash,
            error=message if status == STATUS_PARTIAL else "",
            db=db,
        )
        return self._result(
            key, kind, target, period, status, message,
            path=str(path), content_hash=content_hash, count=len(documents),
        )

    def _skip(
        self, key: str, kind: str, target: date_cls, period: Dict[str, str], message: str, db=None
    ) -> Dict[str, Any]:
        knowledge_dao.add_export_record(
            document_id=key, file_path="", status=STATUS_SKIPPED, error=message, db=db
        )
        return self._result(key, kind, target, period, STATUS_SKIPPED, message, count=0)

    def _fail(
        self,
        key: str,
        kind: str,
        target: date_cls,
        period: Dict[str, str],
        message: str,
        db=None,
        status: str = STATUS_FAILED,
    ) -> Dict[str, Any]:
        logger.warning(message)
        knowledge_dao.add_export_record(
            document_id=key, file_path="", status=status, error=message, db=db
        )
        return self._result(key, kind, target, period, status, message, error=message)

    @staticmethod
    def _result(
        key: str,
        kind: str,
        target: date_cls,
        period: Dict[str, str],
        status: str,
        message: str,
        path: str = "",
        content_hash: str = "",
        count: int = 0,
        error: str = "",
    ) -> Dict[str, Any]:
        return {
            "document_id": key,
            "type": kind,
            "date": target.isoformat(),
            "week": week_label(target) if kind == "weekly" else "",
            "period": period,
            "status": status,
            "message": message,
            "file_path": path,
            "path": path,
            "content_hash": content_hash,
            "document_count": count,
            "error": error,
        }


briefing_service = BriefingService()
