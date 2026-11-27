"""混合检索（产品自研）：向量余弦 + 词项重合，打分口径与 RAGFlow 的 vector_similarity_weight 一致。

  hybrid = vector_weight × 向量相似度 + (1 − vector_weight) × 词项相似度

向量来自产品库（嵌入模型由配置决定），词项来自 RAGFlow 分词器（知识内核算），
因此"检索口径"和"入库口径"同源。

**取数走常驻索引**（docs/16 D91）：矩阵（已归一化）、词项集合、密级秩由
`store.retrieval_index()` 常驻内存，问句只做一次 matmul + 交集 + argsort；
切片数超过上限时该函数返回 `None`，这里退回逐题载入路径。
两条路径**共用** `normalize_matrix` / `_unit` / `_term_scores`，算式一行不差。

**可选的重排阶段**（docs/16 D53）：混合检索负责"把对的切片捞进来"，重排负责"把对的排到第一"。
配置了重排角色（`MODEL_RERANK_*` 或门户绑定的 rerank 接入配置）且 `RERANK_MODE` 非 off 时，
先按 `top_k × RERANK_CANDIDATE_FACTOR` 放大召回（阈值放宽到 `min(threshold, 0.1)`），
交给交叉编码器逐对打分，再按重排分截取 top_k；重排服务不可用时**静默回落**混合排序，
绝不因为重排挂掉而让问答失败。
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional

import numpy as np

from . import kernels
from .embedder import ModelError, ModelGateway
from .graph import annotate_communities, build_graph_entities, merge_similar_entities
from .lexicon import parse_lexicon
from .secret import RANK, current_limit, filter_rows, row_level, user_level
from .store import Store, normalize_matrix
from .textutil import terms

#: 图谱启用策略 = auto 时的触发条件（与 docs/16 D9·D15、旧 BFF `KG_TRIGGER_RE` 同口径）：
#: 只对"哪些 / 涉及 / 对比 / 汇总 / 清单"等跨文档·多跳类问题启用图谱。
KG_TRIGGER_RE = re.compile(r"哪些资料|哪几份|涉及|关联|跨文档|对比|区别|差异|汇总|清单|都有|一共有")


def kg_needed(question: str, mode: str = "auto") -> bool:
    """图谱启用策略：off/never 关、on/always 开，其余（默认 auto）按问题意图判定。"""
    mode = (mode or "auto").strip().lower()
    if mode in ("off", "false", "0", "never", "no"):
        return False
    if mode in ("on", "true", "1", "always", "yes"):
        return True
    return bool(KG_TRIGGER_RE.search(str(question or "")))


#: 重排角色的配置判据与 `/api/settings` 的凭据判据同一口径（url + 模型名都非空）。
RERANK_OFF_VALUES = ("off", "false", "0", "never", "no", "none")


def rerank_configured(gateway: ModelGateway) -> bool:
    """重排角色是否配置齐。"""
    config = gateway.resolve("rerank")
    return bool(config.get("base_url") and config.get("name"))


def rerank_enabled(gateway: ModelGateway, use_rerank: Optional[bool] = None) -> bool:
    """重排开关：显式参数优先；否则「配置了就用，`RERANK_MODE=off` 才关」（与 `KG_MODE` 同一风格）。"""
    if not rerank_configured(gateway):
        return False
    if use_rerank is not None:
        return bool(use_rerank)
    mode = (gateway.env.get("RERANK_MODE", "auto") or "auto").strip().lower()
    return mode not in RERANK_OFF_VALUES


def _apply_rerank(gateway: ModelGateway, question: str, rows: List[Dict[str, Any]],
                  hybrid: Any, order: Any, top_k: int, threshold: float):
    """放大召回 → 交叉编码器重排；返回 (新的切片顺序, {行号: 重排分})。"""
    factor = max(1, int(gateway.env.get("RERANK_CANDIDATE_FACTOR", "4") or 4))
    candidates = int(min(len(order), max(top_k * factor, top_k)))
    # 阈值放宽到 min(threshold, 0.1)：重排的意义就是从"混合分偏低但语义相关"的切片里挑出对的，
    # 沿用原阈值会把候选池卡死（与旧 BFF EXT_KB_RERANK 的放大口径一致）。
    floor = min(float(threshold), 0.1)
    picked = [int(index) for index in order[:candidates] if float(hybrid[int(index)]) >= floor]
    if len(picked) <= 1:
        return list(order), {}
    limit = max(200, int(gateway.env.get("RERANK_DOC_MAX_CHARS", "1200") or 1200))
    documents = [str(rows[index]["content"])[:limit] for index in picked]
    result = gateway.rerank(question, documents, top_n=len(picked))
    scores: Dict[int, float] = {}
    ranked: List[int] = []
    for item in result.get("results") or []:
        position = int(item.get("index") or 0)
        if not 0 <= position < len(picked):
            continue
        row_index = picked[position]
        if row_index in scores:
            continue
        ranked.append(row_index)
        scores[row_index] = float(item.get("relevance_score") or 0.0)
    if not ranked:
        return list(order), {}
    ranked_set = set(ranked)
    tail = [int(index) for index in order if int(index) not in ranked_set]
    return ranked + tail, scores


def retrieve(store: Store, gateway: ModelGateway, question: str, dataset_ids: List[str],
             top_k: int = 10, threshold: float = 0.2, vector_weight: float = 0.3,
             use_kg: bool = False, document_ids: Optional[List[str]] = None,
             use_rerank: Optional[bool] = None, max_secret: Optional[str] = None) -> Dict[str, Any]:
    """返回 {chunks: [...], total, elapsed_ms, mode, secret}。

    ``max_secret``：调用方的密级上限（公开/内部/秘密/机密）。不传则读当前请求上下文
    （服务端中间件按登录态写入），再兜底为「机密」——脚本直连调用的行为与改造前一致。
    高密切片在**打分之前**就被裁掉，不会进入候选池、不会进重排、也不会被图谱回捞。
    """
    started = time.perf_counter()
    question = (question or "").strip()
    limit = user_level(max_secret or current_limit(), "user")
    if not question or not dataset_ids:
        return {"chunks": [], "total": 0, "elapsed_ms": 0, "mode": "empty",
                "secret": {"limit": limit, "dropped": 0}}

    query_vector = np.asarray(gateway.embed_one(question), dtype=np.float32)
    # 检索索引（D91）：矩阵、词项集合、密级秩都已常驻，问句只做一次 matmul + 交集。
    # 超过 `index_max_chunks` 时返回 None，退回逐题路径（现建现算）——宁可慢，也不把内存吃穿。
    cache = store.retrieval_index(dataset_ids)
    if cache is not None:
        if cache.matrix.shape[1] != query_vector.shape[0]:
            raise ValueError(f"向量维度不一致：库内 {cache.matrix.shape[1]}，"
                             f"查询 {query_vector.shape[0]}（请重建索引）")
        positions, secret_dropped = cache.visible(RANK[limit], document_ids)
        if not len(positions):
            return {"chunks": [], "total": 0,
                    "elapsed_ms": int((time.perf_counter() - started) * 1000),
                    "mode": "no-data", "secret": {"limit": limit, "dropped": secret_dropped}}
        rows = [cache.rows[int(position)] for position in positions]
        # 全量算完再按下标取分：`matrix[positions]` 会拷贝整块矩阵（10 万片 410 MB），
        # 而一维分数数组只有几百 KB。
        vector_scores = np.clip(cache.matrix @ _unit(query_vector), 0.0, 1.0)[positions]
        token_sets = [cache.token_sets[int(position)] for position in positions]
    else:
        rows = store.vectors(dataset_ids)
        if document_ids:
            allowed = set(document_ids)
            rows = [row for row in rows if row["document_id"] in allowed]
        rows, secret_dropped = filter_rows(rows, limit)
        if not rows:
            return {"chunks": [], "total": 0,
                    "elapsed_ms": int((time.perf_counter() - started) * 1000),
                    "mode": "no-data", "secret": {"limit": limit, "dropped": secret_dropped}}
        matrix = np.vstack([row["vector"] for row in rows])
        if matrix.shape[1] != query_vector.shape[0]:
            raise ValueError(f"向量维度不一致：库内 {matrix.shape[1]}，查询 {query_vector.shape[0]}（请重建索引）")
        normalize_matrix(matrix)   # 与索引路径同一份归一化：余弦退化为点积
        vector_scores = np.clip(matrix @ _unit(query_vector), 0.0, 1.0)
        token_sets = [frozenset(_terms(row.get("tokens") or row.get("content") or ""))
                      for row in rows]

    term_scores = _term_scores(token_sets, _query_terms(question))
    hybrid = vector_weight * vector_scores + (1.0 - vector_weight) * term_scores
    order = np.argsort(-hybrid)

    # 候选池：**全部切片**（不受 threshold 限制），供图谱按实体链接回捞；
    # 向量/词项命中仍按 threshold + top_k 截取，图谱命中不另造分数、沿用切片真实混合得分。
    # 只有开了图谱才建这个池子：10 万片时它是 10 万次 dict 构造（约 60 ms），
    # 不开图谱就白花——而 `use_kg=False` 时下游根本没人读它。
    scored: Dict[str, Dict[str, Any]] = {}
    if use_kg:
        for index in order:
            score = float(hybrid[index])
            row = rows[int(index)]
            scored[row["id"]] = {"row": row, "score": score,
                                 "vector": float(vector_scores[index]),
                                 "term": float(term_scores[index])}

    # ---------------------------------------------------------------- 重排（可选）
    rank_order: List[int] = [int(index) for index in order]
    rerank_scores: Dict[int, float] = {}
    rerank_note = ""
    if rerank_enabled(gateway, use_rerank):
        try:
            rank_order, rerank_scores = _apply_rerank(gateway, question, rows, hybrid, order,
                                                      top_k, threshold)
            rerank_note = "+rerank"
        except ModelError as exc:  # 重排挂了不能拖垮问答：回落混合排序并在 mode 里如实标注
            rerank_note = "+rerank-failed"
            print(f"[retrieve] 重排不可用，回落混合排序：{exc}", flush=True)

    hits: List[Dict[str, Any]] = []
    for index in rank_order:
        score = float(hybrid[index])
        row = rows[int(index)]
        # 参与过重排的候选已把阈值放宽到 min(threshold, 0.1)，此处不再用原阈值把它们挡回去；
        # 未参与重排的切片仍按原阈值过滤，口径与不开重排时逐字一致。
        if score < threshold and index not in rerank_scores:
            continue
        if len(hits) >= top_k:
            break
        payload = row.get("meta") or {}
        clause_no = row.get("clause_no") or ""
        title_path = row.get("title_path") or ""
        doc_no = row.get("doc_no") or payload.get("doc_no") or ""
        version = row.get("version") or payload.get("version") or ""
        part_index = int(row.get("part_index") or 1)
        part_total = int(row.get("part_total") or 1)
        citation = " ".join(part for part in (doc_no, version) if part)
        if clause_no:
            citation = f"{citation} §{clause_no}".strip()
        if part_total > 1:
            citation = f"{citation} ({part_index}/{part_total})"
        hit = {
            "id": row["id"],
            "content": row["content"],
            "document_id": row["document_id"],
            "document_name": row.get("doc_name") or "",
            "document_keyword": row.get("doc_name") or "",
            "dataset_id": row["dataset_id"],
            "similarity": round(score, 6),
            "vector_similarity": round(float(vector_scores[index]), 6),
            "term_similarity": round(float(term_scores[index]), 6),
            "important_keywords": row.get("keywords") or [],
            "metadata": payload,
            "doc_no": doc_no,
            "version": version,
            # 条款级溯源（docs/18 6.5.1.2 / docs/19 三期）：引用可定位到具体条款
            "clause_no": clause_no,
            "title_path": title_path,
            "part_index": part_index,
            "part_total": part_total,
            "citation": citation.strip(),
            # 资料密级（docs/16 D71）：引用面板与审计据此显示"这条来自什么密级的资料"
            "secret_level": row_level(row),
        }
        if index in rerank_scores:
            hit["rerank_score"] = round(float(rerank_scores[index]), 6)
        hits.append(hit)

    # 图谱命中与向量/词项命中**合并**（按 id 去重、按真实得分排序后截断 top_k）。
    # 旧实现用「混合命中自己的 id 集合」过滤混合命中，导致图谱一旦有结果就把正常结果全部丢弃。
    kg_hits = _graph_hits(store, dataset_ids, question, scored) if use_kg else []
    if kg_hits:
        merged = {hit["id"]: hit for hit in hits}
        for hit in kg_hits:
            merged.setdefault(hit["id"], hit)
        if rerank_scores:
            # 重排生效时按**重排后的名次**合并（图谱回捞的切片也有真实名次，不会被打回原处）
            position = {rows[index]["id"]: rank for rank, index in enumerate(rank_order)}
            hits = sorted(merged.values(), key=lambda hit: position.get(hit["id"], 10 ** 6))[:top_k]
        else:
            hits = sorted(merged.values(), key=lambda hit: hit["similarity"], reverse=True)[:top_k]

    return {
        "chunks": hits,
        "total": len(hits),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "mode": "hybrid" + ("+kg" if use_kg and kg_hits else "") + rerank_note,
        "weights": {"vector": vector_weight, "term": round(1 - vector_weight, 4)},
        "candidates": len(rows),
        "reranked": len(rerank_scores),
        "secret": {"limit": limit, "dropped": secret_dropped},
    }


def _unit(vector: Any) -> Any:
    """单位化（余弦的分母）。**唯一实现**：索引路径与逐题路径共用，浮点运算顺序必须一致。"""
    return vector / (np.linalg.norm(vector) or 1.0)


def _term_scores(token_sets: List[frozenset], query_terms: set) -> Any:
    """词项重合得分（**唯一实现**，D91）：索引路径与逐题路径都调它。

    公式与改造前逐字一致：``|交集| / sqrt(|问句词项| × |切片词项|) × 3``，截到 [0,1]。
    索引只是把「每片现切词」换成「构建时切一次」，算式本身一行未改。
    """
    scores = np.zeros(len(token_sets), dtype=np.float32)
    if not query_terms:
        return scores
    denominator = len(query_terms) ** 0.5
    for position, tokens in enumerate(token_sets):
        if not tokens:
            continue
        scores[position] = len(query_terms & tokens) / (denominator * len(tokens) ** 0.5) * 3.0
    np.clip(scores, 0.0, 1.0, out=scores)
    return scores


def _query_terms(question: str) -> set:
    """查询侧词项：**直接用知识内核（RAGFlow）分词器**，与入库口径同源。

    旧实现把原始问句交给 `_terms()`，而 `_terms()` 的「已分词」判断恒为真
    （含空格即整段切分），导致「发射机冷却液液位低于 1/3 时能否短时开机运行？」
    这类含空格的中文问句被切成 3 个巨型词项、与库内任意切片零重合 →
    词项得分恒为 0，混合分只剩 0.3 的向量项，相关问句几乎必然低于阈值而召回为空。
    """
    try:
        tokenized = kernels.tokenize_batch([question])[0]
    except Exception:  # noqa: BLE001
        tokenized = ""
    terms = {word for word in (tokenized or "").split() if word}
    return terms or set(_terms(question))


def _terms(text: str) -> List[str]:
    """词项切分。**实现已下沉到 `textutil.terms`**（D91）：检索索引的预建词项集合
    也要用它，两处必须是同一份代码，否则索引里的词与问句切的词不是一套口径。
    保留本名只为兼容既有调用点。"""
    return terms(text)


def _graph_hits(store: Store, dataset_ids: List[str], question: str,
                scored: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    """图谱检索：实体名与问题做子串匹配 → 回捞该实体覆盖切片的真实混合得分 top-2。

    修正点：① 匹配方式由「字符二元组精确等于实体全名」改为「实体名是问题子串」
    （长度 ≥2，ASCII 忽略大小写）——原逻辑对中文几乎必然空转；② 相似度不再写死 0.99，
    直接沿用该切片在混合检索里的真实得分；③ 文档名 / 文号 / 版本从检索行补齐。
    """
    if not question or not scored:
        return []
    probe = question.lower()
    hits: List[Dict[str, Any]] = []
    seen: set = set()
    for dataset_id in dataset_ids:
        entries = [entry for entry in scored.values()
                   if entry["row"]["dataset_id"] == dataset_id]
        if not entries:
            continue
        graph = store.get_graph(dataset_id)
        for node in graph.get("nodes") or []:
            name = str(node.get("name") or "").strip()
            if len(name) < 2:
                continue
            needle = name.lower()
            if needle not in probe:
                continue
            matched = [entry for entry in entries
                       if needle in str(entry["row"].get("content") or "").lower()
                       or any(needle in str(keyword).lower()
                              for keyword in (entry["row"].get("keywords") or []))]
            matched.sort(key=lambda entry: entry["score"], reverse=True)
            for entry in matched[:2]:
                row = entry["row"]
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                payload = row.get("meta") or {}
                clause_no = row.get("clause_no") or ""
                doc_no = row.get("doc_no") or payload.get("doc_no") or ""
                version = row.get("version") or payload.get("version") or ""
                citation = " ".join(part for part in (doc_no, version) if part)
                if clause_no:
                    citation = f"{citation} §{clause_no}".strip()
                hits.append({
                    "id": row["id"],
                    "content": row["content"],
                    "document_id": row["document_id"],
                    "document_name": row.get("doc_name") or "",
                    "document_keyword": row.get("doc_name") or "",
                    "dataset_id": dataset_id,
                    "similarity": round(entry["score"], 6),
                    "vector_similarity": round(entry["vector"], 6),
                    "term_similarity": round(entry["term"], 6),
                    "important_keywords": row.get("keywords") or [],
                    "metadata": {"source": "graph", "entity": name},
                    "doc_no": doc_no,
                    "version": version,
                    "clause_no": clause_no,
                    "title_path": row.get("title_path") or "",
                    "part_index": int(row.get("part_index") or 1),
                    "part_total": int(row.get("part_total") or 1),
                    "citation": citation.strip(),
                })
    return hits


def build_graph(store: Store, dataset_id: str, max_nodes: int = 400, max_edges: int = 800,
                graphdb: Any = None, gateway: Any = None, per_node: int = 6) -> Dict[str, Any]:
    """知识图谱构建流水线（**全程不用生成式大模型**）：

      1. 词典驱动：从语料自带的对照表/版本台账解析权威实体与关系（部件↔代号、缩略语含义、
         资料↔现行版本、已作废版本）；
      2. 规则抽词 + 切片共现：得到同文档 / 跨资料的关系；
      3. 嵌入归并：只用嵌入模型（bge-m3）算相似度，合并同义实体；
      4. 社区发现：纯图算法，给节点打社区号，供前端按社区着色/聚合；
      5. 同时写入自研图库与产品库：图库是权威存储（Cypher 查询、多跳关联），
         产品库里的图只在图库不可达时作为只读兜底。
    """
    chunks = store.list_chunks(dataset_id=dataset_id, limit=5000)
    lexicon = parse_lexicon(chunks)
    result = build_graph_entities(chunks, top_n=max_nodes, max_edges=max_edges, lexicon=lexicon,
                                  per_node=per_node)
    if gateway is not None:
        merged_nodes, merged_edges, merge_stats = merge_similar_entities(
            result["nodes"], result["edges"], gateway, protected=set(lexicon.terms))
        result["nodes"], result["edges"] = merged_nodes, merged_edges
        result["stats"]["merge"] = merge_stats
        result["stats"]["node_count"] = len(merged_nodes)
        result["stats"]["edge_count"] = len(merged_edges)
    annotate_communities(result)
    nodes = [{"id": item["id"], "name": item["name"], "category": item.get("category") or "术语",
              "weight": float(item["value"]), "community": item.get("community") or ""}
             for item in result["nodes"]]
    store.replace_graph(dataset_id, nodes, result["edges"])
    payload: Dict[str, Any] = {"nodes": result["nodes"], "edges": result["edges"],
                               "stats": result["stats"], "entity_count": len(result["nodes"]),
                               "relation_count": len(result["edges"]), "graphdb": None}
    if graphdb is not None and getattr(graphdb, "enabled", False):
        dataset = store.get_dataset(dataset_id) or {}
        try:
            stats = graphdb.replace_dataset_graph(dataset_id, dataset.get("name") or dataset_id,
                                                  result["nodes"], result["edges"])
            payload["graphdb"] = {"backend": "graph", "ok": True, **stats}
        except Exception as exc:  # noqa: BLE001
            payload["graphdb"] = {"backend": "graph", "ok": False, "error": str(exc)[:300]}
    return payload
