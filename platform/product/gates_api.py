"""发布卡点（G12 / ADR-D86）：产品侧只读快照 + 人工签核。

**重算不在这里做**。七条卡点里「黄金集回归」要跑 12 条 LLM 问答、「资料入库门禁」要扫 6 份资料，
产品进程里既慢又不该承担这个职责。评估由发布流程用 `python eval_service\\cli.py gates` 跑完落库
（`release_gate_runs` 表，在评测库），产品侧只做三件事：

1. `overview()` —— 读最近一份快照 + 评估历史 + 证据来源状态（哪个文件、什么时候生成的）
2. `evaluate()` —— 允许界面「重新评估」：读 `<out>/regression_items.json` 与 `<out>/corpus.json`
   重算七条并落新快照（不做回归、不扫语料，只重读已有证据）
3. `signoff()` —— 收人工抽样签核，补上第 7 条后生成新快照（`supersedes` 指向上一份）

**判定函数仍只有一份**：`eval_service.gates.evaluate_gates`。本模块不写任何阈值比较——
一旦这里出现「作废版本占比不超过三个百分点」这类比较，D84「同一判据两套数」的老问题就会
以新形式回来（漂移检查第 14 节会抓）。
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    # append 而不是 insert(0)：仓库根下有 platform/ 目录，插到最前会遮蔽标准库 platform
    sys.path.append(str(_REPO))

from eval_service import gates  # noqa: E402

from .kernels import ENV  # noqa: E402

#: 口径出处，前端用来标注「这个判定是谁算的」
METRIC_SOURCE = "eval_service.gates"

#: 七条卡点的定义（给前端展示判据原文，不在前端另抄一份）
GATE_DEFS = tuple(dict(g) for g in gates.RELEASE_GATES)
EQUIPMENT_CODES = tuple(gates.EQUIPMENT_CODES)

#: 人工抽样条数区间（报告给定 10~15，改它就是改验收口径）
MANUAL_MIN, MANUAL_MAX = 10, 15


def _repo_path(value: Any, default: Path) -> Path:
    text = str(value or "").strip()
    return Path(text) if text else default


def eval_db_path() -> Path:
    """评测库（`release_gate_runs` 快照表与 `evaluations` 三域都在这里）。"""
    return _repo_path(ENV.get("EVAL_DB_PATH"), _REPO / "eval_service" / "data" / "eval.db")


def out_dir() -> Path:
    """评测产物目录（`regression_items.json` / `corpus.json` / `baseline.json`）。"""
    return _repo_path(ENV.get("EVAL_OUT_DIR"), _REPO / "eval_service" / "out")


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _baseline_p0(path: Path) -> Optional[list]:
    """基线里的 P0 id 集合；`None` 表示基线不存在或是不含分级的旧格式。"""
    payload = _read_json(path)
    if payload is None or "p0_ids" not in payload:
        return None
    return list(payload.get("p0_ids") or [])


def collect_evidence(manual: Optional[Dict[str, Any]] = None,
                     baseline_gap: Optional[float] = None) -> Dict[str, Any]:
    """读文件拼证据（不做判定）。缺文件就让对应 `facts` 为空 → 判定会是「证据不足」。"""
    out = out_dir()
    items_path = out / "regression_items.json"
    golden: Dict[str, Any] = {}
    payload = _read_json(items_path)
    if payload:
        golden = gates.facts_from_regression(payload.get("items") or [],
                                             _baseline_p0(out / "baseline.json"))
        golden["source"] = str(items_path)
        golden["generated_at"] = payload.get("generated_at")
        golden["mode"] = payload.get("mode")

    corpus: Dict[str, Any] = {}
    corpus_path = out / "corpus.json"
    corpus_payload = _read_json(corpus_path)
    if corpus_payload:
        corpus = gates.facts_from_corpus_json(corpus_payload)
        corpus["source"] = str(corpus_path)
        corpus["generated_at"] = corpus_payload.get("generated_at")

    return gates.collect_facts(eval_db_path(), golden=golden, corpus=corpus,
                               manual=manual or {}, baseline_gap=baseline_gap)


def _age_days(text: Any) -> Optional[int]:
    """证据生成距今多少天（前端用来提示「这份回归是上周跑的」）。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return (datetime.now() - datetime.strptime(raw[:19], fmt)).days
        except ValueError:
            continue
    return None


def source_status() -> Dict[str, Any]:
    """证据来源状态：路径、是否存在、生成时间、距今几天。

    **这一屏比卡点结论更该被看见**：拿一份一个月前的回归结果当今天的发布依据，
    结论再漂亮也是假的。所以时间必须跟着结论一起露出来。
    """
    out = out_dir()
    items_path = out / "regression_items.json"
    corpus_path = out / "corpus.json"
    items = _read_json(items_path) or {}
    corpus = _read_json(corpus_path) or {}
    db = eval_db_path()
    return {
        "regression": {
            "path": str(items_path),
            "exists": items_path.exists(),
            "generated_at": items.get("generated_at"),
            "age_days": _age_days(items.get("generated_at")),
            "mode": items.get("mode"),
            "count": items.get("count"),
        },
        "corpus": {
            "path": str(corpus_path),
            "exists": corpus_path.exists(),
            "generated_at": corpus.get("generated_at"),
            "age_days": _age_days(corpus.get("generated_at")),
            "verdict": corpus.get("verdict"),
            "files": corpus.get("files"),
        },
        "eval_db": {"path": str(db), "exists": db.exists()},
    }


def _pack(run: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """把快照整理成接口返回结构（去掉 facts 里的原始长文本，只留判定需要的）。"""
    if not run:
        return None
    facts = run.get("facts") or {}
    results = run.get("results") or []
    agg = gates.aggregate_gates(results) if results else {}
    return {
        "run_id": run.get("run_id"),
        "created_at": run.get("created_at"),
        "decision": run.get("decision"),
        "passed": run.get("passed"),
        "failed": run.get("failed"),
        "insufficient": run.get("insufficient"),
        "supersedes": run.get("supersedes"),
        "signed_by": run.get("signed_by"),
        "signed_at": run.get("signed_at"),
        "sample_size": run.get("sample_size"),
        "conclusion": run.get("conclusion"),
        "notes": run.get("notes"),
        "results": results,
        "summary": agg,
        "facts": {
            "generated_at": facts.get("generated_at"),
            "golden": facts.get("golden") or {},
            "corpus": facts.get("corpus") or {},
            "domain": facts.get("domain") or {},
            "gap": facts.get("gap") or {},
            "manual": facts.get("manual") or {},
        },
    }


def overview(limit: int = 12) -> Dict[str, Any]:
    """`GET /api/gov/gates`：定义 + 最近快照 + 历史 + 证据状态。"""
    db = eval_db_path()
    latest = _pack(gates.latest_gate_run(db))
    history = gates.list_gate_runs(db, limit=limit)
    for row in history:
        row.pop("notes", None)
    return {
        "metric_source": METRIC_SOURCE,
        "gates": GATE_DEFS,
        "equipment_codes": EQUIPMENT_CODES,
        "manual_range": {"min": MANUAL_MIN, "max": MANUAL_MAX},
        "latest": latest,
        "history": history,
        "sources": source_status(),
        "evaluated": latest is not None,
    }


def evaluate(manual: Optional[Dict[str, Any]] = None,
             baseline_gap: Optional[float] = None,
             note: Optional[str] = None) -> Dict[str, Any]:
    """读已有证据重算七条并落快照（不跑回归、不扫语料）。

    人工签核从「最近快照」继承：页面上先评估、再签核，签核后调 `signoff()`；
    这里的 `manual` 参数留给 CLI 或脚本注入，正常流程不用。
    """
    db = eval_db_path()
    previous = gates.latest_gate_run(db)
    if manual is None:
        manual = ((previous or {}).get("facts") or {}).get("manual") or {}
    facts = collect_evidence(manual=manual, baseline_gap=baseline_gap)
    results = gates.evaluate_gates(facts)
    agg = gates.aggregate_gates(results)
    run_id = gates.store_gate_run(db, facts, results, agg, manual=manual,
                                  supersedes=(previous or {}).get("run_id"), notes=note)
    return {"run_id": run_id, "facts": facts, "results": results, "summary": agg}


def signoff(sample_size: Any, conclusion: Any, reviewer: Any, note: Any = None) -> Dict[str, Any]:
    """人工抽样签核：补第 7 条卡点后生成新快照。

    只做**类型与必填**校验；「10~15 条」这条业务规则由 `evaluate_gates()` 判
    （不在 10~15 会给 `insufficient` 而不是 400）——判定规则只有一处。
    """
    size = int(sample_size or 0)
    if size <= 0:
        raise ValueError("sample_size 必须是正整数（报告要求抽 10~15 条）")
    verdict = str(conclusion or "").strip()
    if not verdict:
        raise ValueError("conclusion 不能为空（pass / fail）")
    who = str(reviewer or "").strip()
    if not who:
        raise ValueError("reviewer 不能为空（签核要留人名）")

    manual = {
        "sample_size": size,
        "conclusion": verdict,
        "reviewer": who,
        "reviewed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "note": str(note or "").strip(),
    }
    db = eval_db_path()
    previous = gates.latest_gate_run(db)
    # 以最近快照的证据为基础，只替换人工签核那一块；不重读回归/语料文件，
    # 避免「签核时顺手换了另一份证据」——签核是对某一次评估的确认，不是重新评估。
    facts = ((previous or {}).get("facts") or {}) if previous else collect_evidence()
    facts = json.loads(json.dumps(facts, ensure_ascii=False))  # 深拷贝，不改库里的快照
    facts["manual"] = manual
    results = gates.evaluate_gates(facts)
    agg = gates.aggregate_gates(results)
    run_id = gates.store_gate_run(db, facts, results, agg, manual=manual,
                                  supersedes=(previous or {}).get("run_id"),
                                  notes=str(note or "").strip() or None)
    return {"run_id": run_id, "results": results, "summary": agg, "manual": manual}
