# -*- coding: utf-8 -*-
"""装备Harness 自研分词器（自研阶段 2，替代 RAGFlow 的 `rag.nlp.rag_tokenizer`）。

**契约**：输入任意文本，输出**空格连接的小写词串**（与 legacy 同形态），
供入库落库（`chunks.tokens`）、词项检索打分（`retriever._terms`）与图谱实体抽取使用。

**两个后端**（自动选优，都不引入必须外网安装的依赖）：
  - `jieba`：装了就用（词级切分，质量最好）；纯 Python，可离线装 wheel。
  - `bigram`：**标准库兜底**——中文按「重叠二元组」切，ASCII/数字整词保留。
    这是无词典中文检索的通行做法：不依赖任何词表，对"同一段文字"稳定一致。

与 legacy 的差异是**预期内的**（词粒度不同 ⇒ 词项相似度分布不同）：
双跑对照台用 `--allow-diff cases.tokenize` 放行，但要求**其余用例零差异**，
并以 24 题检索基线卡住"检索质量不降"。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, List

#: 单个 ASCII 词/数字词的最大长度（防止把超长 base64 当词）
MAX_ASCII_TOKEN = 40
_ASCII_RUN = re.compile(r"[a-z0-9][a-z0-9._\-]*", re.I)
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")

_backend_cache: str | None = None


def backend() -> str:
    """当前实际使用的后端：`jieba` 或 `bigram`。"""
    global _backend_cache
    if _backend_cache is None:
        try:
            import jieba  # noqa: F401,PLC0415

            _backend_cache = "jieba"
        except Exception:  # noqa: BLE001  任何导入失败都退回标准库实现
            _backend_cache = "bigram"
    return _backend_cache


def normalize(text: str) -> str:
    """全角转半角 + 小写 + 去控制字符（与 legacy 的 strQ2B/lower 同口径）。"""
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or unicodedata.category(ch)[0] != "C")
    return text.lower()


def _ascii_tokens(text: str) -> List[str]:
    out: List[str] = []
    for match in _ASCII_RUN.finditer(text):
        token = match.group(0).strip("._-")
        if token and len(token) <= MAX_ASCII_TOKEN:
            out.append(token)
    return out


def _cjk_tokens(text: str) -> List[str]:
    """中文词元：jieba 优先，否则**重叠二元组**（长度 1 的连续段按单字）。"""
    if backend() == "jieba":
        import jieba  # noqa: PLC0415

        return [token for token in jieba.cut_for_search(text) if token.strip() and _CJK.search(token)]

    tokens: List[str] = []
    # 先按非中文字符切成连续中文段，段内再取二元组，避免跨标点粘连
    for run in re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+", text):
        if len(run) == 1:
            tokens.append(run)
            continue
        tokens.extend(run[index:index + 2] for index in range(len(run) - 1))
    return tokens


def tokenize(text: str) -> str:
    """文本 → 空格连接的词串（契约入口，与 legacy `tokenize` 同形态）。"""
    line = normalize(text)
    if not line.strip():
        return ""
    tokens = _ascii_tokens(line) + _cjk_tokens(line)
    # 按出现顺序去重：词项打分的下游用的是集合，提前去重能显著缩小 tokens 体积
    seen: set[str] = set()
    ordered: List[str] = []
    for token in tokens:
        if token not in seen:
            seen.add(token)
            ordered.append(token)
    return " ".join(ordered)


def tokenize_raw(text: str) -> str:
    """**不去重**的词串：用于按词元计量（`max_token_size` / `chunk_step`）。

    检索与落库用去重后的 `tokenize()`（词项打分是集合运算，去重能显著缩小体积），
    但「这段有多少词元」必须按实际长度算——否则重复段落会被严重低估（实测过：
    一段 1400 字的重复文本被算成 30 个词元，长片二次切分因此不触发）。
    """
    line = normalize(text)
    if not line.strip():
        return ""
    return " ".join(_ascii_tokens(line) + _cjk_tokens(line))


def count_tokens(text: str) -> int:
    """词元数（按实际长度，不去重）——详设 §A.3 的计量口径。"""
    return len(tokenize_raw(text).split())


def tokenize_batch(texts: Iterable[str]) -> List[str]:
    return [tokenize(text) for text in texts]


def info() -> dict:
    return {"backend": backend(), "form": "space-joined lowercase tokens",
            "note": "bigram 后端为无词典兜底；装了 jieba 自动升级为词级切分"}
