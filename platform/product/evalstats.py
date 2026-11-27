"""评价与治理口径的唯一入口（ADR-D84）：只做字段映射与汇总，算法在 `eval_service.metrics`。

三条纪律（写进代码，避免又长出第二套数）：

1. **权重、四档阈值、红线顺序、DQI 公式一律不在这里出现**——`derive()` / `aggregate()` /
   `dqi_from_counts()` / `wilson_interval()` 全部 import 共享包。抄一遍必然漂移：改了一处，
   另一处不知道，于是同一指标在「问答评价」和「质量治理」两页显示出两个值。
2. **三类样本不进分母，必须单列**：`no_hit=1`（本次没检索到资料，客观三项不适用）、
   客观三项缺项（自动判分未完成）、主观缺项（SSI 按已填项算，不补默认值）。
   前两类不进任何均值与占比——`csi=None` 时 `decide_verdict` 返回「不合格」，
   混进四档会让不合格占比凭空变高。
3. **每条问答只算一次 CSI**：看板、记分卡、月报都拿这同一个结果，不再各算一遍。
4. **周期与告警线也只许转发**（ADR-D85）：`period_start()` / `filter_by_period()` /
   `ALERT_LINES` / `evaluate_alerts()` 全部来自共享包；产品侧不许出现 3.5 / 0.10 / 0 这类
   告警阈值字面量，也不许另写一套「近 7 天」。

字段映射（产品库 → 评测服务口径）：
    `us_satisfaction` → `user_score`（US 满意度）
    `us_usefulness`   → `usefulness`（UF 有用性）
    `us_experience`   → `experience`（EX 体验感）
    `obj_fa`          → `factual_accuracy`（FA 事实准确性）
    `obj_kc`          → `knowledge_completeness`（KC 知识完备性）
    `obj_re`          → `relevance`（RE 相关性）
    `obj_cl`          → `clarity`（诊断项，不进 CSI）
    `gap_json` 非空   → `knowledge_gap=True`（已登记覆盖缺口）
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

#: 仓库根（`platform/product/evalstats.py` → platform → 仓库根）
_REPO = Path(__file__).resolve().parents[2]
# 追加而不是插到最前：仓库根下有 `platform/` 目录，若放在 sys.path[0] 会遮蔽标准库 `platform`
# （`server.py` 里有 `import platform as _platform`），追加则只在标准库与 site-packages 之后兜底。
if str(_REPO) not in sys.path:
    sys.path.append(str(_REPO))

from eval_service import metrics as shared  # noqa: E402

#: 供调用方直接使用的共享口径符号（不在本模块重新定义，只是转发）
SEV_WEIGHT = shared.SEV_WEIGHT
MIN_SAMPLES = shared.MIN_SAMPLES
wilson_interval = shared.wilson_interval
weighted_defects = shared.weighted_defects
defect_density = shared.defect_density
dqi_from_counts = shared.dqi_from_counts

#: 日报三条告警线（ADR-D85）：阈值 3.5 / 10% / P0=0 只在 `metrics.ALERT_LINES` 里出现一次
ALERT_LINES = shared.ALERT_LINES
evaluate_alerts = shared.evaluate_alerts
aggregate_alerts = shared.aggregate_alerts
period_start = shared.period_start

#: 口径出处（写进接口响应，现场被问「这个数怎么算的」时能直接指到文件）
METRIC_SOURCE = "eval_service.metrics"

#: 兼容键用的维度名映射（旧前端/旧报表按这三个分组读）
_SUBJECTIVE_KEYS = (("satisfaction", "user_score"), ("usefulness", "usefulness"),
                    ("experience", "experience"))
_OBJECTIVE_KEYS = (("fa", "factual_accuracy"), ("kc", "knowledge_completeness"),
                   ("re", "relevance"))
_DIAGNOSTIC_KEYS = (("cl", "clarity"),)


def _resources(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """取一条消息的引用片段列表（已解析则直接返回，字符串则解析，坏 JSON 当空）。"""
    raw = item.get("resources")
    if isinstance(raw, list):
        return [entry for entry in raw if isinstance(entry, dict)]
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [entry for entry in parsed if isinstance(entry, dict)] if isinstance(parsed, list) else []


def _gaps(item: Dict[str, Any]) -> List[Dict[str, Any]]:
    """取覆盖缺口：优先用 store 已解析的，其次解析 `gap_json`。"""
    gaps = item.get("gaps")
    if isinstance(gaps, list):
        return gaps
    try:
        parsed = json.loads(item.get("gap_json") or "[]")
    except (TypeError, ValueError):
        return []
    return parsed if isinstance(parsed, list) else []


def _to_int(value: Any) -> Optional[int]:
    """把库里的整数分转成 int（空/非数字一律 None，不补默认值）。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _epoch(value: Any) -> int:
    """把库里的时间列换算成 Unix 秒（周期过滤用）。

    产品库 `messages.created_at` 是 `YYYY-MM-DD HH:MM:SS` 文本；不是这个形状就返回 0，
    由调用方决定怎么处理（宁可漏一条，也不猜一个时间）。
    """
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip().replace("T", " ")
    if not text:
        return 0
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(text[:19] if fmt != "%Y-%m-%d" else text[:10], fmt)
                       .replace(tzinfo=None).timestamp())
        except ValueError:
            continue
    return 0


def build_rows(messages: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把产品库的问答行映射成评测服务的评价行，并派生 SSI / OSI / CSI / verdict / badcase。

    :param messages: `Store.assistant_eval_rows()` 的结果（assistant 消息 + 评价字段 + 引用片段）
    :return: 每条问答一行；`judged=True` 表示该条 CSI 可计算（只有这些进汇总的分母）
    """
    rows: List[Dict[str, Any]] = []
    for item in messages:
        gaps = _gaps(item)
        no_hit = bool(item.get("no_hit"))
        row: Dict[str, Any] = {
            "message_id": item.get("id") or item.get("message_id") or "",
            "conversation_id": item.get("conversation_id") or "",
            "created_at": item.get("created_at") or "",
            # 周期过滤只认这个字段（`metrics.filter_by_period` 要的是 Unix 秒）
            "msg_epoch": _epoch(item.get("created_at")),
            "no_hit": no_hit,
            "knowledge_gap": bool(gaps),
            "resources": _resources(item),
            "objective_source": item.get("obj_source") or "",
            # 原始分（derive 会做归一化，缺项保持 None，不补默认值）
            "user_score": _to_int(item.get("us_satisfaction")),
            # 用户原始评分单独留一份：`derive` 会把 `user_score` 归一成数值，
            # 而分级（P1 的 dislike）要看原值（评测服务行的同名字段就是这个用途）
            "user_score_raw": _to_int(item.get("us_satisfaction")),
            "usefulness": _to_int(item.get("us_usefulness")),
            "experience": _to_int(item.get("us_experience")),
            "factual_accuracy": _to_int(item.get("obj_fa")),
            "knowledge_completeness": _to_int(item.get("obj_kc")),
            "relevance": _to_int(item.get("obj_re")),
            "clarity": _to_int(item.get("obj_cl")),
        }
        row.update(shared.derive(
            row["factual_accuracy"], row["knowledge_completeness"], row["relevance"],
            row["clarity"], row["knowledge_gap"], row["user_score"],
            usefulness=row["usefulness"], experience=row["experience"],
        ))
        # no_hit 的行即使被人工覆盖了客观分，也不进分母（文档里写明了，代码里照做）
        row["judged"] = (not no_hit) and row.get("csi") is not None
        # badcase 的 P0/P1/P2 分级也走共享实现：**不算这一列，第三条告警线 P0 永远不会命中**
        # （`aggregate()` 的 `severity_distribution` 只统计 `severity` 非空的行）。
        # 只给 badcase 分级——`severity_of` 本身不看 badcase 标记，直接全量调用会把
        # 「KC<=3 但没被判定为 badcase」的行也算成 P2，P2 计数会虚高。
        row["severity"] = shared.severity_of(row) if row.get("badcase") else None
        rows.append(row)
    return rows


def filter_messages(messages: Iterable[Dict[str, Any]], period: Optional[str]) -> List[Dict[str, Any]]:
    """按周期筛原始问答行（给记分卡这类「先按周期定样本、再归集」的调用方用）。

    :param period: `day` / `week` / `month` / `all`；未知取值抛 `ValueError`（由接口翻成 400）
    """
    items = list(messages)
    if not period:
        return items
    start = shared.period_start(period)
    if start is None:
        return items
    return [item for item in items if _epoch(item.get("created_at")) >= start]


def summary(messages: Iterable[Dict[str, Any]], period: Optional[str] = None) -> Dict[str, Any]:
    """看板与月报的唯一汇总入口：CSI / 四档 / badcase / 维度均值 + 日报告警线。

    :param messages: `Store.assistant_eval_rows()` 的结果
    :param period: `day` / `week` / `month` / `all`（滚动窗口，换算在 `metrics.period_start`）；
                   不传等价 `all`。未知取值由 `metrics.period_start` 抛 `ValueError`，
                   接口层翻成 400 `param_invalid`（不静默当 all）。
    :return: 含 `total` / `no_hit` / `unjudged` / `scored` 与 aggregate 的完整结果；
             另给 `subjected` / `objective` / `diagnostic` 三个兼容键（值同出自这份汇总），
             以及 `alerts`（三条告警线判定）与 `alert_summary`（命中/正常/样本不足计数）。
    """
    rows = build_rows(messages)
    # 周期过滤走共享实现（ADR-D85）：产品侧不另写一套「近 7 天」的算法
    rows = shared.filter_by_period(rows, period, ts_key="msg_epoch")
    total = len(rows)
    no_hit = sum(1 for row in rows if row["no_hit"])
    judged = [row for row in rows if row["judged"]]
    unjudged = total - no_hit - len(judged)
    stats = shared.aggregate(judged)
    means = stats.get("dimension_means") or {}

    def pick(pairs) -> Dict[str, Any]:
        return {alias: means.get(key) for alias, key in pairs}

    result: Dict[str, Any] = {
        "metric_source": METRIC_SOURCE,
        # 样本口径：分母只算「可算 CSI」的问答，其余三类单列（见模块头第 2 条）
        "total": total,
        "no_hit": no_hit,
        "unjudged": unjudged,
        "scored": len(judged),
        "reviewed": sum(1 for row in rows if row["objective_source"] == "human"),
        # 兼容键（旧前端按这两个分组读，值不再来自 SQL AVG）
        "subjected": pick(_SUBJECTIVE_KEYS),
        "objective": pick(_OBJECTIVE_KEYS),
        "diagnostic": pick(_DIAGNOSTIC_KEYS),
        "dimension_means": means,
    }
    for key in ("csi", "ssi", "osi", "csi_mode_distribution", "verdict_distribution",
                "verdict_ratio", "pass_rate_35", "pass_rate_42", "badcase_count",
                "badcase_rate", "knowledge_gap_rate", "user_score", "domain",
                "severity_distribution"):
        result[key] = stats.get(key)

    # 日报告警线（报告表 78 / ADR-D85）：三条线的判定只调共享实现，产品侧不算阈值
    alerts = shared.evaluate_alerts(stats)
    result["alerts"] = alerts
    result["alert_summary"] = shared.aggregate_alerts(alerts)
    result["period"] = str(period or "all").strip().lower() or "all"
    start = shared.period_start(period)
    result["period_start"] = (
        datetime.fromtimestamp(start).strftime("%Y-%m-%d %H:%M:%S") if start else None
    )
    return result


def doc_stats(messages: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """按资料归集探针数与 CSI 均值（DQI 的分母）。

    **探针 = 引用该资料的已判分问答条数**，不是缺陷数、也不是切片数（ADR-D84 第③条）。
    键同时放 `document_id` 与文档名：产品库文档有稳定 id，人工标注的缺陷却只带文档名，
    两边各用各的键，查的时候先 id 后名字兜底。

    :return: `{key: {"probes": 次数, "csi": […], "csi_mean": 均值}}`
    """
    out: Dict[str, Dict[str, Any]] = {}
    for row in build_rows(messages):
        if not row["judged"]:
            continue
        keys = set()
        for chunk in row["resources"]:
            doc_id = str(chunk.get("document_id") or "").strip()
            doc_name = str(chunk.get("document_name") or "").strip()
            if doc_id:
                keys.add(doc_id)
            if doc_name:
                keys.add(doc_name)
        for key in keys:
            slot = out.setdefault(key, {"probes": 0, "csi": []})
            slot["probes"] += 1
            slot["csi"].append(row["csi"])
    for slot in out.values():
        values = slot["csi"]
        slot["csi_mean"] = round(sum(values) / len(values), 2) if values else None
    return out
