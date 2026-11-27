"""xlsx 表格切片：按工作表分片、每片重复表头、单片受字符与词元双上限约束。

依据 V8.3 报告：表 9「.xlsx 按工作表与表头结构解析」、3.7.4「表格先转结构化片段再还原为
纯文本，两列输出『键：值』、三列以上竖线分隔」、表 64「切片 2048 词元 / 嵌入 6000 字符，
两项上限先到者为准」、3.7.5「单张表超上限时按行拆分为多个子片，每个子片重复表头」。

**为什么不直接用 RAGFlow 的 xlsx 分支**（2026-10-27 实测）：
`rag/app/naive.py` 的 `.xlsx` 分支把整本工作簿拼成纯文本行，并**强制**
`chunk_token_num=12800`（产品传的 512 被覆盖）；打开 `html4excel` 后又会把相邻工作表
并进同一个 `<table>`，`<caption>` 还只写第一张表——301 行台账 + 20 行检修记录的实测结果
是：第一片 22,264 字符（超 6000，嵌入时被截断掉 73%），第二片 caption 写「装备台账」
而尾部其实是检修记录的行。所以这里自己按 sheet / 表头 / 行边界切，行为可解释、可回归。

只做这一步：`xlsx → 文本切片`。不做 OCR、不识别合并单元格语义、不计算公式（`data_only`
取 Excel 已缓存的值，没有缓存则为空——如实留空，不猜）。
"""

from __future__ import annotations

import html as html_lib
import io
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

#: 单片字符上限（与 `embed_max_chars` 默认一致，实际分组留 500 字符余量给标题行）
DEFAULT_MAX_CHARS = 6000
#: 单片词元上限（V8.3 表 64）
DEFAULT_MAX_TOKENS = 2048
#: 预算余量：标题/表头/分片标记也要进正文
_MARGIN_CHARS = 500
_MARGIN_TOKENS = 160
#: 表头识别扫描范围（前 N 行里挑非空单元格最多的一行）
_HEADER_SCAN = 5
#: 单张工作表最多读多少行（防误传超大表把内存打满；超出部分如实记 hint）
MAX_ROWS = 200000


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value).strip()


def _headers(cells: Sequence[str]) -> List[str]:
    """列名：空列名补「第 N 列」，重名加序号（不静默丢列）。"""
    counts: Dict[str, int] = {}
    out: List[str] = []
    for index, raw in enumerate(cells):
        base = raw.strip() or f"第{index + 1}列"
        seen = counts.get(base, 0) + 1
        counts[base] = seen
        out.append(base if seen == 1 else f"{base}({seen})")
    return out


def _pick_header(rows: Sequence[Sequence[str]]) -> Optional[int]:
    """表头行：前 5 行里非空单元格最多的一行；都不足 2 列则视为无表头。"""
    best_index, best_filled = None, 1
    for index, row in enumerate(rows[:_HEADER_SCAN]):
        filled = sum(1 for cell in row if cell)
        if filled > best_filled:
            best_index, best_filled = index, filled
    return best_index


def _render_row(cells: Sequence[str], width: int) -> str:
    values = list(cells) + [""] * (width - len(cells))
    values = values[:width]
    if width == 1:
        return values[0]
    if width == 2:
        # 报告 3.7.4：两列输出「键：值」（与 ingest.html_to_text 的既定口径一致）
        return f"{values[0]}：{values[1]}"
    return " | ".join(values)


def _token_counter(count_tokens: Optional[Callable[[str], int]]) -> Callable[[str], int]:
    if count_tokens is not None:
        return count_tokens

    def estimate(text: str) -> int:
        cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
        return int(cjk + (len(text) - cjk) / 4) + 1

    return estimate


def _sheet_parts(sheet: str, rows: Sequence[Sequence[str]], *, max_chars: int,
                 max_tokens: int, count_tokens: Callable[[str], int]) -> List[Dict[str, Any]]:
    """把一张工作表切成若干片：每片都带标题行与表头行。"""
    header_index = _pick_header(rows)
    if header_index is None:
        header = [""]
        data = list(rows)
        width = max((len(row) for row in rows), default=1) or 1
    else:
        header = _headers(rows[header_index])
        data = [row for row in rows[header_index + 1:]]
        width = len(header)

    header_line = " | ".join(name for name in header if name) or f"表：{sheet}"
    char_budget = max(max_chars - _MARGIN_CHARS, 200)
    token_budget = max(max_tokens - _MARGIN_TOKENS, 40)

    parts: List[Dict[str, Any]] = []
    current: List[str] = []
    used_chars = 0
    used_tokens = 0
    current_start = 0
    for offset, cells in enumerate(data):
        line = _render_row([_cell(cell) for cell in cells], width)
        if not line.strip():
            continue
        cost_chars = len(line) + 1
        cost_tokens = count_tokens(line) + 1
        if current and (used_chars + cost_chars > char_budget or used_tokens + cost_tokens > token_budget):
            parts.append({"start": current_start, "lines": current})
            current, used_chars, used_tokens = [], 0, 0
        if not current:
            current_start = header_index + offset + 2  # 1-based：表头行之后的第一行
        current.append(line)
        used_chars += cost_chars
        used_tokens += cost_tokens
    if current:
        parts.append({"start": current_start, "lines": current})

    chunks: List[Dict[str, Any]] = []
    total = len(parts)
    for index, part in enumerate(parts, start=1):
        lines = part["lines"]
        start_row = part["start"]
        end_row = start_row + len(lines) - 1
        caption = f"【表：{sheet} 第 {start_row}-{end_row} 行 / 共 {total} 片】"
        if index == 1 and header_index is not None:
            caption = f"【表：{sheet} 表头 + 第 {start_row}-{end_row} 行 / 共 {total} 片】"
        body = "\n".join([caption, header_line] + lines)
        chunks.append({
            "content": body,
            "sheet": sheet,
            "row_from": start_row,
            "row_to": end_row,
            "part_index": index,
            "part_total": total,
            "over_limit": len(body) > max_chars,
        })
    return chunks


def parse_workbook(path: Optional[str] = None, name: str = "", binary: Optional[bytes] = None,
                   *, max_chars: int = DEFAULT_MAX_CHARS, max_tokens: int = DEFAULT_MAX_TOKENS,
                   count_tokens: Optional[Callable[[str], int]] = None) -> Dict[str, Any]:
    """读一本工作簿并按工作表切分。返回与内核 `op_chunk` 同形的 `chunks`。"""
    try:
        from openpyxl import load_workbook  # 内核 venv 自带（RAGFlow ExcelParser 依赖它）
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"openpyxl 不可用，无法解析 xlsx：{type(exc).__name__}: {exc}") from exc

    if binary is None:
        if not path:
            raise ValueError("必须提供 path 或 binary")
        binary = Path(path).read_bytes()

    workbook = load_workbook(io.BytesIO(binary), read_only=True, data_only=True)
    counter = _token_counter(count_tokens)
    chunks: List[Dict[str, Any]] = []
    hints: List[str] = []
    rows_total = 0
    try:
        for sheet in workbook.worksheets:
            rows: List[List[str]] = []
            truncated = False
            for index, values in enumerate(sheet.iter_rows(values_only=True)):
                if index >= MAX_ROWS:
                    truncated = True
                    break
                rows.append([_cell(value) for value in values])
            # 去掉尾部全空行（Excel 常在末尾留一堆空行）
            while rows and not any(rows[-1]):
                rows.pop()
            if not rows:
                hints.append(f"工作表「{sheet.title}」为空，未产出切片")
                continue
            rows_total += len(rows)
            if truncated:
                hints.append(f"工作表「{sheet.title}」超过 {MAX_ROWS} 行，只读了前 {MAX_ROWS} 行")
            chunks.extend(_sheet_parts(sheet.title, rows, max_chars=max_chars,
                                       max_tokens=max_tokens, count_tokens=counter))
    finally:
        try:
            workbook.close()
        except Exception:  # noqa: BLE001
            pass

    for index, chunk in enumerate(chunks):
        chunk["index"] = index
        chunk["chars"] = len(chunk["content"])
        chunk["tokens"] = counter(chunk["content"])
        chunk["title"] = chunk["sheet"]
        chunk["doc_name"] = name
        chunk["important_keywords"] = []
        chunk["has_table"] = False  # 正文是文本化后的行，不含 <table>
    over = sum(1 for chunk in chunks if chunk.get("over_limit"))
    if over:
        hints.append(f"{over} 个切片单行本身超过 {max_chars} 字符，无法再按行拆（嵌入会被截断）")
    return {
        "sheets": len(workbook.sheetnames),
        "rows": rows_total,
        "chunks": chunks,
        "hints": hints,
        "stats": {"sheets": len(workbook.sheetnames), "rows": rows_total,
                  "chunks": len(chunks), "over_limit": over,
                  "max_chars": max_chars, "max_tokens": max_tokens},
    }


def is_workbook(name: str) -> bool:
    """openpyxl 只认 OOXML（.xlsx/.xlsm）；老式 .xls 仍走 RAGFlow，别在这里假装支持。"""
    return Path(name).suffix.lower() in (".xlsx", ".xlsm")
