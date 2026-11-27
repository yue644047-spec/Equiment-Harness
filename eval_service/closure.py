"""闭环模块：低分归因分类 + 单缺陷回归（verify-defect）+ 闭环率（docs/10 §7.2、§G3）。

三件事：

1. **低分归因分类**（docs/19 §4 四期工作项⑤）：把已有归因（attribution.py 的 defect_type /
   blame）收敛成四类可统计的**低分原因**——资料缺失 / 内容错误 / 版本过期 / 检索召回失效，
   随低分清单一起输出；未落入这四类的系统侧原因（提示词 / 模型 / 幻觉 / 问题歧义）如实单列，
   **不硬塞进四类里冒充口径**。

2. **单缺陷回归 verify-defect**（docs/10 §7.2）：这是与「黄金集回归」并列的第二种回归——
   黄金集防全局退化，单缺陷回归验证「这一条改好了没有」。做法是拿该缺陷关联的探针
   （同资料、优先同条款）**重跑问答链并重新评分**，与缺陷记录里的整改前证据对比：
   全部探针不再坏例且 CSI 不低于阈值 → 判定「已验证关闭」，写回 defects（含证据）。

3. **闭环率** = 已验证关闭的缺陷数 / 缺陷总数（分母剔除已驳回 rejected）。
   「已验证关闭」的判据是**探针重跑通过**，不是资料员口头确认——这是本框架与报表的分界线。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

#: 低分归因的四类口径（docs/19 §4 四期工作项⑤，顺序即输出顺序）
LOW_SCORE_CAUSES: Sequence[str] = ("资料缺失", "内容错误", "版本过期", "检索召回失效")

#: 四类之外的系统侧原因（如实单列，不并入四类）
LOW_SCORE_OTHER = "其他系统侧"

#: 缺陷类型 / 归因 → 低分原因分类（确定性映射，LLM 不参与）
LOW_SCORE_CAUSE_MAP: Dict[str, str] = {
    # 资料缺失：该写的没写
    "D1_MISSING": "资料缺失",
    "D1_INCOMPLETE": "资料缺失",
    # 内容错误：写了但写错 / 写得不一致 / 漏了安全要求 / 术语错 / 型号不适配 / 引用不可追溯
    "D2_WRONG": "内容错误",
    "D2_ADAPT": "内容错误",
    "D3_CONFLICT": "内容错误",
    "D5_TERM": "内容错误",
    "D6_SAFETY": "内容错误",
    "D8_TRACE": "内容错误",
    # 版本过期
    "D4_STALE": "版本过期",
    "D4_OBSOLETE": "版本过期",
    "知识过期": "版本过期",
    "版本失效": "版本过期",
    # 检索召回失效：资料里有、系统没取到（含结构不可检索导致取不到）
    "D7_STRUCT": "检索召回失效",
    "S_NO_RETRIEVAL": "检索召回失效",
    "S_MISS": "检索召回失效",
    "S_CHUNK": "检索召回失效",
    "检索未命中": "检索召回失效",
    "分块不当": "检索召回失效",
    # 其他系统侧
    "S_HALLUCINATION": "其他系统侧",
    "S_PROMPT": "其他系统侧",
    "S_MODEL": "其他系统侧",
    "S_AMBIG": "其他系统侧",
    "幻觉编造": "其他系统侧",
    "提示词缺陷": "其他系统侧",
    "模型能力不足": "其他系统侧",
    "问题歧义": "其他系统侧",
}

#: 判定「已验证关闭」的 CSI 下限（低于 badcase 阈值 3.0 无意义，取 3.0）
VERIFY_CSI_PASS = 3.0


def classify_low_score(attributed: Optional[Dict[str, Any]], row: Optional[Dict[str, Any]] = None) -> str:
    """把一条低分记录的归因收敛到低分原因分类。

    判定顺序：确定性缺陷类型 → error_cause 文本 → 默认「其他系统侧」。

    :param attributed: attribution.attribute_evaluation 的输出（可为 None）
    :param row: 评价行（用于回落读 error_cause / blame）
    :return: 四类之一，或「其他系统侧」
    """
    attributed = attributed or {}
    row = row or {}
    for key in (attributed.get("defect_type"), row.get("defect_type")):
        cause = LOW_SCORE_CAUSE_MAP.get(str(key or "").strip())
        if cause:
            return cause
    for key in (attributed.get("error_cause"), row.get("error_cause")):
        cause = LOW_SCORE_CAUSE_MAP.get(str(key or "").strip())
        if cause:
            return cause
    return LOW_SCORE_OTHER


def summarize_low_scores(
    items: Sequence[Dict[str, Any]],
    attributed: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """按四类口径统计低分清单。

    :param items: 低分记录（evaluations 行；通常只传 badcase 或 CSI < 3.0 的行）
    :param attributed: 与 items 等长的归因结果（可为 None）
    :return: {"total": n, "counts": {四类 + 其他系统侧: n}, "shares": {...},
              "details": [ {message_id, question, csi, verdict, cause, defect_type, doc_no} ]}
    """
    attributed = list(attributed or [])
    counts: Dict[str, int] = {cause: 0 for cause in LOW_SCORE_CAUSES}
    counts[LOW_SCORE_OTHER] = 0
    details: List[Dict[str, Any]] = []
    for index, row in enumerate(items):
        attr = attributed[index] if index < len(attributed) else None
        cause = classify_low_score(attr, row)
        counts[cause] = counts.get(cause, 0) + 1
        details.append(
            {
                "message_id": row.get("message_id"),
                "question": str(row.get("question") or "")[:120],
                "csi": row.get("csi"),
                "verdict": row.get("verdict"),
                "cause": cause,
                "defect_type": (attr or {}).get("defect_type") or row.get("defect_type") or "",
                "defect_label": (attr or {}).get("defect_label") or "",
                "blame": (attr or {}).get("blame") or row.get("blame") or "",
                "doc_no": (attr or {}).get("doc_no") or row.get("doc_no") or "",
                "error_cause": (attr or {}).get("error_cause") or row.get("error_cause") or "",
            }
        )
    total = len(items)
    shares = {key: (round(value / total, 4) if total else None) for key, value in counts.items()}
    return {"total": total, "counts": counts, "shares": shares, "details": details}


def write_low_score_report(summary: Dict[str, Any], path: Path | str) -> Path:
    """输出低分归因清单（Markdown）：四类计数 + 逐条明细。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    add = lines.append
    add("# 低分归因清单（四类口径）")
    add("")
    add(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    add(f"- 低分样本数：{summary['total']}")
    add("")
    add("## 一、分类计数")
    add("")
    add("| 低分原因 | 条数 | 占比 |")
    add("| --- | --- | --- |")
    for cause in list(LOW_SCORE_CAUSES) + [LOW_SCORE_OTHER]:
        share = summary["shares"].get(cause)
        add(f"| {cause} | {summary['counts'].get(cause, 0)} | "
            f"{'—' if share is None else f'{share * 100:.1f}%'} |")
    add("")
    add("> 说明：前四类为口径要求项（资料缺失 / 内容错误 / 版本过期 / 检索召回失效）；"
        "「其他系统侧」为四类之外的系统原因（提示词 / 模型 / 幻觉 / 问题歧义），如实单列、不并入四类。")
    add("")
    add("## 二、逐条明细")
    add("")
    add("| 消息 | 问题 | CSI | 判定 | 低分原因 | 缺陷类型 | 归因对象 | 资料编号 |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in summary["details"]:
        add(
            "| {mid} | {q} | {csi} | {verdict} | {cause} | {dtype} | {blame} | {doc} |".format(
                mid=item.get("message_id") or "-",
                q=str(item.get("question") or "").replace("|", "\\|")[:40] or "-",
                csi=item.get("csi") if item.get("csi") is not None else "-",
                verdict=item.get("verdict") or "-",
                cause=item.get("cause") or "-",
                dtype=item.get("defect_type") or "-",
                blame=item.get("blame") or "-",
                doc=item.get("doc_no") or "-",
            )
        )
    add("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------- 单缺陷回归


@dataclass
class ProbeOutcome:
    """一条探针的重跑结果。"""

    probe_id: str
    clause_no: str
    category: str
    question: str
    before_csi: Optional[float]
    after_csi: Optional[float]
    before_badcase: bool
    after_badcase: bool
    passed: bool
    after_verdict: str = ""
    after_answer: str = ""
    error: str = ""

    def as_dict(self) -> Dict[str, Any]:
        """序列化。"""
        return {
            "probe_id": self.probe_id,
            "clause_no": self.clause_no,
            "category": self.category,
            "question": self.question,
            "before_csi": self.before_csi,
            "after_csi": self.after_csi,
            "before_badcase": self.before_badcase,
            "after_badcase": self.after_badcase,
            "passed": self.passed,
            "after_verdict": self.after_verdict,
            "after_answer": self.after_answer[:300],
            "error": self.error,
        }


@dataclass
class VerifyResult:
    """单缺陷回归结论。"""

    defect_id: str
    doc_no: str
    clause_no: str
    defect_type: str
    probes: List[ProbeOutcome] = field(default_factory=list)
    passed: bool = False
    csi_before: Optional[float] = None
    csi_after: Optional[float] = None
    note: str = ""

    def as_dict(self) -> Dict[str, Any]:
        """序列化。"""
        return {
            "defect_id": self.defect_id,
            "doc_no": self.doc_no,
            "clause_no": self.clause_no,
            "defect_type": self.defect_type,
            "passed": self.passed,
            "csi_before": self.csi_before,
            "csi_after": self.csi_after,
            "note": self.note,
            "probes": [p.as_dict() for p in self.probes],
        }


def select_probes_for_defect(
    defect: Dict[str, Any],
    probes: Sequence[Dict[str, Any]],
    limit: int = 3,
) -> List[Dict[str, Any]]:
    """挑出该缺陷关联的探针：同资料优先、同条款优先、必抽优先、母题优先。

    :param defect: defects 表行（含 doc_no / clause_no）
    :param probes: probe_set（probe.load_probe_set 的输出）
    :param limit: 最多取几条
    """
    doc_no = str(defect.get("doc_no") or "")
    clause_no = str(defect.get("clause_no") or "")
    candidates = [p for p in probes if str(p.get("doc_no") or "") == doc_no]
    if not candidates:
        # 覆盖缺口类缺陷（doc_no = 「（资料整体）」）没有具体资料：退回全部必抽探针
        candidates = [p for p in probes if p.get("mandatory")]
    candidates = [p for p in candidates if not p.get("variant_of")]
    if clause_no:
        same_clause = [p for p in candidates if str(p.get("clause_no") or "") == clause_no]
        if same_clause:
            candidates = same_clause
    candidates.sort(key=lambda p: (not p.get("mandatory"), str(p.get("clause_no") or "")))
    return candidates[: max(1, int(limit))]


def verify_defect(
    defect: Dict[str, Any],
    probes: Sequence[Dict[str, Any]],
    score_fn: Callable[[str, str], Dict[str, Any]],
    limit: int = 3,
    csi_pass: float = VERIFY_CSI_PASS,
) -> VerifyResult:
    """对单个缺陷做回归：重跑关联探针并比对整改前后。

    :param defect: defects 行
    :param probes: 探针集
    :param score_fn: (question, variant) -> 评分行（含 csi / badcase / verdict / answer）。
                     variant 取 "baseline"（整改前）与 "current"（整改后）。
    :param limit: 每个缺陷最多重跑几条探针
    :param csi_pass: 判定通过所需的 CSI 下限
    :return: VerifyResult
    """
    result = VerifyResult(
        defect_id=str(defect.get("defect_id") or ""),
        doc_no=str(defect.get("doc_no") or ""),
        clause_no=str(defect.get("clause_no") or ""),
        defect_type=str(defect.get("defect_type") or ""),
    )
    picked = select_probes_for_defect(defect, probes, limit=limit)
    if not picked:
        result.note = "未找到该缺陷关联的探针（探针集为空或资料不匹配）"
        return result

    for probe in picked:
        question = str(probe.get("question") or "")
        outcome = ProbeOutcome(
            probe_id=str(probe.get("probe_id") or ""),
            clause_no=str(probe.get("clause_no") or ""),
            category=str(probe.get("category") or ""),
            question=question,
            before_csi=None,
            after_csi=None,
            before_badcase=True,
            after_badcase=True,
            passed=False,
        )
        try:
            before = score_fn(question, "baseline") or {}
            after = score_fn(question, "current") or {}
        except Exception as exc:  # noqa: BLE001 - 单条探针失败不能中断整轮
            outcome.error = f"{type(exc).__name__}: {exc}"
            result.probes.append(outcome)
            continue
        outcome.before_csi = before.get("csi")
        outcome.after_csi = after.get("csi")
        outcome.before_badcase = bool(before.get("badcase"))
        outcome.after_badcase = bool(after.get("badcase"))
        outcome.after_verdict = str(after.get("verdict") or "")
        outcome.after_answer = str(after.get("answer") or "")
        outcome.passed = (
            not outcome.after_badcase
            and outcome.after_csi is not None
            and float(outcome.after_csi) >= float(csi_pass)
        )
        result.probes.append(outcome)

    csis_before = [p.before_csi for p in result.probes if p.before_csi is not None]
    csis_after = [p.after_csi for p in result.probes if p.after_csi is not None]
    result.csi_before = round(sum(csis_before) / len(csis_before), 2) if csis_before else None
    result.csi_after = round(sum(csis_after) / len(csis_after), 2) if csis_after else None
    result.passed = bool(result.probes) and all(p.passed for p in result.probes)
    if not result.passed:
        failed = [p.clause_no for p in result.probes if not p.passed]
        result.note = f"未通过：条款 {'、'.join(failed)} 的探针仍不达标（CSI ≥ {csi_pass} 且非坏例才算通过）"
    else:
        result.note = f"通过：{len(result.probes)} 条探针全部达标，可关闭该缺陷"
    return result


def closure_rate(defects: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """闭环率 = 已验证关闭的缺陷数 / 缺陷总数（分母剔除已驳回）。

    :param defects: defects 表行（含 status）
    :return: {"total": n, "closed": n, "rate": float|None, "by_status": {...}}
    """
    considered = [d for d in defects if str(d.get("status") or "") != "rejected"]
    by_status: Dict[str, int] = {}
    for defect in considered:
        key = str(defect.get("status") or "open")
        by_status[key] = by_status.get(key, 0) + 1
    closed = by_status.get("closed", 0)
    total = len(considered)
    return {
        "total": total,
        "closed": closed,
        "rate": (round(closed / total, 4) if total else None),
        "by_status": by_status,
    }


def write_verify_outputs(
    results: Sequence[VerifyResult],
    defects: Sequence[Dict[str, Any]],
    out_dir: Path | str,
) -> Dict[str, Path]:
    """写出单缺陷回归报告（md）+ 明细（csv）+ 结论（json）。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rate = closure_rate(defects)

    lines: List[str] = []
    add = lines.append
    add("# 单缺陷回归（verify-defect）报告")
    add("")
    add(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    add(f"- 本轮回归缺陷数：{len(results)}，通过 {sum(1 for r in results if r.passed)}")
    add(f"- **闭环率**：{rate['closed']} / {rate['total']} = "
        f"{'—' if rate['rate'] is None else format(rate['rate'] * 100, '.0f') + '%'}")
    add("")
    add("| 定级状态 | 条数 |")
    add("| --- | --- |")
    for status, count in sorted(rate["by_status"].items()):
        add(f"| {status} | {count} |")
    add("")
    add("## 一、逐缺陷结论")
    add("")
    add("| 缺陷ID | 资料编号 | 条款 | 类型 | 整改前 CSI | 整改后 CSI | 结论 |")
    add("| --- | --- | --- | --- | --- | --- | --- |")
    for item in results:
        add(
            f"| {item.defect_id} | {item.doc_no} | {item.clause_no or '-'} | {item.defect_type or '-'} | "
            f"{item.csi_before if item.csi_before is not None else '-'} | "
            f"{item.csi_after if item.csi_after is not None else '-'} | "
            f"{'✅ 已验证关闭' if item.passed else '⏳ 未通过'} |"
        )
    add("")
    add("## 二、探针明细（证据链）")
    add("")
    for item in results:
        add(f"### {item.defect_id}（{item.doc_no}）")
        add("")
        add(f"- 结论：{item.note}")
        add("")
        add("| 探针 | 条款 | 类别 | 整改前 CSI | 整改后 CSI | 整改后判定 | 通过 |")
        add("| --- | --- | --- | --- | --- | --- | --- |")
        for probe in item.probes:
            add(
                f"| {probe.probe_id} | {probe.clause_no or '-'} | {probe.category or '-'} | "
                f"{probe.before_csi if probe.before_csi is not None else '-'} | "
                f"{probe.after_csi if probe.after_csi is not None else '-'} | "
                f"{probe.after_verdict or '-'} | {'是' if probe.passed else '否'} |"
            )
            add(f"| ↳ 问句 | {probe.question.replace('|', chr(92) + '|')} | | | | | |")
        add("")
    add("> 判据（docs/10 §7.2）：**已验证关闭 = 该缺陷对应探针重跑通过**，不是资料员口头确认。")
    add("")
    md_path = out_dir / "closure_report.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")

    csv_path = out_dir / "closure_detail.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["缺陷ID", "资料编号", "条款", "类型", "探针", "类别", "整改前CSI", "整改后CSI",
                         "整改后判定", "通过", "问句", "整改后答案"])
        for item in results:
            for probe in item.probes:
                writer.writerow([
                    item.defect_id, item.doc_no, probe.clause_no, item.defect_type,
                    probe.probe_id, probe.category, probe.before_csi, probe.after_csi,
                    probe.after_verdict, "是" if probe.passed else "否", probe.question, probe.after_answer,
                ])

    json_path = out_dir / "closure_summary.json"
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "closure_rate": rate,
        "results": [item.as_dict() for item in results],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"md": md_path, "csv": csv_path, "json": json_path}
