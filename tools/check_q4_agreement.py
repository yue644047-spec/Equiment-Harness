"""Q4 自动评分可信度 · 人工抽检一致率工具（v2.0 六期 ②）。

Q4 口径（`docs/11` §7 表 18、`docs/01` §10.4 / §12.3、`docs/03` 第 6 节）：
  * 每天/每月抽 **30 条**已评分问答，人工独立打分，与机器打分比对；
  * **完全一致率 ≥ 70%**（各维度分数完全相同）；
  * **相邻一致率 ≥ 95%**（各维度分数差 ≤ 1）；
  * **事实准确性维度一致率 ≥ 85%**（单独统计）；
  * 样本量 < 100 时必须标注「样本不足，仅供参考」。

两段式用法（工具只负责"抽样 + 算数"，**不代替人工打分**）：
  1) 抽样：`python tools/check_q4_agreement.py --sample 30`
     → 生成 `q4-sample-<时间>.csv`（机器分已填好，人工分留空）+ 同名 `.md` 说明；
     人工用 Excel 打开 CSV，把 5 列人工分补齐（不涉及的维度可留空）。
  2) 算数：`python tools/check_q4_agreement.py --score <填好的.csv>`
     → 输出完全一致率 / 相邻一致率 / 逐维度一致率 / FA 专项 + 95% 置信区间 + 达标判定。

数据源（`--source`）：
  * `eval`（默认）：评测服务的评价事实表 `evaluations`（judge 输出，字段最全）；
  * `product`：产品库 `messages` 的客观三项（obj_fa / obj_kc / obj_cl）。

自测：`python tools/check_q4_agreement.py --selftest`（不依赖数据库，用合成样本验算公式）。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _shared_stats import iso_now, rate_stats, rel, stamp, write_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "deploy" / "d3000" / "reports"
EVAL_DBS = [ROOT / "eval_service" / "data" / "eval_live.db",
            ROOT / "eval_service" / "data" / "eval.db",
            ROOT / "eval_service" / "data" / "demo.db"]
PRODUCT_DB = ROOT / "platform" / "data" / "equipment.db"

# 维度简称 → 中文名（与 `docs/01` 3.3 维度总表一致）
DIMENSIONS = [
    ("FA", "事实准确性", "factual_accuracy"),
    ("KC", "知识完整性", "knowledge_completeness"),
    ("SC", "安全合规性", "safety_compliance"),
    ("VC", "版本时效性", "version_currency"),
    ("TN", "术语规范性", "terminology_norm"),
]
PRODUCT_MAP = [("FA", "事实准确性", "obj_fa"), ("KC", "知识完整性", "obj_kc"),
               ("CL", "表述清晰性", "obj_cl")]
THRESHOLD_FULL = 70.0     # 完全一致率 ≥ 70%
THRESHOLD_NEAR = 95.0     # 相邻一致率 ≥ 95%
THRESHOLD_FACT = 85.0     # 事实准确性维度一致率 ≥ 85%


def pick_db(source: str, explicit: str = "") -> Path:
    if explicit:
        return Path(explicit)
    if source == "product":
        return PRODUCT_DB
    for candidate in EVAL_DBS:
        if candidate.exists() and candidate.stat().st_size > 0:
            return candidate
    return EVAL_DBS[-1]


def query_rows(db: Path, source: str, where: str = "", params: Tuple[Any, ...] = ()) -> List[Dict[str, Any]]:
    """只读打开（`mode=ro`）——抽样与算数都不许改评价数据。"""
    uri = "file:%s?mode=ro" % str(db).replace("\\", "/")
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        if source == "product":
            sql = ("select m.id as message_id, m.content as answer, m.obj_fa, m.obj_kc, m.obj_cl, "
                   "m.created_at, (select content from messages q where q.conversation_id = m.conversation_id "
                   "and q.role = 'user' order by q.created_at limit 1) as question "
                   "from messages m where m.role = 'assistant' and m.obj_fa is not null ")
            sql += where + " order by m.created_at desc"
        else:
            sql = ("select message_id, question, answer, factual_accuracy, knowledge_completeness, "
                   "safety_compliance, version_currency, terminology_norm, csi, verdict, source, "
                   "created_at from evaluations where 1=1 ")
            sql += where + " order by created_at desc"
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def machine_scores(row: Dict[str, Any], source: str) -> Dict[str, Optional[int]]:
    mapping = PRODUCT_MAP if source == "product" else DIMENSIONS
    out: Dict[str, Optional[int]] = {}
    for short, _label, column in mapping:
        value = row.get(column)
        out[short] = int(value) if isinstance(value, (int, float)) else None
    return out


def dimension_labels(source: str) -> List[Tuple[str, str]]:
    return [(short, label) for short, label, _column in (PRODUCT_MAP if source == "product" else DIMENSIONS)]


# ----------------------------------------------------------------- 抽样

def cmd_sample(args: argparse.Namespace) -> int:
    db = pick_db(args.source, args.db)
    if not db.exists():
        print("[FATAL] 评价事实表不存在：%s" % db)
        return 2
    rows = query_rows(db, args.source, where=("and m.obj_fa is not null " if args.source == "product" else ""))
    if not rows:
        print("[FATAL] 评价事实表里没有可抽样的记录：%s（先跑一次评价）" % db)
        return 2
    print("评价事实表：%s（可抽样 %d 条）" % (db, len(rows)))
    rng = random.Random(args.seed) if args.seed is not None else random.Random()
    picked = rows if args.sample >= len(rows) else rng.sample(rows, args.sample)
    picked = sorted(picked, key=lambda item: str(item.get("created_at") or ""), reverse=True)

    dims = dimension_labels(args.source)
    out_dir = Path(args.out) / ("q4-sample-" + stamp())
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "q4-sample.csv"
    header = ["序号", "message_id", "question"]
    header += ["机器_" + short for short, _ in dims]
    header += ["人工_" + short for short, _ in dims]
    header += ["人工_标注", "人工_备注"]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    for index, row in enumerate(picked, 1):
        scores = machine_scores(row, args.source)
        line = [index, row.get("message_id") or "", (row.get("question") or "")[:120]]
        line += ["" if scores.get(short) is None else scores[short] for short, _ in dims]
        line += ["" for _ in dims]
        line += ["", ""]
        writer.writerow(line)
    # utf-8-sig：Excel 直接双击打开不乱码
    csv_path.write_text(buffer.getvalue(), encoding="utf-8-sig")

    md = ["# Q4 一致率抽检表（人工打分用）", "",
          "| 项 | 内容 |", "| --- | --- |",
          "| 生成时间 | %s |" % iso_now(),
          "| 评价事实表 | `%s` |" % rel(db, ROOT),
          "| 抽样条数 | %d（目标 30 条，`docs/11` 表 18 Q4） |" % len(picked),
          "| 抽样方式 | %s |" % ("固定种子 seed=%s" % args.seed if args.seed is not None else "随机"),
          "| 填表文件 | `%s` |" % csv_path.name,
          "",
          "## 怎么填", "",
          "1. 用 Excel 打开同目录 `%s`；" % csv_path.name,
          "2. 逐条**独立**给人工分（1~5；不涉及的维度留空即可）到 `人工_XX` 五列；",
          "3. 存回 CSV（保持列名不变），执行：", "",
          "```",
          "python tools/check_q4_agreement.py --score %s" % str(csv_path),
          "```", "",
          "## 口径（`docs/01` §12.3 / `docs/03` 第 6 节）", "",
          "- 完全一致率 ≥ **70%%**：参与比较的维度**分数全部相同**的样本占比；",
          "- 相邻一致率 ≥ **95%%**：参与比较的维度**分数差 ≤ 1** 的样本占比；",
          "- 事实准确性（FA）维度一致率 ≥ **85%%**；",
          "- 样本量 < 100 一律标注「样本不足，仅供参考」。", "",
          "## 抽到的题（便于回看原文）", ""]
    for index, row in enumerate(picked, 1):
        scores = machine_scores(row, args.source)
        md.append("%d. `%s` 机器分 %s" % (
            index, row.get("message_id") or "",
            " / ".join("%s=%s" % (short, scores.get(short)) for short, _ in dims)))
        md.append("   - 问题：%s" % (row.get("question") or "").replace("\n", " ")[:160])
    (out_dir / "q4-sample.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    write_json(out_dir / "q4-sample.json", {
        "generated_at": iso_now(), "db": str(db), "source": args.source, "n": len(picked),
        "seed": args.seed, "message_ids": [row.get("message_id") for row in picked],
    })
    print("抽检表已生成：")
    print("  %s" % csv_path)
    print("  %s" % (out_dir / "q4-sample.md"))
    return 0


# ----------------------------------------------------------------- 算一致率

def _to_int(value: Any) -> Optional[int]:
    text = str(value or "").strip()
    if text == "":
        return None
    try:
        return int(float(text))
    except ValueError:
        return None


def score_rows(csv_path: Path, source: str) -> Dict[str, Any]:
    dims = dimension_labels(source)
    text = Path(csv_path).read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return {"error": "抽检表为空：%s" % csv_path}

    per_dim: Dict[str, Dict[str, int]] = {short: {"total": 0, "full": 0, "near": 0} for short, _ in dims}
    full_ok = near_ok = compared = 0
    skipped_rows = 0
    detail: List[Dict[str, Any]] = []

    for index, row in enumerate(rows, 1):
        machine = {short: _to_int(row.get("机器_" + short)) for short, _ in dims}
        human = {short: _to_int(row.get("人工_" + short)) for short, _ in dims}
        pairs = [(short, machine[short], human[short]) for short, _ in dims
                 if machine[short] is not None and human[short] is not None]
        if not pairs:
            skipped_rows += 1
            detail.append({"no": index, "message_id": row.get("message_id") or "",
                           "status": "未填人工分（跳过）"})
            continue
        compared += 1
        same = all(ma == hu for _s, ma, hu in pairs)
        near = all(abs(ma - hu) <= 1 for _s, ma, hu in pairs)
        full_ok += 1 if same else 0
        near_ok += 1 if near else 0
        for short, ma, hu in pairs:
            per_dim[short]["total"] += 1
            per_dim[short]["full"] += 1 if ma == hu else 0
            per_dim[short]["near"] += 1 if abs(ma - hu) <= 1 else 0
        detail.append({"no": index, "message_id": row.get("message_id") or "",
                       "machine": {s: m for s, m, _h in pairs},
                       "human": {s: h for s, _m, h in pairs},
                       "full_match": same, "near_match": near,
                       "status": "完全一致" if same else ("相邻一致" if near else "不一致")})

    dim_stats = {}
    for short, label in dims:
        item = per_dim[short]
        dim_stats[short] = {
            "label": label,
            "full": rate_stats(item["full"], item["total"]),
            "near": rate_stats(item["near"], item["total"]),
        }
    full_rate = rate_stats(full_ok, compared)
    near_rate = rate_stats(near_ok, compared)
    fact = dim_stats.get("FA", {}).get("full") or rate_stats(0, 0)
    judgements = {
        "full_match": {"target_pct": THRESHOLD_FULL,
                       "value_pct": full_rate["rate_pct"],
                       "pass": None if full_rate["rate_pct"] is None else full_rate["rate_pct"] >= THRESHOLD_FULL},
        "near_match": {"target_pct": THRESHOLD_NEAR,
                       "value_pct": near_rate["rate_pct"],
                       "pass": None if near_rate["rate_pct"] is None else near_rate["rate_pct"] >= THRESHOLD_NEAR},
        "fact_accuracy": {"target_pct": THRESHOLD_FACT,
                          "value_pct": fact["rate_pct"],
                          "pass": None if fact["rate_pct"] is None else fact["rate_pct"] >= THRESHOLD_FACT},
    }
    return {"rows": detail, "compared": compared, "skipped": skipped_rows,
            "full_match": full_rate, "near_match": near_rate, "per_dimension": dim_stats,
            "judgements": judgements, "total_rows": len(rows)}


def render_md(result: Dict[str, Any], csv_path: Path) -> str:
    lines = ["# Q4 自动评分可信度 · 一致率结果", "",
             "| 项 | 内容 |", "| --- | --- |",
             "| 生成时间 | %s |" % iso_now(),
             "| 抽检表 | `%s` |" % rel(csv_path, ROOT),
             "| 表内行数 | %s |" % result["total_rows"],
             "| 参与比较 | %s（未填人工分的跳过 %s 行） |" % (result["compared"], result["skipped"]),
             ""]
    if not result["compared"]:
        lines += ["> **没有任何一行填了人工分，算不出一致率。**",
                  "> 请按 `q4-sample.md` 的填表说明补齐 `人工_XX` 列后重跑。", ""]
        return "\n".join(lines) + "\n"

    def rate_line(title: str, stats: Dict[str, Any], target: float) -> str:
        verdict = "达标" if (stats["rate_pct"] is not None and stats["rate_pct"] >= target) else "不达标"
        note = "（%s）" % stats["note"] if stats.get("note") else ""
        return ("| %s | %s%% | %s | %s~%s%% | %s | %s |" % (
            title, "%.1f" % stats["rate_pct"], "≥ %g%%" % target,
            "%.1f" % stats["ci95_low_pct"], "%.1f" % stats["ci95_high_pct"], verdict, note or "—"))

    lines += ["## 1 合同口径三项", "",
              "| 指标 | 实测 | 目标 | 95% CI | 判定 | 备注 |", "| --- | --- | --- | --- | --- | --- |",
              rate_line("完全一致率", result["full_match"], THRESHOLD_FULL),
              rate_line("相邻一致率", result["near_match"], THRESHOLD_NEAR),
              rate_line("事实准确性(FA)一致率", result["per_dimension"].get("FA", {}).get("full", rate_stats(0, 0)),
                        THRESHOLD_FACT), ""]
    lines += ["## 2 逐维度一致率", "",
              "| 维度 | 可比样本 | 完全一致率 | 相邻一致率 |", "| --- | --- | --- | --- |"]
    for short, item in result["per_dimension"].items():
        if not item["full"]["n"]:
            continue
        lines.append("| %s（%s） | %d | %.1f%% | %.1f%% |" % (
            short, item["label"], item["full"]["n"], item["full"]["rate_pct"], item["near"]["rate_pct"]))
    lines += ["", "## 3 逐条比对", "",
              "| # | 消息 | 机器分 | 人工分 | 结论 |", "| --- | --- | --- | --- | --- |"]
    for row in result["rows"]:
        if "machine" not in row:
            lines.append("| %s | %s | — | — | %s |" % (row["no"], row["message_id"], row["status"]))
            continue
        lines.append("| %s | %s | %s | %s | %s |" % (
            row["no"], row["message_id"],
            " ".join("%s=%s" % (k, v) for k, v in row["machine"].items()),
            " ".join("%s=%s" % (k, v) for k, v in row["human"].items()),
            row["status"]))
    lines += ["", "## 4 处置（`docs/03` 第 6 节）", "",
              "- 一致率不达标时，**优先修订评分锚点描述与评委提示词**，而不是直接改判定阈值；",
              "- 校准结果应登记到 `docs/calibration-log.md`（每次一行：日期、样本量、一致率、结论、是否调整提示词）；",
              "- 本报告只做取证与判定，**不改口径**。", ""]
    return "\n".join(lines) + "\n"


def cmd_score(args: argparse.Namespace) -> int:
    csv_path = Path(args.score)
    if not csv_path.exists():
        print("[FATAL] 找不到抽检表：%s" % csv_path)
        return 2
    result = score_rows(csv_path, args.source)
    if result.get("error"):
        print("[FATAL] %s" % result["error"])
        return 2
    out_dir = Path(args.out) / ("q4-agreement-" + stamp())
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "q4-agreement.md"
    md_path.write_text(render_md(result, csv_path), encoding="utf-8")
    write_json(out_dir / "q4-agreement.json", result)
    print(render_md(result, csv_path))
    print("归档：%s" % out_dir)
    return 0 if result["compared"] else 3


# ----------------------------------------------------------------- 自测

def cmd_selftest(_args: argparse.Namespace) -> int:
    import tempfile

    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    def write_csv(path: Path, rows: List[List[Any]]) -> None:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["序号", "message_id", "question", "机器_FA", "机器_KC", "机器_SC", "机器_VC",
                             "机器_TN", "人工_FA", "人工_KC", "人工_SC", "人工_VC", "人工_TN",
                             "人工_标注", "人工_备注"])
            writer.writerows(rows)

    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        case = tmp / "case.csv"
        # 10 行：7 行完全一致（70%），9 行相邻一致（90%），1 行差 2 分
        rows = []
        for index in range(7):
            rows.append([index + 1, "m%d" % index, "q", 5, 4, 0, 5, 4, 5, 4, "", 5, 4, "正确", ""])
        rows.append([8, "m7", "q", 5, 4, 0, 5, 4, 4, 4, "", 5, 4, "正确", ""])       # 相邻（差 1）
        rows.append([9, "m8", "q", 5, 4, 0, 5, 4, 5, 3, "", 5, 4, "正确", ""])       # 相邻（差 1）
        rows.append([10, "m9", "q", 5, 4, 0, 5, 4, 3, 4, "", 5, 4, "错误", "差 2"])  # 不一致
        write_csv(case, rows)
        result = score_rows(case, "eval")
        expect(result["compared"] == 10, "应有 10 行参与比较（实测 %s）" % result["compared"])
        expect(abs(result["full_match"]["rate_pct"] - 70.0) < 1e-9,
               "完全一致率应为 70%%（实测 %s）" % result["full_match"]["rate_pct"])
        expect(abs(result["near_match"]["rate_pct"] - 90.0) < 1e-9,
               "相邻一致率应为 90%%（实测 %s）" % result["near_match"]["rate_pct"])
        expect(result["judgements"]["full_match"]["pass"] is True, "70% 应判达标")
        expect(result["judgements"]["near_match"]["pass"] is False, "90% 应判不达标")
        expect(result["per_dimension"]["FA"]["full"]["n"] == 10, "FA 可比样本应为 10")
        expect(abs(result["per_dimension"]["FA"]["full"]["rate_pct"] - 80.0) < 1e-9,
               "FA 完全一致率应为 80%%（实测 %s）" % result["per_dimension"]["FA"]["full"]["rate_pct"])
        expect(result["per_dimension"]["SC"]["full"]["n"] == 0 or
               abs(result["per_dimension"]["SC"]["full"]["rate_pct"] - 100.0) < 1e-9,
               "不涉及（0）维度只在填了人工分时才参与比较")
        expect(result["full_match"]["note"] != "", "n<100 必须带「样本不足」提示")

        # 空人工分：算不出来，必须明说而不是给 0%
        blank = tmp / "blank.csv"
        write_csv(blank, [[1, "m1", "q", 5, 4, "", "", "", "", "", "", "", "", "", ""]])
        blank_result = score_rows(blank, "eval")
        expect(blank_result["compared"] == 0, "全空人工分时参与比较应为 0")
        expect("没有任何一行填了人工分" in render_md(blank_result, blank), "空表报告应明确说明")

        # 非数值与越界：按跳过处理，不炸
        weird = tmp / "weird.csv"
        write_csv(weird, [[1, "m1", "q", 5, 4, "", "", "", "很好", "", "", "", "", "", ""]])
        weird_result = score_rows(weird, "eval")
        expect(weird_result["compared"] == 0, "人工分非数值应按未填处理")

        # product 源：维度映射为 FA/KC/CL
        product_case = tmp / "product.csv"
        with product_case.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["序号", "message_id", "question", "机器_FA", "机器_KC", "机器_CL",
                             "人工_FA", "人工_KC", "人工_CL", "人工_标注", "人工_备注"])
            writer.writerow([1, "p1", "q", 5, 4, 3, 5, 4, 3, "", ""])
            writer.writerow([2, "p2", "q", 5, 4, 3, 4, 4, 3, "", ""])
        product_result = score_rows(product_case, "product")
        expect(product_result["compared"] == 2, "product 源应有 2 行参与比较")
        expect(abs(product_result["full_match"]["rate_pct"] - 50.0) < 1e-9, "product 源完全一致率应为 50%")
        expect("CL" in product_result["per_dimension"], "product 源维度应含 CL")

    for label in failures:
        print("  [FAIL] " + label)
    print("Q4 抽检自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Q4 自动评分可信度 · 人工抽检一致率（≥70% / ≥95% / FA≥85%）")
    parser.add_argument("--sample", type=int, nargs="?", const=30, default=0,
                        help="抽 N 条生成人工抽检表（不带数字时默认 30）")
    parser.add_argument("--score", default="", help="已填人工分的抽检表 CSV，算一致率")
    parser.add_argument("--source", default="eval", choices=["eval", "product"], help="数据源")
    parser.add_argument("--db", default="", help="指定评价事实表路径")
    parser.add_argument("--seed", type=int, default=None, help="抽样随机种子（可复现）")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="报告输出目录")
    parser.add_argument("--selftest", action="store_true", help="算法自测（不依赖数据库）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    if args.score:
        return cmd_score(args)
    if args.sample:
        return cmd_sample(args)
    build_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
