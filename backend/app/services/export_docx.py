"""FR-28：笔记导出 Word（.docx），基于 python-docx（纯 Python，无浏览器依赖）。

结构映射：
- `#`/`##`/`###` → 标题 1/2/3；无序/有序列表 → 对应段落样式；
- `**粗体**`、`` `行内代码` `` 保留；`![](本地截图 URL)` → 内嵌图片（宽 14cm 等比），
  文件不存在则跳过并在文末注明「缺失截图 N 张」；
- 文档首部：标题、来源链接、平台、时长、生成时间、模型、预设名（有则写）；
- 字体：正文中文用「微软雅黑」回退，不内置字体文件。
"""

import json
import os
import re
import time
from pathlib import Path
from typing import List, Optional, Tuple

from app.utils.logger import get_logger

logger = get_logger(__name__)

try:
    import docx
    from docx import Document as DocxDocument
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    DOCX_AVAILABLE = True
except Exception:  # pragma: no cover - 打包漏收依赖时给明确错误而不是崩
    docx = None
    DocxDocument = None
    WD_ALIGN_PARAGRAPH = None
    qn = None
    Cm = Pt = RGBColor = None
    DOCX_AVAILABLE = False

try:
    from app.services.note import IMAGE_BASE_URL, IMAGE_OUTPUT_DIR
except Exception:
    IMAGE_BASE_URL = "/static/screenshots"
    IMAGE_OUTPUT_DIR = "./static/screenshots"

# 导出文件落这里：{NOTE_OUTPUT_DIR}/exports
_EXPORT_DIR = Path(os.getenv("NOTE_OUTPUT_DIR", "note_results")) / "exports"

_FONT_CN = "微软雅黑"
_ILLEGAL_FILENAME = re.compile(r'[\\/:*?"<>|]')


def _set_cn_font(run, name: str = _FONT_CN) -> None:
    """中文回退字体：python-docx 需要同时设 eastAsia 才能对中文生效。"""
    run.font.name = name
    try:
        run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    except Exception:
        pass


def _add_runs_with_inline(paragraph, text: str) -> None:
    """解析 `**粗体**` 与 `` `行内代码` ``，其余按普通文本。"""
    pattern = re.compile(r"(\*\*.+?\*\*|`[^`]+`)")
    for part in pattern.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
            _set_cn_font(run)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
        else:
            run = paragraph.add_run(part)
            _set_cn_font(run)


def _strip_timestamp(text: str) -> str:
    """`*Content-[mm:ss]` / `Content-[mm:ss]` 等 → 普通文本 `[mm:ss]`。"""
    text = re.sub(r"\*?Content-\[(\d{1,2}:\d{2}(?::\d{2})?)\]\*?", r"[\1]", text)
    return text


def _resolve_screenshot_url(url: str) -> Optional[Path]:
    """把 /static/screenshots/{task}/{file} 映射到本地文件；不存在返回 None。"""
    prefix = IMAGE_BASE_URL.rstrip("/")
    if not url.startswith(prefix):
        return None
    rel = url[len(prefix):].lstrip("/")
    path = (Path(IMAGE_OUTPUT_DIR) / rel).resolve()
    if path.exists() and path.is_file():
        return path
    return None


def _safe_filename(title: str) -> str:
    return _ILLEGAL_FILENAME.sub("_", (title or "笔记").strip())[:60] or "笔记"


def _strip_leading_noise(lines: List[str], title: str) -> List[str]:
    """去掉正文开头与「首部元信息」重复的 来源链接 行与同名 H1 标题。

    笔记正文通常以「来源链接：https://…」+「# {标题}」开头，而导出件首部
    已经写过标题与来源；不去掉会在 Word 里重复一遍。
    """
    i = 0
    n = len(lines)
    title_norm = (title or "").strip()
    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s.startswith("来源链接：") or s.startswith("来源链接:"):
            i += 1
            continue
        m = re.match(r"^#\s+(.+)$", s)
        if m and title_norm and m.group(1).strip() == title_norm:
            i += 1
            continue
        break
    return lines[i:]


def export_docx(
    document: dict,
    *,
    output_dir: Optional[Path] = None,
    target_path: Optional[Path] = None,
) -> dict:
    """把文档 dict（含 title/content/...) 导出为 .docx。

    返回 {file_path, missing_screenshots}。docx 依赖缺失时抛 ImportError。
    - output_dir：写到该目录，文件名自动生成 {标题}_{时间戳}.docx（默认 exports）
    - target_path：用户通过保存对话框选定的完整路径，直接写到这里（优先于 output_dir）
    """
    if not DOCX_AVAILABLE:
        raise ImportError("python-docx 未安装或打包遗漏（import docx 失败）")

    title = document.get("title") or "笔记"
    content = document.get("content") or ""
    meta_lines: List[str] = []
    if document.get("source_url") or document.get("videoUrl"):
        meta_lines.append(f"来源：{document.get('source_url') or document.get('videoUrl')}")
    if document.get("platform"):
        meta_lines.append(f"平台：{document.get('platform')}")
    if document.get("duration"):
        seconds = int(document["duration"])
        meta_lines.append(f"时长：{seconds // 60} 分 {seconds % 60} 秒")
    if document.get("createdAt") or document.get("created_at"):
        meta_lines.append(f"生成时间：{document.get('createdAt') or document.get('created_at')}")
    if document.get("modelName") or document.get("model"):
        meta_lines.append(f"模型：{document.get('modelName') or document.get('model')}")
    if document.get("presetName") or document.get("preset_name"):
        meta_lines.append(f"预设：{document.get('presetName') or document.get('preset_name')}")

    doc = DocxDocument()
    # 标题
    h = doc.add_heading(title, level=0)
    for run in h.runs:
        _set_cn_font(run)
    # 元信息（小字）
    for line in meta_lines:
        p = doc.add_paragraph()
        run = p.add_run(_strip_timestamp(line))
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
        _set_cn_font(run)
    doc.add_paragraph()

    missing_screenshots = 0
    lines = _strip_leading_noise(content.splitlines(), title)
    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue

        # 截图图片：![](url)
        img_match = re.fullmatch(r"!\[[^\]]*\]\(([^)]+)\)", stripped)
        if img_match:
            local = _resolve_screenshot_url(img_match.group(1).strip())
            if local:
                try:
                    doc.add_picture(str(local), width=Cm(14))
                    continue
                except Exception as e:
                    logger.warning(f"内嵌截图失败（跳过）：{e}")
            missing_screenshots += 1
            continue

        # 标题
        heading = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if heading:
            level = len(heading.group(1))
            p = doc.add_heading(_strip_timestamp(heading.group(2)), level=level)
            for run in p.runs:
                _set_cn_font(run)
            continue

        # 列表：无序 / 有序
        ul = re.match(r"^[-*+]\s+(.*)$", stripped)
        ol = re.match(r"^(\d+)[.、]\s+(.*)$", stripped)
        if ul:
            p = doc.add_paragraph(style="List Bullet")
            _add_runs_with_inline(p, _strip_timestamp(ul.group(1)))
            continue
        if ol:
            p = doc.add_paragraph(style="List Number")
            _add_runs_with_inline(p, _strip_timestamp(ol.group(2)))
            continue

        # 引用
        if stripped.startswith(">"):
            p = doc.add_paragraph(style="Intense Quote")
            _add_runs_with_inline(p, _strip_timestamp(stripped.lstrip("> ").strip()))
            continue

        # 代码块（跨行在 Markdown 里成对出现；逐行处理时按「```」开关）
        p = doc.add_paragraph()
        _add_runs_with_inline(p, _strip_timestamp(stripped))

    if missing_screenshots:
        p = doc.add_paragraph()
        run = p.add_run(f"缺失截图 {missing_screenshots} 张（原文件已不在本机）")
        run.font.size = Pt(9)
        run.italic = True
        _set_cn_font(run)

    if target_path is not None:
        file_path = Path(target_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
    else:
        out_dir = Path(output_dir) if output_dir else _EXPORT_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{_safe_filename(title)}_{time.strftime('%Y%m%d_%H%M%S')}.docx"
        file_path = out_dir / filename
    doc.save(str(file_path))
    logger.info(f"Word 导出完成：{file_path}（缺失截图 {missing_screenshots} 张）")
    return {"file_path": str(file_path), "missing_screenshots": missing_screenshots}
