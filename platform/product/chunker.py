# -*- coding: utf-8 -*-
"""装备Harness 自研分片引擎（自研阶段 3，依据详设 §6.5.1.2 与 §5.3.8）。

职责边界：**只做「块序列 → 分片」**，不碰原件解析；块序列来自 `product.clause` 的取块
（docx 走 python-docx 按文档顺序，md/txt 走行解析），所以本模块不依赖任何第三方引擎。

对齐详设的四处硬要求：
  - **七种 `split_method`**：`title` / `pre_defined_separator` / `customized_separator` /
    `fixed_size` / `regex` / `row` / `whole`
  - **A.1 标题识别三来源**（样式 → 编号 → 视觉）、A.2 切分算法（只切到 maxLevel、空片不产出、
    标题块入片、seq 从 1 连续）、A.3 长片二次切分（词元计量 + chunk_step 重叠 + 继承 title_path + partIndex）、
    A.4 标题路径（`title` + `title_path`，上限 500 字）
  - **三层规则**：`split_rule` / `clean_rule`（6 项）/ `image_rule`（4 档）
  - **保存时校验**：`chunk_step ≥ max_token_size/2`、`max_token_size ≤ 嵌入上限`、`min_chunk_size ≤ max_token_size/3`

对外只有两个函数：`preprocess_document()`（产出 doc_id 用的块序列与元数据）与 `chunk_blocks()`（按规则切片）。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .clause import Block, blocks_from_docx, blocks_from_text, parse_doc_meta
from .extractors import route_for
from .clause import FORMULA_SPAN_RE
from .ingest import clean_chunk_text
from .tokenizer import count_tokens as _raw_count
from .tokenizer import tokenize

# ---------------------------------------------------------------- 默认值（对齐详设）

DEFAULT_RULE: Dict[str, Dict[str, Any]] = {
    "split_rule": {
        "split_method": "title",
        "reference_title": 1,          # 是否关联标题及子标题
        "enable_links_ptitle": True,   # 是否把父目录路径写进分片
        "max_token_size": 512,         # 切片最大词元数（详设 §（7.1））
        "chunk_size": 512,             # fixed_size 用
        "chunk_step": 448,             # 步长 → 重叠 = max_token_size − chunk_step = 64 词元
        "separator": "\n\n",
        "split_row_count": 20,         # 表格按多少行切一份
        "footer_rule": 0,              # 0 不保留页眉页脚
        "reference_file": 1,
        "formula_handle_rule": "latex_only",
        "index_type": 2,                # 1 仅问题作索引 / 2 问题+答案（默认 2，避免静默丢答案）
        "max_level": 3,                # A.2 的 maxLevel
        "prefix_meta": True,           # 片首写【资料编号 版本 §条款号】（详设三约束之③）
        "min_chunk_size": 0,           # 0 = 不启用（仅「按分隔符」方式会用；详设 API 示例未给）
        "regex": "",
    },
    "clean_rule": {
        "clean_customized_separators": True,
        "clean_consecutive_spaces": True,
        "clean_images": False,
        "clean_tables": False,
        "clean_links": False,
        "clean_separator_rule": "",    # positive / negative / truncate / 空
        "clean_match_pattern": "",
    },
    "image_rule": {
        "image_handle_rule": "document_metadata",   # ignore / only_metadata / only_document / document_metadata
    },
}

SPLIT_METHODS = ("title", "pre_defined_separator", "customized_separator", "fixed_size",
                 "regex", "row", "whole")
#: 兼容别名：旧参数名 → 新方式（产品既有 naive/clause 两种写法继续可用）
METHOD_ALIAS = {"naive": "title", "clause": "title", "manual": "title", "book": "title",
                "paper": "title", "laws": "regex", "qa": "customized_separator",
                "delimiter": "customized_separator", "file": "whole", "folder": "title"}
TITLE_PATH_LIMIT = 500
#: 已知易回溯爆炸的写法（详设 §方式三 高危写法）
REGEX_DANGER = (r"\(\.\*\)\*", r"\(\.\+\)\+", r"\([^)]*[+*][^)]*\)[+*]")
PREDEFINED_SEPARATORS = {"\n\n": "\n\n", "blank_line": "\n\n", "newline": "\n",
                         "semicolon": "；", "chinese_period": "。"}


# ---------------------------------------------------------------- 规则

def normalize_rule(rule: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """把用户传的规则合并到默认值上（三层结构；缺哪层补哪层）。"""
    rule = rule or {}
    # 容忍扁平写法：产品数据集的 parser_config 历来是扁平的（max_token_size 直接放顶层），
    # 没有 split_rule/clean_rule/image_rule 三层时，把认识的键归到对应层里
    if not any(layer in rule for layer in ("split_rule", "clean_rule", "image_rule")):
        flat = dict(rule)
        known = {key for values in DEFAULT_RULE.values() for key in values}
        rule = {}
        for key, value in flat.items():
            if key not in known:
                continue
            layer = next(name for name, values in DEFAULT_RULE.items() if key in values)
            rule.setdefault(layer, {})[key] = value
    out = {layer: dict(values) for layer, values in DEFAULT_RULE.items()}
    for layer in out:
        for key, value in (rule.get(layer) or {}).items():
            out[layer][key] = value
    split = out["split_rule"]
    method = str(split.get("split_method") or "title").strip().lower()
    split["split_method"] = METHOD_ALIAS.get(method, method)
    for key in ("max_token_size", "chunk_size", "chunk_step", "split_row_count", "max_level",
                "min_chunk_size", "reference_title", "footer_rule", "reference_file"):
        if not isinstance(split.get(key), int):
            try:
                split[key] = int(split[key])
            except (TypeError, ValueError):
                split[key] = DEFAULT_RULE["split_rule"][key]
    return out


def validate_rule(rule: Dict[str, Dict[str, Any]], embed_token_limit: int = 8192) -> List[str]:
    """保存时校验（详设 §A.3 后那张表）。返回错误清单，空 = 通过。"""
    split = rule["split_rule"]
    errors: List[str] = []
    method = split["split_method"]
    if method not in SPLIT_METHODS:
        errors.append(f"未知分片方式：{method}（可选 {SPLIT_METHODS}）")
    # fixed_size 的「片长」是 chunk_size，其余方式的片长才是 max_token_size
    effective_max = split["chunk_size"] if method == "fixed_size" else split["max_token_size"]
    if split["chunk_step"] < effective_max / 2:
        errors.append(f"步长过小：chunk_step={split['chunk_step']} 小于 片长/2={effective_max // 2}，"
                      f"会把同一段内容反复切进多片")
    if split["max_token_size"] > embed_token_limit:
        errors.append(f"单片上限过大：max_token_size={split['max_token_size']} 超过嵌入模型上限 {embed_token_limit}")
    if 0 < split["min_chunk_size"] and split["min_chunk_size"] > split["max_token_size"] / 3:
        errors.append(f"最小片长过大：min_chunk_size={split['min_chunk_size']} 超过 max_token_size/3")
    if method == "row" and int(split.get("index_type") or 2) not in (1, 2):
        errors.append(f"index_type 只能是 1（仅问题作索引）或 2（问题+答案），当前 {split.get('index_type')}")
    if method == "customized_separator" and not str(split.get("separator") or ""):
        errors.append("customized_separator 必须提供 separator")
    if method == "regex":
        pattern = str(split.get("regex") or "")
        if not pattern:
            errors.append("regex 方式必须提供 regex")
        else:
            for danger in REGEX_DANGER:
                if re.search(danger, pattern):
                    errors.append(f"正则含高危写法（{danger}），可能造成回溯爆炸，请简化")
                    break
            else:
                try:
                    re.compile(pattern)
                except re.error as exc:
                    errors.append(f"正则编译失败：{exc}")
    return errors


# ---------------------------------------------------------------- 清洗与图片

def clean_text(text: str, clean_rule: Dict[str, Any], separator: str = "") -> str:
    """按 clean_rule 清洗片内文本（默认只清「为切分插入的符号」与「连续空白」）。"""
    value = text or ""
    if clean_rule.get("clean_images"):
        value = re.sub(r"<img[^>]*>", "", value, flags=re.I)
    if clean_rule.get("clean_tables"):
        value = re.sub(r"<table[\s\S]*?</table>", "", value, flags=re.I)
    if clean_rule.get("clean_links"):
        value = re.sub(r"\]\((?:https?://|mailto:)[^)]*\)", "]", value)          # markdown 链接
        value = re.sub(r"<(?:https?://)[^>]*>", "", value)                        # 裸 URL
    pattern = str(clean_rule.get("clean_match_pattern") or "")
    mode = str(clean_rule.get("clean_separator_rule") or "").strip().lower()
    if pattern and mode:
        if mode == "positive":
            value = pattern + value[value.find(pattern) + len(pattern):] if pattern in value else value
        elif mode == "negative":
            value = value[:value.find(pattern)] if pattern in value else value
        elif mode == "truncate":
            value = value.replace(pattern, "")
    if clean_rule.get("clean_customized_separators") and separator:
        value = value.replace(separator, "")
    if clean_rule.get("clean_consecutive_spaces"):
        value = re.sub(r"[ \t\u3000]+", " ", value)
        value = re.sub(r"\n{3,}", "\n\n", value)
    return value.strip()


def apply_image_rule(text: str, image_rule: Dict[str, Any]) -> Tuple[str, List[Dict[str, Any]]]:
    """图片四档：忽略 / 只留元数据 / 只存原图 / 原图+元数据（默认）。返回 (文本, 附件清单)。"""
    mode = str(image_rule.get("image_handle_rule") or "document_metadata").strip().lower()
    assets: List[Dict[str, Any]] = []
    for index, match in enumerate(re.finditer(r"<img[^>]*>", text or "", flags=re.I), 1):
        tag = match.group(0)
        source = (re.search(r'src\s*=\s*"([^"]*)"', tag, flags=re.I) or [None, ""])[1]
        assets.append({"index": index, "src": source, "size": len(tag),
                       "kept": mode in ("only_document", "document_metadata")})
    if mode == "ignore":
        return re.sub(r"<img[^>]*>", "", text or "", flags=re.I), []
    if mode == "only_metadata":
        return re.sub(r"<img[^>]*>", "［图片］", text or "", flags=re.I), assets
    return text or "", assets


# ---------------------------------------------------------------- 词元与长片二次切分

def count_tokens(text: str) -> int:
    """词元数：按**实际长度**算（不去重）——长片二次切分与上限校验都用它。"""
    return _raw_count(text)


def _split_long(text: str, max_tokens: int, step_tokens: int, token_cache: Dict[str, int]) -> List[str]:
    """A.3 长片二次切分：贪心累积到上限 → 找最近的合法切点 → 步长重叠。

    切点优先级：空行 > 句末标点（。！？；）> 逗号顿号 > 硬切。
    """
    if count_tokens(text) <= max_tokens:
        return [text]

    protected = [(match.start(), match.end()) for match in FORMULA_SPAN_RE.finditer(text)]

    def inside_formula(position: int) -> bool:
        return any(start < position < end for start, end in protected)

    def split_point(window: str) -> int:
        """在 window 里找最后一个合法切点，返回字符位置（找不到给 -1）。

        **切点不许落在公式内部**（`$...$` / `$$...$$`）：公式被切开就既不可读也检索不到变量名。
        """
        for pattern in (r"\n\s*\n", r"[。！？；]", r"[，、,;]"):
            for match in reversed(list(re.finditer(pattern, window))):
                if not inside_formula(start + match.end()):
                    return match.end()
        return -1

    parts: List[str] = []
    start = 0
    length = len(text)
    while start < length:
        # 用词元数估一个字符窗口，再微调到词元上限
        window = text[start:start + max_tokens * 3]
        if count_tokens(window) <= max_tokens:
            parts.append(text[start:])
            break
        low, high = 1, len(window)
        while low < high:
            mid = (low + high + 1) // 2
            if count_tokens(window[:mid]) <= max_tokens:
                low = mid
            else:
                high = mid - 1
        cut = low
        point = split_point(window[:cut])
        if point > 0:
            cut = point
        parts.append(text[start:start + cut])
        # 步长决定下一片的起点：重叠 = max_tokens − step_tokens
        advance = max(1, cut - (max_tokens - step_tokens) * 3)
        start += advance
    return parts


# ---------------------------------------------------------------- 七种切分方式

def _segments_title(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    """方式一：按标题（A.1 标题识别已完成于取块阶段；这里实现 A.2 切分算法）。"""
    max_level = int(split.get("max_level") or 3)
    out: List[Dict[str, Any]] = []
    path: List[Tuple[int, str]] = []
    start = 0
    index = 0

    def flush(end: int) -> None:
        nonlocal start
        if end <= start:
            return
        body = blocks[start:end]
        text = "\n".join(block.text for block in body if block.text)
        if not text.strip():
            start = end
            return
        title = path[-1][1] if path else ""
        out.append({"text": text, "title": title,
                    "title_path": " › ".join(item[1] for item in path),
                    "clause_no": _clause_of(body), "blocks": body})
        start = end

    while index < len(blocks):
        block = blocks[index]
        if block.kind == "heading" and block.level > 0:
            level = int(block.level)
            # 顺序要紧：**先产出前一片（用它自己的标题栈）再回退**。
            # 详设 A.2 的伪代码把 pop 写在 emit 之前，那样「上一节最后一篇」会丢掉标题路径
            # （实测：seq=2 的片 title_path 为空）。A.4 要求片记录其所在章节路径，故按此实现。
            if level <= max_level and index > start:
                flush(index)
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, block.text))
        index += 1
    flush(len(blocks))
    return out


def _clause_of(blocks: Sequence[Block]) -> str:
    for block in blocks:
        if block.kind == "heading":
            match = re.match(r"^\s*(\d+(?:\.\d+){0,3})", block.text or "")
            if match:
                return match.group(1)
    return ""


def _segments_separator(blocks: Sequence[Block], split: Dict[str, Any], separator: str) -> List[Dict[str, Any]]:
    """方式二：按分隔符（预定义 / 自定义共用）。分隔符保留在前一片末尾；过短片与下一片合并。"""
    text = "\n".join(block.text for block in blocks if block.text)
    min_size = int(split.get("min_chunk_size") or 0) or 200
    pieces = text.split(separator) if separator else [text]
    out: List[Dict[str, Any]] = []
    buffer = ""
    for position, piece in enumerate(pieces):
        buffer += piece + (separator if position < len(pieces) - 1 else "")
        if count_tokens_rough(buffer) >= min_size:
            out.append({"text": buffer, "title": "", "title_path": "", "clause_no": "", "blocks": []})
            buffer = ""
    if buffer.strip():
        if out:
            out[-1]["text"] += buffer
        else:
            out.append({"text": buffer, "title": "", "title_path": "", "clause_no": "", "blocks": []})
    return out


def count_tokens_rough(text: str) -> int:
    return count_tokens(text)


def _segments_regex(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    """方式三：按正则。捕获组内容作为该片的 title；匹配数为 0 时退化为整文件。"""
    text = "\n".join(block.text for block in blocks if block.text)
    # 按行锚定是正则方式的常见用法（如 `^第\d+条`），故默认带 MULTILINE
    pattern = re.compile(str(split.get("regex") or ""), re.M)
    matches = list(pattern.finditer(text))
    if not matches:
        return [{"text": text, "title": "", "title_path": "", "clause_no": "", "blocks": []}]
    out: List[Dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[match.start():end].strip()
        if not body:
            continue
        title = ""
        if match.groups():
            title = str(match.group(1) or "").strip()
        out.append({"text": body, "title": title, "title_path": title,
                    "clause_no": _clause_from_text(body), "blocks": []})
    return out


def _clause_from_text(text: str) -> str:
    match = re.match(r"^\s*(\d+(?:\.\d+){0,3})", text or "")
    return match.group(1) if match else ""


def _segments_fixed_size(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    """方式：固定大小（chunk_size + chunk_step 重叠）。"""
    text = "\n".join(block.text for block in blocks if block.text)
    size = max(1, int(split.get("chunk_size") or split.get("max_token_size") or 512))
    step = max(1, int(split.get("chunk_step") or size))
    out: List[Dict[str, Any]] = []
    start = 0
    while start < len(text):
        out.append({"text": text[start:start + size], "title": "", "title_path": "",
                    "clause_no": _clause_from_text(text[start:start + size]), "blocks": []})
        start += min(step, size)
    return out


def _segments_row(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    """方式：按行（表格用）——把**表格块展开成行**，每 `split_row_count` 行一份，每份重复表头。

    注意粒度是「表格行」不是「块」：Excel/表格类资料整张表只有一个 table 块，
    按块切会切出一片（实测踩过）。
    """
    rows: List[str] = []
    for block in blocks:
        text = block.text or ""
        if block.kind == "table" or "<table" in text.lower():
            # 表格块，或**段落里内嵌的 HTML 表格**（html/csv 来源常见）——都要展开成行，
            # 否则整张表会被塞进一个 <td> 里，`index_type` 也就无从裁列（实测踩过）
            found = re.findall(r"<tr[^>]*>[\s\S]*?</tr>", text, flags=re.I)
            rows.extend(found or [f"<tr><td>{text.strip()}</td></tr>"])
        elif text.strip():
            rows.append(f"<tr><td>{text.strip()}</td></tr>")
    per = max(1, int(split.get("split_row_count") or 20))
    header = rows[0] if rows else ""
    # Excel 专用：`index_type=1` 仅「问题」作索引（每行只留第一个非空单元格），
    # `index_type=2`（默认）问题+答案都进索引 —— 详设 §6.5.1.2（7.1）
    index_type = int(split.get("index_type") or 2)
    if index_type == 1:
        trimmed: List[str] = []
        for row in rows:
            cells = re.findall(r"<td[^>]*>[\s\S]*?</td>", row, flags=re.I)
            keep = next((cell for cell in cells if re.sub(r"<[^>]+>", "", cell).strip()), row)
            trimmed.append("<tr>" + keep + "</tr>")
        rows = trimmed
        header = rows[0] if rows else ""
    out: List[Dict[str, Any]] = []
    for index in range(0, len(rows), per):
        body = rows[index:index + per]
        if index > 0 and header:
            body = [header] + body
        # 包回 <table>：下游 clean_chunk_text 靠它把行还原成「键：值 / 单元格 | 单元格」文本
        out.append({"text": "<table>" + "".join(body) + "</table>", "title": "", "title_path": "",
                    "clause_no": "", "blocks": []})
    return out


def _segments_whole(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    """方式：整文件——不拆；超上限时只在元数据里标注（向量化阶段再分段）。"""
    text = "\n".join(block.text for block in blocks if block.text)
    return [{"text": text, "title": "", "title_path": "", "clause_no": "", "blocks": []}]


def _segment(blocks: Sequence[Block], split: Dict[str, Any]) -> List[Dict[str, Any]]:
    method = split["split_method"]
    if method == "title":
        return _segments_title(blocks, split)
    if method == "pre_defined_separator":
        name = str(split.get("separator") or "\n\n")
        return _segments_separator(blocks, split, PREDEFINED_SEPARATORS.get(name, name))
    if method == "customized_separator":
        return _segments_separator(blocks, split, str(split.get("separator") or "\n\n"))
    if method == "regex":
        return _segments_regex(blocks, split)
    if method == "fixed_size":
        return _segments_fixed_size(blocks, split)
    if method == "row":
        return _segments_row(blocks, split)
    return _segments_whole(blocks, split)


# ---------------------------------------------------------------- 对外：分片

def chunk_blocks(blocks: Sequence[Block], rule: Optional[Dict[str, Any]] = None,
                 doc_no: str = "", version: str = "", document_name: str = "",
                 source_hash: str = "") -> Dict[str, Any]:
    """块序列 → 分片列表（含 A.3 二次切分、清洗、图片规则、元数据装配）。"""
    normalized = normalize_rule(rule)
    split, clean_rule, image_rule = normalized["split_rule"], normalized["clean_rule"], normalized["image_rule"]
    errors = validate_rule(normalized)
    if errors:
        return {"ok": False, "errors": errors, "chunks": [], "meta": {}}

    segments = _segment([block for block in blocks if not block.header], split)
    #: 正文串（与 preprocess_document 同口径：**所有块**按序用换行拼接）与每块在其中的区间。
    #: 切片带上的 char_start/char_end 就是「这一段原文在整篇里的起止」，供图谱节点回到原文定位。
    full_text = "\n".join(block.text or "" for block in blocks)
    spans: Dict[int, Tuple[int, int]] = {}
    cursor = 0
    for block in blocks:
        text = block.text or ""
        spans[id(block)] = (cursor, cursor + len(text))
        cursor += len(text) + 1
    search_from = 0
    max_tokens = int(split["max_token_size"])
    step_tokens = int(split["chunk_step"])
    method = split["split_method"]

    formula_rule = str(split.get("formula_handle_rule") or "latex_only").strip().lower()
    chunks: List[Dict[str, Any]] = []
    seq = 0
    pending_formula = ""
    for segment in segments:
        blocks_here = segment.get("blocks") or []
        # 这一片的出处定位：页码取本片块区间的页范围；偏移取块区间在正文串里的起止。
        # 拿不到块（按分隔符/正则等方式切出来的段）时按顺序在正文串里就近搜一次，搜不到就留 0。
        spans_here = [spans[id(block)] for block in blocks_here if id(block) in spans]
        pages_here = [int(block.page or 0) for block in blocks_here if int(block.page or 0) > 0]
        page = min(pages_here) if pages_here else 0
        page_end = max(pages_here) if pages_here else 0
        if spans_here:
            char_start, char_end = min(item[0] for item in spans_here), max(item[1] for item in spans_here)
        else:
            probe = str(segment.get("text") or "")[:80]
            found = full_text.find(probe, search_from) if probe else -1
            char_start = found if found >= 0 else 0
            char_end = (found + len(str(segment.get("text") or ""))) if found >= 0 else 0
        search_from = char_end if char_end else search_from
        if blocks_here and all(block.kind == "formula" for block in blocks_here):
            # 整段就是公式：详设（5）要求它与前后文本绑在同一片 —— 挂到上一片尾部；
            # 若它是最前面一段，就先攒着，并入下一片
            text_only = clean_chunk_text(segment["text"])
            if chunks:
                chunks[-1]["content"] = chunks[-1]["content"] + "\n" + text_only
                chunks[-1]["char_end"] = max(int(chunks[-1].get("char_end") or 0), char_end)
                chunks[-1]["page_end"] = max(int(chunks[-1].get("page_end") or 0), page_end)
                continue
            pending_formula = text_only
            continue
        raw = segment["text"]
        # 表格/图片的清洗必须在 HTML→纯文本 转换**之前**（转换后 <table> 标签就没了，
        # 再按标签清就清不掉——实测踩过）
        if clean_rule.get("clean_tables"):
            raw = re.sub(r"<table[\s\S]*?</table>", "", raw, flags=re.I)
        if clean_rule.get("clean_images"):
            raw = re.sub(r"<img[^>]*>", "", raw, flags=re.I)
        if pending_formula:
            raw = pending_formula + "\n" + raw
            pending_formula = ""
        text = clean_chunk_text(raw)
        text, assets = apply_image_rule(text, image_rule)
        if formula_rule != "latex_only":
            text = re.sub(r"\$\$([^$]+)\$\$", r"\1", text)
            text = re.sub(r"\$([^$\n]+)\$", r"\1", text)
        text = clean_text(text, clean_rule, separator=str(split.get("separator") or ""))
        if not text.strip():
            continue
        # A.3：只有非「整文件/按行」两种方式才做二次切分（整文件明确不拆；表格按行已控粒度）
        if method in ("whole", "row"):
            parts = [text]
        else:
            parts = _split_long(text, max_tokens, step_tokens, {})
        for index, part in enumerate(parts, 1):
            seq += 1
            clause_no = segment.get("clause_no") or _clause_from_text(part)
            title = segment.get("title") or clause_no
            # 片内固化资料编号 + 版本号（详设三约束之③）：格式与条款引擎 _compose 完全一致，
            # 这样两个引擎产出的片在引用面板与提示词里长得一样，检索口径也可直接对比
            if split.get("prefix_meta", True):
                tags = " ".join(value for value in (doc_no, version) if value)
                if clause_no:
                    tags = f"{tags} §{clause_no}".strip()
                if len(parts) > 1:
                    tags = f"{tags} ({index}/{len(parts)})".strip()
                if tags:
                    path_text = str(segment.get("title_path") or "")
                    part = f"【{tags}】{path_text}\n{part}" if path_text else f"【{tags}】\n{part}"
            chunks.append({
                "seq": seq,
                "content": part,
                "title": title,
                "title_path": str(segment.get("title_path") or "")[:TITLE_PATH_LIMIT],
                "clause_no": clause_no,
                "doc_no": doc_no,
                "version": version,
                "document_name": document_name,
                "part_index": index,
                "part_total": len(parts),
                "tokens": count_tokens(part),
                "has_table": "<table" in part.lower(),
                "has_image": "<img" in part.lower(),
                "assets": assets,
                "split_method": method,
                "source_hash": source_hash,
                # 出处定位（详设 §6.1：引用精确到页码与字符偏移）：page=本片起始页、0 表示该类文件无页码
                "page": page,
                "page_end": page_end,
                "char_start": char_start,
                "char_end": char_end,
            })

    meta = {
        "split_method": method,
        "count": len(chunks),
        "total_chars": sum(len(item["content"]) for item in chunks),
        "total_tokens": sum(item["tokens"] for item in chunks),
        "over_limit": [item["seq"] for item in chunks if item["tokens"] > max_tokens],
        "rule": normalized,
    }
    return {"ok": True, "errors": [], "chunks": chunks, "meta": meta}


# ---------------------------------------------------------------- 边界规则（详设（5））

#: 页眉页脚判重键：把数字抹成 #（页码每页不同，按原文比永远不重复）
_FOOTER_DIGITS_RE = re.compile(r"\d+")
#: 判重键两端要抹掉的纯装饰字符（破折号 / 点 / 星号 这类页码装饰）
_FOOTER_DECOR_RE = re.compile(r"^[—–\-·.…_*=~|（(【\[]+|[—–\-·.…_*=~|）)】\]]+$")
#: 判重键长度上限：只有短行（页码 / 文档名 / 密级）才可能是页眉页脚
FOOTER_KEY_MAX_CHARS = 30


def _footer_key(text: str) -> str:
    """页眉页脚的判重键：空白压平 + 数字归一 + 两端装饰抹掉。

    `—22—` 与 `第 3 页 共 67 页` 都归到同一个键，同一份文件的页脚才能被统计到。
    """
    key = _FOOTER_DIGITS_RE.sub("#", re.sub(r"[\s\u3000]+", "", text or ""))
    return _FOOTER_DECOR_RE.sub("", key)


def strip_header_footer(blocks: Sequence[Block], footer_rule: int = 0) -> tuple[List[Block], int]:
    """页眉页脚剔除（详设（5））：判据 = 同一文本出现次数 > 页数 × 0.8。

    只有带页号信息的块（PDF 取块时 style 写成 `pageN`）才参与统计；页数少于 3 页不判定
    （样本太小，任何重复都可能是正常结构）。`footer_rule=1` 表示保留，直接原样返回。

    **2026-10-12 修正**：判重键改成「空白压平 + 数字抹成 #」。原来按原文逐字比，
    而页脚页码每页都不同（`—22—` / `第 3 页 共 67 页`），于是这类页脚一次也剔不掉
    （实测 67 页的报告 dropped=0，页码原文进了切片与检索）。同时给判重键加长度上限，
    避免把「每页都出现的长句」误当页脚剔掉。
    """
    if footer_rule:
        return list(blocks), 0
    pages = {block.style for block in blocks if (block.style or "").startswith("page")}
    if len(pages) < 3:
        return list(blocks), 0

    def key_of(block: Block) -> str:
        key = _footer_key(block.text)
        return key if len(key) <= FOOTER_KEY_MAX_CHARS else ""

    counts: Dict[str, int] = {}
    for block in blocks:
        if (block.style or "").startswith("page") and block.kind == "paragraph":
            key = key_of(block)
            if key:
                counts[key] = counts.get(key, 0) + 1
    threshold = len(pages) * 0.8
    dropped = 0
    out: List[Block] = []
    for block in blocks:
        key = key_of(block)
        if ((block.style or "").startswith("page") and block.kind == "paragraph"
                and key and counts.get(key, 0) > threshold):
            dropped += 1
            continue
        out.append(block)
    return out, dropped


def drop_repeated_paragraphs(blocks: Sequence[Block], min_chars: int = 20) -> tuple[List[Block], int]:
    """重复段落去重（详设（5））：按内容哈希判重，只保留首次出现。

    只对**正文块**且长度 ≥ min_chars 的段落生效 —— 表格行、标题、短行（如「（续）」）
    重复出现是正常的，不能一律删掉。
    """
    seen: set[str] = set()
    dropped = 0
    out: List[Block] = []
    for block in blocks:
        text = (block.text or "").strip()
        if block.kind == "paragraph" and len(text) >= min_chars:
            digest = hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()
            if digest in seen:
                dropped += 1
                continue
            seen.add(digest)
        out.append(block)
    return out, dropped


# ---------------------------------------------------------------- 对外：预处理

def preprocess_document(path: Optional[str] = None, text: Optional[str] = None,
                        name: str = "", binary: Optional[bytes] = None,
                        footer_rule: int = 0) -> Dict[str, Any]:
    """两阶段里的第一阶段：原件 → 有序块序列 + 标题树 + 元数据（**不分片、不向量化**）。"""
    suffix = Path(path).suffix.lower() if path else (Path(name).suffix.lower() if name else ".txt")
    if suffix in (".docx", ".doc"):
        blocks = blocks_from_docx(Path(path) if path else None, binary=binary)
    elif suffix in (".md", ".markdown", ".txt", ".html", ".htm", ".csv", ".json"):
        raw = text if text is not None else (Path(path).read_text(encoding="utf-8", errors="ignore") if path else "")
        blocks = blocks_from_text(raw)
    else:
        # 按文件类型路由（详设 §6.5.1.2（6））：pdf / xlsx / pptx 各有自研取块器
        route = route_for(suffix)
        if route is None:
            raise ValueError(f"暂不支持的文件类型：{suffix or '（无后缀）'}"
                             "（当前自研取块支持 docx / md / txt / html / csv / pdf / xlsx / pptx）")
        blocks = route(Path(path) if path else None, binary=binary)

    # 详设（5）边界规则：解析阶段剔除页眉页脚；重复段落去重后只留首次出现
    blocks, dropped_hf = strip_header_footer(blocks, footer_rule=int(footer_rule or 0))
    blocks, dropped_dup = drop_repeated_paragraphs(blocks)

    head_text = "\n".join(block.text for block in blocks if block.header)
    meta = parse_doc_meta(head_text)
    outline: List[Dict[str, Any]] = []
    for index, block in enumerate(blocks):
        if block.kind == "heading" and block.level > 0:
            outline.append({"index": index, "level": block.level, "text": block.text,
                            "source": block.style or "number"})
    payload = "\n".join(block.text for block in blocks)
    doc_id = "pd" + hashlib.sha256(payload.encode("utf-8", "ignore")).hexdigest()[:24]
    return {
        "doc_id": doc_id,
        "name": name or (Path(path).name if path else "inline"),
        "suffix": suffix,
        "blocks": [{"kind": block.kind, "text": block.text, "level": block.level,
                    "style": block.style, "page": int(block.page or 0),
                    "header": block.header} for block in blocks],
        "outline": outline,
        "meta": {**meta, "block_count": len(blocks), "heading_count": len(outline),
                 "chars": len(payload), "tables": sum(1 for b in blocks if "<table" in (b.text or "").lower()),
                 "images": sum(1 for b in blocks if "<img" in (b.text or "").lower()),
                 "dropped_header_footer": dropped_hf, "dropped_duplicates": dropped_dup},
        "source_hash": doc_id[2:],
    }


def blocks_from_payload(items: Sequence[Dict[str, Any]]) -> List[Block]:
    """把落库的 blocks JSON 还原成 Block 列表（第二次分片时用）。

    `page` 兼容两种老数据：显式存了就用它；没存（加字段之前落的）但 `style` 是 `pageN`（PDF 取块
    一直这么写）时，从 style 里把页码还原出来 —— 否则老库重切一次页码就丢了。
    """
    out: List[Block] = []
    for item in items:
        style = str(item.get("style") or "")
        page = int(item.get("page") or 0)
        if not page and style.startswith("page") and style[4:].isdigit():
            page = int(style[4:])
        out.append(Block(kind=str(item.get("kind") or "paragraph"), text=str(item.get("text") or ""),
                         level=int(item.get("level") or 0), style=style, page=page,
                         header=bool(item.get("header"))))
    return out
