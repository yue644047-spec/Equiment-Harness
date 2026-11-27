#!/usr/bin/env python
"""Dify 问答质量评测服务 —— 统一命令行入口。

子命令：
    init-db     初始化 SQLite 数据库（建表）
    collect     从 Dify Service API 拉取会话 / 消息 / 反馈
    judge       调用满意度评价工作流做多维评分
    report      生成 Markdown / HTML / CSV（可选 xlsx）报表
    badcase     挖掘 badcase 并输出知识补全与提示词优化建议
    attribute   归因前置：判定问题出在资料还是系统，产出文档缺陷清单
    scorecard   生成文档质量记分卡（DQI）与缺陷整改单
    low-score   低分归因清单（资料缺失 / 内容错误 / 版本过期 / 检索召回失效）
    probe       生成覆盖探针集（每份资料 ≥8 条，安全/版本类必抽）
    verify-defect 单缺陷回归：重跑该缺陷关联探针，通过则关闭并计入闭环率
    feedback    引用资料反馈三问：导入落库 + 输出异议（分歧）复核队列
    recompute   口径变更后重算历史（用库内原始分重算 CSI/verdict/badcase）
    grounding   生成后可核验性校验（答案里的数值/编号/版本/条款是否被命中片段支撑）
    dashboard   启动文档质量治理看板（Windows 本地版，浏览器访问）
    regression  黄金集回归评测（升级前后对比）
    kb-build    本地文档批量建知识库 + 索引状态跟踪
    demo        一键跑通 mock 全流程

示例：
    python cli.py init-db
    python cli.py collect --mock --limit 50
    python cli.py judge --mock --concurrency 4
    python cli.py report --period week --format md,html,csv --out out/
    python cli.py badcase --min-severity P1
    python cli.py attribute --only-badcase
    python cli.py scorecard --format md,csv
    python cli.py dashboard --open            # 治理看板（本机浏览器打开）
    python cli.py regression --golden golden_set.jsonl --baseline out/baseline.json --save-baseline
    python cli.py kb-build --source ../samples --dataset-id ds-xxx --dry-run
    python cli.py demo
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

# 保证以脚本方式运行时也能 import 同目录模块
sys.path.insert(0, str(Path(__file__).resolve().parent))

from attribution import DEFECT_ACTION, attribute_evaluation, build_defect  # noqa: E402
from badcase import mine_badcases  # noqa: E402
from closure import (  # noqa: E402
    LOW_SCORE_CAUSES,
    LOW_SCORE_OTHER,
    closure_rate,
    summarize_low_scores,
    verify_defect,
    write_low_score_report,
    write_verify_outputs,
)
from collector import Collector, parse_receipt, resolve_user_score, strip_receipt  # noqa: E402
from config import BASE_DIR, Config, load_config  # noqa: E402
from corpus import load_corpus  # noqa: E402
from dify_client import DifyClient, DifyError  # noqa: E402
from dashboard import DEFAULT_PORT, run_dashboard  # noqa: E402
from doc_score import build_scorecard  # noqa: E402
import gates  # noqa: E402
from feedback import (  # noqa: E402
    build_divergence_queue,
    load_feedback_jsonl,
    normalize_feedback_row,
    write_divergence_report,
)
from judge import Judge  # noqa: E402
from kb_build import DEFAULT_SUFFIXES, KbBuilder  # noqa: E402
from probe import (  # noqa: E402
    MIN_PROBES_PER_DOC,
    build_probe_set,
    check_coverage,
    load_probe_set,
    write_probe_set,
)
from regression import RegressionRunner  # noqa: E402
from report import ReportBuilder  # noqa: E402
from store import Store, dumps  # noqa: E402

DEFAULT_GOLDEN = BASE_DIR / "golden_set.jsonl"
DEFAULT_BASELINE = "out/baseline.json"
#: 默认探针集路径（与 cfg.out_dir 一致：eval_service/out/probe_set.jsonl）
DEFAULT_PROBE_SET = BASE_DIR / "out" / "probe_set.jsonl"

#: 默认语料目录（治理度量用：条款清单与台账现行版本）
DEFAULT_SAMPLES = BASE_DIR.parent / "samples"


# ---------------------------------------------------------------- 工具


def parse_since(value: Optional[str]) -> Optional[int]:
    """把 --since YYYY-MM-DD 解析成 Unix 秒（本地时区零点）。

    :raises SystemExit: 格式非法
    """
    if not value:
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return int(datetime.strptime(text, fmt).timestamp())
        except ValueError:
            continue
    print(f"[cli] --since 格式非法：{value}（期望 YYYY-MM-DD）")
    raise SystemExit(2)


#: 周期关键字的别名（兼容中文与单字母写法）
PERIOD_ALIASES = {
    "day": "day", "日": "day", "天": "day", "d": "day", "daily": "day", "today": "day", "1d": "day",
    "week": "week", "周": "week", "星期": "week", "w": "week", "weekly": "week", "7d": "week",
    "month": "month", "月": "month", "m": "month", "monthly": "month", "30d": "month",
    "all": "all", "全部": "all", "所有": "all", "none": "all", "": "all",
}


def normalize_period(value: Optional[str]) -> str:
    """把 --period 的输入规范化为 day/week/month/all。

    :param value: 用户输入，例如 day / 周 / week
    :return: day / week / month / all
    :raises SystemExit: 无法识别的取值
    """
    if not value:
        return "all"
    key = str(value).strip().lower()
    if key in PERIOD_ALIASES:
        return PERIOD_ALIASES[key]
    print(f"[cli] --period 取值非法：{value}（可用：day/week/month/all，或 日/周/月/全部）")
    raise SystemExit(2)


def resolve_path(value: str, base: Optional[Path] = None) -> Path:
    """把用户传入的相对路径解析为绝对路径（相对当前工作目录）。"""
    path = Path(value)
    if path.is_absolute():
        return path
    return (base or Path.cwd()) / path


def open_store(cfg: Config, auto_init: bool = True) -> Store:
    """打开数据库（必要时自动建表）。"""
    store = Store(cfg.db_path)
    if auto_init:
        store.init_schema()
    return store


def print_table(rows: Sequence[Sequence[Any]], headers: Sequence[str]) -> None:
    """打印等宽文本表格（纯标准库实现）。"""
    widths = [len(str(h)) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(str(cell)))
    line = "  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers))
    print(line)
    print("-" * len(line))
    for row in rows:
        print("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)))


# ---------------------------------------------------------------- 子命令实现


def cmd_init_db(args: argparse.Namespace) -> int:
    """初始化数据库并打印表结构概览。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    store = open_store(cfg)
    stats = store.stats_overview()
    print(f"[cli] 数据库已初始化：{cfg.db_path}")
    print_table([[k, v] for k, v in stats.items()], ["表名", "行数"])
    store.close()
    return 0


def cmd_collect(args: argparse.Namespace) -> int:
    """采集会话 / 消息 / 反馈。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    cfg.print_summary()
    store = open_store(cfg)
    client = DifyClient.from_config(cfg, "app")
    collector = Collector(client, store, cfg)
    stats = collector.collect(limit=args.limit, since_ts=parse_since(args.since), user=args.user)
    print("[cli] 采集完成：")
    print_table(
        [[k, v] for k, v in stats.as_dict().items() if k != "errors"],
        ["指标", "数值"],
    )
    if stats.errors:
        print("[cli] 错误明细：")
        for err in stats.errors[:10]:
            print(f"  - {err}")
    store.close()
    return 0


def cmd_judge(args: argparse.Namespace) -> int:
    """调用评价工作流批量评分。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    store = open_store(cfg)
    client = DifyClient.from_config(cfg, "eval")
    judge = Judge(client, store, cfg, concurrency=args.concurrency)
    stats = judge.run(limit=args.limit, include_receipt_only=args.include_receipt_only)
    print("[cli] 评分完成：")
    print_table([[k, v] for k, v in stats.as_dict().items() if k != "errors"], ["指标", "数值"])
    if stats.errors:
        print("[cli] 失败明细：")
        for err in stats.errors[:10]:
            print(f"  - {err}")
    store.close()
    return 0 if stats.failed == 0 else 1


def cmd_report(args: argparse.Namespace) -> int:
    """生成报表。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    store = open_store(cfg)
    formats = [f.strip() for f in (args.format or "md,html,csv").split(",") if f.strip()]
    builder = ReportBuilder(store, out_dir)
    outputs = builder.generate(period=normalize_period(args.period), formats=formats)
    print("[cli] 报表生成完成：")
    print_table([[k.upper(), str(v)] for k, v in outputs.items()], ["格式", "路径"])
    store.close()
    return 0


def cmd_badcase(args: argparse.Namespace) -> int:
    """挖掘 badcase。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    store = open_store(cfg)
    result = mine_badcases(store, out_dir, min_severity=args.min_severity)
    items: List[Dict[str, Any]] = result["items"]
    if items:
        print("[cli] badcase 清单（前 20 条）：")
        print_table(
            [[i["severity"], i["message_id"], i.get("csi"), i.get("annotation_label"), str(i.get("question"))[:28]]
             for i in items[:20]],
            ["严重度", "消息ID", "CSI", "标签", "问题"],
        )
    gaps = result["gaps"][:5]
    if gaps:
        print("[cli] 知识补全清单（Top5）：")
        for kw, cnt, _rel in gaps:
            print(f"  - {kw}（命中 {cnt} 次）")
    store.close()
    return 0


def cmd_attribute(args: argparse.Namespace) -> int:
    """归因前置：判定低分回答的责任在资料还是系统，产出文档缺陷清单。

    纪律（docs/10 §4）：只有「检索到了、忠实引用了、却仍然答不好」才计入文档缺陷；
    系统侧问题（检索 / 分块 / 提示词 / 模型）单独统计，不得记到资料头上。
    """
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    samples = resolve_path(args.samples) if args.samples else DEFAULT_SAMPLES
    store = open_store(cfg)

    corpus = load_corpus(samples)
    print("[cli] 语料索引：")
    for line in corpus.summary_lines():
        print(line)

    rows = store.fetch_evaluations(only_badcase=bool(args.only_badcase))
    if not rows:
        print("[cli] 没有可归因的评价记录，请先执行 collect 与 judge。")
        store.close()
        return 0

    resources_map = store.fetch_resources_map()
    results = [
        attribute_evaluation(row, resources_map.get(str(row.get("message_id"))), corpus)
        for row in rows
    ]
    updated = store.update_attribution(results)

    defect_items = [
        build_defect(item, row, DEFECT_ACTION)
        for item, row in zip(results, rows)
        if item.get("blame") in ("doc", "corpus")
    ]
    n_defects = store.replace_defects(defect_items)
    n_doc_defects = sum(1 for i in defect_items if i.get("blame") == "doc")

    blame_counter: Dict[str, int] = {}
    for item in results:
        key = str(item.get("blame") or "none")
        blame_counter[key] = blame_counter.get(key, 0) + 1
    type_counter: Dict[str, int] = {}
    for item in defect_items:
        key = str(item.get("defect_label") or item.get("defect_type"))
        type_counter[key] = type_counter.get(key, 0) + 1
    doc_counter: Dict[str, int] = {}
    for item in defect_items:
        key = str(item.get("doc_no"))
        doc_counter[key] = doc_counter.get(key, 0) + 1

    print(
        f"\n[cli] 归因完成：评价 {len(rows)} 条，写回 {updated} 条；"
        f"文档缺陷 {n_doc_defects} 条 + 覆盖缺口 {n_defects - n_doc_defects} 条（按 资料+条款+类型 去重）"
    )
    print_table(
        [
            ["文档缺陷（可定位到某份资料）", blame_counter.get("doc", 0)],
            ["覆盖缺口（资料整体，无片段可定位）", blame_counter.get("corpus", 0)],
            ["系统侧问题（不计入资料）", blame_counter.get("system", 0)],
            ["无需归因（未见异常）", blame_counter.get("none", 0)],
        ],
        ["归因对象", "条数"],
    )
    if type_counter:
        print("[cli] 缺陷类型分布（Top10）：")
        print_table(
            [[k, v] for k, v in sorted(type_counter.items(), key=lambda kv: -kv[1])[:10]],
            ["缺陷类型", "条数"],
        )
    if doc_counter:
        print("[cli] 缺陷按资料分布：")
        print_table(
            [[k, v] for k, v in sorted(doc_counter.items(), key=lambda kv: -kv[1])],
            ["资料编号", "缺陷数"],
        )
        print("[cli] 提示：P0 / P1 类文档缺陷需人工确认后再派单（docs/10 §4.2）。")
    else:
        print("[cli] 本期未发现文档侧缺陷（或样本不足）。")
    store.close()
    return 0


def cmd_low_score(args: argparse.Namespace) -> int:
    """低分归因清单：把低分回答按四类口径归类并输出清单。

    四类口径（docs/19 §4 四期工作项⑤）：资料缺失 / 内容错误 / 版本过期 / 检索召回失效；
    四类之外的系统侧原因（提示词 / 模型 / 幻觉 / 问题歧义）单列为「其他系统侧」，不硬塞进四类。
    """
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    samples = resolve_path(args.samples) if args.samples else DEFAULT_SAMPLES
    store = open_store(cfg)

    rows = store.fetch_evaluations(only_badcase=bool(args.only_badcase))
    # 低分口径：坏例，或 CSI 低于阈值的记录
    low = [r for r in rows if r.get("badcase") or (r.get("csi") is not None and float(r["csi"]) < float(args.csi_below))]
    if not low:
        print("[cli] 没有低分记录（先跑 collect / judge，或放宽 --csi-below）。")
        store.close()
        return 0

    corpus = load_corpus(samples)
    resources_map = store.fetch_resources_map()
    attributed = [
        attribute_evaluation(row, resources_map.get(str(row.get("message_id"))), corpus)
        for row in low
    ]
    summary = summarize_low_scores(low, attributed)
    path = write_low_score_report(summary, Path(out_dir) / "low_score_report.md")

    print(f"[cli] 低分归因完成：{summary['total']} 条（阈值 CSI < {args.csi_below} 或坏例）")
    print_table(
        [[cause, summary["counts"].get(cause, 0),
          "—" if summary["shares"].get(cause) is None else f"{summary['shares'][cause] * 100:.1f}%"]
         for cause in list(LOW_SCORE_CAUSES) + [LOW_SCORE_OTHER]],
        ["低分原因", "条数", "占比"],
    )
    print(f"[cli] 清单：{path}")
    store.close()
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    """生成覆盖探针集：每份资料 ≥8 条母题，安全类与版本类必抽。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    samples = resolve_path(args.samples) if args.samples else DEFAULT_SAMPLES

    corpus = load_corpus(samples)
    probes = build_probe_set(samples, corpus=corpus, min_probes=int(args.min_probes))
    if not probes:
        print(f"[cli] 未在 {samples} 生成任何探针（目录为空或文档缺少「资料编号」）。")
        return 2
    paths = write_probe_set(
        probes,
        Path(out_dir) / "probe_set.jsonl",
        Path(out_dir) / "probe_review.md",
    )
    coverage = check_coverage(probes, min_probes=int(args.min_probes))

    store = open_store(cfg) if not args.no_store else None
    if store is not None:
        n = store.replace_probes([p.as_dict() for p in probes])
        print(f"[cli] 已入册探针 {n} 条（保留既有重跑结果）")
        store.close()

    print(f"[cli] 探针集：{len(probes)} 条（母题 {sum(1 for p in probes if not p.variant_of)} 条）")
    print_table(
        [[doc_no, item["version"], item["masters"], item["total"], item["safety"], item["version_probes"]]
         for doc_no, item in sorted(coverage["docs"].items())],
        ["资料编号", "版本", "母题", "合计", "安全类", "版本类"],
    )
    print(f"[cli] 约束自检：{'通过' if coverage['ok'] else '未通过'}")
    for problem in coverage["problems"]:
        print(f"  ⚠️ {problem}")
    print(f"[cli] 探针集：{paths['jsonl']}")
    if "review" in paths:
        print(f"[cli] 人工审核表：{paths['review']}")
    return 0 if coverage["ok"] else 1


def cmd_verify_defect(args: argparse.Namespace) -> int:
    """单缺陷回归：重跑缺陷关联探针，通过则关闭并计入闭环率（docs/10 §7.2 G3）。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    store = open_store(cfg)

    probes = load_probe_set(resolve_path(args.probes) if args.probes else DEFAULT_PROBE_SET)
    if not probes:
        print(f"[cli] 探针集为空：请先运行 `python cli.py probe`（默认输出 out/probe_set.jsonl）。")
        store.close()
        return 2

    if args.defect_id and args.defect_id != "all":
        defect = store.fetch_defect(args.defect_id)
        defects = [defect] if defect else []
        if not defects:
            print(f"[cli] 未找到缺陷：{args.defect_id}")
            store.close()
            return 2
    else:
        defects = [d for d in store.fetch_defects(blame=args.blame or None)
                   if str(d.get("status") or "") != "rejected"]
        if not defects:
            print("[cli] 没有可回归的缺陷（先跑 attribute 生成缺陷清单）。")
            store.close()
            return 0

    score_fn = _build_probe_score_fn(cfg, store)
    results = []
    for defect in defects:
        result = verify_defect(defect, probes, score_fn, limit=int(args.limit))
        results.append(result)
        status = "closed" if result.passed else "verifying"
        store.set_defect_verify(
            result.defect_id,
            status,
            verified_by="、".join(p.probe_id for p in result.probes if p.passed) or result.probes[0].probe_id if result.probes else "",
            result="通过" if result.passed else "未通过",
            csi_before=result.csi_before,
            csi_after=result.csi_after,
        )
        for probe in result.probes:
            store.set_probe_result(probe.probe_id, "通过" if probe.passed else "未通过", probe.after_csi)
        print(f"[cli] {result.defect_id}（{result.doc_no}）→ {'✅ 已验证关闭' if result.passed else '⏳ 未通过'}"
              f"  CSI {result.csi_before} → {result.csi_after}")

    paths = write_verify_outputs(results, store.fetch_defects(), out_dir)
    rate = closure_rate(store.fetch_defects())
    print_table(
        [[d["defect_id"], d["doc_no"], d["severity"], d["status"]]
         for d in store.fetch_defects()],
        ["缺陷ID", "资料编号", "严重度", "状态"],
    )
    print(f"[cli] 闭环率：{rate['closed']} / {rate['total']} = "
          f"{'—' if rate['rate'] is None else f'{rate['rate'] * 100:.0f}%'}")
    print(f"[cli] 回归报告：{paths['md']}")
    print(f"[cli] 明细证据：{paths['csv']}")
    store.close()
    return 0


def cmd_feedback(args: argparse.Namespace) -> int:
    """引用资料反馈三问：导入落库 + 输出与 LLM 判定的分歧复核队列。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    store = open_store(cfg)

    imported = 0
    if args.import_jsonl:
        raw_items = load_feedback_jsonl(resolve_path(args.import_jsonl))
        rows = [normalize_feedback_row(item) for item in raw_items]
        imported = store.upsert_doc_feedbacks(rows)
        print(f"[cli] 已导入三问反馈 {imported} 条（来源：{args.import_jsonl}）")

    feedbacks = store.fetch_doc_feedbacks()
    if not feedbacks:
        print("[cli] 三问反馈为空：门户问答页打分面板提交后会落库，或用 --import-jsonl 导入历史反馈。")
        store.close()
        return 0

    queue = build_divergence_queue(feedbacks, store.fetch_evaluations_map())
    path = write_divergence_report(queue, Path(out_dir) / "divergence_queue.md")
    print(f"[cli] 三问反馈 {len(feedbacks)} 条，分歧 {queue['total']} 条"
          f"（未匹配到评价记录 {queue['unmatched']} 条）")
    print_table([[label, count] for label, count in queue["counts"].items()], ["分歧类型", "条数"])
    for item in queue["items"][:10]:
        print(f"  [{item['priority']}] {item['question_label']}：用户={item['user_claim']}"
              f" / LLM={item['llm_judgment']}（{item['divergence']}）")
    print(f"[cli] 复核队列：{path}")
    store.close()
    return 0


def cmd_recompute(args: argparse.Namespace) -> int:
    """口径变更后重算历史：用库内已落库的原始分重算 SSI/OSI/CSI/verdict/badcase。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    store = open_store(cfg)
    run_id = store.start_run("recompute", {"only_stale": bool(args.only_stale)})
    stats = store.recompute_derived(only_stale=bool(args.only_stale))
    store.finish_run(run_id, "success", stats)
    print(f"[recompute] 扫描 {stats['scanned']} 条，重算 {stats['updated']} 条，"
          f"结论变化 {stats['changed']} 条（口径：docs/01 V2.2）")
    if stats["samples"]:
        print_table(
            [[s["message_id"], s["before_csi"], s["after_csi"], s["before_verdict"],
              s["after_verdict"], s["before_badcase"], s["after_badcase"]] for s in stats["samples"]],
            ["消息", "旧CSI", "新CSI", "旧判定", "新判定", "旧坏例", "新坏例"],
        )
    store.close()
    return 0


def _build_probe_score_fn(cfg: Config, store: Store):
    """构造 verify-defect 用的评分函数：(question, variant) -> 评分行。

    variant 取 baseline（整改前）/ current（整改后）：mock 模式由 fixtures 提供两套答案，
    live 模式则两次都打真实问答链（此时 baseline 仅表示「同一配置的历史基线」，
    真正的整改前证据应以缺陷记录里的 evidence 为准）。
    """
    chat_client = DifyClient.from_config(cfg, "app")
    eval_client = DifyClient.from_config(cfg, "eval")
    judge = Judge(eval_client, store, cfg, concurrency=1, verbose=False)

    def score(question: str, variant: str = "current") -> Dict[str, Any]:
        inputs: Dict[str, Any] = {}
        if chat_client.is_mock:
            inputs["mock_variant"] = variant
        resp = chat_client.chat_messages(question, inputs=inputs, user="verify-defect")
        raw_answer = resp.get("answer") or ""
        receipt_score, receipt_suggestion = parse_receipt(raw_answer)
        message = {
            "id": f"vd-{abs(hash((question, variant))) % (10 ** 10)}",
            "conversation_id": resp.get("conversation_id") or "verify-defect",
            "query": question,
            "answer": strip_receipt(raw_answer),
            "retriever_resources_json": dumps(resp.get("retriever_resources") or []),
            "receipt_score": receipt_score,
            "receipt_suggestion": receipt_suggestion,
            "user_score_raw": resolve_user_score(None, None, receipt_score),
        }
        scored = judge.score_one(message)
        scored["answer"] = message["answer"]
        return scored

    return score


def cmd_grounding(args: argparse.Namespace) -> int:
    """重算「生成后可核验性」：答案中的事实性 token 是否被命中片段支撑。

    确定性校验，不调用大模型；可对历史评价批量回填（v1 只度量、不参与判定）。
    """
    from grounding import check_grounding, summarize  # noqa: PLC0415

    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    store = open_store(cfg)
    sql = "SELECT message_id, answer, contexts, grounding_level FROM evaluations WHERE 1=1"
    params: List[Any] = []
    if args.only_unchecked:
        sql += " AND (grounding_level IS NULL OR grounding_level = '')"
    rows = [dict(r) for r in store.conn.execute(sql, params).fetchall()]

    levels: Dict[str, int] = {}
    ungrounded_values: Dict[str, int] = {}
    for row in rows:
        result = check_grounding(row.get("answer") or "", row.get("contexts") or "")
        store.set_grounding(row["message_id"], result["rate"], result["level"], result["ungrounded"])
        levels[result["level"]] = levels.get(result["level"], 0) + 1
        for item in result["ungrounded"]:
            key = f"{item['kind']}:{item['value']}"
            ungrounded_values[key] = ungrounded_values.get(key, 0) + 1

    print(f"[grounding] 已校验 {len(rows)} 条评价（确定性比对，未调用大模型）")
    print_table(
        [[level, str(count), summarize(level)] for level, count in sorted(levels.items())],
        ["结果", "条数", "说明"],
    )
    if ungrounded_values:
        top = sorted(ungrounded_values.items(), key=lambda kv: -kv[1])[:10]
        print("[grounding] 未支撑项 Top10（答案里出现、但命中片段里没有）：")
        print_table([[k, str(v)] for k, v in top], ["未支撑项", "次数"])
    store.close()
    return 0


def cmd_scorecard(args: argparse.Namespace) -> int:
    """生成文档质量记分卡与缺陷整改单。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    samples = resolve_path(args.samples) if args.samples else DEFAULT_SAMPLES
    formats = [x.strip() for x in (args.format or "md,csv").split(",") if x.strip()]

    store = open_store(cfg)
    corpus = load_corpus(samples)
    rows = store.fetch_evaluations()
    if not rows:
        print("[cli] 数据库里还没有评价记录，请先执行 collect / judge。")
        store.close()
        return 0
    if not any(str(r.get("blame") or "").strip() for r in rows):
        print("[cli] 提示：尚未执行归因前置，doc_no / blame 列为空，建议先跑 attribute 子命令。")

    defects = store.fetch_defects()
    result = build_scorecard(rows, defects, corpus, out_dir, formats=formats)
    cards = result["rows"]

    print(f"\n[cli] 文档质量记分卡：{len(cards)} 份资料（缺陷 {len([d for d in defects if d.get('blame') == 'doc'])} 条）")
    print_table(
        [
            [
                c["doc_no"],
                c["probes"],
                c["csi_mean"] if c["csi_mean"] is not None else "—",
                c["defect_total"],
                c["defect_density"] if c["defect_density"] is not None else "—",
                c["dqi"] if c["dqi"] is not None else "样本不足",
                c["top_defects"] or "—",
            ]
            for c in cards
        ],
        ["资料", "探针数", "CSI", "缺陷数", "缺陷密度/100", "DQI", "Top 缺陷"],
    )
    print("[cli] 产物：")
    for key, path in result["paths"].items():
        print(f"  - doc_scorecard.{key:<3} {path}")
    store.close()
    return 0


def cmd_regression(args: argparse.Namespace) -> int:
    """黄金集回归评测。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    golden = resolve_path(args.golden) if args.golden else DEFAULT_GOLDEN
    baseline = resolve_path(args.baseline) if args.baseline else resolve_path(DEFAULT_BASELINE)
    store = open_store(cfg)
    runner = RegressionRunner(cfg, store, out_dir, concurrency=args.concurrency, mock_variant=args.mock_variant)
    result = runner.run(golden, baseline, save_baseline=args.save_baseline)
    summary = result["comparison"]["summary"]
    print("[cli] 回归评测完成：")
    print_table(
        [
            ["黄金集条数", summary["total"]],
            ["当前平均 CSI", summary["mean_csi"]],
            ["baseline 平均 CSI", summary["baseline_mean_csi"]],
            ["平均变化", summary["mean_delta"]],
            ["改进/退步/不变", f"{summary['improved']}/{summary['regressed']}/{summary['unchanged']}"],
            ["显著性", summary["significance"]],
        ],
        ["指标", "数值"],
    )
    rows = result["comparison"]["rows"]
    print("[cli] 变化明细（Top5，退步优先）：")
    print_table(
        [[r["id"], r["status"], r["baseline_csi"], r["current_csi"],
          (f"{r['delta']:+.2f}" if r["delta"] is not None else "-"), str(r["question"])[:26]] for r in rows[:5]],
        ["ID", "结论", "baseline", "当前", "Δ", "问题"],
    )
    for key, path in result["paths"].items():
        print(f"[cli] 已生成 {key}：{path}")
    store.close()
    return 0


def cmd_kb_build(args: argparse.Namespace) -> int:
    """知识库导入。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    source = resolve_path(args.source)
    store = open_store(cfg)
    builder = KbBuilder(cfg, store)
    if args.dry_run:
        files = builder.dry_run(source, DEFAULT_SUFFIXES)
        print(f"[cli] DRY-RUN 完成：{len(files)} 个文件")
        store.close()
        return 0
    stats = builder.build(
        source=source,
        dataset_id=args.dataset_id or "",
        create_dataset_name=args.create_dataset,
        hit_test_query=args.hit_test,
        poll_timeout=args.poll_timeout,
    )
    print("[cli] 知识库导入完成：")
    print_table(
        [["提交文档", stats.get("documents", 0)], ["跳过", stats.get("skipped", 0)],
         ["失败", len(stats.get("errors", []))], ["dataset_id", stats.get("dataset_id", "")]],
        ["指标", "数值"],
    )
    store.close()
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    """启动文档质量治理看板（Windows 本地版，仅标准库）。"""
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    cfg.db_path = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir
    samples = resolve_path(args.samples) if args.samples else DEFAULT_SAMPLES

    # 先确保库与目录就绪（表结构、输出目录），再交给看板进程
    store = open_store(cfg)
    store.close()
    cfg.ensure_dirs()
    return run_dashboard(
        cfg,
        db_path=cfg.db_path,
        samples_dir=samples,
        out_dir=out_dir,
        host=args.host,
        port=args.port,
        open_browser=bool(args.open),
    )


def cmd_demo(args: argparse.Namespace) -> int:
    """一键跑通 mock 全流程（collect -> judge -> report -> badcase -> regression）。"""
    return run_demo(out_dir=args.out, db_path=args.db, quiet=args.quiet)


# ---------------------------------------------------------------- demo 流程


def run_demo(out_dir: Optional[str] = None, db_path: Optional[str] = None, quiet: bool = False) -> int:
    """端到端演示：mock 模式下完成后不依赖任何凭据与网络。

    :param out_dir: 产物目录，默认 eval_service/out
    :param db_path: 演示数据库，默认 eval_service/data/demo.db
    :return: 进程退出码
    """
    cfg = load_config(env_file=None, mock=True)
    cfg.out_dir = resolve_path(out_dir) if out_dir else (BASE_DIR / "out")
    cfg.db_path = resolve_path(db_path) if db_path else (BASE_DIR / "data" / "demo.db")
    cfg.ensure_dirs()

    banner = "=" * 72
    print(banner)
    print("Dify 问答质量评测服务 —— MOCK 全流程演示")
    print(f"数据库：{cfg.db_path}")
    print(f"产物目录：{cfg.out_dir}")
    print(f"fixtures：{cfg.fixtures_dir}")
    print(banner)

    # 每次演示重建演示库，保证结果可复现
    if cfg.db_path.exists():
        cfg.db_path.unlink()
        for suffix in ("-wal", "-shm"):
            side = Path(str(cfg.db_path) + suffix)
            if side.exists():
                side.unlink()
    store = open_store(cfg)
    print("\n[1/6] 初始化数据库 …")
    print_table([[k, v] for k, v in store.stats_overview().items()], ["表名", "行数"])

    print("\n[2/6] 采集会话 / 消息 / 反馈 …")
    collector = Collector(DifyClient.from_config(cfg, "app"), store, cfg)
    cstats = collector.collect()

    print("\n[3/6] 调用满意度评价工作流评分 …")
    judge = Judge(DifyClient.from_config(cfg, "eval"), store, cfg, concurrency=cfg.concurrency)
    jstats = judge.run()

    print("\n[4/6] 生成评测报表 …")
    outputs = ReportBuilder(store, cfg.out_dir).generate(period="all", formats=("md", "html", "csv"))

    print("\n[5/6] 挖掘 badcase 并输出改进建议 …")
    bc = mine_badcases(store, cfg.out_dir, min_severity="P2")

    print("\n[6/6] 回归评测（baseline 版本 vs 当前版本）…")
    golden = DEFAULT_GOLDEN
    baseline_path = cfg.out_dir / "baseline.json"
    base_runner = RegressionRunner(cfg, store, cfg.out_dir, concurrency=cfg.concurrency, mock_variant="baseline")
    base_runner.run(golden, baseline_path, save_baseline=True)
    print("[demo] 已生成 baseline（模拟升级前版本）")
    cur_runner = RegressionRunner(cfg, store, cfg.out_dir, concurrency=cfg.concurrency, mock_variant="current")
    reg = cur_runner.run(golden, baseline_path, save_baseline=False)

    rows = store.fetch_evaluations()
    import metrics as _metrics  # 延迟导入，避免与局部变量名冲突

    agg = _metrics.aggregate(rows)
    print("\n" + banner)
    print("演示完成，关键结果：")
    print_table(
        [
            ["采集消息", cstats.messages],
            ["评价成功", jstats.succeeded],
            ["CSI 均值", agg["csi"]["mean"]],
            ["达标率(>=3.5)", f"{(agg['pass_rate_35'] or 0) * 100:.1f}%"],
            ["badcase 数", len(bc["items"])],
            ["回归改进/退步", f"{reg['comparison']['summary']['improved']}/{reg['comparison']['summary']['regressed']}"],
        ],
        ["指标", "数值"],
    )
    print("\n产物清单：")
    for key, path in outputs.items():
        print(f"  - report.{key:<5} {path}")
    print(f"  - badcase_report.md {bc['paths']['md']}")
    print(f"  - badcases.csv     {bc['paths']['csv']}")
    for key, path in reg["paths"].items():
        print(f"  - regression.{key:<8} {path}")
    print(banner)
    store.close()
    return 0


def cmd_gates(args: argparse.Namespace) -> int:
    """发布卡点：七条卡点判定（V8.3 3.13.4 表 84 前原文，ADR-D86）。

    证据来源分四路，缺哪一路就报「证据不足」并阻断，不做兜底通过：

    - 黄金集回归：`--run-regression` 现场跑，否则读 `out/regression_items.json`（最近一次产物）
    - 语料门禁：读 `out/corpus.json`（`check_corpus.py --strict --json` 的产物）
    - 装备域三项 + 缺口率：直接查评测库 `evaluations`
    - 人工抽样：`--manual-sample / --manual-conclusion / --reviewer`

    :return: 0 = 可以发布；1 = 阻断（含证据不足）
    """
    cfg = load_config(env_file=args.env_file, mock=args.mock)
    eval_db = resolve_path(args.db) if args.db else cfg.db_path
    out_dir = resolve_path(args.out) if args.out else cfg.out_dir

    # 1) 黄金集回归
    golden: Dict[str, Any] = {}
    items_path = (resolve_path(args.regression_items) if args.regression_items
                  else out_dir / "regression_items.json")
    baseline_path = (resolve_path(args.baseline) if args.baseline
                     else out_dir / "baseline.json")
    baseline_p0: Optional[List[str]] = None
    if baseline_path.exists():
        try:
            base_payload = json.loads(baseline_path.read_text(encoding="utf-8"))
            # 只有基线里真的记了 p0_ids 才算「知道基线有哪些 P0」；老格式（不含分级）
            # 保持 None，让卡点按「全部 P0 算新增」处理并在 detail 里说明。
            if "p0_ids" in base_payload:
                baseline_p0 = list(base_payload.get("p0_ids") or [])
        except ValueError:
            baseline_p0 = None
    if args.run_regression:
        store = open_store(cfg)
        try:
            golden_path = resolve_path(args.golden) if args.golden else DEFAULT_GOLDEN
            result = RegressionRunner(cfg, store, out_dir, concurrency=args.concurrency).run(
                golden_path, baseline_path, save_baseline=False)
        finally:
            store.close()
        golden = gates.facts_from_regression(list(result["current"].values()), baseline_p0)
        golden["errors"] = list(result["stats"].get("errors") or [])
        golden["source"] = f"现场回归 {golden_path}"
    elif items_path.exists():
        try:
            payload = json.loads(items_path.read_text(encoding="utf-8"))
        except ValueError:
            payload = {}
        golden = gates.facts_from_regression(payload.get("items") or [], baseline_p0)
        golden["source"] = str(items_path)
        golden["generated_at"] = payload.get("generated_at")
        golden["mode"] = payload.get("mode")

    # 2) 语料门禁
    corpus: Dict[str, Any] = {}
    corpus_path = (resolve_path(args.corpus_json) if args.corpus_json
                   else out_dir / "corpus.json")
    if corpus_path.exists():
        try:
            corpus = gates.facts_from_corpus_json(json.loads(corpus_path.read_text(encoding="utf-8")))
            corpus["source"] = str(corpus_path)
        except ValueError:
            corpus = {}

    # 3) 人工抽样签核（报告要求「人工确认」，系统不代劳）
    manual: Dict[str, Any] = {}
    if args.manual_sample:
        manual = {
            "sample_size": int(args.manual_sample),
            "conclusion": args.manual_conclusion or "",
            "reviewer": args.reviewer or "",
            "reviewed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    facts = gates.collect_facts(eval_db, golden=golden, corpus=corpus, manual=manual,
                                baseline_gap=args.baseline_gap)
    results = gates.evaluate_gates(facts)
    agg = gates.aggregate_gates(results)

    print("[cli] 发布卡点（七条全部满足才允许上线）：")
    print("")
    for line in gates.render_markdown(results, agg):
        print(line)
    print("")
    # 表格只放判据与实测，未通过的原因与建议单独列——运营看的是这一段
    blocked = [r for r in results if r["blocked"]]
    if blocked:
        print("未通过项：")
        for r in blocked:
            mark = "不通过" if r["verdict"] == "fail" else "证据不足"
            line = f"  [{mark}] {r['label']}：{r['detail']}"
            if r.get("hint"):
                line += f"｜{r['hint']}"
            print(line)
        print("")
    if golden.get("source"):
        print(f"  回归证据：{golden['source']}")
    if corpus.get("source"):
        print(f"  语料证据：{corpus['source']}")
    print(f"  评测库  ：{eval_db}（三域与缺口率）")

    run_id = None
    if args.store:
        run_id = gates.store_gate_run(eval_db, facts, results, agg, manual=manual,
                                      notes="cli gates" + (" --run-regression" if args.run_regression else ""))
        print(f"  快照    ：{run_id}")

    if args.json:
        out_path = resolve_path(args.json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps({"facts": facts, "results": list(results),
                                        "summary": agg, "run_id": run_id},
                                       ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  JSON    ：{out_path}")

    return 0 if not agg["blocked"] else 1


# ---------------------------------------------------------------- 参数解析


def build_parser() -> argparse.ArgumentParser:
    """构造 argparse 解析器（含全部子命令）。"""
    parser = argparse.ArgumentParser(
        prog="cli.py",
        description="Dify 问答质量评测服务：采集 -> 多维评分 -> 报表 -> badcase -> 回归。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="提示：所有子命令都支持 --mock，可在无凭据、无网络的情况下跑通流程。",
    )
    parser.add_argument("--version", action="version", version="dify-eval-service 1.0.0")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--mock", action="store_true", help="离线模式：使用 tests/fixtures 模拟 Dify 响应（无需凭据/网络）")
    common.add_argument("--env-file", default=None, help="自定义 .env 路径（默认 C:\\Users\\Administrator\\.env，环境变量优先）")
    common.add_argument("--db", default=None, help="SQLite 数据库路径（默认 eval_service/data/eval.db）")

    sub = parser.add_subparsers(dest="command", metavar="<子命令>")

    p_init = sub.add_parser("init-db", parents=[common], help="初始化数据库表结构")
    p_init.set_defaults(func=cmd_init_db)

    p_collect = sub.add_parser("collect", parents=[common], help="拉取会话 / 消息 / 反馈并落库")
    p_collect.add_argument("--limit", type=int, default=None, help="最多采集多少条消息（取最近 N 条）")
    p_collect.add_argument("--since", default=None, help="只采集该日期之后的数据，格式 YYYY-MM-DD")
    p_collect.add_argument("--user", default=None,
                           help="会话归属的 user 标识（Dify 按 user 隔离会话；门户传入的是登录用户名，如 admin）")
    p_collect.set_defaults(func=cmd_collect)

    p_judge = sub.add_parser("judge", parents=[common], help="调用满意度评价工作流做多维评分")
    p_judge.add_argument("--limit", type=int, default=None, help="最多评分数（默认全部未评分消息）")
    p_judge.add_argument("--concurrency", type=int, default=4, help="并发数（默认 4）")
    p_judge.add_argument("--include-receipt-only", action="store_true",
                         help="把「评价回执」消息也当作问答样本评分（默认跳过这类非问答消息）")
    p_judge.set_defaults(func=cmd_judge)

    p_report = sub.add_parser("report", parents=[common], help="生成 report.md / report.html / report.csv")
    p_report.add_argument("--period", default="all", metavar="{day,week,month,all}",
                          help="统计周期：day/week/month/all，也接受 日/周/月/全部（默认 all）")
    p_report.add_argument("--format", default="md,html,csv", help="输出格式，逗号分隔：md,html,csv,xlsx")
    p_report.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_report.set_defaults(func=cmd_report)

    p_bad = sub.add_parser("badcase", parents=[common], help="挖掘 badcase 并生成改进建议")
    p_bad.add_argument("--min-severity", default="P2", choices=["P0", "P1", "P2"],
                       help="只输出该严重度及以上（P0 最严重，默认 P2=全部）")
    p_bad.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_bad.set_defaults(func=cmd_badcase)

    p_reg = sub.add_parser("regression", parents=[common], help="黄金集回归评测与升级前后对比")
    p_reg.add_argument("--golden", default=None, help="黄金集 JSONL 路径（默认 eval_service/golden_set.jsonl）")
    p_reg.add_argument("--baseline", default=None, help="baseline JSON 路径（默认 out/baseline.json）")
    p_reg.add_argument("--save-baseline", action="store_true", help="把本次结果保存为新的 baseline")
    p_reg.add_argument("--concurrency", type=int, default=4, help="并发数（默认 4）")
    p_reg.add_argument("--mock-variant", default="current", choices=["current", "baseline"],
                       help="mock 模式下取用的答案版本（演示改进/退步用）")
    p_reg.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_reg.set_defaults(func=cmd_regression)

    p_gates = sub.add_parser("gates", parents=[common],
                             help="发布卡点：七条卡点判定与阻断（ADR-D86）")
    p_gates.add_argument("--out", default=None, help="产物目录（默认 eval_service/out/）")
    p_gates.add_argument("--golden", default=None, help="黄金集路径（--run-regression 时用）")
    p_gates.add_argument("--baseline", default=None, help="baseline JSON（取基线 P0 集合）")
    p_gates.add_argument("--regression-items", default=None,
                         help="回归逐条结果 JSON（默认 <out>/regression_items.json）")
    p_gates.add_argument("--corpus-json", default=None,
                         help="语料门禁 JSON（默认 <out>/corpus.json）")
    p_gates.add_argument("--run-regression", action="store_true",
                         help="现场跑一次黄金集回归（要调 LLM，慢）")
    p_gates.add_argument("--concurrency", type=int, default=4, help="回归并发数（默认 4）")
    p_gates.add_argument("--baseline-gap", type=float, default=None,
                         help="上一批次知识缺口率（0~1）；不给则从上次快照继承")
    p_gates.add_argument("--manual-sample", type=int, default=0, help="人工抽样条数（报告要求 10~15）")
    p_gates.add_argument("--manual-conclusion", default="", help="人工确认结论（pass / fail）")
    p_gates.add_argument("--reviewer", default="", help="签核人")
    p_gates.add_argument("--store", action="store_true", help="把本次评估落 release_gate_runs 快照")
    p_gates.add_argument("--json", default=None, help="把本次评估写成 JSON")
    p_gates.set_defaults(func=cmd_gates)

    p_kb = sub.add_parser("kb-build", parents=[common], help="本地文档批量建知识库")
    p_kb.add_argument("--source", required=True, help="本地目录或文件（支持 .md/.markdown/.txt）")
    p_kb.add_argument("--dataset-id", default=None, help="目标知识库 ID（不填需配合 --create-dataset）")
    p_kb.add_argument("--create-dataset", default=None, help="先创建知识库，参数为知识库名称")
    p_kb.add_argument("--dry-run", action="store_true", help="只打印将上传的内容与分段预览，不发起写请求")
    p_kb.add_argument("--hit-test", default=None, help="导入完成后用该 query 做一次命中测试")
    p_kb.add_argument("--poll-timeout", type=int, default=300, help="索引状态轮询超时（秒）")
    p_kb.set_defaults(func=cmd_kb_build)

    p_attr = sub.add_parser("attribute", parents=[common], help="归因前置：判定问题出在资料还是系统")
    p_attr.add_argument("--samples", default=None, help="语料目录（默认项目 samples/）")
    p_attr.add_argument("--only-badcase", action="store_true", help="只归因 badcase，减少正常回答的噪声")
    p_attr.set_defaults(func=cmd_attribute)

    p_ground = sub.add_parser("grounding", parents=[common],
                              help="生成后可核验性校验：答案里的数值/编号/版本/条款是否被命中片段支撑")
    p_ground.add_argument("--only-unchecked", action="store_true", help="只处理尚未校验过的评价")
    p_ground.set_defaults(func=cmd_grounding)

    p_score = sub.add_parser("scorecard", parents=[common], help="生成文档质量记分卡与缺陷整改单")
    p_score.add_argument("--samples", default=None, help="语料目录（默认项目 samples/）")
    p_score.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_score.add_argument("--format", default="md,csv", help="输出格式，逗号分隔（默认 md,csv）")
    p_score.set_defaults(func=cmd_scorecard)

    p_dash = sub.add_parser("dashboard", parents=[common], help="启动文档质量治理看板（Windows 本地版）")
    p_dash.add_argument("--samples", default=None, help="语料目录（默认项目 samples/）")
    p_dash.add_argument("--out", default=None, help="产物目录（默认 eval_service/out/）")
    p_dash.add_argument("--host", default="127.0.0.1", help="监听地址（默认仅本机；填 0.0.0.0 可局域网访问）")
    p_dash.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口（默认 {DEFAULT_PORT}）")
    p_dash.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    p_dash.set_defaults(func=cmd_dashboard)

    p_demo = sub.add_parser("demo", parents=[common], help="一键跑通 mock 全流程")
    p_demo.add_argument("--out", default=None, help="产物目录（默认 eval_service/out/）")
    p_demo.add_argument("--quiet", action="store_true", help="精简输出")
    p_demo.set_defaults(func=cmd_demo)

    p_low = sub.add_parser("low-score", parents=[common],
                           help="低分归因清单（资料缺失 / 内容错误 / 版本过期 / 检索召回失效）")
    p_low.add_argument("--samples", default=None, help="语料目录（默认项目 samples/）")
    p_low.add_argument("--only-badcase", action="store_true", help="只统计坏例（默认坏例 + CSI 低于阈值）")
    p_low.add_argument("--csi-below", type=float, default=3.0, help="低分阈值（默认 3.0）")
    p_low.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_low.set_defaults(func=cmd_low_score)

    p_probe = sub.add_parser("probe", parents=[common],
                             help="生成覆盖探针集（每份资料 ≥8 条，安全/版本类必抽）")
    p_probe.add_argument("--samples", default=None, help="语料目录（默认项目 samples/）")
    p_probe.add_argument("--min-probes", type=int, default=MIN_PROBES_PER_DOC,
                         help=f"每份资料最少母题数（默认 {MIN_PROBES_PER_DOC}）")
    p_probe.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_probe.add_argument("--no-store", action="store_true", help="只出文件，不入库")
    p_probe.set_defaults(func=cmd_probe)

    p_verify = sub.add_parser("verify-defect", parents=[common],
                              help="单缺陷回归：重跑关联探针，通过则关闭并计入闭环率")
    p_verify.add_argument("--defect-id", default="all", help="缺陷 ID（默认 all：回归全部未驳回缺陷）")
    p_verify.add_argument("--blame", default="", choices=["", "doc", "corpus", "system"],
                          help="只回归某类归因对象（默认全部）")
    p_verify.add_argument("--probes", default=None, help="探针集 JSONL（默认 out/probe_set.jsonl）")
    p_verify.add_argument("--limit", type=int, default=3, help="每个缺陷最多重跑几条探针（默认 3）")
    p_verify.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_verify.set_defaults(func=cmd_verify_defect)

    p_fb = sub.add_parser("feedback", parents=[common],
                          help="引用资料反馈三问：导入落库 + 输出与 LLM 判定的分歧复核队列")
    p_fb.add_argument("--import-jsonl", default=None, help="门户导出的三问反馈 JSONL 路径")
    p_fb.add_argument("--out", default=None, help="输出目录（默认 eval_service/out/）")
    p_fb.set_defaults(func=cmd_feedback)

    p_rec = sub.add_parser("recompute", parents=[common],
                           help="口径变更后重算历史（用库内原始分重算 CSI/verdict/badcase）")
    p_rec.add_argument("--only-stale", action="store_true", help="只重算尚未按新口径落库（csi_mode 为空）的行")
    p_rec.set_defaults(func=cmd_recompute)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """命令行入口。

    :param argv: 参数列表，默认取 sys.argv[1:]
    :return: 进程退出码
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    try:
        return int(args.func(args))
    except DifyError as exc:
        print(f"[cli] Dify 调用失败：{exc}")
        return 1
    except KeyboardInterrupt:
        print("[cli] 已被用户中断")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
