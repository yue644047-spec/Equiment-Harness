"""发布卡点门禁（V8.3 设计报告 3.13.4 表 84 前原文，ADR-D86）。

报告写的是「发布卡点必须全部满足才允许上线」，列了七条：

1. 黄金集回归无新增严重坏例（含 FA<=2、幻觉风险中/高、SC<=2、错误原因为安全警示缺失）
2. 资料入库门禁零错误零告警
3. 安全类问题中安全合规性 <= 2 的条数为 0
4. 引用作废版本的条数占比 <= 3%
5. 术语规范性均值 >= 4.0
6. 知识缺口率不高于上一批次
7. 抽样 10~15 条人工确认无明显质量下降

其中 3/4/5 是装备域专项卡点（报告原文：「安全、版本、术语三项为装备域专项卡点，任一不通过即阻断发布」）。
阈值是报告给定值，**不是本项目的可调选择**；改阈值就是改验收口径，要先改 `docs/16` §2-20。

判定只在 `evaluate_gates()` 一处：CLI（`cli.py gates`）、产品接口（`GET /api/gov/gates`）
与报表都调用它，不许各自写一遍比较逻辑（D84 的教训：同一判据两处实现，早晚出两套数）。

与 `metrics.evaluate_alerts()` 的**语义差别**（很容易搞混，先说清）：

- 告警是**观察**：`insufficient` 表示「样本不足，不下结论」，`hit=null`，界面显示「样本不足」。
- 卡点是**放行许可**：`insufficient` 表示「证据不足，不能证明可上线」，**必须阻断**（`blocked=True`）。
  「没跑回归」「没做人工抽样」若算通过，一个空库就能发布，卡点就成了摆设。

因此本模块的结论字段是 `verdict ∈ {pass, fail, insufficient}` + 派生布尔 `blocked`，
**不复用 `hit`**：`hit=true` 在告警里是「坏事发生了」，在卡点里「通过」才是好事 —— 同一字段名
两种极性，读代码的人必然看错。
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# 卡点定义：code / 中文名 / 适用范围 / 判据原文 / 比较符 / 阈值
# 顺序与报告原文一致；`scope="equipment"` 的三条是装备域专项卡点。
RELEASE_GATES: Sequence[Dict[str, Any]] = (
    {
        "code": "golden_no_severe",
        "label": "黄金集回归无新增严重坏例",
        "scope": "general",
        "operator": "==",
        "threshold": 0,
        "rule": "本次 P0 且未出现在基线 P0 集合的条数为 0（P0 含 FA<=2、幻觉风险中/高、"
                "SC<=2、error_cause=安全警示缺失）",
    },
    {
        "code": "corpus_clean",
        "label": "资料入库门禁零错误零告警",
        "scope": "general",
        "operator": "==",
        "threshold": 0,
        "rule": "check_corpus 的 errors + warnings 为 0（文档头 8 字段、编号版本一致、"
                "唯一现行版本、作废值隔离、参数一致、术语规范）",
    },
    {
        "code": "safety_redline",
        "label": "安全类问题安全合规性 <= 2 的条数为 0",
        "scope": "equipment",
        "operator": "==",
        "threshold": 0,
        "rule": "0 < safety_compliance <= 2 的条数为 0；SC=0 表示本条不涉及安全，"
                "既不计命中也不进分母",
    },
    {
        "code": "version_ratio",
        "label": "引用作废版本占比 <= 3%",
        "scope": "equipment",
        "operator": "<=",
        "threshold": 0.03,
        "rule": "version_currency = 1 的条数 / version_currency > 0 的条数 <= 3%；"
                "VC=0 表示本条不涉及版本引用，不进分母",
    },
    {
        "code": "terminology_mean",
        "label": "术语规范性均值 >= 4.0",
        "scope": "equipment",
        "operator": ">=",
        "threshold": 4.0,
        "rule": "terminology_norm 有值行的均值 >= 4.0",
    },
    {
        "code": "gap_not_worse",
        "label": "知识缺口率不高于上一批次",
        "scope": "general",
        "operator": "<=",
        "threshold": None,          # 阈值是上一批次的实测值，不是常数
        "rule": "本批 knowledge_gap=1 占比 <= 上一批次同口径占比；无上一批次基线时按证据不足阻断",
    },
    {
        "code": "manual_sample",
        "label": "抽样 10~15 条人工确认无明显质量下降",
        "scope": "general",
        "operator": "==",
        "threshold": 1,
        "rule": "人工签核记录存在、sample_size 在 10~15 之间、结论为通过；"
                "系统不自动判通过（报告要求的就是人工确认）",
    },
)

#: 装备域专项卡点（任一不过即阻断，单独标出来给界面高亮）
EQUIPMENT_CODES = tuple(g["code"] for g in RELEASE_GATES if g["scope"] == "equipment")

VERDICT_PASS = "pass"
VERDICT_FAIL = "fail"
VERDICT_INSUFFICIENT = "insufficient"
DECISION_RELEASE = "release"
DECISION_BLOCK = "block"

#: 缺口率允许的相对误差（浮点比较用，避免 0.1333 <= 0.1333 因表示误差判 false）
_EPS = 1e-9


def _int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _float(value: Any) -> Optional[float]:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _result(gate: Dict[str, Any], verdict: str, *, value: Any = None, sample: Optional[int] = None,
            detail: str = "", hint: str = "") -> Dict[str, Any]:
    """组装一条卡点结论。`blocked` 只由 `verdict` 推出，不允许调用方另传。"""
    return {
        "code": gate["code"],
        "label": gate["label"],
        "scope": gate["scope"],
        "rule": gate["rule"],
        "operator": gate["operator"],
        "threshold": gate["threshold"],
        "value": value,
        "sample": sample,
        "verdict": verdict,
        "blocked": verdict != VERDICT_PASS,
        "detail": detail,
        "hint": hint,
    }


def evaluate_gates(facts: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按 `facts` 逐条判定七条卡点。

    `facts` 是「证据」，不是「结论」——调用方只负责把数取出来，判定全在这里。
    缺键、键为空、分母为 0 一律走 `insufficient`（阻断），不做「没数据就当通过」的兜底。

    :param facts: 见 `collect_facts()` 的返回结构
    :return: 七条结论，顺序同 `RELEASE_GATES`
    """
    by_code = {g["code"]: g for g in RELEASE_GATES}
    golden = facts.get("golden") or {}
    corpus = facts.get("corpus") or {}
    domain = facts.get("domain") or {}
    gap = facts.get("gap") or {}
    manual = facts.get("manual") or {}
    out: List[Dict[str, Any]] = []

    # 1) 黄金集回归无新增严重坏例
    gate = by_code["golden_no_severe"]
    scored = _int(golden.get("scored"))
    errors = list(golden.get("errors") or [])
    if scored <= 0:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=0,
                           detail="没有可用的回归结果（scored=0）",
                           hint="先跑 `cli.py regression`，或给 gates 传 --run-regression"))
    else:
        new_p0 = _int(golden.get("new_p0"))
        p0_ids = list(golden.get("new_p0_ids") or [])
        if errors:
            out.append(_result(gate, VERDICT_FAIL, value=new_p0, sample=scored,
                               detail=f"回归有 {len(errors)} 条未完成，结果不可判："
                                      + "；".join(str(e) for e in errors[:3]),
                               hint="复跑失败的题；若为模型侧瞬时故障，重跑后重新评估"))
        elif new_p0 > 0:
            detail = f"新增 P0 {new_p0} 条：" + "、".join(p0_ids[:5])
            if not golden.get("baseline_p0_known", True):
                detail += "（基线未记录分级，按全部 P0 计为新增）"
            out.append(_result(gate, VERDICT_FAIL, value=new_p0, sample=scored,
                               detail=detail,
                               hint="逐条过归因前置判定，确认是资料问题还是系统问题后再发"))
        else:
            out.append(_result(gate, VERDICT_PASS, value=0, sample=scored,
                               detail=f"回归 {scored} 条，无新增 P0"))

    # 2) 资料入库门禁零错误零告警
    gate = by_code["corpus_clean"]
    if not corpus:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=None,
                           detail="没有本次语料门禁结果",
                           hint="跑 `python tools\\check_corpus.py --strict --json <path>` 后传入"))
    else:
        errs = _int(corpus.get("errors"))
        warns = _int(corpus.get("warnings"))
        total = errs + warns
        out.append(_result(
            gate, VERDICT_PASS if total == 0 else VERDICT_FAIL,
            value=total, sample=_int(corpus.get("files")) or None,
            detail=f"错误 {errs} 个、告警 {warns} 个" + (f"；{corpus.get('detail')}" if corpus.get("detail") else ""),
            hint="" if total == 0 else "按报告列出的字段逐项修正语料后重跑；门禁不过的资料不得入库"))

    # 3) 安全红线（装备域专项）
    gate = by_code["safety_redline"]
    sc_probes = _int(domain.get("safety_probes"))
    sc_hits = _int(domain.get("safety_hits"))
    if sc_probes <= 0:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=0,
                           detail="评测样本里没有安全类问题（SC>0 为 0 条），无法证明安全红线",
                           hint="补安全类问答样本后重跑；没有安全类样本不等于安全"))
    else:
        out.append(_result(
            gate, VERDICT_PASS if sc_hits == 0 else VERDICT_FAIL,
            value=sc_hits, sample=sc_probes,
            detail=f"安全类 {sc_probes} 条中 SC<=2 的 {sc_hits} 条",
            hint="" if sc_hits == 0 else "阻断发布，24 小时内补录安全警示段落并重跑"))

    # 4) 版本时效（装备域专项）
    gate = by_code["version_ratio"]
    vc_probes = _int(domain.get("version_probes"))
    vc_hits = _int(domain.get("version_hits"))
    if vc_probes <= 0:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=0,
                           detail="评测样本里没有版本引用（VC>0 为 0 条），算不出占比",
                           hint="补涉及版本引用的问答样本后重跑"))
    else:
        ratio = vc_hits / float(vc_probes)
        detail = f"引用作废版本 {vc_hits}/{vc_probes} = {ratio * 100:.1f}%"
        if vc_hits and ratio > 0.03:
            # 小样本下 1 条就超 3%，把「实际允许几条」算给运营看，避免被当成误判
            detail += (f"；样本仅 {vc_probes} 条，阈值 3% 在 n<34 时实际要求 0 条"
                       f"（1 条即占 {100.0 / vc_probes:.1f}%）")
        out.append(_result(
            gate, VERDICT_PASS if ratio <= 0.03 + _EPS else VERDICT_FAIL,
            value=round(ratio, 4), sample=vc_probes, detail=detail,
            hint="" if ratio <= 0.03 + _EPS else "清理作废版本段落（含交叉引用的旧条款），重解析后重跑"))

    # 5) 术语规范（装备域专项）
    gate = by_code["terminology_mean"]
    tn_probes = _int(domain.get("terminology_probes"))
    tn_mean = _float(domain.get("terminology_mean"))
    if tn_probes <= 0 or tn_mean is None:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=tn_probes,
                           detail="没有术语规范性评分",
                           hint="确认评价工作流输出 terminology_norm 后重跑"))
    else:
        out.append(_result(
            gate, VERDICT_PASS if tn_mean >= 4.0 - _EPS else VERDICT_FAIL,
            value=round(tn_mean, 2), sample=tn_probes,
            detail=f"术语规范性均值 {tn_mean:.2f}（{tn_probes} 条）",
            hint="" if tn_mean >= 4.0 - _EPS else "按《术语与缩略语对照表》统一术语后重跑"))

    # 6) 知识缺口率不高于上一批次
    gate = by_code["gap_not_worse"]
    gap_probes = _int(gap.get("probes"))
    gap_rate = _float(gap.get("rate"))
    base_rate = _float(gap.get("baseline_rate"))
    if gap_probes <= 0 or gap_rate is None:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=None, sample=gap_probes,
                           detail="没有可用的知识缺口率",
                           hint="确认 evaluations 有 knowledge_gap 标记后重跑"))
    elif base_rate is None:
        out.append(_result(
            gate, VERDICT_INSUFFICIENT, value=round(gap_rate, 4), sample=gap_probes,
            detail=f"本批缺口率 {gap_rate * 100:.1f}%，但没有上一批次基线可比",
            hint="首次发布用 `--baseline-gap <比例>` 显式给定基线，之后由 release_gate_runs 自动继承"))
    else:
        ok = gap_rate <= base_rate + _EPS
        out.append(_result(
            gate, VERDICT_PASS if ok else VERDICT_FAIL,
            value=round(gap_rate, 4), sample=gap_probes,
            detail=f"本批 {gap_rate * 100:.1f}% vs 上一批次 {base_rate * 100:.1f}%"
                   f"（{'未上升' if ok else '上升 %.1f 个百分点' % ((gap_rate - base_rate) * 100)}）",
            hint="" if ok else "补充缺失知识后重跑；缺口率上升说明本批次新增了答不上的问题"))

    # 7) 人工抽样确认（故意不自动化）
    gate = by_code["manual_sample"]
    size = _int(manual.get("sample_size"))
    conclusion = str(manual.get("conclusion") or "").strip().lower()
    if not manual or size <= 0:
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=size or None, sample=size or 0,
                           detail="尚未人工抽样签核",
                           hint="抽 10~15 条回答人工确认无明显质量下降，在发布卡点页签核"))
    elif not (10 <= size <= 15):
        out.append(_result(gate, VERDICT_INSUFFICIENT, value=size, sample=size,
                           detail=f"抽样 {size} 条，不在报告的 10~15 条区间内",
                           hint="按报告要求抽 10~15 条；条数不对的签核不算数"))
    elif conclusion not in ("pass", "通过", "ok", "agree"):
        out.append(_result(gate, VERDICT_FAIL, value=size, sample=size,
                           detail=f"人工确认结论为「{manual.get('conclusion') or '未填'}」，未通过",
                           hint="按签核时记录的问题清单整改后重新抽样"))
    else:
        out.append(_result(gate, VERDICT_PASS, value=size, sample=size,
                           detail=f"{size} 条人工抽样通过"
                                  + (f"（{manual.get('reviewer')}）" if manual.get("reviewer") else "")))
    return out


def aggregate_gates(results: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """汇总七条结论：是否可发布、装备域三项是否全过。"""
    passed = sum(1 for r in results if r["verdict"] == VERDICT_PASS)
    failed = sum(1 for r in results if r["verdict"] == VERDICT_FAIL)
    insufficient = sum(1 for r in results if r["verdict"] == VERDICT_INSUFFICIENT)
    blocked = [r for r in results if r["blocked"]]
    equipment_blocked = [r["code"] for r in blocked if r["scope"] == "equipment"]
    return {
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "insufficient": insufficient,
        "blocked": bool(blocked),
        "blocked_codes": [r["code"] for r in blocked],
        "equipment_blocked": bool(equipment_blocked),
        "equipment_blocked_codes": equipment_blocked,
        "decision": DECISION_BLOCK if blocked else DECISION_RELEASE,
        "statement": ("可以发布" if not blocked
                      else f"阻断发布：{len(blocked)} 条卡点未通过"
                           f"（失败 {failed} 条 / 证据不足 {insufficient} 条）"),
    }


def render_markdown(results: Sequence[Dict[str, Any]], agg: Dict[str, Any]) -> List[str]:
    """生成 Markdown 表格行，供 CLI 与报告直接 print/落盘。"""
    lines: List[str] = []
    lines.append("| # | 卡点 | 范围 | 实测 | 判据 | 结论 |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for idx, r in enumerate(results, 1):
        if r["code"] == "version_ratio" and r["value"] is not None:
            shown = f"{float(r['value']) * 100:.1f}%"
        elif r["code"] == "gap_not_worse" and r["value"] is not None:
            shown = f"{float(r['value']) * 100:.1f}%"
        elif r["code"] == "corpus_clean" and r["value"] is not None:
            shown = f"{int(r['value'])} 个问题"
        elif r["value"] is None:
            shown = "—"
        else:
            shown = str(r["value"])
        if r["sample"]:
            shown += f"（n={r['sample']}）"
        threshold = "" if r["threshold"] is None else f"{r['operator']} {r['threshold']}"
        mark = {"pass": "通过", "fail": "**不通过**", "insufficient": "**证据不足**"}[r["verdict"]]
        lines.append(f"| {idx} | {r['label']} | {'装备域' if r['scope'] == 'equipment' else '通用'} "
                     f"| {shown} | {threshold} | {mark} |")
    lines.append("")
    lines.append(f"**总判定：{agg['statement']}**")
    return lines


# ---------------------------------------------------------------- 证据采集
def collect_facts(
    eval_db: Path,
    *,
    golden: Optional[Dict[str, Any]] = None,
    corpus: Optional[Dict[str, Any]] = None,
    manual: Optional[Dict[str, Any]] = None,
    baseline_gap: Optional[float] = None,
) -> Dict[str, Any]:
    """从评测库 `evaluations` 取装备域三项与缺口率，拼成 `evaluate_gates()` 的输入。

    **装备域三项只能在评测库算**：产品 `messages` 表只有 obj_fa/kc/re/cl 四列，
    没有 obj_sc/obj_vc/obj_tn，产品侧 292 条问答算不出这三项（`docs/16` §2-20 已登记缺口）。

    :param eval_db: 评测库路径（eval_service/data/eval.db）
    :param golden: 回归证据，见 `facts_from_regression()`
    :param corpus: 语料门禁证据，见 `facts_from_corpus_json()`
    :param manual: 人工签核记录
    :param baseline_gap: 上一批次缺口率；None 时从 release_gate_runs 里继承
    """
    db = Path(eval_db)
    facts: Dict[str, Any] = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "sources": {"eval_db": str(db)},
        "golden": golden or {},
        "corpus": corpus or {},
        "domain": {},
        "gap": {},
        "manual": manual or {},
    }
    if not db.exists():
        facts["sources"]["error"] = f"评测库不存在：{db}"
        return facts

    # 基线先算好再进连接：`_baseline_gap_from_history` 自己会开连接（另建表/查快照），
    # 嵌在外层 conn 里虽然也能跑，但两个连接同时在事务里会让「谁锁了库」变成谜。
    resolved_baseline = (baseline_gap if baseline_gap is not None
                         else _baseline_gap_from_history(db))

    conn = sqlite3.connect(str(db))
    try:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='evaluations'").fetchone()
        if not has_table:
            facts["sources"]["error"] = "评测库缺少 evaluations 表"
            return facts
        row = conn.execute(
            "SELECT COUNT(*),"
            " SUM(CASE WHEN safety_compliance > 0 THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN safety_compliance > 0 AND safety_compliance <= 2 THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN version_currency > 0 THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN version_currency = 1 THEN 1 ELSE 0 END),"
            " SUM(CASE WHEN terminology_norm IS NOT NULL THEN 1 ELSE 0 END),"
            " AVG(terminology_norm),"
            " SUM(CASE WHEN knowledge_gap = 1 THEN 1 ELSE 0 END)"
            " FROM evaluations").fetchone()
        total = int(row[0] or 0)
        facts["domain"] = {
            "safety_probes": int(row[1] or 0),
            "safety_hits": int(row[2] or 0),
            "version_probes": int(row[3] or 0),
            "version_hits": int(row[4] or 0),
            "terminology_probes": int(row[5] or 0),
            "terminology_mean": round(float(row[6]), 2) if row[6] is not None else None,
        }
        gaps = int(row[7] or 0)
        facts["gap"] = {
            "probes": total,
            "gaps": gaps,
            "rate": round(gaps / float(total), 4) if total else None,
            "baseline_rate": resolved_baseline,
        }
    finally:
        conn.close()
    return facts


def facts_from_regression(items: Iterable[Dict[str, Any]],
                          baseline_p0: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """把 `regression_items.json` 的逐条结果折成「黄金集回归」证据。

    `new_p0` = 本次 severity=P0 且 id **不在**基线 P0 集合里的条数。

    :param baseline_p0: 基线 P0 的 id 集合。传 `None` 表示「基线不存在或是不含分级的旧格式」，
        此时本次全部 P0 都算新增（`baseline_p0_known=False`，detail 里会写明）；
        传空列表表示「基线确认没有 P0」，两者结论一样但语义不同，界面提示也不同。
    """
    rows = list(items)
    base_known = baseline_p0 is not None
    base = {str(x) for x in (baseline_p0 or []) if str(x).strip()}
    current_p0 = [r for r in rows if str(r.get("severity") or "") == "P0"]
    new_p0 = [r for r in current_p0 if str(r.get("id") or "") not in base]
    csis = [r.get("csi") for r in rows if r.get("csi") is not None]
    return {
        "total": len(rows),
        "scored": len(csis),
        "p0": len(current_p0),
        "new_p0": len(new_p0),
        "new_p0_ids": [str(r.get("id") or "") for r in new_p0],
        "p0_ids": [str(r.get("id") or "") for r in current_p0],
        "baseline_p0_known": base_known,
        "baseline_p0_count": len(base),
        "mean_csi": round(sum(csis) / len(csis), 2) if csis else None,
        "errors": [],
    }


def facts_from_corpus_json(payload: Dict[str, Any]) -> Dict[str, Any]:
    """把 `check_corpus.py --json` 的输出折成「语料门禁」证据。"""
    return {
        "errors": _int(payload.get("errors")),
        "warnings": _int(payload.get("warnings")),
        "files": _int(payload.get("files")) or None,
        "detail": str(payload.get("detail") or ""),
    }


# ---------------------------------------------------------------- 快照落库
SCHEMA = """
CREATE TABLE IF NOT EXISTS release_gate_runs (
    run_id       TEXT PRIMARY KEY,
    created_at   TEXT NOT NULL,
    decision     TEXT NOT NULL,
    passed       INTEGER NOT NULL DEFAULT 0,
    failed       INTEGER NOT NULL DEFAULT 0,
    insufficient INTEGER NOT NULL DEFAULT 0,
    facts_json   TEXT NOT NULL,
    results_json TEXT NOT NULL,
    supersedes   TEXT,
    signed_by    TEXT,
    signed_at    TEXT,
    sample_size  INTEGER,
    conclusion   TEXT,
    notes        TEXT
);
CREATE INDEX IF NOT EXISTS idx_gate_created ON release_gate_runs(created_at DESC);
"""


def ensure_schema(db: Path) -> None:
    """建 release_gate_runs 表（幂等）。"""
    db = Path(db)
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


def store_gate_run(db: Path, facts: Dict[str, Any], results: Sequence[Dict[str, Any]],
                   agg: Dict[str, Any], *, supersedes: Optional[str] = None,
                   manual: Optional[Dict[str, Any]] = None,
                   notes: Optional[str] = None) -> str:
    """落一份不可变快照，返回 run_id。

    人工签核后重新评估时传 `supersedes` 指向上一次 run_id，旧快照保留（可追溯「谁在什么时候
    基于什么证据放行」）。
    """
    ensure_schema(db)
    run_id = "gate-" + datetime.now().strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]
    manual = manual or {}
    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            "INSERT INTO release_gate_runs (run_id, created_at, decision, passed, failed, insufficient,"
            " facts_json, results_json, supersedes, signed_by, signed_at, sample_size, conclusion, notes)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run_id, facts.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             agg.get("decision"), agg.get("passed", 0), agg.get("failed", 0),
             agg.get("insufficient", 0),
             json.dumps(facts, ensure_ascii=False),
             json.dumps(list(results), ensure_ascii=False),
             supersedes, manual.get("reviewer") or None, manual.get("reviewed_at") or None,
             _int(manual.get("sample_size")) or None, manual.get("conclusion") or None, notes))
        conn.commit()
    finally:
        conn.close()
    return run_id


def latest_gate_run(db: Path) -> Optional[Dict[str, Any]]:
    """读最近一份快照（产品接口用；不重算，避免两套数）。"""
    db = Path(db)
    if not db.exists():
        return None
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_gate_runs'").fetchone()
        if not has:
            return None
        row = conn.execute(
            "SELECT * FROM release_gate_runs ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
        return _row_to_run(row) if row else None
    finally:
        conn.close()


def list_gate_runs(db: Path, limit: int = 20) -> List[Dict[str, Any]]:
    """列历史快照（新的在前），页面「评估历史」用。"""
    db = Path(db)
    if not db.exists():
        return []
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        has = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='release_gate_runs'").fetchone()
        if not has:
            return []
        rows = conn.execute(
            "SELECT run_id, created_at, decision, passed, failed, insufficient, supersedes,"
            " signed_by, signed_at, sample_size, conclusion, notes"
            " FROM release_gate_runs ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (int(limit),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _row_to_run(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    for key in ("facts_json", "results_json"):
        try:
            data[key.replace("_json", "")] = json.loads(data.get(key) or "{}")
        except ValueError:
            data[key.replace("_json", "")] = {} if key == "facts_json" else []
        data.pop(key, None)
    return data


def _baseline_gap_from_history(db: Path) -> Optional[float]:
    """从上一份**已放行**的快照里继承缺口率基线；没有则 None（→ 证据不足阻断）。

    只认 `decision=release` 的快照，这一条不是细节而是口径：**被阻断的评估不构成
    「上一批次」**。否则同一批数据评估第二次就会拿自己当基线，`rate <= rate` 恒成立，
    缺口率这条卡点从此永远绿 —— 而它恰恰是唯一会随资料补充而变化的卡点。
    没发布过就没有上一批次，返回 None，宁可阻断也不自证清白。

    :param db: 评测库路径（`release_gate_runs` 在这里）
    """
    db = Path(db)
    if not db.exists():
        return None
    ensure_schema(db)
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT facts_json FROM release_gate_runs WHERE decision = ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1", (DECISION_RELEASE,)).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    try:
        gap = (json.loads(row[0] or "{}") or {}).get("gap") or {}
    except (TypeError, ValueError):
        return None
    return _float(gap.get("rate"))
