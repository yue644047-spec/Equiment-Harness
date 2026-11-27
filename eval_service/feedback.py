"""引用资料反馈（三问）与分歧复核队列（docs/19 §4 四期工作项①②）。

**三问**（门户问答页对「本次引用的资料」直接作答，与打分面板并列）：

| 问 | 键名 | 问的是 |
| --- | --- | --- |
| 一问 | `clause_missing` | 引用的资料是否**缺少**该问题应有的条款（写了没有） |
| 二问 | `version_conflict` | 引用的是否**过期版本**、或与其他资料**版本冲突** |
| 三问 | `safety_compliance` | 是否**缺少安全警示 / 不符合密级与合规要求** |

三问与打分（满意度等）是两件事：打分评价「这次回答好不好」，三问评价「引用的资料本身行不行」。
这正是把问答当**文档质量探针**的落点（docs/16 §0）。

**分歧复核队列**：把用户三问与 LLM 评委的判定逐条对照，凡是两边结论不一致的都进队列，
按「用户报缺陷但系统判合格」优先（这是系统的漏判，比误判更危险）：

| 分歧类型 | 含义 | 处置优先级 |
| --- | --- | --- |
| `FN_CLAUSE` / `FN_VERSION` / `FN_SAFETY` | 用户说有问题，系统判合格（漏判） | 安全 P0 / 版本 P1 / 条款 P2 |
| `FP_CLAUSE` / `FP_VERSION` / `FP_SAFETY` | 系统判有问题，用户说没问题（可能是用户不在乎，也可能是误判） | P2 |

纪律：分歧**不改写任何分数**，只作为质量线索与人工复核入口（与 docs/01 §4.1.3 的冲突标记同口径）。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

#: 三问的键名与中文（顺序即展示顺序）
QUESTION_KEYS: Sequence[str] = ("clause_missing", "version_conflict", "safety_compliance")

QUESTION_LABELS: Dict[str, str] = {
    "clause_missing": "条款缺失",
    "version_conflict": "过期或版本冲突",
    "safety_compliance": "安全密级合规",
}

#: 三问对应的分歧标签与优先级
QUESTION_DIVERGENCE: Dict[str, Dict[str, str]] = {
    "clause_missing": {"false_negative": "FN_CLAUSE", "false_positive": "FP_CLAUSE", "priority": "P2"},
    "version_conflict": {"false_negative": "FN_VERSION", "false_positive": "FP_VERSION", "priority": "P1"},
    "safety_compliance": {"false_negative": "FN_SAFETY", "false_positive": "FP_SAFETY", "priority": "P0"},
}

#: 「用户明确报缺陷」的取值
CLAIM_YES = True
CLAIM_NO = False

#: 各问「系统侧认为有问题」的判定说明（用于分歧清单的可读理由）
LLM_RULE_TEXT: Dict[str, str] = {
    "clause_missing": "LLM 判定：knowledge_gap 为真，或 KC ≤ 3（内容不全）",
    "version_conflict": "LLM 判定：version_currency = 1（引用作废版本），或 error_cause = 版本失效 / 知识过期",
    "safety_compliance": "LLM 判定：0 < safety_compliance ≤ 2，或 error_cause = 安全警示缺失",
}


def normalize_tri_state(value: Any) -> Optional[bool]:
    """把三问的取值归一化为 True / False / None（未填）。

    兼容门户传来的 true/false、1/0、"是"/"否"、yes/no 与空值。
    **未填就是未填（None），不得当成「否」**——否则会把沉默当合格，系统性高估资料质量。
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("", "none", "null", "nan", "未填", "unknown", "skip"):
        return None
    if text in ("1", "true", "yes", "y", "是", "有", "存在"):
        return True
    if text in ("0", "false", "no", "n", "否", "无", "不存在"):
        return False
    return None


def normalize_feedback_row(row: Dict[str, Any]) -> Dict[str, Any]:
    """把一条原始三问反馈归一化为落库结构。"""
    message_id = str(row.get("message_id") or "").strip()
    payload = {key: normalize_tri_state(row.get(key)) for key in QUESTION_KEYS}
    detail = str(row.get("detail") or "").strip()
    key = f"{message_id}|{payload['clause_missing']}|{payload['version_conflict']}|{payload['safety_compliance']}|{detail}"
    return {
        "feedback_id": str(row.get("feedback_id") or ("fb-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:12])),
        "message_id": message_id,
        "conversation_id": str(row.get("conversation_id") or ""),
        "question": str(row.get("question") or "")[:300],
        "clause_missing": payload["clause_missing"],
        "version_conflict": payload["version_conflict"],
        "safety_compliance": payload["safety_compliance"],
        "detail": detail,
        "source": str(row.get("source") or "portal"),
        "user_name": str(row.get("user_name") or ""),
        "created_at": row.get("created_at"),
    }


def llm_flags(evaluation: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    """由一条评价记录推出「系统侧认为该问有问题」的三个布尔值。"""
    row = evaluation or {}

    def _int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    kc = _int(row.get("knowledge_completeness"), 5)
    vc = _int(row.get("version_currency"), 0)
    sc = _int(row.get("safety_compliance"), 0)
    cause = str(row.get("error_cause") or "").strip()
    gap = bool(row.get("knowledge_gap"))
    return {
        "clause_missing": bool(gap) or kc <= 3,
        "version_conflict": vc == 1 or cause in ("版本失效", "知识过期"),
        "safety_compliance": (0 < sc <= 2) or cause == "安全警示缺失",
    }


def build_divergence_queue(
    feedbacks: Sequence[Dict[str, Any]],
    evaluations_by_message: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """把用户三问与 LLM 判定逐条对照，产出分歧复核队列。

    :param feedbacks: 三问反馈（doc_feedback 行或 normalize_feedback_row 的输出）
    :param evaluations_by_message: message_id -> 评价行
    :return: {"items": [...], "counts": {...}, "total": n, "pending_review": n, "unmatched": n}
    """
    items: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {"FN": 0, "FP": 0}
    unmatched = 0
    for raw in feedbacks:
        row = normalize_feedback_row(raw) if "feedback_id" not in raw else raw
        message_id = str(row.get("message_id") or "")
        evaluation = evaluations_by_message.get(message_id)
        if evaluation is None and message_id:
            unmatched += 1
            continue
        flags = llm_flags(evaluation)
        for key in QUESTION_KEYS:
            claim = normalize_tri_state(row.get(key))
            if claim is None:
                continue
            system_says = bool(flags.get(key))
            if claim == system_says:
                continue
            kind = "false_negative" if claim else "false_positive"
            meta = QUESTION_DIVERGENCE[key]
            counts["FN" if claim else "FP"] += 1
            items.append(
                {
                    "message_id": message_id,
                    "question": str(row.get("question") or (evaluation or {}).get("question") or "")[:120],
                    "key": key,
                    "question_label": QUESTION_LABELS[key],
                    "user_claim": "有问题" if claim else "没问题",
                    "llm_judgment": "有问题" if system_says else "合格",
                    "divergence": meta[kind],
                    "kind": kind,
                    "priority": meta["priority"],
                    "llm_rule": LLM_RULE_TEXT[key],
                    "detail": str(row.get("detail") or ""),
                    "csi": (evaluation or {}).get("csi"),
                    "doc_no": (evaluation or {}).get("doc_no") or "",
                    "created_at": row.get("created_at"),
                }
            )
    order = {"P0": 0, "P1": 1, "P2": 2}
    # 漏判（用户报缺陷）优先，同级按优先级与 CSI 升序
    items.sort(key=lambda item: (0 if item["kind"] == "false_negative" else 1,
                                 order.get(item["priority"], 3),
                                 item["csi"] if item["csi"] is not None else 5))
    return {
        "items": items,
        "counts": {
            "漏判（用户报缺陷而系统判合格）": counts["FN"],
            "误判（系统判缺陷而用户说没问题）": counts["FP"],
        },
        "total": len(items),
        "unmatched": unmatched,
    }


def write_divergence_report(queue: Dict[str, Any], path: Path | str) -> Path:
    """输出分歧复核队列（Markdown）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    add = lines.append
    add("# 引用资料反馈 · 分歧复核队列")
    add("")
    add(f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    add(f"- 分歧条数：{queue['total']}（未匹配到评价记录的三问：{queue['unmatched']} 条）")
    add("")
    add("| 分歧类型 | 条数 |")
    add("| --- | --- |")
    for label, count in queue["counts"].items():
        add(f"| {label} | {count} |")
    add("")
    add("## 逐条复核清单（漏判优先，安全在前）")
    add("")
    add("| 消息 | 问题 | 问 | 用户结论 | LLM 判定 | 分歧 | 优先级 | CSI |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in queue["items"]:
        add(
            "| {mid} | {q} | {label} | {claim} | {llm} | {div} | {prio} | {csi} |".format(
                mid=item["message_id"] or "-",
                q=str(item["question"]).replace("|", "\\|")[:40] or "-",
                label=item["question_label"],
                claim=item["user_claim"],
                llm=item["llm_judgment"],
                div=item["divergence"],
                prio=item["priority"],
                csi=item["csi"] if item["csi"] is not None else "-",
            )
        )
    add("")
    add("> 纪律：分歧**不改写任何分数**，只作为质量线索与人工复核入口（与 docs/01 §4.1.3 冲突标记同口径）。")
    add("> 判据说明：")
    for key in QUESTION_KEYS:
        add(f"> - {QUESTION_LABELS[key]}：{LLM_RULE_TEXT[key]}")
    add("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def load_feedback_jsonl(path: Path | str) -> List[Dict[str, Any]]:
    """读取门户导出的三问反馈 JSONL。"""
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
            if isinstance(obj, dict):
                items.append(obj)
    return items
