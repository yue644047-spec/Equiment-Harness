# -*- coding: utf-8 -*-
"""PDF / Excel / PPT 的**自研取块**（自研阶段 3）。

详设 §6.5.1.2（6）要求分片入口**按文件类型路由**（pdf / excel / md / txt 各一条），
把「文件怎么读」与「内容怎么切」分开。本模块只做前半句：把这三类文件读成
**有序块序列**（`clause.Block`），后半句交给 `product.chunker`。

只用知识内核 venv 里已有的库：`pdfplumber` / `openpyxl` / `python-pptx`。
不引入新依赖，也不做任何 OCR（扫描件按边界不做画面识别，见项目硬规则 7）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .clause import Block, _is_doc_header_line, match_heading, table_to_html


def _open_binary(path: Optional[str], binary: Optional[bytes]) -> bytes:
    if binary is not None:
        return binary
    if not path:
        raise ValueError("必须提供 path 或 binary")
    return Path(path).read_bytes()


def _text_blocks(line: str, style: str = "", page: int = 0) -> Block:
    """一行文本 → 标题块或正文块（PDF/PPT 没有段落样式，靠编号正则识别标题）。"""
    clause_no, level, source = match_heading(line)
    if level > 0 and source in ("number", "item"):
        return Block(kind="heading", text=line, level=level, style=style or source, page=page)
    return Block(kind="paragraph", text=line, style=style, page=page)


# ---------------------------------------------------------------- Excel

def blocks_from_xlsx(path: Optional[str] = None, binary: Optional[bytes] = None) -> List[Block]:
    """Excel → 每个工作表一个一级标题 + 一张表格块（保留行列结构，供 `row` 方式按行切）。"""
    import io

    import openpyxl

    source = io.BytesIO(_open_binary(path, binary))
    book = openpyxl.load_workbook(source, read_only=True, data_only=True)
    blocks: List[Block] = []
    for sheet_no, sheet in enumerate(book.worksheets, 1):
        rows: List[List[str]] = []
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if cell is None else str(cell).strip() for cell in row]
            if any(cells):
                rows.append(cells)
        if not rows:
            continue
        # 页码口径：Excel 没有"页"，用**第几个工作表**（page=1 起）；前端按「工作表 N」展示
        blocks.append(Block(kind="heading", text=f"# {sheet.title}", level=1, style="sheet", page=sheet_no))
        # 首页表头若是「资料编号 / 版本号」这类键值，标 header 供 parse_doc_meta 取值
        header_row = rows[0]
        if len(header_row) >= 2 and _is_doc_header_line(f"| {header_row[0]} | {header_row[1]} |"):
            blocks.append(Block(kind="paragraph", text=f"| {header_row[0]} | {header_row[1]} |",
                                header=True, page=sheet_no))
        width = max(len(row) for row in rows)
        lines = ["<table>"]
        for row in rows:
            padded = list(row) + [""] * (width - len(row))
            lines.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in padded) + "</tr>")
        lines.append("</table>")
        blocks.append(Block(kind="table", text="".join(lines), page=sheet_no))
    book.close()
    return blocks


# ---------------------------------------------------------------- PPT

def blocks_from_pptx(path: Optional[str] = None, binary: Optional[bytes] = None) -> List[Block]:
    """PPT → 每页一个标题块（页标题或「第 N 页」）+ 该页文本与表格块。"""
    import io

    from pptx import Presentation

    source = io.BytesIO(_open_binary(path, binary))
    deck = Presentation(source)
    blocks: List[Block] = []
    for index, slide in enumerate(deck.slides, 1):
        title = ""
        try:
            if slide.shapes.title is not None:
                title = (slide.shapes.title.text or "").strip()
        except Exception:  # noqa: BLE001  布局异常不影响取块
            title = ""
        blocks.append(Block(kind="heading", text=f"# 第 {index} 页 {title}".strip(), level=1,
                            style="slide", page=index))
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = (shape.text_frame.text or "").strip()
                if text and text != title:
                    for line in text.splitlines():
                        line = line.strip()
                        if line:
                            blocks.append(_text_blocks(line, page=index))
            if getattr(shape, "has_table", False):
                blocks.append(Block(kind="table", text=table_to_html(shape.table), page=index))
        # 备注页（讲稿）：详设把 PPT 的备注也算内容，单独标一块，供分片时并入本页
        try:
            notes = (slide.notes_slide.notes_text_frame.text or "").strip()
        except Exception:  # noqa: BLE001  没有备注页/布局异常不影响取块
            notes = ""
        if notes:
            blocks.append(Block(kind="paragraph", text=f"[备注] {notes}", style="notes", page=index))
    return blocks


# ---------------------------------------------------------------- PDF

#: 页面上下两条「页眉页脚带」的占比：落在这两条带里的行不并进正文段落
#: （实测本机样本的页脚落在版心高度的 89.8%，故取 12%；取太小会让页脚被并进上一段正文）
MARGIN_BAND = 0.12
#: 行合并容差（字符宽的倍数）：上一行右端离版心右界不到这个距离，就算「这行没写完」
LINE_FULL_TOL = 1.8
#: 行合并：行间距超过本页中位行距的这个倍数就另起一段
PARA_GAP_RATIO = 1.35
#: 句末标点：上一行以它收尾就一定另起一段（PDF 没有段落信息，只能靠这个）
SENTENCE_END = tuple("。！？；：!?;:")
#: 目录的点引线（`1 概述 ........ 5`）：不并进正文段落，也不当标题
TOC_LEADER_RE = re.compile(r"[.．。·…]{4,}\s*\d{1,4}\s*$")
#: 版心右界的取值分位：正文行大多顶到右界，取 90 分位比取最大值稳（页脚常常比正文更靠右）
RIGHT_EDGE_QUANTILE = 0.9


def _warn(message: str) -> None:
    """降级路径的提示写 stderr（内核 worker 会把 stderr 尾部带出来），不吞错、也不中断。"""
    print(f"[extractors] {message}", file=sys.stderr, flush=True)


def _inside_box(box: Sequence[float], obj: Any) -> bool:
    x0, top, x1, bottom = box
    return (obj["x0"] >= x0 - 0.5 and obj["x1"] <= x1 + 0.5
            and obj["top"] >= top - 0.5 and obj["bottom"] <= bottom + 0.5)


def _find_tables(page: Any) -> List[Any]:
    try:
        return [table for table in (page.find_tables() or []) if getattr(table, "bbox", None)]
    except Exception as exc:  # noqa: BLE001  表格识别失败不该拖垮整份文件
        _warn(f"表格识别失败，本页表格按纯文本处理：{exc}")
        return []


def _text_lines(page: Any, boxes: Sequence[Sequence[float]]) -> List[Dict[str, Any]]:
    """取本页文字行（带坐标）。表格区域内的字符先剔掉，否则表格内容会被算两遍。

    整页 `extract_text()` 会把表格单元格也当正文行输出，再叠一份表格块，
    实测 67 页的报告 78% 的单元格被计两遍（同一内容重复入索引）。
    """
    if boxes:
        page = page.filter(lambda obj: not (obj.get("object_type") == "char"
                                            and any(_inside_box(box, obj) for box in boxes)))
    try:
        return list(page.extract_text_lines() or [])
    except Exception as exc:  # noqa: BLE001
        _warn(f"按行取文失败，退回整页取文（放弃段落合并）：{exc}")
        return [{"text": line, "x0": None, "x1": None, "top": float(index),
                 "bottom": float(index), "chars": []}
                for index, line in enumerate((page.extract_text() or "").splitlines())]


def _char_width(line: Dict[str, Any]) -> float:
    """这一行的字符宽度（取中位数，避开全角/半角混排的极值）。"""
    widths = sorted(char["x1"] - char["x0"] for char in (line.get("chars") or [])
                    if char["x1"] > char["x0"])
    return widths[len(widths) // 2] if widths else 0.0


def _join_lines(prev: str, cur: str) -> str:
    """合并同一段的两行：中文直接接起来，英文单词被行切断才补一个空格。"""
    if not prev:
        return cur
    if prev[-1].isascii() and prev[-1].isalnum() and cur[:1].isascii() and cur[:1].isalnum():
        return prev + " " + cur
    return prev + cur


def _continues(prev: Dict[str, Any], cur: Dict[str, Any], right_edge: float,
               median_gap: float) -> bool:
    """上一行与这一行是否同属一段（PDF 没有段落信息，只能用版式特征判断）。

    任一条件命中就另起一段：坐标缺失（退化路径）/ 任一行落在页眉页脚带 /
    上一行以句末标点收尾 / 上一行没顶到版心右界 / 行间距明显变大 / 这一行缩进了。
    """
    if prev.get("x1") is None or cur.get("x0") is None:
        return False
    if prev.get("_margin") or cur.get("_margin"):
        return False
    if (prev.get("text") or "").rstrip().endswith(SENTENCE_END):
        return False
    if TOC_LEADER_RE.search(prev.get("text") or "") or TOC_LEADER_RE.search(cur.get("text") or ""):
        return False
    width = _char_width(prev) or _char_width(cur)
    if right_edge and width and float(prev["x1"]) < right_edge - LINE_FULL_TOL * width:
        return False
    gap = float(cur.get("top") or 0.0) - float(prev.get("bottom") or 0.0)
    if median_gap > 0 and gap > PARA_GAP_RATIO * median_gap:
        return False
    if width and float(cur["x0"]) - float(prev.get("x0") or 0.0) > 1.5 * width:
        return False
    return True


def _pdf_block(text: str, page: int, style: str, multiline: bool) -> Block:
    """合并后的一段文字 → 标题块或正文块。

    只有**单独成行**的短行才可能是标题：合并出来的长段落一律当正文。
    原实现按视觉行逐行判标题，67 页的报告被判出 224 个标题，其中大量是折行的列表项。
    """
    if not multiline:
        _clause_no, level, source = match_heading(text)
        if level > 0 and source in ("number", "item"):
            return Block(kind="heading", text=text, level=level, style=style, page=page)
    return Block(kind="paragraph", text=text, style=style, page=page)


def _table_block(table: Any, page: int) -> Optional[Block]:
    try:
        raw = table.extract()
    except Exception as exc:  # noqa: BLE001  一张表读不出来不该丢掉整页
        _warn(f"第 {page} 页有张表读不出来，已跳过该表：{exc}")
        return None
    rows = [[("" if cell is None else str(cell).strip()) for cell in row] for row in (raw or [])]
    rows = [row for row in rows if any(row)]
    if not rows:
        return None
    html = ["<table>"]
    for row in rows:
        html.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>")
    html.append("</table>")
    return Block(kind="table", text="".join(html), page=page)


def _page_blocks(page: Any, index: int) -> List[Block]:
    """一页 → 有序块：正文段落（按版式合并行）+ 表格（插在它本来的纵向位置）。"""
    style = f"page{index}"
    height = float(getattr(page, "height", 0) or 0)
    tables = _find_tables(page)
    lines = [line for line in _text_lines(page, [table.bbox for table in tables])
             if (line.get("text") or "").strip()]
    for line in lines:
        top = float(line.get("top") or 0.0)
        bottom = float(line.get("bottom") or 0.0)
        line["_margin"] = bool(height) and (bottom <= height * MARGIN_BAND
                                           or top >= height * (1 - MARGIN_BAND))

    items: List[tuple] = [(float(line.get("top") or 0.0), 0, line) for line in lines]
    items += [(float(table.bbox[1]), 1, table) for table in tables]
    items.sort(key=lambda item: (item[0], item[1]))

    gaps = sorted(gap for gap in (float(cur.get("top") or 0.0) - float(prev.get("bottom") or 0.0)
                                  for prev, cur in zip(lines, lines[1:])) if gap > 0)
    median_gap = gaps[len(gaps) // 2] if gaps else 0.0
    # 版心右界只看正文本（页脚常常比正文更靠右，取全页最大值会把正文行误判成"没顶到边"）
    body_rights = sorted(float(line.get("x1") or 0.0) for line in lines if not line.get("_margin"))
    right_edge = (body_rights[min(len(body_rights) - 1, int(len(body_rights) * RIGHT_EDGE_QUANTILE))]
                  if body_rights else 0.0)

    blocks: List[Block] = []
    pending: List[Dict[str, Any]] = []

    def flush() -> None:
        if not pending:
            return
        merged = len(pending) > 1
        text = ""
        for line in pending:
            text = _join_lines(text, (line.get("text") or "").strip())
        pending.clear()
        text = text.strip()
        if text:
            blocks.append(_pdf_block(text, index, style, multiline=merged))

    for _top, kind, payload in items:
        if kind == 1:
            flush()
            block = _table_block(payload, index)
            if block is not None:
                blocks.append(block)
            continue
        if pending and not _continues(pending[-1], payload, right_edge, median_gap):
            flush()
        pending.append(payload)
    flush()
    return blocks


def blocks_from_pdf(path: Optional[str] = None, binary: Optional[bytes] = None,
                    max_pages: int = 0) -> List[Block]:
    """PDF → 逐页有序块（正文段落按版式合并行 + 表格插在真实位置）。

    三条口径是 2026-10-12 在仓里真实 PDF 上实测定下来的（见 docs/16 §7）：
      - **表格内容只算一次**：先剔掉表格区域内的字符，再叠表格块（原来两份都进库）；
      - **表格按纵向位置插入**：原来一律追加到页尾，表格与原位脱节；
      - **行合并成段**：PDF 只有视觉行，逐行成块会把一句话砍成几块，还会让
        折行的列表项被误判成标题。

    扫描件（无文本层）仍然得到空结果 —— 本项目**不做 OCR**（硬规则 7），
    由调用方按「块数为 0」如实报错，不伪造内容。
    """
    import io

    import pdfplumber

    blocks: List[Block] = []
    with pdfplumber.open(io.BytesIO(_open_binary(path, binary))) as pdf:
        pages = pdf.pages[:max_pages] if max_pages else pdf.pages
        for index, page in enumerate(pages, 1):
            try:
                blocks.extend(_page_blocks(page, index))
            except Exception as exc:  # noqa: BLE001  单页异常不该让整份文件解析失败
                _warn(f"第 {index} 页按版式取块失败，退回整页纯文本：{exc}")
                for line in (page.extract_text() or "").splitlines():
                    line = line.strip()
                    if line:
                        blocks.append(_text_blocks(line, style=f"page{index}", page=index))
    return blocks


#: 后缀 → 取块函数（详设（6）的「按文件类型路由」）
ROUTES: dict[str, Any] = {
    ".pdf": blocks_from_pdf,
    ".xlsx": blocks_from_xlsx,
    ".xlsm": blocks_from_xlsx,
    ".pptx": blocks_from_pptx,
    ".ppt": blocks_from_pptx,
}


def route_for(suffix: str):
    return ROUTES.get((suffix or "").lower())
