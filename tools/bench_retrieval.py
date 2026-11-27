# -*- coding: utf-8 -*-
"""检索性能基准（O3）：切片规模 × 单题耗时的离线可复现测量。

为什么需要它
    `notes/V8.3设计报告-代码对照` O3 的目标是「10 万片规模下 QPS 提升一个数量级」，
    但当时只有 1702 片、无感，也没有任何可复现的测量口径 —— 于是「优化了多少」只能靠感觉。
    本脚本把「造多大规模的库 → 跑多少题 → 报 p50/p95」固化成一条命令，改检索前后各跑一次即可对比。

测什么、不测什么
    只测**产品侧检索**：`store.vectors()` 取数 + 打分 + 排序 + 组装命中。
    **不含**嵌入模型与知识内核分词的网络往返（那两项是外部服务、与切片规模无关，
    混进来只会让数字随机器负载乱跳）。因此 `--kernel local` 用本进程内的
    `kernels._simple_tokens` 顶替内核分词，形状与内核可用时一致（空格分隔词）。
    真实端到端延迟仍以 `tools/eval_retrieval.py`（打 8090/8095）为准。

判据
    规模每 ×10，理想情况耗时也只 ×10（线性）；若出现超线性（如 ×30），说明有
    「每题重建全量结构」的热点。本脚本会打印**每千片单题耗时**，这个值应当基本持平。

用法
    python tools/bench_retrieval.py                          # 1k / 10k 两档
    python tools/bench_retrieval.py --sizes 1000,10000,100000
    python tools/bench_retrieval.py --repeat 30 --json-out bench.json
    python tools/bench_retrieval.py --profile                # 附带热点函数表

注意：合成库写在临时目录，跑完即删（`--keep` 保留）。10 万片约 410 MB 库 + 1 GB 内存。
"""

from __future__ import annotations

import argparse
import cProfile
import gc
import io
import json
import pstats
import random
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

REPO = Path(__file__).resolve().parents[1]
#: 与 `tools/selftest_offline.py` 同法：把 `platform/` 当包根，避开标准库 `platform` 同名冲突
sys.path.insert(0, str(REPO / "platform"))

from product.store import Store          # noqa: E402
from product import retriever as rt      # noqa: E402

#: 造语料用的装备类词表（中文为主，掺型号/编号，贴近真实资料的词面）
WORDS = [
    "液压", "举升", "系统", "操作规程", "冷却液", "液位", "发射机", "功放", "电源",
    "蓄电池", "充电", "配电", "保险", "继电器", "天线", "伺服", "驱动", "减速器",
    "润滑", "密封", "油滤", "压力", "温度", "转速", "振动", "噪声", "接地", "屏蔽",
    "检修", "保养", "故障", "排除", "更换", "拆装", "力矩", "间隙", "标定", "校准",
    "联调", "测试", "记录", "台账", "履历", "备件", "库存", "寿命", "磨损", "腐蚀",
    "绝缘", "耐压", "泄漏", "报警", "联锁", "保护", "限位", "行程", "流量", "阀体",
]


class StubGateway:
    """只提供检索用到的三个面：`embed_one` / `resolve` / `env`（鸭子类型，不建 HTTP 客户端）。"""

    def __init__(self, base: np.ndarray):
        self.env: Dict[str, str] = {}
        # 问句向量就用基向量：库内有 5% 切片沿同方向（加 0.05 噪声，余弦≈0.53），
        # 才会真的产生 top_k 命中。若问句也加噪，两者余弦会掉到 0.16、被默认阈值 0.2 全部筛掉，
        # 排序与命中组装那段就跑不到（基准会退化成「只测到算分、没测到组装」）。
        self._query = base / (np.linalg.norm(base) or 1.0)

    def embed_one(self, text: str) -> List[float]:
        return self._query.tolist()

    def resolve(self, role: str) -> Dict[str, Any]:
        return {}


def _content(rng: random.Random, target: int = 800) -> str:
    parts: List[str] = []
    size = 0
    while size < target:
        word = rng.choice(WORDS)
        seg = f"{word}{rng.choice(WORDS)}{rng.randint(1, 999)}"
        parts.append(seg)
        size += len(seg) + 1
    return "，".join(parts)


def _tokens(content: str) -> str:
    """模拟内核分词结果：空格分隔的短词（真实库 tokens 平均 900 字符 / 约 150 词）。"""
    out: List[str] = []
    for seg in content.replace("，", " ").split():
        out.append(seg[:2])
        if len(seg) > 2:
            out.append(seg[2:])
    return " ".join(out)


def build(store: Store, count: int, dim: int, base: np.ndarray, seed: int = 7,
          per_doc: int = 2000, relevant: float = 0.05) -> str:
    """灌一个合成数据集，返回 dataset_id。字段形状与真实库一致（`vectors()` 的 SELECT 全用上）。

    `relevant` 比例的切片向量沿 `base` 方向（加噪），其余为随机方向 —— 这样阈值筛选、
    top_k 截取、命中组装都按真实分布走一遍，而不是「全部不命中」的空转。
    """
    rng = random.Random(seed)
    nrng = np.random.default_rng(seed)
    dataset_id = "bench-ds"
    docs = max(1, (count + per_doc - 1) // per_doc)
    with store.connect() as conn:
        conn.execute("DELETE FROM chunks WHERE dataset_id = ?", (dataset_id,))
        conn.execute("DELETE FROM documents WHERE dataset_id = ?", (dataset_id,))
        conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))
        conn.execute(
            "INSERT INTO datasets (id,name,description,chunk_method,parser_config,embedding_model,"
            "created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (dataset_id, "性能基准库", "bench", "naive", "{}", "bench-embed",
             "2026-10-22 00:00:00", "2026-10-22 00:00:00"))
        conn.executemany(
            "INSERT INTO documents (id,dataset_id,name,stored_path,size,status,progress,message,"
            "chunk_count,meta,created_at,updated_at,enabled) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [(f"doc-{index}", dataset_id, f"资料-{index}.pdf", "", 0, "SUCCESS", 1.0, "",
              per_doc, json.dumps({"doc_no": f"HYS-BM-{index:03d}", "version": "V1.0"},
                                  ensure_ascii=False),
              "2026-10-22 00:00:00", "2026-10-22 00:00:00", 1)
             for index in range(docs)])
        batch: List[tuple] = []
        for index in range(count):
            content = _content(rng)
            noise = nrng.standard_normal(dim).astype(np.float32)
            if index % max(1, int(1 / relevant)) == 0:
                # 0.05×噪声在 1024 维下范数约 1.6，与 base 的余弦 ≈0.53，混合分才过得了默认阈值 0.2
                vector = base + 0.05 * noise
            else:
                vector = noise
            batch.append((
                f"c{index:08d}", dataset_id, f"doc-{index // per_doc}", index, content,
                _tokens(content),
                json.dumps(rng.sample(WORDS, 4), ensure_ascii=False),
                vector.tobytes(), dim, 1, "2026-10-22 00:00:00",
                f"{index // 10 + 1}.1", "第 1 章 > 第 1 节", f"HYS-BM-{index // per_doc:03d}",
                "V1.0", 1, 1, None))
            if len(batch) >= 2000:
                _flush(conn, batch)
                batch.clear()
        if batch:
            _flush(conn, batch)
        conn.commit()
    return dataset_id


CHUNK_SQL = (
    "INSERT OR REPLACE INTO chunks (id,dataset_id,document_id,seq,content,tokens,keywords,"
    "embedding,dim,available,created_at,clause_no,title_path,doc_no,version,part_index,"
    "part_total,slice_meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")


def _flush(conn: Any, batch: List[tuple]) -> None:
    conn.executemany(CHUNK_SQL, batch)


def _percentile(values: List[float], ratio: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round(ratio * (len(ordered) - 1)))))
    return ordered[index]


def run_size(count: int, args: argparse.Namespace, root: Path) -> Dict[str, Any]:
    db_path = root / f"bench-{count}.db"
    store = Store(db_path)
    base_rng = np.random.default_rng(17)
    base = base_rng.standard_normal(args.dim).astype(np.float32)
    base = base / (np.linalg.norm(base) or 1.0)
    started = time.perf_counter()
    dataset_id = build(store, count, args.dim, base)
    build_s = time.perf_counter() - started
    size_mb = db_path.stat().st_size / 1024 / 1024

    gateway = StubGateway(base)
    question = "发射机冷却液液位低于三分之一时能否短时开机运行"
    kwargs = dict(top_k=args.top_k, threshold=args.threshold, vector_weight=args.vector_weight)

    # 取数单独计时：`vectors()` 是公开方法，直接测它，就能把「载入」与「算分」分开。
    # **只测一次**：10 万片一次载入就约 750 MB，连测三次等于反复吃满内存（实测 MemoryError）。
    mark = time.perf_counter()
    rows = store.vectors([dataset_id])
    load_ms = (time.perf_counter() - mark) * 1000
    row_count = len(rows)
    del rows
    gc.collect()

    rt.retrieve(store, gateway, question, [dataset_id], **kwargs)  # warmup（首题含页面缓存冷启动）
    elapsed: List[float] = []
    for _ in range(args.repeat):
        mark = time.perf_counter()
        result = rt.retrieve(store, gateway, question, [dataset_id], **kwargs)
        elapsed.append((time.perf_counter() - mark) * 1000)

    profile_text = ""
    if args.profile:
        profiler = cProfile.Profile()
        profiler.enable()
        rt.retrieve(store, gateway, question, [dataset_id], **kwargs)
        profiler.disable()
        stream = io.StringIO()
        pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(14)
        profile_text = stream.getvalue()

    median = statistics.median(elapsed)
    result_summary = {
        "chunks": count,
        "rows_loaded": row_count,
        "db_mb": round(size_mb, 1),
        "build_s": round(build_s, 1),
        "load_ms_p50": round(load_ms, 1),
        "load_ms_p95": round(load_ms, 1),
        "query_ms_p50": round(median, 1),
        "query_ms_p95": round(_percentile(elapsed, 0.95), 1),
        "query_ms_min": round(min(elapsed), 1),
        "qps": round(1000.0 / median, 2) if median else 0.0,
        "ms_per_1k_chunks": round(median / (count / 1000.0), 2),
        "hits": result.get("total"),
        "candidates": result.get("candidates"),
        "mode": result.get("mode"),
        "profile": profile_text,
    }
    # 这一档的索引矩阵（10 万片 410 MB）在换下一档前就该释放，否则两档叠加直接 OOM
    store._index_cache.clear()
    store.close()
    gc.collect()
    return result_summary


def main() -> int:
    parser = argparse.ArgumentParser(description="检索性能基准（切片规模 × 单题耗时）")
    parser.add_argument("--sizes", default="1000,10000",
                        help="切片规模，逗号分隔（10 万片约需 410MB 磁盘 + 1GB 内存）")
    parser.add_argument("--repeat", type=int, default=15, help="每档计时次数")
    parser.add_argument("--dim", type=int, default=1024)
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--threshold", type=float, default=0.2)
    parser.add_argument("--vector-weight", type=float, default=0.3)
    parser.add_argument("--profile", action="store_true", help="附带热点函数表（cProfile）")
    parser.add_argument("--keep", action="store_true", help="保留临时库")
    parser.add_argument("--json-out", default="", help="把结果写到该 JSON 文件")
    args = parser.parse_args()

    # 内核分词在本进程内就地替换：基准只测产品侧，避免外部服务往返污染数字
    rt.kernels.tokenize_batch = lambda texts: [" ".join(rt.kernels._simple_tokens(text))
                                               for text in texts]

    root = Path(tempfile.mkdtemp(prefix="bench-retrieval-"))
    sizes = [int(item) for item in args.sizes.split(",") if item.strip()]
    results: List[Dict[str, Any]] = []
    try:
        print(f"检索性能基准：dim={args.dim} top_k={args.top_k} threshold={args.threshold} "
              f"vector_weight={args.vector_weight} repeat={args.repeat}")
        print(f"临时目录 {root}")
        print("-" * 96)
        print(f"{'切片数':>8} {'载入p50':>9} {'单题p50':>9} {'单题p95':>9} {'QPS':>7} "
              f"{'每千片ms':>9} {'命中':>5} {'库MB':>7}")
        for size in sizes:
            item = run_size(size, args, root)
            results.append(item)
            print(f"{item['chunks']:>8} {item['load_ms_p50']:>9} {item['query_ms_p50']:>9} "
                  f"{item['query_ms_p95']:>9} {item['qps']:>7} {item['ms_per_1k_chunks']:>9} "
                  f"{item['hits']:>5} {item['db_mb']:>7}")
            if args.profile and item["profile"]:
                print(item["profile"])
        print("-" * 96)
        if len(results) >= 2:
            first, last = results[0], results[-1]
            scale = last["chunks"] / first["chunks"]
            growth = last["query_ms_p50"] / max(first["query_ms_p50"], 1e-9)
            verdict = "线性（无规模热点）" if growth <= scale * 1.6 else "超线性（存在每题重建全量的热点）"
            print(f"规模 ×{scale:.0f} → 耗时 ×{growth:.1f}；每千片耗时 "
                  f"{first['ms_per_1k_chunks']} → {last['ms_per_1k_chunks']} ms ⇒ {verdict}")
        if args.json_out:
            Path(args.json_out).write_text(
                json.dumps({"args": vars(args), "results": results}, ensure_ascii=False, indent=2),
                encoding="utf-8")
            print(f"结果已写入 {args.json_out}")
    finally:
        if args.keep:
            print(f"[keep] 临时目录保留：{root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
