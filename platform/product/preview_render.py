"""原件自带预览的渲染层 —— 不依赖任何外部预览服务。

四条设计取舍，先说清楚：

1. **不引入新依赖**。docx / pptx 本质是 zip + xml，用标准库 `zipfile` + `ElementTree` 直接解；
   xlsx 用产品已有的 openpyxl；pdf 交给 PyMuPDF 出页图（`page.png` 那条老路）。
   交付树要求离线纯标准库可跑，不为预览加一个新包。
2. **只转「看得懂的结构」**：标题、段落、列表、表格。图片留占位符——产品边界里不做图像理解
   （ADR-D73），这里也不假装把内嵌图渲染出来。
3. **先 escape 再拼标签**。文档正文里的尖括号不会变成标签，避免把原件内容当 HTML 执行。
4. **有上限**。超长文档只出前若干块，并在返回里如实写 `truncated`，不假装给全了。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

#: HTML 预览的格式（走本模块渲染）
HTML_SUFFIXES = {".docx", ".md", ".txt", ".csv", ".xlsx", ".pptx"}

#: 交给页图通道的格式（PyMuPDF 逐页出 PNG）
PAGE_SUFFIXES = {".pdf"}

#: 单份文档最多渲染的块数 / 表格行数 / 幻灯片数：再长就截断并如实标注。
#: 800 块 ≈ 一份 40 页规格说明；再大就只给前段 + 截断提示，避免一屏拖死浏览器。
MAX_BLOCKS = 800
MAX_TABLE_ROWS = 150
MAX_TABLE_COLS = 24
MAX_SLIDES = 60

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"

_HEADING_STYLES = {"heading1": 1, "heading2": 2, "heading3": 3,
                   "标题 1": 1, "标题 2": 2, "标题 3": 3, "标题1": 1, "标题2": 2, "标题3": 3}


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _html(body: str, note: str = "") -> str:
    tail = f'<p class="pp-preview-note">{_esc(note)}</p>' if note else ""
    return f'<div class="pp-preview-body">{body}{tail}</div>'


def _paragraph_html(text: str, heading: int = 0) -> str:
    text = text.strip()
    if not text:
        return ""
    if heading:
        tag = "h3" if heading == 1 else ("h4" if heading == 2 else "h5")
        return f"<{tag}>{_esc(text)}</{tag}>"
    if re.match(r"^([-*+·]|\d+[.、)])\s+", text):
        return f"<p class=\"pp-preview-li\">{_esc(text)}</p>"
    return f"<p>{_esc(text)}</p>"


def _table_html(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    out = ['<table class="pp-preview-table">']
    for index, row in enumerate(rows[:MAX_TABLE_ROWS]):
        cells = row[:MAX_TABLE_COLS]
        tag = "th" if index == 0 else "td"
        out.append("<tr>" + "".join(f"<{tag}>{_esc(cell)}</{tag}>" for cell in cells) + "</tr>")
    out.append("</table>")
    if len(rows) > MAX_TABLE_ROWS:
        out.append(f'<p class="pp-preview-note">表格只显示前 {MAX_TABLE_ROWS} 行</p>')
    return "".join(out)


# ---------------------------------------------------------------- docx


def _docx_text(node: ET.Element) -> str:
    """把一个 w:p / w:tc 里的文字按顺序拼出来（含制表符与换行）。"""
    parts: List[str] = []
    for child in node.iter():
        if child.tag == f"{W}t" and child.text:
            parts.append(child.text)
        elif child.tag == f"{W}tab":
            parts.append("\t")
        elif child.tag in (f"{W}br", f"{W}cr"):
            parts.append("\n")
    return "".join(parts)


def _docx_heading(paragraph: ET.Element) -> int:
    style = paragraph.find(f"{W}pPr/{W}pStyle")
    if style is None:
        return 0
    value = str(style.get(f"{W}val") or "").strip().lower()
    return _HEADING_STYLES.get(value, 0)


def _render_docx(path: Path) -> Dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as book:
            root = ET.fromstring(book.read("word/document.xml"))
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        return {"kind": "unsupported", "html": "", "note": f"这个 docx 打不开：{type(exc).__name__}"}
    body = root.find(f"{W}body")
    if body is None:
        return {"kind": "unsupported", "html": "", "note": "docx 里没有正文段落"}

    out: List[str] = []
    blocks = 0
    truncated = False
    for node in body:
        if blocks >= MAX_BLOCKS:
            truncated = True
            break
        if node.tag == f"{W}p":
            html = _paragraph_html(_docx_text(node), _docx_heading(node))
            if html:
                out.append(html)
                blocks += 1
        elif node.tag == f"{W}tbl":
            rows = []
            for tr in node.findall(f"{W}tr"):
                rows.append([_docx_text(tc) for tc in tr.findall(f"{W}tc")])
            table = _table_html(rows)
            if table:
                out.append(table)
                blocks += 3
    note = f"文档过长，只渲染了前 {MAX_BLOCKS} 块" if truncated else ""
    return {"kind": "html", "html": _html("".join(out), note), "note": note,
            "truncated": truncated}


# ---------------------------------------------------------------- pptx


def _slide_number(name: str) -> int:
    match = re.search(r"slide(\d+)\.xml$", name)
    return int(match.group(1)) if match else 0


def _render_pptx(path: Path) -> Dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as deck:
            names = sorted((n for n in deck.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                           key=_slide_number)[:MAX_SLIDES]
            sections = []
            for index, name in enumerate(names, start=1):
                root = ET.fromstring(deck.read(name))
                lines = [node.text or "" for node in root.iter(f"{A}t")]
                text = "\n".join(line for line in (item.strip() for item in lines) if line)
                sections.append(f"<section><h4>第 {index} 页</h4>"
                                + ("<pre class=\"pp-preview-pre\">" + _esc(text) + "</pre>"
                                   if text else '<p class="pp-preview-note">（这一页没有文字）</p>')
                                + "</section>")
    except (KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        return {"kind": "unsupported", "html": "", "note": f"这个 pptx 打不开：{type(exc).__name__}"}
    if not sections:
        return {"kind": "unsupported", "html": "", "note": "ppt 里没有幻灯片"}
    return {"kind": "html", "html": _html("".join(sections)), "truncated": False, "note": ""}


# ---------------------------------------------------------------- xlsx / 文本


def _render_xlsx(path: Path) -> Dict[str, Any]:
    try:
        import openpyxl  # noqa: PLC0415 - 可选依赖，只在真要用时导入
    except ImportError:
        return {"kind": "unsupported", "html": "", "note": "本机没有 openpyxl，Excel 预览不可用"}
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        return {"kind": "unsupported", "html": "", "note": f"这个表格打不开：{type(exc).__name__}"}
    out: List[str] = []
    with book:
        for sheet in book.worksheets[:5]:
            out.append(f"<h4>{_esc(sheet.title or '工作表')}</h4>")
            rows: List[List[str]] = []
            for row in sheet.iter_rows(values_only=True):
                if len(rows) >= MAX_TABLE_ROWS:
                    break
                rows.append(["" if cell is None else str(cell) for cell in row])
            out.append(_table_html([row for row in rows if any(cell.strip() for cell in row)])
                       or '<p class="pp-preview-note">（这张表是空的）</p>')
    return {"kind": "html", "html": _html("".join(out)), "truncated": False, "note": ""}


def _md_to_html(lines: List[str]) -> str:
    """极简 Markdown → HTML：标题、管道表格、围栏代码块、段落。

    够用即可：资料里的表格是重点（切分与检索都按表格走），所以这里必须认出来，
    不能把 `| 序号 | 名称 |` 当成一行普通正文。
    """
    parts: List[str] = []
    index = 0
    total = len(lines)
    while index < total:
        stripped = lines[index].strip()
        if stripped.startswith("```"):
            index += 1
            code: List[str] = []
            while index < total and not lines[index].strip().startswith("```"):
                code.append(lines[index].rstrip())
                index += 1
            index += 1
            code_text = "\n".join(code)
            parts.append('<pre class="pp-preview-pre">' + _esc(code_text) + "</pre>")
            continue
        if stripped.startswith("|"):
            rows: List[List[str]] = []
            while index < total and lines[index].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
                rows.append(cells)
                index += 1
            # 第二行是 |---|---| 分隔行时丢掉，不当数据
            if len(rows) >= 2 and all(re.fullmatch(r":?-{2,}:?", cell or "") for cell in rows[1]):
                rows.pop(1)
            if rows:
                parts.append(_table_html(rows))
            continue
        match = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if match:
            level = min(len(match.group(1)) + 1, 6)
            parts.append(f"<h{level}>{_esc(match.group(2))}</h{level}>")
        elif stripped:
            parts.append(_paragraph_html(stripped))
        index += 1
    return "".join(parts)


def _render_text(path: Path) -> Dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {"kind": "unsupported", "html": "", "note": f"读不到文件：{type(exc).__name__}"}
    lines = text.splitlines()
    truncated = len(lines) > 1500
    body_lines = lines[:1500]
    if path.suffix.lower() == ".md":
        body = _md_to_html(body_lines)
    else:
        text_body = "\n".join(body_lines)
        body = '<pre class="pp-preview-pre">' + _esc(text_body) + "</pre>"
    note = "文件太长，只显示前 1500 行" if truncated else ""
    return {"kind": "html", "html": _html(body, note), "truncated": truncated, "note": note}


# ---------------------------------------------------------------- 入口


def render_document(path: Path, name: str = "") -> Dict[str, Any]:
    """把一份原件渲染成门户能直接显示的形态。

    返回 `{kind, html, pages, truncated, note}`：
    - `kind=html`  → `html` 是要 v-html 的片段（内容已 escape）
    - `kind=pages` → 让前端走 `page.png` 逐页出图，`pages` 是总页数
    - `kind=unsupported` → 如实说明为什么看不了
    """
    suffix = path.suffix.lower()
    if not path.exists():
        return {"kind": "unsupported", "html": "", "pages": 0, "truncated": False,
                "note": "原件不在磁盘上"}
    if suffix in PAGE_SUFFIXES:
        try:
            import fitz  # noqa: PLC0415
        except ImportError:
            return {"kind": "unsupported", "html": "", "pages": 0, "truncated": False,
                    "note": "本机没有 PyMuPDF，PDF 页图不可用"}
        try:
            with fitz.open(str(path)) as pdf:
                return {"kind": "pages", "html": "", "pages": pdf.page_count,
                        "truncated": False, "note": ""}
        except Exception as exc:  # noqa: BLE001
            return {"kind": "unsupported", "html": "", "pages": 0, "truncated": False,
                    "note": f"打不开 PDF：{type(exc).__name__}"}
    if suffix == ".docx":
        return {**_render_docx(path), "pages": 0}
    if suffix == ".pptx":
        return {**_render_pptx(path), "pages": 0}
    if suffix in (".xlsx",):
        return {**_render_xlsx(path), "pages": 0}
    if suffix in (".md", ".txt", ".csv"):
        return {**_render_text(path), "pages": 0}
    return {"kind": "unsupported", "html": "", "pages": 0, "truncated": False,
            "note": f"暂不支持 {suffix or '无后缀'} 格式的在线预览"}
