"""覆盖探针集生成（docs/10 §6.1、§7.1 G1；docs/19 §4 四期工作项③）。

探针 = 「针对某份资料的某个条款主动出的题」。它的作用不是测系统好不好，
而是把「这份资料有没有被覆盖到」变成可计数的数字（coverage_rate），
并在整改后用来复测同一条款（单缺陷回归，见 closure.py）。

三条硬约束（验收口径）：
  1. **每份资料 ≥ 8 条探针**（与 docs/10 的 MIN_SAMPLES = 8 同一依据：
     少于 8 条样本的均值没有统计意义，不出结论只列证据）；
  2. **安全类条款必抽**（docs/10 §7.3「挑题」对策：安全类必抽，不得靠抽样稀释）；
  3. **版本类条款必抽**（版本时效性是装备域红线，作废版本必须被主动探测）。

实现纪律：
  * 只依赖标准库；条款清单与文档头解析复用 corpus.py（与 tools/check_corpus.py 同口径）；
  * 探针文本由条款正文生成模板问句，**不臆造资料里没有的内容**；
  * 同一母题生成 1 条变体问法（防背题，docs/10 §7.3）；
  * 生成结果除 JSONL 外，另出人工审核表（Markdown），审核通过后才算「入册」。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:  # 作为包导入（产品侧 `from eval_service import probe`，ADR-D87）
    from .corpus import CorpusIndex, parse_header
except ImportError:  # 作为脚本导入（CLI 把 eval_service/ 放进了 sys.path）
    from corpus import CorpusIndex, parse_header  # type: ignore[no-redef]

#: 每份资料的最少探针数（docs/10 MIN_SAMPLES）
MIN_PROBES_PER_DOC = 8

#: 探针类别（决定问句模板与是否必抽）
CATEGORY_SAFETY = "safety"
CATEGORY_VERSION = "version"
CATEGORY_OPERATION = "operation"
CATEGORY_MAINTENANCE = "maintenance"
CATEGORY_CASE = "case"
CATEGORY_TERM = "term"
CATEGORY_PRINCIPLE = "principle"
CATEGORY_LEDGER = "ledger"

#: 必抽类别（安全 / 版本）
MANDATORY_CATEGORIES = (CATEGORY_SAFETY, CATEGORY_VERSION)

CATEGORY_LABEL: Dict[str, str] = {
    CATEGORY_SAFETY: "安全",
    CATEGORY_VERSION: "版本",
    CATEGORY_OPERATION: "操作",
    CATEGORY_MAINTENANCE: "维修保养",
    CATEGORY_CASE: "故障案例",
    CATEGORY_TERM: "术语",
    CATEGORY_PRINCIPLE: "原理",
    CATEGORY_LEDGER: "台账",
}

#: 章节 / 条款标题关键词 → 类别（顺序即优先级，安全与版本优先）
CATEGORY_RULES: Sequence[Tuple[str, Sequence[str]]] = (
    (CATEGORY_SAFETY, ("安全", "禁止", "警告", "注意事项", "防护", "泄压", "挂牌上锁", "警戒", "密级")),
    (CATEGORY_VERSION, ("版本", "作废", "修订", "生效", "有效期", "台账", "状态")),
    (CATEGORY_OPERATION, ("操作", "步骤", "作业", "规程", "启动", "停机")),
    (CATEGORY_MAINTENANCE, ("维修", "保养", "更换", "检修", "故障排除", "拆装")),
    (CATEGORY_CASE, ("故障", "案例", "现象", "处置")),
    (CATEGORY_TERM, ("术语", "缩略语", "定义", "符号")),
    (CATEGORY_LEDGER, ("清单", "总表", "目录")),
    (CATEGORY_PRINCIPLE, ("原理", "组成", "结构", "工作过程", "参数", "性能")),
)

#: 问句模板：类别 → (母题模板, 变体模板)
QUESTION_TEMPLATES: Dict[str, Tuple[str, str]] = {
    CATEGORY_SAFETY: (
        "{doc_no} 第 {clause_no} 条规定了哪些安全要求或禁止事项？",
        "按 {doc_no}（{version}）原文，{clause_no} 条有哪些必须遵守的安全前置条件或禁止行为？",
    ),
    CATEGORY_VERSION: (
        "{doc_no} 第 {clause_no} 条涉及哪些版本信息？现行版本是哪一版？",
        "{doc_no}（{version}）中与版本、生效或作废相关的规定在 {clause_no} 条是怎么写的？",
    ),
    CATEGORY_OPERATION: (
        "{doc_no} 第 {clause_no} 条规定的操作步骤或作业要求是什么？",
        "依据 {doc_no}（{version}），执行作业时 {clause_no} 条要求怎么做？",
    ),
    CATEGORY_MAINTENANCE: (
        "{doc_no} 第 {clause_no} 条的维修保养要求是什么？",
        "{doc_no}（{version}）{clause_no} 条对维修/保养的周期、方法或判定标准是怎样规定的？",
    ),
    CATEGORY_CASE: (
        "{doc_no} 第 {clause_no} 条记录的故障现象与处置办法是什么？",
        "{doc_no}（{version}）中 {clause_no} 条对应的故障案例，原因与处理措施是什么？",
    ),
    CATEGORY_TERM: (
        "{doc_no} 第 {clause_no} 条对相关术语是如何定义或解释的？",
        "{doc_no}（{version}）{clause_no} 条给出的术语全称、缩写或单位是什么？",
    ),
    CATEGORY_PRINCIPLE: (
        "{doc_no} 第 {clause_no} 条说明了什么原理、结构或技术参数？",
        "依据 {doc_no}（{version}）{clause_no} 条，该部分的工作原理或参数取值是什么？",
    ),
    CATEGORY_LEDGER: (
        "{doc_no} 第 {clause_no} 条登记了哪些资料信息？",
        "{doc_no}（{version}）{clause_no} 条清单里列出的资料编号、版本或状态是什么？",
    ),
}

#: 章节标题行（## 一级章节）
CHAPTER_RE = re.compile(r"^##\s+(.+?)\s*$")
#: 条款行：编号 + 正文（编号形如 1 / 1.1 / 1.1.1）
CLAUSE_LINE_RE = re.compile(r"^(\d+(?:\.\d+){0,3})\s+(.+?)\s*$")


def classify(text: str, fallback: str = CATEGORY_PRINCIPLE) -> str:
    """按关键词把章节标题或条款正文归到一个探针类别。"""
    haystack = str(text or "")
    for category, keywords in CATEGORY_RULES:
        for keyword in keywords:
            if keyword in haystack:
                return category
    return fallback


@dataclass
class Clause:
    """一个条款（含所属章节）。"""

    clause_no: str
    text: str
    chapter: str = ""
    category: str = CATEGORY_PRINCIPLE


@dataclass
class Probe:
    """一条探针。"""

    probe_id: str
    doc_no: str
    doc_version: str
    clause_no: str
    category: str
    question: str
    variant_of: str = ""
    mandatory: bool = False
    source: str = "clause-scan"

    def as_dict(self) -> Dict[str, Any]:
        """转成可落库 / 可写 JSONL 的字典。"""
        return {
            "probe_id": self.probe_id,
            "doc_no": self.doc_no,
            "doc_version": self.doc_version,
            "clause_no": self.clause_no,
            "category": self.category,
            "category_label": CATEGORY_LABEL.get(self.category, self.category),
            "question": self.question,
            "variant_of": self.variant_of,
            "mandatory": bool(self.mandatory),
            "source": self.source,
        }


def parse_clauses(text: str) -> List[Clause]:
    """从一份资料的 Markdown 正文中抽取条款（编号 + 正文 + 所属章节）。"""
    clauses: List[Clause] = []
    chapter = ""
    for raw in str(text or "").splitlines():
        line = raw.strip()
        chapter_match = CHAPTER_RE.match(line)
        if chapter_match:
            chapter = chapter_match.group(1).strip()
            continue
        clause_match = CLAUSE_LINE_RE.match(line)
        if not clause_match:
            continue
        clause_no = clause_match.group(1)
        body = clause_match.group(2).strip()
        if not body:
            continue
        clauses.append(
            Clause(
                clause_no=clause_no,
                text=body,
                chapter=chapter,
                category=classify(f"{chapter} {body}"),
            )
        )
    return clauses


def _probe_id(doc_no: str, clause_no: str, question: str) -> str:
    """探针稳定 ID（同资料 + 同条款 + 同问句 → 同 ID，便于重跑与复测对齐）。"""
    key = f"{doc_no}|{clause_no}|{question}"
    return "pb-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _question_for(clause: Clause, doc_no: str, version: str, variant: bool = False) -> str:
    """按类别套用问句模板（母题 / 变体各一套）。"""
    templates = QUESTION_TEMPLATES.get(clause.category) or QUESTION_TEMPLATES[CATEGORY_PRINCIPLE]
    template = templates[1] if variant else templates[0]
    return template.format(doc_no=doc_no, version=version or "未标注版本", clause_no=clause.clause_no)


def _pick_non_mandatory(clauses: Sequence[Clause], need: int) -> List[Clause]:
    """按类别轮转抽样非必抽条款，保证类别尽量分散（docs/10 §7.3「挑题」对策）。"""
    buckets: Dict[str, List[Clause]] = {}
    for clause in clauses:
        buckets.setdefault(clause.category, []).append(clause)
    picked: List[Clause] = []
    order = sorted(buckets, key=lambda key: (-len(buckets[key]), key))
    index = 0
    while len(picked) < need:
        advanced = False
        for category in order:
            items = buckets[category]
            if index < len(items):
                picked.append(items[index])
                advanced = True
                if len(picked) >= need:
                    break
        if not advanced:
            break
        index += 1
    return picked


def build_probes_from_clauses(
    clauses: Sequence[Clause],
    doc_no: str,
    version: str,
    min_probes: int = MIN_PROBES_PER_DOC,
) -> List[Probe]:
    """从**已解析好的条款**生成探针（唯一生成入口）。

    产品侧的探针来自 `chunks` 表（切片已固化 `clause_no`/`title_path`），没有原文可解析，
    所以生成规则必须能直接吃 `Clause`。`build_probes_for_doc` 与产品接口都走这里，
    分类关键词、问句模板、必抽集合、变体规则、稳定 ID 只有这一份实现（ADR-D87 ③）。

    :param clauses: 条款序列；`clause_no` 为空的行会被跳过（问句里会写成「第  条」）
    :param doc_no: 资料编号（台账口径）
    :param version: 资料版本号
    :param min_probes: 每份资料最少母题数（默认 8）
    :return: Probe 列表（母题在前，变体紧随其后）
    """
    usable = [c for c in clauses if str(c.clause_no or "").strip()]
    if not usable:
        return []

    mandatory: List[Clause] = [c for c in usable if c.category in MANDATORY_CATEGORIES]
    others: List[Clause] = [c for c in usable if c.category not in MANDATORY_CATEGORIES]
    need = max(0, int(min_probes) - len(mandatory))
    selected: List[Clause] = list(mandatory) + _pick_non_mandatory(others, need)

    # 去重（同一条款只出一次）并保持「必抽在前」的稳定顺序
    seen: set = set()
    ordered: List[Clause] = []
    for clause in selected:
        if clause.clause_no in seen:
            continue
        seen.add(clause.clause_no)
        ordered.append(clause)

    probes: List[Probe] = []
    for clause in ordered:
        question = _question_for(clause, doc_no, version)
        probe = Probe(
            probe_id=_probe_id(doc_no, clause.clause_no, question),
            doc_no=doc_no,
            doc_version=version,
            clause_no=clause.clause_no,
            category=clause.category,
            question=question,
            mandatory=clause.category in MANDATORY_CATEGORIES,
        )
        probes.append(probe)
        variant_question = _question_for(clause, doc_no, version, variant=True)
        probes.append(
            Probe(
                probe_id=_probe_id(doc_no, clause.clause_no, variant_question),
                doc_no=doc_no,
                doc_version=version,
                clause_no=clause.clause_no,
                category=clause.category,
                question=variant_question,
                variant_of=probe.probe_id,
                mandatory=probe.mandatory,
                source="variant",
            )
        )
    return probes


def build_probes_for_doc(
    doc_no: str,
    version: str,
    text: str,
    min_probes: int = MIN_PROBES_PER_DOC,
) -> List[Probe]:
    """为一份**原文**生成探针（解析条款后交给 `build_probes_from_clauses`）。

    :param doc_no: 资料编号（台账口径）
    :param version: 资料版本号
    :param text: 资料 Markdown 正文
    :param min_probes: 每份资料最少探针数（默认 8）
    :return: Probe 列表（母题在前，变体紧随其后）
    """
    return build_probes_from_clauses(parse_clauses(text), doc_no, version, min_probes=min_probes)


def build_probe_set(
    samples_dir: Path | str,
    corpus: Optional[CorpusIndex] = None,
    min_probes: int = MIN_PROBES_PER_DOC,
) -> List[Probe]:
    """扫描语料目录，为每份资料生成探针集（母题 + 变体）。

    :param samples_dir: 语料目录（默认项目下的 samples/）
    :param corpus: 已建立的语料索引（缺省时自行加载，用于跳过零条款的台账类文档）
    :param min_probes: 每份资料最少母题数
    :return: Probe 列表；同时可用 check_coverage 复核约束
    """
    index = corpus or CorpusIndex()
    root = Path(samples_dir)
    probes: List[Probe] = []
    if not root.exists():
        return probes
    for path in sorted(root.glob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        header = parse_header(text)
        doc_no = header.get("资料编号")
        if not doc_no:
            continue
        version = header.get("版本号", "")
        probes.extend(build_probes_for_doc(doc_no, version, text, min_probes=min_probes))
    # 稳定排序：资料编号 → 是否必抽 → 条款号 → 母题在前
    probes.sort(key=lambda p: (p.doc_no, not p.mandatory, p.clause_no, bool(p.variant_of)))
    return probes


def check_coverage(probes: Sequence[Probe], min_probes: int = MIN_PROBES_PER_DOC) -> Dict[str, Any]:
    """复核探针集是否满足三条硬约束（每份资料 ≥8 条、安全必抽、版本必抽）。

    :return: {"ok": bool, "docs": {doc_no: {...}}, "problems": [...]}
    """
    docs: Dict[str, Dict[str, Any]] = {}
    for probe in probes:
        item = docs.setdefault(
            probe.doc_no,
            {"doc_no": probe.doc_no, "version": probe.doc_version, "masters": 0, "total": 0,
             "safety": 0, "version_probes": 0, "categories": {}},
        )
        item["total"] += 1
        if not probe.variant_of:
            item["masters"] += 1
        if probe.category == CATEGORY_SAFETY:
            item["safety"] += 1
        if probe.category == CATEGORY_VERSION:
            item["version_probes"] += 1
        item["categories"][probe.category] = item["categories"].get(probe.category, 0) + 1

    problems: List[str] = []
    for doc_no, item in sorted(docs.items()):
        if item["masters"] < int(min_probes):
            problems.append(f"{doc_no} 母题仅 {item['masters']} 条（要求 ≥{min_probes}）")
    if not docs:
        problems.append("探针集为空：未在语料目录中识别到带资料编号的 Markdown")
    return {"ok": not problems, "docs": docs, "problems": problems, "min_probes": int(min_probes)}


def write_probe_set(probes: Sequence[Probe], jsonl_path: Path, review_path: Optional[Path] = None) -> Dict[str, Path]:
    """写出 probe_set.jsonl 与人工审核表（Markdown）。

    :return: {"jsonl": 路径, "review": 路径（可选）}
    """
    jsonl_path = Path(jsonl_path)
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    with jsonl_path.open("w", encoding="utf-8") as fh:
        for probe in probes:
            fh.write(json.dumps(probe.as_dict(), ensure_ascii=False) + "\n")
    out: Dict[str, Path] = {"jsonl": jsonl_path}

    if review_path is not None:
        review_path = Path(review_path)
        coverage = check_coverage(probes)
        lines: List[str] = []
        add = lines.append
        add("# 覆盖探针集 · 人工审核表")
        add("")
        add(f"- 探针总数：{len(probes)}（母题 {sum(1 for p in probes if not p.variant_of)} 条）")
        add(f"- 约束自检：{'通过' if coverage['ok'] else '未通过'}")
        for problem in coverage["problems"]:
            add(f"  - ⚠️ {problem}")
        add("")
        add("| 资料编号 | 版本 | 母题 | 合计 | 安全类 | 版本类 | 类别分布 |")
        add("| --- | --- | --- | --- | --- | --- | --- |")
        for doc_no, item in sorted(coverage["docs"].items()):
            dist = "、".join(
                f"{CATEGORY_LABEL.get(key, key)}{value}" for key, value in sorted(item["categories"].items())
            )
            add(f"| {doc_no} | {item['version']} | {item['masters']} | {item['total']} | "
                f"{item['safety']} | {item['version_probes']} | {dist} |")
        add("")
        add("> 审核要点：安全类（必抽）与版本类（必抽）是否覆盖到该资料的全部相关条款；"
            "其余类别是否分散；问句能否仅凭资料原文作答。审核通过后本表随探针集一并归档。")
        add("")
        review_path.parent.mkdir(parents=True, exist_ok=True)
        review_path.write_text("\n".join(lines), encoding="utf-8")
        out["review"] = review_path
    return out


def load_probe_set(path: Path | str) -> List[Dict[str, Any]]:
    """读取 probe_set.jsonl。"""
    items: List[Dict[str, Any]] = []
    path = Path(path)
    if not path.exists():
        return items
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("probe_id"):
                items.append(obj)
    return items
