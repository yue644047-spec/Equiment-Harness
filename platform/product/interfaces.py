"""接口管理（ADR-D81 / docs/16 §2-15）：三类接口的清单、连通核验与错误码分档。

设计要点（别改回去）：

1. **清单由代码生成，不维护第二份**。门户接口从 FastAPI 的 `app.routes` 枚举，鉴权档从
   依赖树判定（`current_superadmin` > `current_admin` > `current_user` > 公开）。手写清单
   一定会和路由漂移——`config.json` 里那张 routes 就是前车之鉴（26 条实有只登记了 15 条）。
2. **核验必须真打**。「配置了」和「能用」是两件事：模型端点可以配得完全正确而对端已停；
   业务库可以连接串合法而库文件被移走。核验对每个目标发一次**最小真实请求**，不做「跳过即通过」。
3. **错误码只给五档**（参数 / 未认证 / 越权 / 不存在 / 服务端异常），参数档内再分
   `param_missing`（缺字段）与 `param_invalid`（越界 / 类型错 / 枚举外）——现场排障时
   「少传了」和「传错了」是两种改法。

本模块不 import `server`（避免循环依赖）：需要的东西都由调用方传进来。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

#: 门户接口的模块归类：从左到右第一个命中的前缀生效（`/api/rf` 与 `/api/kb` 同属知识库）
MODULES: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("auth", "登录与会话", ("/api/auth",)),
    ("chat", "问答与会话", ("/api/chat", "/api/conversations", "/api/messages")),
    ("kb", "知识库与资料", ("/api/kb", "/api/rf")),
    ("assets", "图片视频资产", ("/api/assets",)),
    ("biz", "业务库查询", ("/api/biz",)),
    ("eval", "评价与治理", ("/api/eval", "/api/gov")),
    ("graph", "知识图谱", ("/api/graph",)),
    ("orch", "编排与应用", ("/api/orchestration",)),
    ("anno", "标注任务", ("/api/anno",)),
    ("qa", "QA 规则链", ("/api/qa",)),
    ("logs", "日志与统计", ("/api/logs",)),
    ("memory", "长期记忆", ("/api/memory",)),
    ("models", "模型接入", ("/api/models",)),
    ("params", "参数中心", ("/api/params",)),
    ("interfaces", "接口管理", ("/api/interfaces",)),
    ("audit", "操作审计", ("/api/audit",)),
    ("backup", "备份恢复", ("/api/backup",)),
    ("platform", "平台运维", ("/api/platform",)),
    ("system", "系统", ("/api/health", "/api/settings", "/api/engine")),
]

#: 允许不挂登录依赖的路由。登录页两个：登录本身、退出（清 cookie 必须永远成功——
#: 会话已失效的用户点退出时若返 401，前端会连 cookie 都清不掉）。其余「裸奔」路由一律
#: 判 `unregistered`，门禁红。
PUBLIC_ROUTES = {("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}

#: 鉴权档 → 人话。`unregistered` 不是给人看的档位，是「这条路由没挂鉴权」的信号
AUTH_LABELS = {
    "public": "公开（仅登录接口）",
    "user": "已登录",
    "admin": "管理员 / 审核员",
    "superadmin": "仅系统管理员",
    "unregistered": "未登记鉴权",
}

#: 五档错误码：状态 → 稳定码。未列出的 4xx 都归参数档（状态码本身仍带回原值）
ERROR_CODES = {
    400: "param_invalid",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "param_invalid",
    409: "param_invalid",
    422: "param_invalid",
}
#: 码 → 承载它的状态码。反查不可靠：`param_missing` 与 `param_invalid` 同为参数档 400，
#: 靠 `ERROR_CODES` 倒着找会把"缺参数"错报成 500（docs/16 §2-15：参数档两者均 400）。
ERROR_STATUS = {
    "param_missing": 400,
    "param_invalid": 400,
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "server_error": 500,
}
ERROR_LABELS = {
    "param_missing": "参数缺失",
    "param_invalid": "参数不合法",
    "unauthenticated": "未认证",
    "forbidden": "越权",
    "not_found": "对象不存在",
    "server_error": "服务端异常",
}


def module_of(path: str) -> Tuple[str, str]:
    for key, name, prefixes in MODULES:
        if any(path == prefix or path.startswith(prefix + "/") or path.startswith(prefix)
               for prefix in prefixes):
            return key, name
    return "other", "其它"


def _collect_calls(dependant: Any, names: set) -> None:
    if dependant is None:
        return
    call = getattr(dependant, "call", None)
    if call is not None:
        names.add(getattr(call, "__name__", "") or "")
    for child in getattr(dependant, "dependencies", None) or []:
        _collect_calls(child, names)


def auth_level(route: Any) -> str:
    """从依赖树判定鉴权档——不是读注释，也不是另抄一份表。"""
    names: set = set()
    _collect_calls(getattr(route, "dependant", None), names)
    if "current_superadmin" in names:
        return "superadmin"
    if "current_admin" in names:
        return "admin"
    if "current_user" in names:
        return "user"
    return "public"


def portal_inventory(app: Any) -> Dict[str, Any]:
    """门户与服务端之间的接口清单：按模块分组，逐条给方法 / 路径 / 鉴权档。"""
    rows: List[Dict[str, Any]] = []
    for route in getattr(app, "routes", []) or []:
        path = str(getattr(route, "path", "") or "")
        if not path.startswith("/api/"):
            continue
        methods = sorted(m for m in (getattr(route, "methods", None) or set())
                         if m.upper() not in ("HEAD", "OPTIONS"))
        for method in methods:
            level = auth_level(route)
            if level == "public" and (method.upper(), path) not in PUBLIC_ROUTES:
                level = "unregistered"
            key, name = module_of(path)
            rows.append({"method": method.upper(), "path": path, "module": key,
                         "module_name": name, "auth": level,
                         "label": AUTH_LABELS.get(level, level)})
    grouped: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        group = grouped.setdefault(row["module"], {"key": row["module"],
                                                   "name": row["module_name"], "routes": []})
        group["routes"].append({k: row[k] for k in ("method", "path", "auth", "label")})
    order = {key: index for index, (key, _name, _prefix) in enumerate(MODULES)}
    modules = sorted(grouped.values(), key=lambda item: order.get(item["key"], 99))
    for module in modules:
        module["routes"].sort(key=lambda item: (item["path"], item["method"]))
    levels: Dict[str, int] = {}
    for row in rows:
        levels[row["auth"]] = levels.get(row["auth"], 0) + 1
    return {"total": len(rows), "modules": modules, "levels": levels}


def model_endpoints(gateway: Any) -> List[Dict[str, Any]]:
    """服务端与模型端点之间的接口：三个角色各一条，只给基地址与模型名，不含密钥。"""
    out: List[Dict[str, Any]] = []
    for role, label in (("chat", "对话模型"), ("embedding", "嵌入模型"), ("rerank", "重排模型")):
        config = gateway.resolve(role) or {}
        out.append({
            "role": role, "label": label,
            "provider": str(config.get("provider") or ""),
            "name": str(config.get("name") or ""),
            "base_url": str(config.get("base_url") or ""),
            # 这里只写协议族，不写具体请求路径：模型路径字面量只允许出现在唯一出口
            # embedder.py（tools/check_model_offline.py::stray_model_paths 守着这条线）
            "protocol": "OpenAI 兼容（对话 / 嵌入 / 重排三类端点）",
            "configured": bool(config.get("base_url") and config.get("name")),
            "dim": int(config.get("dim") or 0) if role == "embedding" else 0,
        })
    return out


# ------------------------------------------------------------------ 连通核验


def _item(target: str, started: float, ok: bool, detail: str,
          extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    item = {"target": target, "ok": ok,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "detail": str(detail)[:300]}
    if extra:
        item.update(extra)
    return item


def probe_portal(store: Any, dist: Path) -> List[Dict[str, Any]]:
    """门户侧两项：产品数据面能不能读、前端产物在不在。"""
    items: List[Dict[str, Any]] = []
    started = time.perf_counter()
    try:
        count = len(store.list_datasets())
        items.append(_item("产品数据面", started, True,
                           f"{count} 个知识库 / {getattr(store, 'path', '')}"))
    except Exception as exc:  # noqa: BLE001
        items.append(_item("产品数据面", started, False, f"{type(exc).__name__}: {exc}"))

    started = time.perf_counter()
    index = Path(dist) / "index.html"
    assets_dir = Path(dist) / "assets"
    files = sorted(p for p in assets_dir.glob("*") if p.is_file()) if assets_dir.is_dir() else []
    if index.exists() and files:
        size = index.stat().st_size
        items.append(_item("前端产物", started, True,
                           f"index.html {size} B / 静态文件 {len(files)} 个 / {Path(dist).name}"))
    else:
        missing = "index.html" if not index.exists() else "assets/"
        items.append(_item("前端产物", started, False, f"缺少 {missing}（先 pnpm build）"))
    return items


def probe_models(gateway: Any) -> List[Dict[str, Any]]:
    """三类模型各发一次最小真实请求——失败也报出失败在哪一步。"""
    items: List[Dict[str, Any]] = []

    started = time.perf_counter()
    try:
        # max_tokens 给 32：16 会被推理模型的思考过程吃光，正文回空串，看着像链路不通
        answer = gateway.chat([{"role": "user", "content": "只回复 ok"}],
                              temperature=0, max_tokens=32)
        if answer.strip():
            items.append(_item("对话模型", started, True, f"回复 {len(answer)} 字：{answer[:40]}"))
        else:
            # 收到了 HTTP 200 但正文为空——链路通、模型没产出，仍是需要人看的问题，不判绿
            items.append(_item("对话模型", started, False,
                               "HTTP 通但正文为空（max_tokens=32 仍无内容）——查模型名与上下文长度"))
    except Exception as exc:  # noqa: BLE001
        items.append(_item("对话模型", started, False, f"{type(exc).__name__}: {exc}"))

    started = time.perf_counter()
    try:
        vectors = gateway.embed(["接口连通核验"], use_cache=False)
        dim = len(vectors[0]) if vectors else 0
        items.append(_item("嵌入模型", started, bool(dim), f"向量维度 {dim}"))
    except Exception as exc:  # noqa: BLE001
        items.append(_item("嵌入模型", started, False, f"{type(exc).__name__}: {exc}"))

    started = time.perf_counter()
    if not gateway.rerank_configured():
        items.append(_item("重排模型", started, True, "未配置重排角色（问答走纯混合排序，不影响可用性）",
                           {"skipped": True}))
    else:
        try:
            result = gateway.rerank("接口核验", ["甲", "乙"])
            items.append(_item("重排模型", started, True,
                               f"{len(result.get('results') or [])} 条打分"))
        except Exception as exc:  # noqa: BLE001
            items.append(_item("重排模型", started, False, f"{type(exc).__name__}: {exc}"))
    return items


def probe_biz(run_sql, max_rows: int, timeout_ms: int) -> List[Dict[str, Any]]:
    """业务库：真跑一条 `SELECT 1`，不是只看连接串解析得开。"""
    items: List[Dict[str, Any]] = []
    started = time.perf_counter()
    try:
        result = run_sql("SELECT 1 AS ok", max_rows, timeout_ms)
        items.append(_item("只读查询", started, True,
                           f"SELECT 1 返回 {result.get('row_count')} 行 / {result.get('elapsed_ms')} ms / "
                           f"上限 {max_rows} 行 / 超时 {timeout_ms} ms"))
    except Exception as exc:  # noqa: BLE001
        items.append(_item("只读查询", started, False, f"{type(exc).__name__}: {exc}"))
    return items


def error_code(status: int, hint: str = "") -> str:
    if hint:
        return hint
    if status >= 500:
        return "server_error"
    return ERROR_CODES.get(int(status), "param_invalid")


def error_body(status: int, detail: Any, code: str = "") -> Dict[str, Any]:
    """统一错误体。**必须保留 `detail`**：门户所有页面的 apiErrorMessage 都读它。"""
    message = detail if isinstance(detail, str) else str(detail)
    return {"code": error_code(status, code), "message": message,
            "detail": message, "status": int(status)}


def summarize(items: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    rows = list(items)
    return {"total": len(rows), "ok": sum(1 for row in rows if row.get("ok")),
            "failed": [row["target"] for row in rows if not row.get("ok")],
            "skipped": [row["target"] for row in rows if row.get("skipped")]}
