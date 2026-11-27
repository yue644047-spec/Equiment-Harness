"""Q6 知识缺口率 · 批次对比工具（v2.0 六期 ②）。

Q6 口径（`docs/11` §7 表 18、`docs/01` §6.2）：
  * **知识缺口率 gap_rate = knowledge_gap=true 的会话数 / 总会话数**，目标 **≤ 10%**；
  * Q6 的验收方式是「**不高于上一批次**」——所以要一批一批地记，跟上一批比；
  * 比率类指标给 95% 置信区间；两批之间用两比例 z 检验（`docs/01` §12.4 场景二，|z|>1.96 即差异显著）。

批次怎么定：`--since/--until`（ISO 时间）或 `--last-days N`；不指定就把现有全部数据当一批。
每跑一批，报告落 `reports/q6-batch-<时间>/`，同时**追加**到批次台账
`reports/q6-batches.json`（下一批的「上一批次」就从台账里取最新一条）。

数据源（`--source`）：
  * `eval`（默认）：评测服务的评价事实表 `evaluations.knowledge_gap`；
  * `product`：产品库 `messages.no_hit`（未命中即视为知识缺口，`docs/16` ADR-D25 口径）。

自测：`python tools/check_q6_gap.py --selftest`（合成数据验算 gap_rate / 批次对比 / z 检验）。
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _shared_stats import iso_now, rate_stats, rel, stamp, write_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "deploy" / "d3000" / "reports"
LEDGER_NAME = "q6-batches.json"
EVAL_DBS = [ROOT / "eval_service" / "data" / "eval_live.db",
            ROOT / "eval_service" / "data" / "eval.db",
            ROOT / "eval_service" / "data" / "demo.db"]
PRODUCT_DB = ROOT / "platform" / "data" / "equipment.db"
TARGET_GAP_PCT = 10.0   # `docs/01` §6.3 知识缺口率目标 ≤ 10%


def pick_db(source: str, explicit: str = "") -> Path:
    if explicit:
        return Path(explicit)
    if source == "product":
        return PRODUCT_DB
    for candidate in EVAL_DBS:
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return EVAL_DBS[-1]


def load_rows(db: Path, source: str) -> List[Dict[str, Any]]:
    uri = "file:%s?mode=ro" % str(db).replace("\\", "/")
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        if source == "product":
            sql = ("select m.id as message_id, m.no_hit as knowledge_gap, m.created_at "
                   "from messages m where m.role = 'assistant' and m.obj_fa is not null")
        else:
            sql = ("select message_id, knowledge_gap, created_at, source, blame, defect_type "
                   "from evaluations")
        return [dict(row) for row in conn.execute(sql)]
    finally:
        conn.close()


def parse_time(text: str) -> Optional[float]:
    text = (text or "").strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern).timestamp()
        except ValueError:
            continue
    return None


def row_epoch(row: Dict[str, Any]) -> Optional[float]:
    value = row.get("created_at")
    if isinstance(value, (int, float)):
        return float(value)
    return parse_time(str(value or ""))


def two_proportion_z(success1: int, total1: int, success2: int, total2: int) -> Dict[str, Any]:
    """两比例 z 检验（`docs/01` §12.4 场景二）。1 = 本批，2 = 上一批。"""
    if total1 <= 0 or total2 <= 0:
        return {"z": None, "significant": None, "note": "样本不足，无法做显著性检验"}
    p1, p2 = success1 / total1, success2 / total2
    pooled = (success1 + success2) / (total1 + total2)
    denominator = math.sqrt(pooled * (1 - pooled) * (1 / total1 + 1 / total2))
    if denominator == 0:
        return {"z": 0.0, "significant": False, "note": "两批缺口率相同"}
    z = (p1 - p2) / denominator
    return {"z": z, "significant": abs(z) > 1.96,
            "note": "差异显著（|z|>1.96）" if abs(z) > 1.96 else "差异不显著"}


def summarize_batch(rows: List[Dict[str, Any]], label: str, since: str, until: str) -> Dict[str, Any]:
    total = len(rows)
    gaps = len([row for row in rows if row.get("knowledge_gap")])
    stats = rate_stats(gaps, total)
    return {
        "batch": label,
        "since": since,
        "until": until,
        "total": total,
        "gaps": gaps,
        "gap_rate_pct": stats["rate_pct"],
        "ci95_low_pct": stats["ci95_low_pct"],
        "ci95_high_pct": stats["ci95_high_pct"],
        "small_sample": stats["small_sample"],
        "note": stats["note"],
        "target_pct": TARGET_GAP_PCT,
        "target_pass": None if stats["rate_pct"] is None else stats["rate_pct"] <= TARGET_GAP_PCT,
        "created_at": iso_now(),
    }


def load_ledger(out_dir: Path) -> List[Dict[str, Any]]:
    path = out_dir / LEDGER_NAME
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def render_md(current: Dict[str, Any], previous: Optional[Dict[str, Any]], compare: Dict[str, Any],
              db: Path, source: str) -> str:
    lines = ["# Q6 知识缺口率 · 批次对比", "",
             "| 项 | 内容 |", "| --- | --- |",
             "| 生成时间 | %s |" % iso_now(),
             "| 数据源 | `%s`（%s） |" % (rel(db, ROOT), "评价事实表 knowledge_gap" if source == "eval"
                                          else "产品库 no_hit"),
             "| 本批次 | %s（%s ~ %s） |" % (current["batch"], current["since"] or "起点",
                                          current["until"] or "现在"),
             "| 样本量 | %d（缺口 %d） |" % (current["total"], current["gaps"]),
             ""]
    lines += ["## 1 本批次结果", "",
              "| 指标 | 实测 | 目标 | 95% CI | 判定 |", "| --- | --- | --- | --- | --- |",
              "| 知识缺口率 gap_rate | %s | ≤ %g%% | %s ~ %s%% | %s |" % (
                  "%.1f%%" % current["gap_rate_pct"] if current["gap_rate_pct"] is not None else "—",
                  TARGET_GAP_PCT,
                  "%.1f" % current["ci95_low_pct"] if current["ci95_low_pct"] is not None else "—",
                  "%.1f" % current["ci95_high_pct"] if current["ci95_high_pct"] is not None else "—",
                  "达标" if current["target_pass"] else ("不达标" if current["target_pass"] is False else "未验证")),
              ""]
    if current.get("note"):
        lines += ["> %s" % current["note"], ""]
    lines += ["## 2 与上一批次对比", ""]
    if not previous:
        lines += ["**没有上一批次记录**（本批是台账里的第一批）。Q6 的验收判据是「不高于上一批次」，"
                  "所以下一批跑完才能给出对比结论。", ""]
    else:
        delta = (current["gap_rate_pct"] or 0) - (previous["gap_rate_pct"] or 0)
        not_higher = None if current["gap_rate_pct"] is None or previous["gap_rate_pct"] is None \
            else current["gap_rate_pct"] <= previous["gap_rate_pct"]
        lines += ["| 项 | 上一批次 | 本批次 | 变化 |", "| --- | --- | --- | --- |",
                  "| 批次 | %s | %s | — |" % (previous["batch"], current["batch"]),
                  "| 缺口率 | %s | %s | %s |" % (
                      "%.1f%%" % (previous["gap_rate_pct"] or 0.0),
                      "%.1f%%" % (current["gap_rate_pct"] or 0.0),
                      "%+.1f 个百分点" % delta),
                  "", "**Q6 判定**：%s（本批 %s 上一批）；两比例 z 检验 z = %s，%s" % (
                      "不高于上一批次，通过" if not_higher else ("高于上一批次，不通过"
                                                            if not_higher is False else "未验证"),
                      "≤" if not_higher else ">",
                      "—" if compare.get("z") is None else "%.3f" % compare["z"],
                      compare.get("note") or ""), ""]
    lines += ["## 3 口径与处置", "",
              "- 缺口率口径：`docs/01` §6.2（knowledge_gap 判定 G1~G5）；指标定义与目标见 §6.3（≤ 10%）；",
              "- Q6 验收判据：**不高于上一批次**（`docs/11` §7 表 18）；",
              "- 缺口清单驱动资料补全，纳入双周批次（`docs/03` 闭环 SOP）；",
              "- 本报告只做取证与判定，**不改口径**；阈值/维度有变必须先改 `docs/01` 并登记 `docs/16`。", ""]
    return "\n".join(lines) + "\n"


def cmd_run(args: argparse.Namespace) -> int:
    db = pick_db(args.source, args.db)
    if not db.exists():
        print("[FATAL] 评价事实表不存在：%s" % db)
        return 2
    rows = load_rows(db, args.source)
    if not rows:
        print("[FATAL] 没有可统计的评价记录：%s" % db)
        return 2
    since_epoch = parse_time(args.since)
    until_epoch = parse_time(args.until)
    if args.last_days:
        until_epoch = until_epoch or time.time()
        since_epoch = until_epoch - args.last_days * 86400
    picked = []
    for row in rows:
        epoch = row_epoch(row)
        if since_epoch is not None and (epoch is None or epoch < since_epoch):
            continue
        if until_epoch is not None and (epoch is None or epoch > until_epoch):
            continue
        picked.append(row)
    label = args.batch or ("batch-" + stamp())
    current = summarize_batch(picked, label, args.since, args.until)
    safe_label = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in label)[:40]
    out_dir = Path(args.out) / ("q6-batch-%s-%s" % (stamp(), safe_label))
    out_dir.mkdir(parents=True, exist_ok=True)

    ledger_dir = Path(args.out)
    ledger = load_ledger(ledger_dir)
    previous = ledger[-1] if ledger else None
    compare = two_proportion_z(current["gaps"], current["total"],
                               (previous or {}).get("gaps", 0), (previous or {}).get("total", 0)) \
        if previous else {"z": None, "significant": None, "note": "无上一批次"}
    md = render_md(current, previous, compare, db, args.source)
    (out_dir / "q6-batch.md").write_text(md, encoding="utf-8")
    write_json(out_dir / "q6-batch.json", {"current": current, "previous": previous, "compare": compare})

    if ledger and ledger[-1].get("batch") == label:
        ledger[-1] = current          # 同一批次重跑：覆盖而不是堆重复行
    else:
        ledger.append(current)
    write_json(ledger_dir / LEDGER_NAME, ledger)
    print(md)
    print("归档：%s" % out_dir)
    print("批次台账：%s（现有 %d 批）" % (ledger_dir / LEDGER_NAME, len(ledger)))
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    rows = [{"knowledge_gap": 1, "created_at": 100}] * 3 + [{"knowledge_gap": 0, "created_at": 200}] * 17
    current = summarize_batch(rows, "b2", "", "")
    expect(current["total"] == 20 and current["gaps"] == 3, "批次统计应为 3/20")
    expect(abs(current["gap_rate_pct"] - 15.0) < 1e-9, "缺口率应为 15%%（实测 %s）" % current["gap_rate_pct"])
    expect(current["target_pass"] is False, "15% 应判不达标（>10%）")
    expect(current["small_sample"] is True, "n=20 应标注样本不足")

    ok = summarize_batch([{"knowledge_gap": 1}] + [{"knowledge_gap": 0}] * 19, "b3", "", "")
    expect(ok["target_pass"] is True, "5% 应判达标")

    # 不高于上一批次：15% → 5% 通过；5% → 15% 不通过
    z = two_proportion_z(2, 20, 6, 20)
    expect(z["z"] is not None and abs(z["z"]) > 0, "z 检验应给出非零 z")
    expect(abs(z["z"] - (-1.6)) < 0.05, "两比例 z 应约 -1.60（实测 %.3f）" % z["z"])
    expect(z["significant"] is False, "|z|<1.96 应判差异不显著")
    z2 = two_proportion_z(0, 100, 30, 100)
    expect(z2["significant"] is True, "0/100 vs 30/100 应判差异显著")
    expect(two_proportion_z(0, 0, 5, 10)["z"] is None, "无样本时应返回 z=None")

    # 时间过滤与台账
    import tempfile
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        filtered = [row for row in rows if (row_epoch(row) or 0) >= 150]
        expect(len(filtered) == 17, "时间过滤应只剩 17 条（实测 %d）" % len(filtered))
        expect(row_epoch({"created_at": "2026-10-09T02:00:00"}) is not None, "ISO 时间应可解析")
        expect(row_epoch({"created_at": "不是时间"}) is None, "非法时间应返回 None")
        ledger = load_ledger(tmp)
        expect(ledger == [], "空目录台账应为空")
        write_json(tmp / LEDGER_NAME, [current, ok])
        ledger = load_ledger(tmp)
        expect(len(ledger) == 2 and ledger[-1]["batch"] == "b3", "台账应可读回且最后一批为 b3")
        (tmp / LEDGER_NAME).write_text("{坏台账}", encoding="utf-8")
        expect(load_ledger(tmp) == [], "坏台账应返回空而不是崩")

    md = render_md(ok, current, {"z": -1.6, "significant": False, "note": "差异不显著"}, Path("x.db"), "eval")
    expect("Q6 判定" in md and "不高于上一批次，通过" in md, "5%% 对 15%% 应判通过")
    md_bad = render_md(current, ok, {"z": 1.6, "significant": False, "note": "差异不显著"}, Path("x.db"), "eval")
    expect("高于上一批次，不通过" in md_bad, "15%% 对 5%% 应判不通过")
    md2 = render_md(current, None, {"z": None, "significant": None, "note": "无上一批次"}, Path("x.db"), "eval")
    expect("没有上一批次记录" in md2, "首批报告应说明没有上一批次")

    for label in failures:
        print("  [FAIL] " + label)
    print("Q6 批次对比自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Q6 知识缺口率 · 批次对比（≤10% 且不高于上一批次）")
    parser.add_argument("--batch", default="", help="批次标签（默认 batch-<时间>）")
    parser.add_argument("--since", default="", help="批次起点（ISO，含）")
    parser.add_argument("--until", default="", help="批次终点（ISO，含）")
    parser.add_argument("--last-days", dest="last_days", type=float, default=0.0,
                        help="最近 N 天作为一批")
    parser.add_argument("--source", default="eval", choices=["eval", "product"], help="数据源")
    parser.add_argument("--db", default="", help="指定评价事实表路径")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="报告与台账目录")
    parser.add_argument("--selftest", action="store_true", help="算法自测（不依赖数据库）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    return cmd_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
