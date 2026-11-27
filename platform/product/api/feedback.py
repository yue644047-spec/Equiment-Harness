"""引用资料反馈三问的路由（v2.0 四期；ADR-D92 拆分第一批）。

三问针对**本次引用的资料**（条款缺失 / 过期或版本冲突 / 安全密级合规），
不是「这次回答好不好」——后者归满意度评价。

`divergence` 是分歧复核队列：用户怎么说 vs 系统客观判定怎么说。
判定规则与 `eval_service/feedback.py` 逐条一致（同一套口径），分歧只作线索、
**不改写任何分数**。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ..runtime import STORE
from .common import current_user, fail

router = APIRouter()


class DocFeedbackPayload(BaseModel):
    """门户「引用资料反馈」三问：三态（True 有问题 / False 没问题 / 不传 = 未填）。"""

    clause_missing: Optional[bool] = None
    version_conflict: Optional[bool] = None
    safety_compliance: Optional[bool] = None
    detail: str = ""
    conversation_id: str = ""
    question: str = ""


@router.post("/api/messages/{message_id}/doc-feedback")
async def message_doc_feedback(message_id: str, payload: DocFeedbackPayload,
                               user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """落库一条三问反馈（针对本次引用的资料，而不是这次回答好不好）。"""
    if payload.clause_missing is None and payload.version_conflict is None \
            and payload.safety_compliance is None:
        raise fail("三问至少要回答一问（条款缺失 / 过期或版本冲突 / 安全密级合规）", 400)
    record = STORE.add_doc_feedback(
        message_id, payload.conversation_id, payload.question,
        payload.clause_missing, payload.version_conflict, payload.safety_compliance,
        payload.detail, user.get("display") or user.get("username") or "", "portal")
    return {"ok": True, "feedback": record, "summary": STORE.doc_feedback_summary()}


@router.get("/api/gov/doc-feedback")
async def gov_doc_feedback(limit: int = 200,
                           user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """三问反馈清单 + 计数汇总。"""
    return {"items": STORE.list_doc_feedback(limit), "summary": STORE.doc_feedback_summary()}


@router.get("/api/gov/doc-feedback/divergence")
async def gov_doc_feedback_divergence(limit: int = 200,
                                      user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """分歧复核队列：用户三问 vs 系统客观判定（docs/19 §4 四期工作项②）。

    判定规则与评测服务 `eval_service/feedback.py` 逐条一致（同一套口径）：
      一问 条款缺失      ← 系统侧 KC ≤ 3
      二问 过期/版本冲突 ← 系统侧 obj_re 判据里命中「作废/版本」或该条回答属于版本类缺陷
      三问 安全密级合规  ← 系统侧 FA ≤ 2 且问题涉及安全
    分歧只作线索，**不改写任何分数**。
    """
    items = STORE.list_doc_feedback(limit)
    answers = STORE.messages_for_feedback([str(item.get("message_id") or "") for item in items])
    queue: List[Dict[str, Any]] = []
    for item in items:
        answer = answers.get(str(item.get("message_id") or "")) or {}
        reason = str(answer.get("obj_reason") or "")
        kc = answer.get("obj_kc")
        fa = answer.get("obj_fa")
        system_flags = {
            "clause_missing": (kc is not None and int(kc) <= 3) or bool(answer.get("no_hit")),
            "version_conflict": ("作废" in reason) or ("版本" in reason and "不一致" in reason),
            "safety_compliance": (fa is not None and int(fa) <= 2),
        }
        labels = {"clause_missing": "条款缺失", "version_conflict": "过期或版本冲突",
                  "safety_compliance": "安全密级合规"}
        priority = {"clause_missing": "P2", "version_conflict": "P1", "safety_compliance": "P0"}
        for key in ("clause_missing", "version_conflict", "safety_compliance"):
            claim = item.get(key)
            if claim is None:
                continue
            claim_bool = bool(claim)
            system_says = bool(system_flags[key])
            if claim_bool == system_says:
                continue
            queue.append({
                "message_id": item.get("message_id"),
                "question": str(item.get("question") or "")[:120],
                "key": key, "question_label": labels[key],
                "user_claim": "有问题" if claim_bool else "没问题",
                "llm_judgment": "有问题" if system_says else "合格",
                "divergence": ("FN_" if claim_bool else "FP_") + key.upper()[:6],
                "kind": "漏判" if claim_bool else "误判",
                "priority": priority[key],
                "detail": item.get("detail") or "",
                "created_at": item.get("created_at"),
            })
    order = {"P0": 0, "P1": 1, "P2": 2}
    queue.sort(key=lambda row: (0 if row["kind"] == "漏判" else 1, order.get(row["priority"], 3)))
    return {
        "items": queue,
        "total": len(queue),
        "counts": {"漏判（用户报缺陷而系统判合格）": sum(1 for r in queue if r["kind"] == "漏判"),
                   "误判（系统判缺陷而用户说没问题）": sum(1 for r in queue if r["kind"] == "误判")},
        "summary": STORE.doc_feedback_summary(),
    }
