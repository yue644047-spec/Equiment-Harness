"""覆盖探针（P10 / ADR-D87）：为**产品库里的资料**生成探针并算覆盖率。

**生成规则不在这里**。分类关键词、问句模板、必抽类别、变体、稳定 ID 全部来自
`eval_service.probe`，本模块只做三件产品侧才有的事：

1. **`chunk → Clause` 适配**：产品库的切片已固化 `clause_no` / `title_path` / `doc_no` /
   `version`，条款粒度天然就绪，不需要重新解析原文（重新解析会与入库结果不一致）；
2. **落库与幂等**：整份替换（`DELETE ... WHERE document_id` + 重插），探针是设计物不是流水；
3. **覆盖率与 Wilson 区间**：已探针条款数 ÷ 条款总数，分母**按条款去重不按片数**。

两条不能走偏的口径（`docs/16` §2-21）：
  * **无条款号 = 不可探针**，要显式标「需重解析」，绝不给「覆盖率 0%」——
    那会被读成「资料很差」，实际是入库时没解析；
  * **覆盖探针 ≠ 问答探针**：本模块算的是设计覆盖，D84 记分卡的分母是已判分问答条数（实测覆盖）。
    两个数字在页面上分行标注，不许混称「探针数」。

数据面由调用方传入（`server.py` 的 `STORE`），本模块不 import server —— 否则循环依赖。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    # append 而不是 insert(0)：仓库根下有 platform/ 目录，插到最前会遮蔽标准库 platform
    sys.path.append(str(_REPO))

from eval_service import metrics  # noqa: E402
from eval_service import probe as probe_lib  # noqa: E402

from .store import Store  # noqa: E402

#: 口径出处，前端用来标注「这个结论是谁算的」
SOURCE = "eval_service.probe"

#: 每份资料最少母题数（报告 3.13.2 给的是 8，改它就是改验收口径）
MIN_MASTERS = probe_lib.MIN_PROBES_PER_DOC

#: 探针类别展示顺序（中文名仍取 `probe.CATEGORY_LABEL`，这里只定序）
CATEGORY_ORDER = (
    probe_lib.CATEGORY_SAFETY,
    probe_lib.CATEGORY_VERSION,
    probe_lib.CATEGORY_OPERATION,
    probe_lib.CATEGORY_MAINTENANCE,
    probe_lib.CATEGORY_CASE,
    probe_lib.CATEGORY_TERM,
    probe_lib.CATEGORY_PRINCIPLE,
    probe_lib.CATEGORY_LEDGER,
)


def _coverage(covered: int, clauses: int) -> Dict[str, Any]:
    """覆盖率 + Wilson 区间。

    `metrics.wilson_interval(k, n)` 是通用的二项比例区间，这里 `k = 已覆盖条款数`
    （不是缺陷数）——同一个函数两种用法，所以把语义写在这里，不另写一份公式
    （D84：判定与口径只许一处）。
    """
    if clauses <= 0:
        return {"rate": None, "low": None, "high": None}
    low, high = metrics.wilson_interval(covered, clauses)
    return {"rate": round(covered / float(clauses), 4),
            "low": round(low, 4) if low is not None else None,
            "high": round(high, 4) if high is not None else None}


def _clauses_of(rows: Sequence[Dict[str, Any]]) -> List[probe_lib.Clause]:
    """把「按条款汇总后的切片」换成生成器认的 `Clause`。

    分类只看标题（`title_path`，为空时 store 已退回正文前 80 字）与条款号——
    这正是把 `title_path` 固化进切片的用处：不必为了判类别去搬整段正文。
    """
    clauses: List[probe_lib.Clause] = []
    for row in rows:
        clause_no = str(row.get("clause_no") or "")
        if not clause_no:
            continue
        heading = str(row.get("heading") or "")
        clauses.append(
            probe_lib.Clause(
                clause_no=clause_no,
                text=heading,
                chapter=heading,
                category=probe_lib.classify(f"{heading} {clause_no}"),
            )
        )
    return clauses


def _first(rows: Sequence[Dict[str, Any]], key: str) -> str:
    for row in rows:
        value = str(row.get(key) or "").strip()
        if value:
            return value
    return ""


def _document_row(store: Store, document: Dict[str, Any],
                  counts: Dict[str, Dict[str, int]]) -> Dict[str, Any]:
    """一份资料的探针状态行（概览表的一行）。"""
    document_id = str(document["id"])
    stat = counts.get(document_id) or {}
    clauses = int(stat.get("clauses") or 0)
    covered = int(stat.get("covered") or 0)
    facets = store.probe_facets(document_id)
    if clauses <= 0:
        state = "no_clause"          # 入库时没解析出条款号 → 需重解析
    elif facets["masters"] <= 0:
        state = "pending"            # 有条款但还没生成
    elif facets["masters"] < MIN_MASTERS:
        state = "thin"               # 母题不足 8 条（条款本身就不够）
    else:
        state = "ready"
    return {
        "document_id": document_id,
        "dataset_id": str(document["dataset_id"]),
        "name": str(document["name"]),
        "clauses": clauses,
        "covered": covered,
        "coverage": _coverage(covered, clauses),
        "chunks": int(stat.get("chunks") or 0),
        # 资料编号只存在于切片上（`documents` 表没有这一列），给它是为了让界面能把
        # 「覆盖探针」和记分卡的「问答探针」按编号对上号。
        "doc_no": str(stat.get("doc_no") or ""),
        "masters": facets["masters"],
        "variants": facets["variants"],
        "mandatory": facets["mandatory"],
        "by_category": facets["by_category"],
        "min_masters": MIN_MASTERS,
        "state": state,
    }


def _iter_documents(store: Store, *, dataset_id: str = "",
                    document_ids: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
    """确定目标资料：显式给的 id 优先，否则按数据集（缺省全库）。"""
    wanted = [str(item) for item in (document_ids or []) if str(item).strip()]
    if wanted:
        out = []
        for document_id in wanted:
            document = store.get_document(document_id)
            if document:
                out.append(document)
        return out
    datasets = [dataset_id] if dataset_id else [d["id"] for d in store.list_datasets()]
    out = []
    for ident in datasets:
        out.extend(store.list_documents(ident))
    return out


def overview(store: Store, dataset_id: str = "") -> Dict[str, Any]:
    """探针总览：KPI + 每份资料一行（含覆盖率与状态）。"""
    counts = store.probe_clause_counts(dataset_id=dataset_id)
    documents = _iter_documents(store, dataset_id=dataset_id)
    rows = [_document_row(store, document, counts) for document in documents]

    measurable = [row for row in rows if row["clauses"] > 0]
    covered_clauses = sum(row["covered"] for row in measurable)
    total_clauses = sum(row["clauses"] for row in measurable)
    summary = {
        "documents": len(rows),
        "measurable": len(measurable),
        "no_clause": sum(1 for row in rows if row["state"] == "no_clause"),
        "ready": sum(1 for row in rows if row["state"] == "ready"),
        "pending": sum(1 for row in rows if row["state"] == "pending"),
        "thin": sum(1 for row in rows if row["state"] == "thin"),
        "clauses": total_clauses,
        "covered": covered_clauses,
        "coverage": _coverage(covered_clauses, total_clauses),
        # 「需重解析」的那些资料有多少片——不给片数，运营看不出是「没解析」还是「解析了个空」
        "no_clause_chunks": sum(row["chunks"] for row in rows if row["state"] == "no_clause"),
        "probes": store.probe_summary(),
        "min_masters": MIN_MASTERS,
    }
    return {
        "source": SOURCE,
        "min_masters": MIN_MASTERS,
        "categories": [{"code": code, "label": probe_lib.CATEGORY_LABEL.get(code, code)}
                       for code in CATEGORY_ORDER],
        "mandatory_categories": [{"code": code, "label": probe_lib.CATEGORY_LABEL.get(code, code)}
                                 for code in probe_lib.MANDATORY_CATEGORIES],
        "summary": summary,
        "datasets": [{"id": d["id"], "name": d["name"]} for d in store.list_datasets()],
        "documents": rows,
    }


def generate(store: Store, *, dataset_id: str = "",
             document_ids: Optional[Iterable[str]] = None,
             min_masters: int = MIN_MASTERS, operator: str = "") -> Dict[str, Any]:
    """为资料生成探针（整份替换），返回每份的生成结果与被跳过的原因。

    :param dataset_id: 限定数据集（为空则全库，除非给了 document_ids）
    :param document_ids: 显式指定资料；给了就只做这些
    :param min_masters: 每份资料最少母题数（默认 8，报告给定）
    """
    floor = max(1, int(min_masters or MIN_MASTERS))
    made: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    for document in _iter_documents(store, dataset_id=dataset_id, document_ids=document_ids):
        document_id = str(document["id"])
        base = {"document_id": document_id, "name": str(document["name"]),
                "dataset_id": str(document["dataset_id"])}
        rows = store.clause_texts(document_id)
        clauses = _clauses_of(rows)
        if not clauses:
            skipped.append({**base, "reason": "no_clause",
                            "detail": "切片里没有条款号，需重新解析后入库"})
            continue
        doc_no = _first(rows, "doc_no")
        version = _first(rows, "version")
        probes = probe_lib.build_probes_from_clauses(clauses, doc_no, version, min_probes=floor)
        if not probes:
            skipped.append({**base, "reason": "empty", "detail": "条款存在但生成结果为空"})
            continue
        written = store.replace_probes(document_id, base["dataset_id"],
                                       [item.as_dict() for item in probes])
        masters = sum(1 for item in probes if not item.variant_of)
        made.append({**base, "doc_no": doc_no, "version": version,
                     "clauses": len(clauses), "masters": masters,
                     "variants": written - masters, "written": written,
                     "thin": masters < floor, "operator": operator})
    return {
        "source": SOURCE,
        "min_masters": floor,
        "generated": made,
        "skipped": skipped,
        "totals": {
            "documents": len(made),
            "skipped": len(skipped),
            "masters": sum(item["masters"] for item in made),
            "written": sum(item["written"] for item in made),
            "clauses": sum(item["clauses"] for item in made),
        },
    }


def _checks(masters: int, safety: int, version: int,
            *, include_variants: bool, shown: int) -> List[Dict[str, Any]]:
    """三条硬约束的当场结论（给运营看的，不是给机器判的）。

    「必抽」的正确读法是**有就必须抽到**，不是**每份都必须有**——出厂检验报告本来
    就没有版本类条款，判它「不通过」是误伤。所以安全/版本两项给 `applicable`：
    本份有该类条款 → `passed=True`（必抽是全量入册，有就抽到了）；没有 → `passed=None`
    （不适用，界面显示灰色「不适用」而不是红色「不通过」）。
    """
    checks = [
        {"code": "min_masters", "label": f"每份资料不少于 {MIN_MASTERS} 条母题",
         "applicable": True, "passed": masters >= MIN_MASTERS,
         "detail": f"本份 {masters} 条母题"},
        {"code": "safety", "label": "安全类条款必抽",
         "applicable": safety > 0, "passed": True if safety > 0 else None,
         "detail": f"安全类 {safety} 条，已全部入册" if safety else
         "本份没有安全类条款（不适用）"},
        {"code": "version", "label": "版本类条款必抽",
         "applicable": version > 0, "passed": True if version > 0 else None,
         "detail": f"版本类 {version} 条，已全部入册" if version else
         "本份没有版本类条款（不适用）"},
    ]
    if not include_variants:
        checks.append({"code": "filtered", "label": "已隐藏变体问法", "applicable": True,
                       "passed": True, "detail": f"当前返回 {shown} 条母题"})
    return checks


def detail(store: Store, document_id: str, *, category: str = "",
           include_variants: bool = True, limit: int = 500) -> Dict[str, Any]:
    """一份资料的探针清单 + 覆盖率 + 三条硬约束的当场结论。"""
    document = store.get_document(document_id)
    if not document:
        raise ValueError(f"资料不存在：{document_id}")
    counts = store.probe_clause_counts(document_id=document_id)
    row = _document_row(store, document, counts)
    probes = store.list_probes(document_id, category=category,
                               include_variants=include_variants, limit=limit)
    facets = store.probe_facets(document_id)
    masters = sum(1 for item in probes if not item["variant_of"])
    safety = sum(1 for item in probes if item["category"] == probe_lib.CATEGORY_SAFETY)
    version = sum(1 for item in probes if item["category"] == probe_lib.CATEGORY_VERSION)
    return {
        "source": SOURCE,
        "min_masters": MIN_MASTERS,
        "document": row,
        "coverage": row["coverage"],
        "facets": facets,
        "probes": probes,
        "checks": _checks(masters, safety, version,
                          include_variants=include_variants, shown=len(probes)),
    }
