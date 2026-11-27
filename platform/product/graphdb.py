"""图数据库后端（自研 Rust 图库 `D:\\app\\Graph`）：HTTP/JSON + Cypher 执行。

**为什么换掉 Neo4j（2026-10-21）**：

  * 目标机是麒麟 ARM64；Neo4j 要拖一个 JVM、一个独立进程、一个 7456 端口，离线包还得塞 JRE。
    自研图库是单个二进制，`graphctl serve --data-dir ...` 直接起，国产化适配清单里本来就要求它；
  * 现有 Cypher 用法（MATCH / OPTIONAL MATCH / UNWIND / WHERE ... CONTAINS / 聚合 / MERGE）
    自研库全部支持，接口是 `POST /api/cypher {"query": "...", "params": {...}}`，
    与 Neo4j HTTP Query API 同形，切换成本只在客户端这一层；
  * 图规模是几百实体、上千关系，自研库的落盘引擎（WAL + 检查点）已经够用，
    且不再有"Neo4j 副本写失败、门户与库内不一致"的问题——图库是唯一权威存储，
    产品库里的 graph_nodes / graph_edges 退化为图库不可达时的只读兜底。

**多知识库隔离**：自研库没有 Neo4j 的 database 概念，这里用节点属性 `dataset` 做逻辑分区
（与 Neo4j 时期的做法一致），节点再加 `eid` 存业务 id、`category` 存语义类别；
关系按 `TYPE_BY_RELATION` 落成真实类型（HAS_CODE / CURRENT_VERSION / OBSOLETE / CO_OCCURS），
中文关系名存在 `relation` 属性里供界面显示。

**为什么最短路径在应用层做**：自研库的 `shortestPath()` 规划在 graph-algo（M3），
当前查询引擎不支持；数据集只有几百节点，拉一次边表跑双向 BFS 是毫秒级。
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

#: 动态标签/关系类型要加反引号；用 chr 拼出来，避免源码里出现裸反引号
BT = chr(96)

#: 语义类别 → 领域标签（与 Neo4j 时期同一套图模型，界面文案不用改）
LABEL_BY_CATEGORY: Dict[str, str] = {
    "部件": "Part",
    "参数": "Parameter",
    "代号": "Code",
    "资料": "Document",
    "版本": "Version",
    "术语": "Term",
    "缩略语": "Abbreviation",
}
#: 中文关系 → 关系类型
TYPE_BY_RELATION: Dict[str, str] = {
    "代号": "HAS_CODE",
    "含义": "MEANS",
    "现行版本": "CURRENT_VERSION",
    "已作废": "OBSOLETE",
    "同文档": "CO_OCCURS",
    "跨资料": "CO_OCCURS",
}
DEFAULT_TYPE = "RELATED"
#: 共现边按 scope 再分，便于按"同文档/跨资料"过滤
SCOPE_BY_RELATION: Dict[str, str] = {"同文档": "same_document", "跨资料": "cross_document"}

#: 版本关系的中英文双写：历史数据可能存中文关系名，新写入用类型
CURRENT_RELATIONS = ("现行版本", "CURRENT_VERSION")
OBSOLETE_RELATIONS = ("已作废", "OBSOLETE")

#: 实体属性索引（图库支持 CREATE INDEX ... IF NOT EXISTS，建一次即可）
_INDEX_PROPS = ("dataset", "eid", "name")


class GraphDBError(RuntimeError):
    """图库调用失败（错误信息可直接展示）。"""


class GraphDB:
    """自研图库的 HTTP 客户端：Cypher 执行 + 建图 + 图查询。"""

    backend = "graph"

    def __init__(self, url: str, timeout: float = 120.0):
        self.url = (url or "").rstrip("/")
        self.timeout = timeout
        self._schema_ready = False
        # 复用连接：建图要连发十几次请求，共享 Client 能省掉重复握手
        self._client = httpx.Client(timeout=timeout)

    # ------------------------------------------------------------ 基础
    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def cypher(self, statement: str, parameters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """执行一条 Cypher，返回 {columns, rows, nodes, edges, stats}。"""
        if not self.enabled:
            raise GraphDBError("图数据库未配置（GRAPH_URL）")
        try:
            response = self._client.post(f"{self.url}/api/cypher",
                                         json={"query": statement, "params": parameters or {}})
        except httpx.HTTPError as exc:
            raise GraphDBError(f"图数据库不可达（{self.url}）：{exc}") from exc
        if response.status_code >= 400:
            detail = response.text[:300]
            try:
                error = (response.json() or {}).get("error") or {}
                if error.get("message"):
                    detail = str(error["message"])
                    if error.get("hint"):
                        detail += "（" + str(error["hint"]) + "）"
            except ValueError:
                pass
            raise GraphDBError(f"Cypher 执行失败（HTTP {response.status_code}）：{detail}")
        return response.json()

    def rows(self, statement: str, parameters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        payload = self.cypher(statement, parameters)
        columns = payload.get("columns") or []
        return [dict(zip(columns, row)) for row in payload.get("rows") or []]

    def _scalar(self, statement: str, parameters: Optional[Dict[str, Any]] = None,
                field: str = "") -> Any:
        rows = self.rows(statement, parameters)
        if not rows:
            return None
        return rows[0].get(field) if field else next(iter(rows[0].values()), None)

    def health(self) -> Dict[str, Any]:
        start = time.perf_counter()
        try:
            info = self._client.get(self.url + "/api/health", timeout=10.0).json()
            stats = self._client.get(self.url + "/api/stats", timeout=10.0).json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"reachable": False, "backend": self.backend,
                    "error": str(exc)[:200], "uri": self.url}
        return {"reachable": True, "backend": self.backend, "uri": self.url,
                "version": info.get("version"), "storage": info.get("storage"),
                "nodes": int(stats.get("nodes") or 0),
                "relationships": int(stats.get("edges") or 0),
                "latency_ms": round((time.perf_counter() - start) * 1000, 1)}

    # ------------------------------------------------------------ 建模：索引
    def ensure_schema(self, force: bool = False) -> None:
        """建实体属性索引（幂等）。"""
        if self._schema_ready and not force:
            return
        for prop in _INDEX_PROPS:
            try:
                self.cypher(f"CREATE INDEX idx_entity_{prop} IF NOT EXISTS "
                            f"FOR (n:Entity) ON (n.{prop})")
            except GraphDBError:
                # 老版本图库不认 IF NOT EXISTS：索引已存在时报错不影响后续查询
                pass
        self._schema_ready = True

    def model(self) -> Dict[str, Any]:
        """图模型自述：标签 / 关系类型 / 约束 / 索引。

        自研库的 `GET /api/schema` 返回**全库**标签（可能混着别的项目的数据），
        这里只把本产品的实体标签体系报出去，其余标签单列在 other_labels 里，如实但不混淆。
        """
        self.ensure_schema()
        try:
            raw = self._client.get(self.url + "/api/schema", timeout=30.0).json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GraphDBError(f"读取图模型失败：{exc}") from exc
        known = set(LABEL_BY_CATEGORY.values())
        labels, other = [], []
        for item in raw.get("labels") or []:
            name = str(item.get("label") or "")
            if name in known or name == "Entity":
                labels.append({"label": name, "count": int(item.get("count") or 0),
                               "properties": item.get("properties") or []})
            elif name != "Dataset":
                other.append({"label": name, "count": int(item.get("count") or 0)})
        types = [str(item.get("type")) for item in raw.get("relationship_types") or []
                 if item.get("type") in set(TYPE_BY_RELATION.values())]
        return {"labels": sorted({item["label"] for item in labels}),
                "relationship_types": sorted(types),
                "by_label": labels, "other_labels": other,
                "constraints": [
                    {"name": "entity_eid_unique", "type": "APPLICATION",
                     "labels": ["Entity"], "props": ["dataset", "eid"]},
                ],
                "indexes": [{"name": f"idx_entity_{prop}", "type": "RANGE",
                             "labels": ["Entity"], "props": [prop], "state": "ONLINE"}
                            for prop in _INDEX_PROPS],
                "label_by_category": LABEL_BY_CATEGORY, "type_by_relation": TYPE_BY_RELATION}

    # ------------------------------------------------------------ 写图
    def replace_dataset_graph(self, dataset_id: str, dataset_name: str,
                              nodes: List[Dict[str, Any]], edges: List[Dict[str, Any]]) -> Dict[str, Any]:
        """整库替换某个知识库的图：先按 dataset 清空，再按标签/关系类型分批写入。"""
        self.ensure_schema()
        self.cypher("MATCH (n:Entity {dataset: $dataset}) DETACH DELETE n", {"dataset": dataset_id})
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for node in nodes:
            category = node.get("category") or "术语"
            label = LABEL_BY_CATEGORY.get(category) or ""
            grouped.setdefault(label, []).append({
                "id": str(node["id"]), "name": str(node["name"]),
                "category": category, "weight": float(node.get("value") or node.get("weight") or 0),
                "community": str(node.get("community") or ""),
            })
        for label, rows in grouped.items():
            marker = (":" + BT + label + BT) if label else ""
            self.cypher(
                "UNWIND $rows AS row CREATE (n:Entity" + marker + " {dataset: $dataset, "
                "eid: row.id, name: row.name, category: row.category, "
                "weight: row.weight, community: row.community})",
                {"rows": rows, "dataset": dataset_id})

        grouped_edges: Dict[str, List[Dict[str, Any]]] = {}
        for edge in edges:
            relation = edge.get("relation") or "共现"
            rtype = TYPE_BY_RELATION.get(relation, DEFAULT_TYPE)
            grouped_edges.setdefault(rtype, []).append({
                "source": str(edge["source"]), "target": str(edge["target"]),
                "relation": relation, "weight": float(edge.get("weight") or 1),
            })
        for rtype, rows in grouped_edges.items():
            self.cypher(
                "UNWIND $rows AS row "
                "MATCH (a:Entity {dataset: $dataset, eid: row.source}) "
                "MATCH (b:Entity {dataset: $dataset, eid: row.target}) "
                "CREATE (a)-[:" + BT + rtype + BT + " {dataset: $dataset, "
                "relation: row.relation, weight: row.weight}]->(b)",
                {"rows": rows, "dataset": dataset_id})

        # 知识库节点：记构建时间，也让图库里能按库浏览
        self.cypher(
            "MERGE (d:Dataset {id: $dataset}) SET d.name = $name, d.updated_at = $stamp",
            {"dataset": dataset_id, "name": dataset_name, "stamp": stamp})
        return self.stats(dataset_id)

    def stats(self, dataset_id: str) -> Dict[str, Any]:
        nodes = int(self._scalar("MATCH (n:Entity {dataset: $dataset}) RETURN count(n) AS n",
                                 {"dataset": dataset_id}, "n") or 0)
        relationships = int(self._scalar(
            "MATCH (:Entity {dataset: $dataset})-[r]->(:Entity {dataset: $dataset}) "
            "RETURN count(r) AS n", {"dataset": dataset_id}, "n") or 0)
        built_at = str(self._scalar(
            "MATCH (d:Dataset {id: $dataset}) RETURN coalesce(d.updated_at, '') AS t",
            {"dataset": dataset_id}, "t") or "")
        return {"nodes": nodes, "relationships": relationships, "built_at": built_at}

    def delete_dataset(self, dataset_id: str) -> None:
        self.cypher("MATCH (n:Entity {dataset: $dataset}) DETACH DELETE n", {"dataset": dataset_id})
        self.cypher("MATCH (d:Dataset {id: $dataset}) DETACH DELETE d", {"dataset": dataset_id})

    # ------------------------------------------------------------ 读图（门户数据面）
    def graph_payload(self, dataset_id: str, limit: int = 400) -> Dict[str, Any]:
        """整图读回：节点带类别/社区/度数，边只保留两端都在返回节点内的。"""
        nodes = self.rows(
            "MATCH (n:Entity {dataset: $dataset}) "
            "OPTIONAL MATCH (n)-[r]-(:Entity {dataset: $dataset}) "
            "RETURN n.eid AS id, n.name AS name, coalesce(n.category, '术语') AS category, "
            "       coalesce(n.community, '') AS community, coalesce(n.weight, 0) AS value, "
            "       count(r) AS degree ORDER BY value DESC LIMIT $limit",
            {"dataset": dataset_id, "limit": max(1, int(limit))})
        keep = {str(node["id"]) for node in nodes}
        edges = self.rows(
            "MATCH (a:Entity {dataset: $dataset})-[r]->(b:Entity {dataset: $dataset}) "
            "RETURN a.eid AS source, b.eid AS target, "
            "       coalesce(r.relation, type(r)) AS relation, type(r) AS type, "
            "       coalesce(r.weight, 1) AS weight ORDER BY weight DESC LIMIT $limit",
            {"dataset": dataset_id, "limit": max(1, int(limit)) * 2})
        edges = [edge for edge in edges
                 if str(edge["source"]) in keep and str(edge["target"]) in keep]
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------ 查询
    def search_entities(self, dataset_id: str, keyword: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        """实体检索：多词 AND 粗筛后按相关度打分（全等 > 前缀 > 包含 > 部分命中）。"""
        keyword = (keyword or "").strip()
        params: Dict[str, Any] = {"dataset": dataset_id, "limit": max(int(limit) * 6, 60)}
        where = ""
        terms = [term for term in keyword.replace("\u3000", " ").split(" ") if term]
        for index, term in enumerate(terms):
            params[f"t{index}"] = term
            where += (" AND " if where else " WHERE ") + f"n.name CONTAINS $t{index}"
        rows = self.rows(
            "MATCH (n:Entity {dataset: $dataset})" + where + " "
            "OPTIONAL MATCH (n)-[r]-(:Entity {dataset: $dataset}) "
            "RETURN n.eid AS id, n.name AS name, coalesce(n.category, '术语') AS category, "
            "       coalesce(n.weight, 0) AS weight, count(r) AS degree "
            "ORDER BY weight DESC LIMIT $limit", params)
        scored: List[Dict[str, Any]] = []
        for row in rows:
            name = str(row.get("name") or "")
            if not keyword or name == keyword:
                score = 1.0
            elif name.startswith(keyword):
                score = 0.9
            elif keyword in name:
                score = 0.8
            else:
                hit = sum(1 for term in terms if term in name)
                score = round(0.4 + 0.3 * hit / max(1, len(terms)), 3)
            scored.append({**row, "score": score})
        scored.sort(key=lambda item: (item["score"], float(item.get("weight") or 0),
                                      int(item.get("degree") or 0)), reverse=True)
        return scored[:max(1, int(limit))]

    def neighbours(self, dataset_id: str, entity: str, limit: int = 30) -> List[Dict[str, Any]]:
        """邻居：带关系类型与中文关系名。entity 接受业务 id 或实体名。"""
        key = (entity or "").strip()
        if not key:
            return []
        rows = self.rows(
            "MATCH (a:Entity {dataset: $dataset}) WHERE a.eid = $key OR a.name = $key "
            "MATCH (a)-[r]-(b:Entity {dataset: $dataset}) "
            "RETURN b.name AS name, coalesce(b.category, '术语') AS category, "
            "       coalesce(r.relation, type(r)) AS relation, type(r) AS type, "
            "       coalesce(r.weight, 1) AS weight ORDER BY weight DESC LIMIT $limit",
            {"dataset": dataset_id, "key": key, "limit": max(int(limit) * 2, 20)})
        out: List[Dict[str, Any]] = []
        seen = set()
        for row in rows:
            mark = (row["name"], row["relation"])
            if mark in seen:
                continue
            seen.add(mark)
            out.append(row)
            if len(out) >= max(1, int(limit)):
                break
        return out

    def _adjacency(self, dataset_id: str) -> Dict[str, List[Tuple[str, str]]]:
        rows = self.rows(
            "MATCH (a:Entity {dataset: $dataset})-[r]->(b:Entity {dataset: $dataset}) "
            "RETURN a.eid AS source, b.eid AS target, "
            "       coalesce(r.relation, type(r)) AS relation", {"dataset": dataset_id})
        graph: Dict[str, List[Tuple[str, str]]] = {}
        for row in rows:
            source, target = str(row["source"]), str(row["target"])
            graph.setdefault(source, []).append((target, str(row["relation"])))
            graph.setdefault(target, []).append((source, str(row["relation"])))
        return graph

    def path_between(self, dataset_id: str, left: str, right: str, limit: int = 3) -> List[Dict[str, Any]]:
        """两个实体之间的最短路径（双向 BFS，最多 6 跳）。

        自研库的 `shortestPath()` 还没进查询引擎（规划在 graph-algo），
        这里拉一次边表在应用层算——几百节点是毫秒级，结果口径与 Cypher 版一致。
        """
        start = self._resolve_entity(dataset_id, left)
        goal = self._resolve_entity(dataset_id, right)
        if not start or not goal:
            return []
        if start["id"] == goal["id"]:
            return [{"names": [start["name"]], "relations": [], "hops": 0}]
        graph = self._adjacency(dataset_id)
        if start["id"] not in graph or goal["id"] not in graph:
            return []

        # 两侧各自维护前驱表：共用一个表会互相覆盖，实测「油缸→液压油」两跳路径会查不出来。
        prev_a: Dict[str, Tuple[str, str]] = {}
        prev_b: Dict[str, Tuple[str, str]] = {}
        front_a, front_b = {start["id"]}, {goal["id"]}
        seen_a, seen_b = {start["id"]}, {goal["id"]}
        meet = ""
        for _ in range(6):
            if not front_a or not front_b:
                break
            if len(front_a) <= len(front_b):
                nxt: set = set()
                for node in front_a:
                    for other, relation in graph.get(node, []):
                        if other in seen_a:
                            continue
                        seen_a.add(other)
                        prev_a[other] = (node, relation)
                        if other in seen_b:
                            meet = other
                            break
                        nxt.add(other)
                    if meet:
                        break
                front_a = nxt
            else:
                nxt = set()
                for node in front_b:
                    for other, relation in graph.get(node, []):
                        if other in seen_b:
                            continue
                        seen_b.add(other)
                        prev_b[other] = (node, relation)
                        if other in seen_a:
                            meet = other
                            break
                        nxt.add(other)
                    if meet:
                        break
                front_b = nxt
            if meet:
                break
        if not meet:
            return []

        # 起点 → 交点：prev_a 存的是"我从谁走来"，回溯后反转
        ids_a, rels_a = [], []
        cursor = meet
        while cursor != start["id"]:
            parent, relation = prev_a.get(cursor, ("", ""))
            if not parent:
                return []
            ids_a.append(cursor)
            rels_a.append(relation)
            cursor = parent
        path_ids = [start["id"]] + list(reversed(ids_a))
        path_rels = list(reversed(rels_a))

        # 交点 → 终点：prev_b 存的是"往终点方向的下一跳"
        cursor = meet
        while cursor != goal["id"]:
            onward, relation = prev_b.get(cursor, ("", ""))
            if not onward:
                return []
            path_ids.append(onward)
            path_rels.append(relation)
            cursor = onward

        names_map = {str(row["id"]): str(row["name"]) for row in self.rows(
            "MATCH (n:Entity {dataset: $dataset}) RETURN n.eid AS id, n.name AS name",
            {"dataset": dataset_id})}
        names = [names_map.get(node_id, node_id) for node_id in path_ids]
        return [{"names": names, "relations": path_rels, "hops": len(path_rels)}]

    def _resolve_entity(self, dataset_id: str, key: str) -> Dict[str, Any]:
        key = (key or "").strip()
        if not key:
            return {}
        rows = self.rows(
            "MATCH (n:Entity {dataset: $dataset}) WHERE n.eid = $key OR n.name = $key "
            "RETURN n.eid AS id, n.name AS name, coalesce(n.category, '术语') AS category, "
            "       coalesce(n.weight, 0) AS weight ORDER BY weight DESC LIMIT 1",
            {"dataset": dataset_id, "key": key})
        return rows[0] if rows else {}

    def central_entities(self, dataset_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        """度中心性排名：OPTIONAL MATCH 现场算，不依赖图算法库。"""
        return self.rows(
            "MATCH (n:Entity {dataset: $dataset}) "
            "OPTIONAL MATCH (n)-[r]-(:Entity {dataset: $dataset}) "
            "RETURN n.eid AS id, n.name AS name, coalesce(n.category, '术语') AS category, "
            "       count(r) AS degree, coalesce(n.weight, 0) AS weight "
            "ORDER BY degree DESC, weight DESC LIMIT $limit",
            {"dataset": dataset_id, "limit": max(1, int(limit))})

    def version_board(self, dataset_id: str) -> List[Dict[str, Any]]:
        """资料—版本—状态：哪份资料的现行版本是哪个、有哪些已作废版本。"""
        docs = self.rows(
            "MATCH (d:Entity {dataset: $dataset}) "
            "WHERE d.category = '资料' OR d.category = '文档' "
            "RETURN d.eid AS id, d.name AS name ORDER BY name",
            {"dataset": dataset_id})
        current = {row["doc_id"]: row["version"] for row in self.rows(
            "MATCH (a:Entity {dataset: $dataset})-[r]->(b:Entity {dataset: $dataset}) "
            "WHERE type(r) = 'CURRENT_VERSION' OR r.relation = '现行版本' "
            "RETURN a.eid AS doc_id, b.name AS version", {"dataset": dataset_id})}
        obsolete: Dict[str, List[str]] = {}
        for row in self.rows(
                "MATCH (a:Entity {dataset: $dataset})<-[r]-(b:Entity {dataset: $dataset}) "
                "WHERE type(r) = 'OBSOLETE' OR r.relation = '已作废' "
                "RETURN a.eid AS doc_id, b.name AS version", {"dataset": dataset_id}):
            obsolete.setdefault(row["doc_id"], []).append(row["version"])
        rows: List[Dict[str, Any]] = []
        for doc in docs:
            rows.append({"doc_no": doc["name"],
                         "current_version": current.get(doc["id"], ""),
                         "obsolete_versions": sorted(set(obsolete.get(doc["id"], [])))})
        return rows

    def composition(self, dataset_id: str) -> Dict[str, Any]:
        """按类别 / 关系类型统计（图模型体检）。"""
        by_label = self.rows(
            "MATCH (n:Entity {dataset: $dataset}) "
            "RETURN coalesce(n.category, '术语') AS category, count(n) AS count "
            "ORDER BY count DESC", {"dataset": dataset_id})
        for row in by_label:
            row["label"] = LABEL_BY_CATEGORY.get(str(row.get("category")), "Entity")
        by_type = self.rows(
            "MATCH (:Entity {dataset: $dataset})-[r]->(:Entity {dataset: $dataset}) "
            "RETURN type(r) AS type, count(r) AS count ORDER BY count DESC",
            {"dataset": dataset_id})
        return {"by_label": by_label, "by_relationship_type": by_type}
