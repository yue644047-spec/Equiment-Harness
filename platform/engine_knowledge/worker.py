"""知识引擎内核（直接套用 RAGFlow 源码，不经过 RAGFlow 服务）。

协议：stdin 一行一个 JSON 请求，stdout 一行一个 JSON 响应（JSON-lines）。
  {"id": 1, "op": "health"}
  {"id": 2, "op": "supported"}
  {"id": 3, "op": "chunk", "path": "...docx", "chunk_method": "naive", "parser_config": {...}}
  {"id": 4, "op": "chunk", "name": "a.txt", "text": "正文...", "chunk_method": "naive"}
  {"id": 5, "op": "tokenize", "text": "..."}
  {"id": 6, "op": "clause_chunk", "path": "...docx", "parser_config": {"max_token_size": 2048}}

依赖：必须用 RAGFlow 的解释器运行（KNOWLEDGE_PYTHON），因为 rag.app / rag.nlp / deepdoc
都来自 RAGFlow 源码树。这里只做"调用与归一化"，解析与分块逻辑一行都不重写。
"""

from __future__ import annotations

# 启动期环境修正：本机 NO_PROXY 里的 IPv6 回环写法会让 httpx 初始化即崩，
# 必须在任何网络库之前 import。详见 platform/envfix.py。
import os as _os
import sys as _sys

for _p in (_os.path.dirname(_os.path.abspath(__file__)),
           _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import envfix  # noqa: E402,F401

import importlib
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------- 源码与运行环境


def _load_env() -> Dict[str, str]:
    """读取统一配置（platform/config/equipment.env）。"""
    here = Path(__file__).resolve().parents[1]
    env_file = Path(os.environ.get("EQUIPMENT_ENV", here / "config" / "equipment.env"))
    values: Dict[str, str] = {}
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    for key, value in os.environ.items():
        if key.startswith(("KNOWLEDGE_", "EQUIPMENT_", "MODEL_")):
            values[key] = value
    return values


# Windows 控制台默认 GBK：内核与网关之间必须强制 UTF-8，否则中文切片内容会被替换成乱码。
for _stream in (sys.stdin, sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

ENV = _load_env()
SOURCE = Path(ENV.get("KNOWLEDGE_SOURCE", r"E:\llm-stack\src\ragflow-py"))
if ENV.get("KNOWLEDGE_NLTK_DATA"):
    os.environ.setdefault("NLTK_DATA", ENV["KNOWLEDGE_NLTK_DATA"])
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))
os.chdir(SOURCE)

# ---------------------------------------------------------------- 解析器分派

#: chunk_method → RAGFlow 解析器模块（键与 RAGFlow API 的 chunk_method 完全一致）
PARSER_MODULES: Dict[str, str] = {
    "naive": "rag.app.naive",
    "paper": "rag.app.paper",
    "book": "rag.app.book",
    "manual": "rag.app.manual",
    "laws": "rag.app.laws",
    "presentation": "rag.app.presentation",
    "table": "rag.app.table",
    "qa": "rag.app.qa",
    "picture": "rag.app.picture",
    "one": "rag.app.one",
    "email": "rag.app.email",
    "tag": "rag.app.tag",
}

#: 扩展名 → 默认 chunk_method
DEFAULT_BY_SUFFIX: Dict[str, str] = {
    ".pdf": "naive", ".docx": "naive", ".doc": "naive", ".txt": "naive", ".md": "naive",
    ".markdown": "naive", ".html": "naive", ".htm": "naive", ".json": "naive", ".csv": "naive",
    ".xlsx": "naive", ".xls": "naive", ".pptx": "presentation", ".ppt": "presentation",
    ".png": "picture", ".jpg": "picture", ".jpeg": "picture", ".bmp": "picture",
    ".eml": "email", ".msg": "email",
}

DEFAULT_PARSER_CONFIG: Dict[str, Any] = {
    "chunk_token_num": 512,
    "delimiter": "\n!?;。；！？",
    # 只对 PDF 生效（其它格式忽略此键）。默认 Plain Text：只读文本层、不做 OCR，
    # 与「扫描件正文不进语义检索」的边界一致；DeepDOC 需显式选，它会对无文本层的页跑 OCR。
    "layout_recognize": "Plain Text",
    "html4excel": False,
    "auto_keywords": 0,
    "auto_questions": 0,
}

#: PDF 版面识别取值 → RAGFlow 认的解析器名。**必须是带空格的 "Plain Text"**：
#: `rag/app/naive.py:114` 是字符串等值比较，写成 "plaintext" 会落回 VisionParser 分支，
#: 那条分支要 `kwargs["tenant_id"]`，离线产品没有租户上下文 → `KeyError: 'tenant_id'`。
PDF_PLAIN = "Plain Text"
PDF_DEEPDOC = "DeepDOC"
_PDF_LAYOUT_ALIASES: Dict[str, str] = {
    "": PDF_PLAIN,
    "naive": PDF_PLAIN,          # 旧界面/旧数据集的写法：本意就是「纯文本」
    "plain": PDF_PLAIN,
    "plaintext": PDF_PLAIN,
    "plain text": PDF_PLAIN,
    "deepdoc": PDF_DEEPDOC,
}


def normalize_pdf_layout(name: str, parser_config: Dict[str, Any]) -> List[str]:
    """把 PDF 的 `layout_recognize` 收口成 RAGFlow 认得的取值，返回改动说明。

    三条背景：① 旧配置写的是 "Naive"，RAGFlow 没有这个解析器名，会落到
    `by_plaintext` 并因缺 `tenant_id` 直接抛错（整份资料判失败）；② 不配置时走同一
    默认值，同样死路；③ 只有 `"Plain Text"` 这个带空格的字符串才会选中 `PlainParser`。
    """
    if Path(name).suffix.lower() != ".pdf":
        return []
    raw = str(parser_config.get("layout_recognize") or "").strip()
    target = _PDF_LAYOUT_ALIASES.get(raw.lower())
    if target is None:
        target = PDF_PLAIN
        hint = f"未知的 PDF 版面识别取值 {raw!r}，已按 {PDF_PLAIN} 处理（只读文本层、不做 OCR）"
    elif target != raw:
        hint = f"PDF 版面识别 {raw!r} → {target}"
    else:
        return []
    parser_config["layout_recognize"] = target
    return [hint]

#: 条款级切分（chunk_method=clause）的默认参数：整条条款不拆，只有超上限才二次切分
CLAUSE_METHOD = "clause"
DEFAULT_CLAUSE_CONFIG: Dict[str, Any] = {
    "max_token_size": 2048,
    "embed_max_chars": 6000,
    # 切分深度：0=不限（切到最细标题，历史口径）；1=只按章；2=章+节；3=章+节+条
    "max_level": 0,
    "prefix_meta": True,
    "doc_no": "",
    "version": "",
}


def parser_for(name: str, chunk_method: Optional[str]) -> str:
    """选解析器：显式 chunk_method 优先，否则按扩展名。"""
    if chunk_method and chunk_method in PARSER_MODULES:
        return chunk_method
    return DEFAULT_BY_SUFFIX.get(Path(name).suffix.lower(), "naive")


def _progress(_progress: float = 0.0, _message: str = "", **_kwargs: Any) -> None:
    """RAGFlow 解析器的进度回调；内核模式下不向前端推流，只保证可调用。

    DeepDOC 分支的两种调用形态都出现过：`callback(prog, msg="...")` 与只给
    `callback(msg="...")`（不带进度）。旧签名是「必填位置参数」，两种都会 `TypeError`，
    一进版面分析整份资料就判失败。这里把第一个参数也设默认值并收下多余关键字。
    """


def _token_count(text: str) -> int:
    """词元数：与检索侧同源（RAGFlow 分词器），用于 xlsx 切片的 2048 词元上限判定。"""
    from rag.nlp import rag_tokenizer
    return len(rag_tokenizer.tokenize(text or "").split())


def _call_chunk(module: Any, name: str, binary: Optional[bytes], text: Optional[str],
                parser_config: Dict[str, Any], from_page: int, to_page: int,
                lang: str) -> List[Dict[str, Any]]:
    """调用 RAGFlow 的 chunk()。不同解析器参数面不同，按"全参数 → 精简参数"降级调用。"""
    rich = {"binary": binary, "from_page": from_page, "to_page": to_page, "lang": lang,
            "callback": _progress, "parser_config": parser_config}
    if text is not None and binary is None:
        rich["binary"] = text.encode("utf-8")
    try:
        return list(module.chunk(name, **rich))
    except TypeError:
        minimal: Dict[str, Any] = {"callback": _progress, "parser_config": parser_config}
        if binary is not None:
            minimal["binary"] = binary
        return list(module.chunk(name, **minimal))


def _normalize(chunks: List[Any], name: str) -> List[Dict[str, Any]]:
    """把 RAGFlow 的片段结构归一化成产品契约（保留原文与可检索字段）。"""
    out: List[Dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            chunk = {"content_with_weight": str(chunk)}
        content = str(chunk.get("content_with_weight") or chunk.get("content") or "")
        keywords = chunk.get("important_kwd") or []
        out.append({
            "index": index,
            "content": content,
            "chars": len(content),
            "tokens": len(chunk.get("content_ltks") or []) or None,
            "title": chunk.get("title_tks") or "",
            "doc_name": chunk.get("docnm_kwd") or name,
            "important_keywords": list(keywords) if isinstance(keywords, list) else [],
            "has_table": "<table" in content.lower(),
            "has_image": "<img" in content.lower(),
        })
    return out


# ---------------------------------------------------------------- 操作


def op_health(_req: Dict[str, Any]) -> Dict[str, Any]:
    from rag.nlp import rag_tokenizer  # noqa: F401  证明源码可用
    return {
        "ok": True,
        "source": str(SOURCE),
        "python": sys.version.split()[0],
        "parsers": sorted(PARSER_MODULES),
        "tokenizer": "rag.nlp.rag_tokenizer",
    }


def op_supported(_req: Dict[str, Any]) -> Dict[str, Any]:
    return {"chunk_methods": sorted(set(PARSER_MODULES) | {CLAUSE_METHOD}),
            "by_suffix": DEFAULT_BY_SUFFIX,
            "default_parser_config": DEFAULT_PARSER_CONFIG,
            "clause_method": {"name": CLAUSE_METHOD, "op": "clause_chunk",
                              "default_parser_config": DEFAULT_CLAUSE_CONFIG}}


def op_tokenize(req: Dict[str, Any]) -> Dict[str, Any]:
    """分词：单条（text）返回词串；批量（texts）返回 results 列表。"""
    from rag.nlp import rag_tokenizer
    if req.get("texts") is not None:
        texts = [str(item or "") for item in (req.get("texts") or [])]
        return {"count": len(texts), "results": [rag_tokenizer.tokenize(text) for text in texts]}
    text = str(req.get("text") or "")
    tokens = rag_tokenizer.tokenize(text)
    return {"count": len(tokens.split()), "tokens": tokens[:2000]}


def op_chunk(req: Dict[str, Any]) -> Dict[str, Any]:
    name = str(req.get("name") or "")
    path = req.get("path")
    text = req.get("text")
    binary: Optional[bytes] = None
    if path:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在：{file_path}")
        name = name or file_path.name
        binary = file_path.read_bytes()
    elif text is not None:
        name = name or "inline.txt"
    else:
        raise ValueError("必须提供 path 或 text")

    method = parser_for(name, req.get("chunk_method"))
    parser_config = dict(DEFAULT_PARSER_CONFIG)
    parser_config.update(req.get("parser_config") or {})
    hints = normalize_pdf_layout(name, parser_config)

    # xlsx 自持切分（V8.3 表 9 / 3.7.4 / 表 64）：按工作表切、每片重复表头、双上限。
    # 只接管 OOXML 且 chunk_method=naive 的情形：用户显式选了别的解析器就尊重他的选择，
    # `.xls`（老二进制格式）openpyxl 读不了，继续走内核。
    if method == "naive":
        from product import xlsxparse
        if xlsxparse.is_workbook(name):
            started = time.perf_counter()
            try:
                parsed = xlsxparse.parse_workbook(
                    path=str(path) if path else None, name=name, binary=binary,
                    max_chars=int(parser_config.get("embed_max_chars") or 6000),
                    max_tokens=int(parser_config.get("max_token_size") or 2048),
                    count_tokens=_token_count)
            except Exception as exc:  # noqa: BLE001
                # 不在这里判失败：回落到内核通用解析，并把原因如实带回去（可能被采集门禁挡下）
                hints.append(f"xlsx 自持切分失败（{type(exc).__name__}: {exc}），回落到内核通用解析")
            else:
                chunks = parsed["chunks"]
                return {
                    "name": name,
                    "chunk_method": method,
                    "parser_module": "product.xlsxparse",
                    "layout_recognize": parser_config.get("layout_recognize"),
                    "count": len(chunks),
                    "total_chars": sum(item["chars"] for item in chunks),
                    "elapsed_ms": int((time.perf_counter() - started) * 1000),
                    "hints": (parsed.get("hints") or [])[:5],
                    "stats": parsed.get("stats") or {},
                    "chunks": chunks,
                }

    module = importlib.import_module(PARSER_MODULES[method])

    started = time.perf_counter()
    try:
        raw = _call_chunk(module, name, binary, text, parser_config,
                          int(req.get("from_page") or 0), int(req.get("to_page") or 100000000),
                          str(req.get("lang") or "Chinese"))
        # 显式选了 DeepDOC（版面分析）却一片都没解析出来：多为缺版面模型或纯图像页，
        # 退到 Plain Text 再试一次，并如实说明——不让「结构更好但不可用」把资料卡死。
        if not raw and parser_config.get("layout_recognize") == PDF_DEEPDOC:
            hints.append("DeepDOC 未解析出内容，已退到 Plain Text 重试")
            parser_config["layout_recognize"] = PDF_PLAIN
            raw = _call_chunk(module, name, binary, text, parser_config,
                              int(req.get("from_page") or 0), int(req.get("to_page") or 100000000),
                              str(req.get("lang") or "Chinese"))
    except Exception as exc:  # noqa: BLE001
        # DeepDOC 崩了（模型缺失/回调签名/版面异常）同样退一次；其它错误照原样抛，
        # 由入库层判 FAIL 并把原因原文带回去，不在这里吞掉。
        if Path(name).suffix.lower() == ".pdf" and parser_config.get("layout_recognize") == PDF_DEEPDOC:
            hints.append(f"DeepDOC 解析失败（{type(exc).__name__}: {exc}），已退到 Plain Text 重试")
            parser_config["layout_recognize"] = PDF_PLAIN
            raw = _call_chunk(module, name, binary, text, parser_config,
                              int(req.get("from_page") or 0), int(req.get("to_page") or 100000000),
                              str(req.get("lang") or "Chinese"))
        else:
            raise
    chunks = _normalize(raw, name)
    total_chars = sum(item["chars"] for item in chunks)
    return {
        "name": name,
        "chunk_method": method,
        "parser_module": PARSER_MODULES[method],
        "layout_recognize": parser_config.get("layout_recognize"),
        "count": len(chunks),
        "total_chars": total_chars,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "hints": hints[:5],
        "chunks": chunks,
    }


def op_clause_chunk(req: Dict[str, Any]) -> Dict[str, Any]:
    """条款级切分：**解析期**按业务条款编号切，并落地 clause_no。

    依据 docs/18 详细设计 6.5.1.2（标题识别 / 切分算法 / 长条款二次切分 / 边界规则）
    与 docs/19 三期三约束。按文档顺序取块的格式（docx / txt / md / html）走条款切分层；
    其余格式（pdf / ppt 等）先走通用解析，再按片内标题行补条款号（如实标 clause_partial）。

    这个操作**不改** RAGFlow 的解析逻辑：它用的是同一个 `_call_chunk` 通用路径，
    只是在块序列之上多走一层「条款边界」。
    """
    from product.clause import annotate_chunks, clause_chunks

    name = str(req.get("name") or "")
    path = req.get("path")
    text = req.get("text")
    parser_config = dict(DEFAULT_CLAUSE_CONFIG)
    parser_config.update(req.get("parser_config") or {})
    if path:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"文件不存在：{file_path}")
        name = name or file_path.name

    cache: Dict[str, int] = {}

    def count_tokens(value: str) -> int:
        """词元数：与知识内核同口径（RAGFlow 分词器），带缓存避免重复切词。"""
        if value in cache:
            return cache[value]
        from rag.nlp import rag_tokenizer
        size = len(rag_tokenizer.tokenize(value or "").split())
        if len(cache) < 20000:
            cache[value] = size
        return size

    suffix = Path(name or path or "").suffix.lower()
    structured = (".docx", ".doc", ".txt", ".md", ".markdown", ".html", ".htm", ".csv", ".json")
    if suffix in structured or text is not None:
        return clause_chunks(path=str(path) if path else None, name=name or "inline.txt",
                             text=text, parser_config=parser_config, count_tokens=count_tokens)

    generic = op_chunk(req)
    if generic.get("parser_module") == "product.xlsxparse":
        # 表格没有条款边界，且数据值（EQ-1000、HYS-1）会命中「业务条目编号」正则：
        # 交给 annotate_chunks 会生成【§EQ-1000】这种假引用，并把 part_total 抹成 1。
        # 表格切片按「表名 + 行区间」定位，原样返回。
        return generic
    head_text = ""
    for chunk in generic.get("chunks") or []:
        head_text += str(chunk.get("content") or "")[:2000]
        if len(head_text) > 4000:
            break
    meta = _doc_meta(head_text, parser_config)
    return annotate_chunks(generic.get("chunks") or [], doc_no=meta["doc_no"],
                           version=meta["version"],
                           prefix_meta=bool(parser_config.get("prefix_meta", True)))


def _doc_meta(head_text: str, parser_config: Dict[str, Any]) -> Dict[str, str]:
    from product.clause import parse_doc_meta

    doc_no = str(parser_config.get("doc_no") or "")
    version = str(parser_config.get("version") or "")
    if doc_no and version:
        return {"doc_no": doc_no, "version": version}
    meta = parse_doc_meta(head_text)
    return {"doc_no": doc_no or meta.get("doc_no", ""), "version": version or meta.get("version", "")}


def op_preprocess(req: Dict[str, Any]) -> Dict[str, Any]:
    """两阶段的第一阶段：原件 → 有序块序列 + 标题树 + 元数据。

    **不分片、不向量化**；产出 doc_id 与 blocks，供 `chunks` 用不同规则反复切。
    """
    from product.chunker import preprocess_document
    path = req.get("path")
    binary = None
    if path and Path(str(path)).exists():
        binary = Path(str(path)).read_bytes()
    return preprocess_document(path=path, text=req.get("text"),
                               name=str(req.get("name") or ""), binary=binary,
                               footer_rule=int(req.get("footer_rule") or 0))


def op_chunks(req: Dict[str, Any]) -> Dict[str, Any]:
    """两阶段的第二阶段：块序列 + 三层规则 → 分片。

    入参二选一：`blocks`（预处理产物，推荐，同一 doc_id 可复用）或 `path`/`text`（一次性）。
    """
    from product.chunker import blocks_from_payload, chunk_blocks, normalize_rule, preprocess_document
    from product.clause import parse_doc_meta
    rule = normalize_rule(req.get("rule") or req.get("parser_config") or {})
    blocks_payload = req.get("blocks")
    doc_no = str(req.get("doc_no") or "")
    version = str(req.get("version") or "")
    source_hash = str(req.get("source_hash") or "")

    blocks = blocks_from_payload(blocks_payload or [])
    if doc_no == "" or version == "":
        # 给了块序列 → 从块序列的表头块里取；没给块 → 才回落到"读一遍原件"。
        if blocks:
            header_blocks = [block for block in blocks if block.header]
            head_text = "\n".join(block.text for block in (header_blocks or blocks[:12]))
            meta = parse_doc_meta(head_text)
            doc_no = doc_no or str(meta.get("doc_no") or "")
            version = version or str(meta.get("version") or "")
        else:
            if not (req.get("path") or req.get("text")):
                raise ValueError("分片需要块序列（blocks）或原件（path / text）之一；两个都没给，无法切分")
            head = preprocess_document(path=req.get("path"), text=req.get("text"),
                                       name=str(req.get("name") or ""))
            blocks_payload = head.get("blocks") or []
            blocks = blocks_from_payload(blocks_payload)
            source_hash = source_hash or str(head.get("source_hash") or "")
            meta = head.get("meta") or {}
            doc_no = doc_no or str(meta.get("doc_no") or "")
            version = version or str(meta.get("version") or "")
    result = chunk_blocks(blocks, rule, doc_no=doc_no, version=version,
                          document_name=str(req.get("name") or ""), source_hash=source_hash)
    if not result.get("ok"):
        raise ValueError("；".join(result.get("errors") or ["分片规则校验未通过"]))
    return result


def op_validate_rule(req: Dict[str, Any]) -> Dict[str, Any]:
    """只校验规则（保存前调用），返回错误清单。"""
    from product.chunker import normalize_rule, validate_rule
    rule = normalize_rule(req.get("rule") or {})
    errors = validate_rule(rule)
    return {"ok": not errors, "errors": errors, "rule": rule}


OPS = {"health": op_health, "supported": op_supported, "tokenize": op_tokenize, "chunk": op_chunk,
       "clause_chunk": op_clause_chunk, "preprocess": op_preprocess, "chunks": op_chunks,
       "validate_rule": op_validate_rule}


def handle(req: Dict[str, Any]) -> Dict[str, Any]:
    op = str(req.get("op") or "")
    if op not in OPS:
        return {"ok": False, "error": f"未知操作：{op}", "ops": sorted(OPS)}
    try:
        data = OPS[op](req)
        return {"ok": True, "data": data}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc()[-1200:]}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError as exc:
            print(json.dumps({"ok": False, "error": f"请求不是合法 JSON：{exc}"}, ensure_ascii=False), flush=True)
            continue
        resp = handle(req)
        resp["id"] = req.get("id")
        print(json.dumps(resp, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
