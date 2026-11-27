"""条款级切分层（解析期）：以业务条款编号为切分边界。

依据 docs/18 详细设计 6.5.1.2（A.1 标题识别 / A.2 切分算法 / A.3 长条款二次切分 /
（5）共用边界规则）与 docs/19 三期三约束：

1. **以条款编号为边界**——编号行开新片，未编号内容归入其所属条款；
2. **单条条款不拆分**——整条条款默认一片；只有超过嵌入上限（词元）时才按 A.3
   二次切分，且**沿用同一 clause_no**，引用仍能定位到该条款；
3. **切片内固化资料编号 + 版本号**——每片首行写入「【资料编号 版本 §条款号】」；
4. **完整表格不跨片**——表格是原子块，二次切分时整块搬移，绝不切开。

只做「有序块 → 条款片」这一步。块序列由解析期给：docx 用 python-docx 按文档顺序
取（段与表交错，与详细设计「预处理产出 blocks[] 有序块序列」一致），其它格式回落到
知识内核（RAGFlow）的通用解析结果。

本模块不依赖 RAGFlow，可离线单独跑；python-docx 只在真正读 docx 时才导入。
"""

from __future__ import annotations

import html as html_lib
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- 识别规则

#: 章/节/篇（设计 6.5.1.2 A.1 编号正则第 1 条）
CHAPTER_RE = re.compile(r"^第\s*([一二三四五六七八九十百零〇0-9]+)\s*([章节篇])")
#: 多级数字编号（第 2 条）：3.2.1 → 层级 = 点数 + 1
DOTTED_RE = re.compile(r"^(\d+(?:\.\d+){0,4})(?=[\.\s\u3000、]|$)")
#: 中文序号（第 3 条）
CN_ORDINAL_RE = re.compile(r"^([一二三四五六七八九十]+)\s*[、\.]")
#: 全角括号中文序号（第 4 条）
CN_PAREN_RE = re.compile(r"^[（(]\s*([一二三四五六七八九十]+)\s*[)）]")
#: 半角括号阿拉伯数字（第 5 条）
NUM_PAREN_RE = re.compile(r"^[（(]\s*(\d+)\s*[)）]")
#: 业务条目编号：ASM-M01 / ASM-M01-R01 / HYS-GY-001（装备资料编号同形）
ITEM_RE = re.compile(r"^(?:需求\s*)?([A-Z][A-Z0-9]{1,6}(?:-[A-Z0-9]{1,6}){1,4})(?=[\s\u3000：:（(]|$)")

#: 目录行：标题后跟制表位 + 页码（设计预处理「目录页剔除」）
TOC_PAGE_RE = re.compile(r"\t\s*\d+\s*$")
#: Word 大纲样式名
HEADING_STYLE_RE = re.compile(r"^(?:Heading|标题)\s*([1-9])$", re.I)
TOC_STYLE_RE = re.compile(r"^(?:toc|目录)\s*[1-9]$", re.I)
#: Markdown 标题（语料库里 .md 资料用 `##` 这种写法）
MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(\S.*)$")

#: 标题文本长度上限（设计 A.1：编号来源要求该行 ≤ 40 字）
HEADING_MAX_CHARS = 40
#: 业务条目编号行的长度上限（"需求 ASM-M01-R01  评估指标体系库" 这类）
ITEM_MAX_CHARS = 60
#: 标题路径长度上限（设计 A.4）
TITLE_PATH_MAX = 500
PATH_SEP = " › "
#: 文档头字段别名 → 取值后落到 doc_no / version
DOC_NO_KEYS = ("资料编号", "文档编号", "文件编号", "文档编码", "文件编码", "编号")
VERSION_KEYS = ("版本号", "版本", "版　　本", "版 本", "版本状态")


@dataclass
class Block:
    """有序块序列里的一块（设计 6.5.1.2（-1）预处理产物）。"""

    kind: str                  # heading | paragraph | list | table | formula | image
    text: str
    level: int = 0             # 标题层级，0 表示不是标题
    style: str = ""            # 原始样式名（Word 样式来源）
    page: int = 0
    header: bool = False       # 文档首页信息表（资料编号 / 版本号）


@dataclass
class Slice:
    """一条条款（或一段无编号前言）切出来的片。"""

    clause_no: str
    level: int
    title: str
    title_path: str
    heading_text: str = ""
    blocks: List[Block] = field(default_factory=list)
    lead: List[str] = field(default_factory=list)   # 空标题并入下一片的兜底文本


# ---------------------------------------------------------------- 文档头

def _clean_cell(raw: str) -> str:
    return re.sub(r"[\s\u3000]+", "", html_lib.unescape(re.sub(r"<[^>]+>", "", raw or "")))


def parse_doc_meta(header_text: str) -> Dict[str, str]:
    """从文档首页信息表里取资料编号与版本号。

    形如 `<tr><td>文档编号</td><td>XQ-JS-02</td></tr><tr><td>版　　本</td><td>V1.0</td></tr>`，
    也兼容「文档编号：XQ-JS-02」这类纯文本写法。
    """
    meta: Dict[str, str] = {}
    text = header_text or ""
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.S | re.I)
    for row in rows:
        cells = [_clean_cell(cell) for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S | re.I)]
        cells = [cell for cell in cells if cell]
        if len(cells) < 2:
            continue
        key, value = cells[0], cells[1]
        if _match_key(key, DOC_NO_KEYS) and "doc_no" not in meta:
            meta["doc_no"] = value
        elif _match_key(key, VERSION_KEYS) and "version" not in meta:
            meta["version"] = _norm_version(value)
    if "doc_no" not in meta:
        m = re.search(r"(?:资料编号|文档编号|文件编号)\s*[：:]\s*([A-Za-z0-9][A-Za-z0-9\-_/\.]{2,40})", text)
        if m:
            meta["doc_no"] = m.group(1).strip()
    if "version" not in meta:
        m = re.search(r"版本(?:号)?\s*[：:]\s*(V?\s*[\d][\d\.]*)", text)
        if m:
            meta["version"] = _norm_version(m.group(1))
    return meta


def _match_key(key: str, names: Sequence[str]) -> bool:
    plain = _clean_cell(key).replace("　", "")
    return any(plain == _clean_cell(name).replace("　", "") for name in names)


def _norm_version(raw: str) -> str:
    value = _clean_cell(raw)
    if not value:
        return ""
    return value if value[:1].upper() == "V" else f"V{value}"


# ---------------------------------------------------------------- 标题识别

def match_heading(text: str, style_level: int = 0,
                  heading_max_chars: int = HEADING_MAX_CHARS,
                  body: bool = False) -> Tuple[str, int, str]:
    """识别一行是不是标题，返回 (条款号, 层级, 来源)。

    来源取值：`style` 文档样式 / `item` 业务条目编号 / `number` 编号模式 / `''` 不是标题。
    多个编号规则同时命中时取**层级最深**者（设计 A.1 冲突规则）；样式来源优先。

    `body=True` 表示这行来自**没有大纲样式的正文**（比如纯文本语料）：收紧判据，
    只认「第 X 章」、多级数字编号（至少一个点）与业务条目编号，避免把
    「（4）…」「一、…」「27 个模块…」这类正文列举当成新条款，把片子切碎。
    """
    line = (text or "").strip()
    if not line:
        return "", 0, ""
    m_md = MD_HEADING_RE.match(line)
    if m_md:
        style_level = max(style_level, len(m_md.group(1)))
        line = m_md.group(2).strip()
    if _is_toc_line(line):
        return "", 0, ""
    if line.replace("　", "").replace(" ", "") in ("目录", "目　录"):
        return "", 0, ""

    best: Tuple[str, int, str] = ("", 0, "")
    m_chapter = CHAPTER_RE.match(line)
    if m_chapter:
        best = (f"第{m_chapter.group(1)}{m_chapter.group(2)}", 1, "number")
    m_dotted = DOTTED_RE.match(line)
    if m_dotted and len(line) <= heading_max_chars and _heading_tail_ok(line):
        if not body or "." in m_dotted.group(1):
            level = m_dotted.group(1).count(".") + 1
            if level > best[1] or (level == best[1] and best[2] == ""):
                best = (m_dotted.group(1), level, "number")
    if not body:
        m_cn = CN_ORDINAL_RE.match(line)
        if m_cn and len(line) <= heading_max_chars and _heading_tail_ok(line):
            if 2 > best[1]:
                best = (m_cn.group(1), 2, "number")
        m_cn_paren = CN_PAREN_RE.match(line)
        if m_cn_paren and len(line) <= heading_max_chars and _heading_tail_ok(line):
            if 3 > best[1]:
                best = (f"（{m_cn_paren.group(1)}）", 3, "number")
        m_num_paren = NUM_PAREN_RE.match(line)
        if m_num_paren and len(line) <= heading_max_chars and _heading_tail_ok(line):
            if 3 > best[1]:
                best = (f"({m_num_paren.group(1)})", 3, "number")

    # 样式来源优先：只要有 Word 大纲样式，层级以样式为准（设计 A.1 冲突规则）
    if style_level > 0:
        clause_no = best[0] or _item_no(line) or ""
        return clause_no, style_level, "style"

    # 无样式可依时，业务条目编号兜底（如 "需求 ASM-M01-R01  评估指标体系库"）
    item_no = _item_no(line)
    if item_no and len(line) <= ITEM_MAX_CHARS:
        level = 2 + item_no.count("-") + 1
        if level >= best[1]:
            return item_no, level, "item"
    return best


def _item_no(line: str) -> str:
    m = ITEM_RE.match(line.strip())
    return m.group(1) if m else ""


def _heading_tail_ok(line: str) -> bool:
    """标题不会以句末标点收尾（设计 A.1 视觉来源的判据之一，这里用于编号来源防误判）。"""
    return not line.endswith(("。", "；", "，", "！", "？", ".", ";", ",", "：", ":"))


def _is_toc_line(line: str) -> bool:
    """目录行：标题 + 制表位 + 页码。"""
    plain = line.strip()
    if TOC_PAGE_RE.search(plain):
        return True
    if re.match(r"^(?:第[一二三四五六七八九十]+[章节篇]|\d+(?:\.\d+)*\s+\S)", plain) \
            and re.search(r"\s\d{1,4}$", plain) and len(plain) <= 60:
        return True
    return False


# ---------------------------------------------------------------- 有序块抽取

def blocks_from_docx(path: Optional[Path] = None, binary: Optional[bytes] = None) -> List[Block]:
    """按**文档顺序**抽取段与表（docx）。

    python-docx 的 `document.paragraphs` 只给段落、丢表格位置；这里直接遍历 body 子元素，
    段与表交错还原，正是设计「预处理产出有序块序列」要求的东西。
    """
    import io

    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(str(path)) if binary is None else Document(io.BytesIO(binary))
    blocks: List[Block] = []
    seen_table = 0
    for child in document.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = (paragraph.text or "").strip()
            if not text:
                continue
            style = ""
            try:
                style = paragraph.style.name or ""
            except Exception:  # noqa: BLE001  样式缺失不影响切分
                style = ""
            if TOC_STYLE_RE.match(style):
                continue                       # 目录样式整段剔除
            level = _style_level(style, child)
            kind = "heading" if level > 0 else "paragraph"
            blocks.append(Block(kind=kind, text=text, level=level, style=style))
        elif tag == "tbl":
            table = Table(child, document)
            blocks.append(Block(kind="table", text=table_to_html(table),
                                header=(seen_table == 0)))
            seen_table += 1
    return blocks


def _style_level(style: str, element: Any) -> int:
    """标题层级：先看样式名，再看 `w:outlineLvl`（自定义样式没名字时靠它）。

    命名空间一律走 python-docx 的 `qn()`，不在源码里写字面量 URL
    （出门禁的出站白名单审计会把源码里的 URL 当外呼目标清点）。
    """
    m = HEADING_STYLE_RE.match((style or "").strip())
    if m:
        return int(m.group(1))
    try:
        from docx.oxml.ns import qn

        node = element.find(qn("w:pPr"))
        if node is not None:
            lvl = node.find(qn("w:outlineLvl"))
            if lvl is not None:
                value = lvl.get(qn("w:val"))
                if value is not None and int(value) < 9:
                    return int(value) + 1
    except Exception:  # noqa: BLE001
        pass
    return 0


def table_to_html(table: Any) -> str:
    """表格 → HTML（与知识内核既有表格写法一致，交给既有清洗逻辑还原成键值文本）。"""
    lines: List[str] = ["<table>"]
    for row in table.rows:
        cells = [(cell.text or "").strip().replace("\n", " ") for cell in row.cells]
        if not any(cells):
            continue
        lines.append("<tr>" + "".join(f"<td>{html_lib.escape(cell)}</td>" for cell in cells) + "</tr>")
    lines.append("</table>")
    return "".join(lines)


def _omml_text(element: Any) -> str:
    """从段落的 XML 里抽 Word 公式（OMML）的文本，包成 `$...$`。

    完整的 OMML→LaTeX 转换器体量很大，这里取公式里的汉字/字母/数字与符号拼成 LaTeX 片段：
    够检索命中变量名（详设（5）「公式以 LaTeX 保留，检索时可命中公式中的变量名」），
    也不假装做了完整排版还原。
    """
    from docx.oxml.ns import qn

    parts = [node.text or "" for node in element.iter(qn("m:t"))]
    text = "".join(part for part in parts if part).strip()
    return f"${text}$" if text else ""


def _is_doc_header_line(line: str) -> bool:
    """判一行是不是「文档首页信息表」的行（→ 标记 header，供 parse_doc_meta 取值）。

    只在键名命中时才标：Markdown 表格取首格、纯文本取冒号前那段。
    不整表标记，避免把正文表格也从条款里剔掉。
    """
    keys = tuple(DOC_NO_KEYS) + tuple(VERSION_KEYS)
    if "|" in line:
        cells = [_clean_cell(cell) for cell in line.strip().strip("|").split("|")]
        cells = [cell for cell in cells if cell and not set(cell) <= set("-: ")]
        return bool(cells) and _match_key(cells[0], keys)
    head = re.split(r"[：:]", line, maxsplit=1)[0]
    return _match_key(head, keys)


#: 整行就是一个公式（`$$...$$` 独立成段，或 `$...$` 独占一行）——详设（5）要求公式以 LaTeX 保留
FORMULA_LINE_RE = re.compile(r"^\$\$?[^$]+\$\$?$")
FORMULA_SPAN_RE = re.compile(r"\$\$[^$]+\$\$|\$[^$\n]+\$")


def _formula_line(line: str) -> bool:
    """这一行是不是「纯公式行」。保守判定：必须是整行公式，正文里的 `$` 不动。"""
    value = (line or "").strip()
    if not value or len(value) < 4:
        return False
    if value.startswith("$$") and value.endswith("$$") and value.count("$$") >= 2:
        return True
    return bool(FORMULA_LINE_RE.match(value))


def blocks_from_text(text: str) -> List[Block]:
    """纯文本 / Markdown → 有序块（行首编号或 `#` 标题按规则识别为标题）。"""
    blocks: List[Block] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        clause_no, level, source = match_heading(line)
        if level > 0 and source in ("number", "item", "style"):
            blocks.append(Block(kind="heading", text=line, level=level, style=source))
        else:
            blocks.append(Block(kind="paragraph", text=line))
    return blocks


# ---------------------------------------------------------------- 条款切分

def split_clauses(blocks: Sequence[Block], item_as_child: bool = True,
                  max_level: int = 0) -> List[Slice]:
    """有序块 → 条款片列表（设计 A.2 切分算法 +（5）边界规则）。

    `max_level` 即设计 A.2 的 maxLevel：只在该层级及更浅的标题处开新片，深于它的标题
    不切、作为正文行留在所属片内。0 表示不设限（切到最细标题，与历史行为一致）。

    常用档位：1 = 按章（一章一片）；2 = 按章 + 节；3 = 章 + 节 + 条。
    """
    out: List[Slice] = []
    stack: List[Tuple[int, str, str]] = []      # (level, clause_no, title)
    current: Optional[Slice] = None
    pending: List[str] = []

    def title_path_of() -> str:
        return _clip_path(PATH_SEP.join(title for _, _, title in stack if title))

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        if current.blocks:
            if pending:
                current.lead = list(pending)
                pending.clear()
            out.append(current)
        else:
            # 空片不产出：后一个空标题并入下一片（设计 A.2 要点 3）
            head = current.heading_text or current.title
            if head:
                pending.append(head)
        current = None

    for block in blocks:
        clause_no, level, source = ("", 0, "")
        if block.kind == "heading":
            clause_no, level, source = match_heading(block.text, block.level)
        else:
            # 无 Word 大纲样式时，正文里长得像编号标题的行也能开新条款（设计 A.1 来源 2/3）
            clause_no, level, source = match_heading(block.text, 0, body=True)
            if source not in ("number", "item"):
                clause_no, level, source = "", 0, ""

        if level <= 0:
            if current is None:
                current = Slice(clause_no="", level=0, title="", title_path="")
            current.blocks.append(block)
            continue

        if item_as_child and source == "item":
            level = max(level, 5)               # 条目编号挂在所属模块之下
        while stack and stack[-1][0] >= level:
            stack.pop()
        title = block.text
        if not clause_no:
            # 无编号标题（如「创新内容」「与已有做法的差别」）：条款号继承最近的编号祖先，
            # 使这一片仍能定位到具体条款；自己的定位由标题路径给出。
            clause_no = next((entry[1] for entry in reversed(stack) if entry[1]), "")
        stack.append((level, clause_no, title))

        if max_level > 0 and level > max_level:
            # 深于切分深度：不产生新片，标题行作为正文留在所属片里（设计 A.2 要点 1）
            if current is None:
                current = Slice(clause_no="", level=0, title="", title_path="")
            current.blocks.append(Block(kind="paragraph", text=block.text, level=level))
            continue

        flush()
        current = Slice(clause_no=clause_no, level=level, title=title,
                        title_path=title_path_of(), heading_text=block.text)

    flush()
    return out


def _clip_path(path: str) -> str:
    if len(path) <= TITLE_PATH_MAX:
        return path
    parts = path.split(PATH_SEP)
    if len(parts) <= 2:
        return path[:TITLE_PATH_MAX]
    return PATH_SEP.join([parts[0], "…", parts[-1]])[:TITLE_PATH_MAX]


# ---------------------------------------------------------------- 切片

DEFAULT_MAX_TOKENS = 2048
DEFAULT_EMBED_MAX_CHARS = 6000


def clause_chunks(path: Optional[str] = None, name: str = "", text: Optional[str] = None,
                  binary: Optional[bytes] = None, parser_config: Optional[Dict[str, Any]] = None,
                  count_tokens: Optional[Callable[[str], int]] = None) -> Dict[str, Any]:
    """解析期主入口：文件/文本 → 条款级切片。

    返回结构与知识内核 `chunk` 操作一致（content / chars / tokens / has_table …），
    另加 `clause_no` / `title_path` / `doc_no` / `version` / `part_index` 等字段。
    """
    config = dict(DEFAULT_PARSER_CONFIG)
    config.update(parser_config or {})
    started = time.perf_counter()

    suffix = Path(name or path or "").suffix.lower()
    if binary is None and path and suffix in (".docx", ".doc"):
        blocks = blocks_from_docx(Path(path))
    elif binary is not None and suffix in (".docx", ".doc"):
        blocks = blocks_from_docx(binary=binary)
    elif text is not None:
        blocks = blocks_from_text(text)
    elif path:
        blocks = blocks_from_text(Path(path).read_text(encoding="utf-8", errors="ignore"))
    else:
        raise ValueError("必须提供 path、binary 或 text")

    return build_clause_payload(blocks, name=name or (Path(path).name if path else "inline.txt"),
                                config=config, count_tokens=count_tokens,
                                started=started)


def build_clause_payload(blocks: Sequence[Block], name: str, config: Optional[Dict[str, Any]] = None,
                         count_tokens: Optional[Callable[[str], int]] = None,
                         started: Optional[float] = None) -> Dict[str, Any]:
    """已抽好的块序列 → 条款级切片结果（供内核与自检共用）。"""
    merged = dict(DEFAULT_PARSER_CONFIG)
    merged.update(config or {})
    started = started if started is not None else time.perf_counter()

    doc_no = str(merged.get("doc_no") or "").strip()
    version = str(merged.get("version") or "").strip()
    if not doc_no or not version:
        head_text = "".join(block.text for block in blocks if block.header)
        head_text = head_text or "".join(block.text for block in blocks[:12])
        meta = parse_doc_meta(head_text)
        doc_no = doc_no or meta.get("doc_no", "")
        version = version or meta.get("version", "")

    max_tokens = int(merged.get("max_token_size") or DEFAULT_MAX_TOKENS)
    embed_max_chars = int(merged.get("embed_max_chars") or DEFAULT_EMBED_MAX_CHARS)
    max_level = int(merged.get("max_level") or 0)
    counter = count_tokens or _char_token_counter

    slices = split_clauses([block for block in blocks if not block.header], max_level=max_level)
    chunks: List[Dict[str, Any]] = []
    hints: List[str] = []
    empty_clause = 0
    for item in slices:
        if not item.clause_no:
            empty_clause += 1
        body = _slice_text(item)
        if not body.strip():
            continue
        parts = _split_oversize(item, max_tokens, embed_max_chars, counter, hints)
        total = len(parts)
        for index, part in enumerate(parts, 1):
            content = _compose(item, part, doc_no, version, index, total, merged)
            chunks.append({
                "index": len(chunks),
                "content": content,
                "chars": len(content),
                "tokens": None,
                "title": item.title,
                "title_path": item.title_path,
                "clause_no": item.clause_no,
                "clause_level": item.level,
                "doc_no": doc_no,
                "version": version,
                "part_index": index,
                "part_total": total,
                "doc_name": name,
                "important_keywords": [kw for kw in (item.clause_no, doc_no) if kw],
                "has_table": "<table" in content.lower(),
                "has_image": "<img" in content.lower(),
            })

    total_chars = sum(item["chars"] for item in chunks)
    with_no = sum(1 for item in chunks if item["clause_no"])
    if empty_clause:
        hints.append(f"{empty_clause} 段无条款编号（封面/前言等），clause_no 置空")
    if max_level > 0:
        hints.append(f"按标题深度切分：只切到第 {max_level} 级，更深的标题并入所属片")
    return {
        "name": name,
        "chunk_method": "clause",
        "parser_module": "product.clause",
        "count": len(chunks),
        "total_chars": total_chars,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "meta": {"doc_no": doc_no, "version": version},
        "stats": {"clauses": len(slices), "chunks_with_clause_no": with_no,
                  "chunks_total": len(chunks), "max_level": max_level,
                  "coverage": round(with_no / len(chunks), 4) if chunks else 0.0},
        "hints": hints,
        "chunks": chunks,
    }


def _slice_text(item: Slice) -> str:
    lines: List[str] = []
    if item.heading_text:
        lines.append(item.heading_text)
    lines.extend(item.lead)
    for block in item.blocks:
        lines.append(block.text)
    return "\n".join(line for line in lines if line is not None)


def _compose(item: Slice, part: str, doc_no: str, version: str, index: int, total: int,
             config: Dict[str, Any]) -> str:
    """组装一片正文：首行固化「资料编号 + 版本号 + 条款号」，再挂完整标题路径。

    标题路径按设计 A.4 用 ` › ` 连接，与知识内核 `laws` 解析器「把父级标题写在片首」同一做法。
    """
    if not config.get("prefix_meta", True):
        return part
    tags = " ".join(value for value in (doc_no, version) if value)
    if item.clause_no:
        tags = f"{tags} §{item.clause_no}".strip()
    if total > 1:
        tags = f"{tags} ({index}/{total})".strip()
    if not tags:
        return part
    path = item.title_path
    return f"【{tags}】{path}\n{part}" if path else f"【{tags}】\n{part}"


def _split_oversize(item: Slice, max_tokens: int, embed_max_chars: int,
                    counter: Callable[[str], int], hints: List[str]) -> List[str]:
    """A.3 长条款二次切分；表格整块不拆。单条条款不超限时原样返回一片。"""
    whole = _slice_text(item)
    if max_tokens <= 0 or (counter(whole) <= max_tokens and len(whole) <= embed_max_chars):
        return [whole]

    units: List[Tuple[str, str]] = []          # (kind, text)
    if item.heading_text:
        units.append(("heading", item.heading_text))
    units.extend(("lead", lead) for lead in item.lead)
    units.extend((block.kind, block.text) for block in item.blocks)

    parts: List[str] = []
    buffer: List[str] = []
    size = 0
    chars = 0

    def flush() -> None:
        nonlocal size, chars
        if buffer:
            parts.append("\n".join(buffer))
        buffer.clear()
        size = 0
        chars = 0

    def room(cost: int, length: int) -> bool:
        """还能不能塞下：两条上限（词元 / 字符）任一超了就换片。"""
        return size + cost <= max_tokens and chars + length <= embed_max_chars

    for kind, text in units:
        if kind == "table":
            # 完整表格不跨片：整块搬移，不切
            if counter(text) <= max_tokens and len(text) <= embed_max_chars:
                if buffer and not room(counter(text), len(text)):
                    flush()
                buffer.append(text)
                size += counter(text)
                chars += len(text)
                continue
            # 唯一的例外（设计 A.3「表格不参与二次切分…若某片只含表格且超长，按行拆分，
            # 并在每个子片重复表头」）：单张表本身就超上限，只能按行拆并重复表头。
            chunks_of_table = _split_table_rows(text, max_tokens, embed_max_chars, counter)
            hints.append(f"条款 {item.clause_no or '(无编号)'} 内单表超上限，按行拆为 "
                         f"{len(chunks_of_table)} 片并重复表头")
            for piece in chunks_of_table:
                if buffer and not room(counter(piece), len(piece)):
                    flush()
                buffer.append(piece)
                size += counter(piece)
                chars += len(piece)
            continue
        for piece in _split_paragraph(text, max_tokens, embed_max_chars, counter):
            cost = counter(piece)
            if buffer and not room(cost, len(piece)):
                flush()
            buffer.append(piece)
            size += cost
            chars += len(piece)
    flush()
    if len(parts) > 1:
        hints.append(f"条款 {item.clause_no or '(无编号)'} 超限，按 A.3 二次切分为 {len(parts)} 片")
    return parts or [whole]


_SENTENCE_RE = re.compile(r"(?<=[。！？；])")
_ROW_RE = re.compile(r"<tr[^>]*>.*?</tr>", re.S | re.I)


def _split_table_rows(html: str, max_tokens: int, embed_max_chars: int,
                      counter: Callable[[str], int]) -> List[str]:
    """按行拆表并给每个子片重复表头（设计 A.3 的表格兜底规则）。"""
    rows = _ROW_RE.findall(html or "")
    if len(rows) < 2:
        return [html]
    head, body = rows[0], rows[1:]
    parts: List[str] = []
    buf: List[str] = []
    size = 0
    chars = 0

    def flush() -> None:
        nonlocal size, chars, buf
        if buf:
            parts.append("<table>" + head + "".join(buf) + "</table>")
        buf = []
        size = 0
        chars = 0

    for row in body:
        cost = counter(row)
        if buf and (size + cost > max_tokens or chars + len(row) > embed_max_chars):
            flush()
        buf.append(row)
        size += cost
        chars += len(row)
    flush()
    return parts or [html]


def _split_paragraph(text: str, max_tokens: int, embed_max_chars: int,
                     counter: Callable[[str], int]) -> List[str]:
    """段落内按句末标点贪心切（设计 A.3 的切点优先级：空行 → 句末标点 → 硬切）。"""
    if counter(text) <= max_tokens and len(text) <= embed_max_chars:
        return [text]
    out: List[str] = []
    buffer = ""
    for sentence in _SENTENCE_RE.split(text):
        if not sentence:
            continue
        while len(sentence) > embed_max_chars:
            out.append(sentence[:embed_max_chars])
            sentence = sentence[embed_max_chars:]
        if buffer and counter(buffer + sentence) > max_tokens:
            out.append(buffer)
            buffer = sentence
        else:
            buffer += sentence
    if buffer:
        out.append(buffer)
    return out


def _char_token_counter(text: str) -> int:
    """无内核分词器时的兜底估算：中文约 1 字 1 词元，英文按 4 字符 1 词元。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return int(cjk + other / 4) + 1


DEFAULT_PARSER_CONFIG: Dict[str, Any] = {
    "max_token_size": DEFAULT_MAX_TOKENS,
    "embed_max_chars": DEFAULT_EMBED_MAX_CHARS,
    "max_level": 0,
    "prefix_meta": True,
    "doc_no": "",
    "version": "",
}


def annotate_chunks(chunks: Sequence[Dict[str, Any]], doc_no: str = "", version: str = "",
                    prefix_meta: bool = True) -> Dict[str, Any]:
    """兜底路径：通用解析器已经切好的片，按片内标题行补 `clause_no` / `title_path`。

    用在 pdf / ppt 这类本模块还不能按文档顺序取块的格式上：编号识别口径与主路径一致，
    只是边界仍由通用解析器决定（因此**不保证**条款完整，结果里如实标注 `clause_partial`）。
    """
    path_stack: List[Tuple[int, str, str]] = []
    out: List[Dict[str, Any]] = []
    with_no = 0
    for index, chunk in enumerate(chunks):
        content = str(chunk.get("content") or "")
        found: List[Tuple[int, str, str]] = []
        for line in content.split("\n"):
            clause_no, level, source = match_heading(line, 0, body=True)
            if level > 0 and clause_no:
                found.append((level, clause_no, line.strip()))
        for level, clause_no, title in found:
            while path_stack and path_stack[-1][0] >= level:
                path_stack.pop()
            path_stack.append((level, clause_no, title))
        clause_no = found[0][1] if found else next((e[1] for e in reversed(path_stack) if e[1]), "")
        title_path = _clip_path(PATH_SEP.join(title for _, _, title in path_stack))
        if clause_no:
            with_no += 1
        body = content
        if prefix_meta and (doc_no or version or clause_no):
            tags = " ".join(value for value in (doc_no, version) if value)
            if clause_no:
                tags = f"{tags} §{clause_no}".strip()
            body = f"【{tags}】{title_path}\n{content}" if tags else content
        item = dict(chunk)
        item.update({"index": index, "content": body, "chars": len(body),
                     "clause_no": clause_no, "title_path": title_path,
                     "clause_level": found[0][0] if found else 0,
                     "doc_no": doc_no, "version": version,
                     "part_index": 1, "part_total": 1,
                     "clause_partial": True})
        out.append(item)
    return {
        "name": "", "chunk_method": "clause", "parser_module": "product.clause.annotate",
        "count": len(out), "total_chars": sum(item["chars"] for item in out),
        "elapsed_ms": 0, "meta": {"doc_no": doc_no, "version": version},
        "stats": {"clauses": len({item["clause_no"] for item in out if item["clause_no"]}),
                  "chunks_with_clause_no": with_no, "chunks_total": len(out),
                  "coverage": round(with_no / len(out), 4) if out else 0.0},
        "hints": ["该格式未按文档顺序取块，条款边界由通用解析器决定（clause_partial=1）"],
        "chunks": out,
    }
