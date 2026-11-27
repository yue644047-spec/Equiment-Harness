"""参数中心（ADR-D80 / docs/16 §2-14）：五组参数的唯一注册表 + 校验 + 生效 + 回滚。

设计要点（别改回去）：

1. **只存改过的项**。`param_values` 不落默认值——默认值只写在 `GROUPS` 里一份。
   若库里也存一份，升级改默认值后旧库仍跑旧值，还没人发现。
2. **不提供假开关**。引擎不支持或接口没有对应字段的项（重合长度 / 索引方式 / 思维链长度上限）
   标 `editable=False` 并写明 `reason`，界面照常列出——看得见比藏起来好。
3. **生效方式如实标**。切片长度是 `reindex`：只影响之后的解析，已入库切片不会变；
   标成 immediate 会让现场以为改完立刻生效。接入组是 `restart`，本页只读。
4. **回滚 = 再记一条变更**，`rollback_of` 指向原记录；历史记录不修改、不删除。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

#: 生效方式：下一请求 / 需重建索引 / 需重启服务
EFFECTS = ("immediate", "reindex", "restart")

#: 五组参数。`default` 必须与改造前的代码取值一致（改这里等于改口径，要登记 ADR）。
GROUPS: List[Dict[str, Any]] = [
    {
        "key": "chunk",
        "name": "切片与索引",
        "note": "切片长度只影响之后的解析；已入库切片要重建索引才会变。",
        "items": [
            {"key": "chunk.token_num", "label": "切片长度", "kind": "int", "default": 512,
             "min": 128, "max": 4096, "unit": "token", "effect": "reindex", "editable": True,
             "description": "通用解析（naive）的单片 token 上限；条款切片按条款边界切，不受此项影响。"},
            {"key": "chunk.overlap", "label": "重合长度", "kind": "int", "default": 0,
             "min": 0, "max": 500, "unit": "token", "effect": "reindex", "editable": False,
             "reason": "解析内核不支持 overlap（条款/段落按边界切；§7 的 G6 已登记建议按“不需要重合”改口径）"},
            {"key": "chunk.index_mode", "label": "索引方式", "kind": "str", "default": "hybrid",
             "effect": "reindex", "editable": False,
             "reason": "固定为混合索引（向量余弦 + 词项重合 + 可选图谱），产品没有第二种索引实现"},
        ],
    },
    {
        "key": "retrieval",
        "name": "检索",
        "note": "四项都按「下一请求」生效，不需要重启或重建索引。",
        "items": [
            {"key": "retrieval.top_k", "label": "返回切片条数", "kind": "int", "default": 10,
             "min": 1, "max": 50, "unit": "条", "effect": "immediate", "editable": True,
             "description": "混合检索最终交给提示词的片段数（重排候选会按倍数放大后截取）。"},
            {"key": "retrieval.threshold", "label": "相似度阈值", "kind": "float", "default": 0.2,
             "min": 0.0, "max": 1.0, "step": 0.01, "effect": "immediate", "editable": True,
             "description": "低于该混合分的片段不进候选池；开重排时候选池阈值会放宽到 min(阈值, 0.1)。"},
            {"key": "retrieval.vector_weight", "label": "向量权重", "kind": "float", "default": 0.3,
             "min": 0.0, "max": 1.0, "step": 0.05, "effect": "immediate", "editable": True,
             "description": "混合分 = 向量权重 × 向量相似度 + (1 − 向量权重) × 词项重合。"},
            {"key": "retrieval.rerank", "label": "重排开关", "kind": "enum", "default": "auto",
             "options": ["auto", "on", "off"], "effect": "immediate", "editable": True,
             "description": "auto = 配了重排角色就用；on = 强开（未配置时静默回落混合排序）；off = 关。"},
        ],
    },
    {
        "key": "generation",
        "name": "生成",
        "note": "只约束模型输出，不改检索与提示词。",
        "items": [
            {"key": "generation.max_tokens", "label": "答复长度上限", "kind": "int", "default": 2048,
             "min": 128, "max": 8192, "unit": "token", "effect": "immediate", "editable": True,
             "description": "对话与业务库答复共用的输出上限，覆盖模型接入里的同名配置。"},
            {"key": "generation.temperature", "label": "生成温度", "kind": "float", "default": 0.2,
             "min": 0.0, "max": 1.0, "step": 0.05, "effect": "immediate", "editable": True,
             "description": "越低越稳定；问答要可溯源，默认 0.2。"},
            {"key": "generation.thinking_tokens", "label": "思维链长度上限", "kind": "int", "default": 0,
             "min": 0, "max": 32768, "unit": "token", "effect": "immediate", "editable": False,
             "reason": "OpenAI 兼容 chat/completions 没有思维链长度字段；当前模型也不返回思考过程"},
        ],
    },
    {
        "key": "resources",
        "name": "资源",
        "note": "并发与超时按请求级生效；业务库行数上限不随问题变化。",
        "items": [
            {"key": "resources.model_concurrency", "label": "模型调用并发数", "kind": "int", "default": 32,
             "min": 1, "max": 64, "unit": "路", "effect": "immediate", "editable": True,
             "description": "同时进行的对话调用上限（默认 32 等效于当前不设限的现状）；改小对之后的调用生效。"},
            {"key": "resources.model_timeout_s", "label": "单次调用超时", "kind": "float", "default": 300.0,
             "min": 1.0, "max": 600.0, "unit": "秒", "effect": "immediate", "editable": True,
             "description": "对话请求的读超时；嵌入批处理不受此项影响。"},
            {"key": "resources.biz_max_rows", "label": "业务库查询行数上限", "kind": "int", "default": 200,
             "min": 10, "max": 2000, "unit": "行", "effect": "immediate", "editable": True,
             "description": "服务端强制收紧到该值（原 BIZ_QUERY_MAX_ROWS 作为初始默认值）。"},
        ],
    },
    {
        "key": "providers",
        "name": "接入",
        "note": "端点 / 模型名 / 密钥在「模型接入」页维护；这里只读展示当前绑定。",
        "items": [
            {"key": "providers.chat", "label": "对话模型", "kind": "str", "default": "",
             "effect": "restart", "editable": False, "source": "providers", "role": "chat",
             "reason": "由「模型接入」页维护（改完需重启服务）"},
            {"key": "providers.embedding", "label": "嵌入模型", "kind": "str", "default": "",
             "effect": "restart", "editable": False, "source": "providers", "role": "embedding",
             "reason": "由「模型接入」页维护（改完需重启服务）"},
            {"key": "providers.rerank", "label": "重排模型", "kind": "str", "default": "",
             "effect": "restart", "editable": False, "source": "providers", "role": "rerank",
             "reason": "由「模型接入」页维护（改完需重启服务）"},
            {"key": "providers.embedding_dim", "label": "嵌入向量维度", "kind": "int", "default": 0,
             "effect": "restart", "editable": False, "source": "providers", "role": "embedding", "field": "dim",
             "reason": "跟随嵌入模型；改维度必须重建索引，故不在本页直接改"},
        ],
    },
]

_ITEMS: Dict[str, Dict[str, Any]] = {}
_GROUP_OF: Dict[str, str] = {}
for _group in GROUPS:
    for _item in _group["items"]:
        if _item["key"] in _ITEMS:  # 注册表自己不许重键
            raise RuntimeError(f"参数键重复：{_item['key']}")
        _ITEMS[_item["key"]] = _item
        _GROUP_OF[_item["key"]] = _group["key"]


def item(key: str) -> Optional[Dict[str, Any]]:
    return _ITEMS.get(key)


def items() -> List[Dict[str, Any]]:
    return list(_ITEMS.values())


def editable_keys() -> List[str]:
    return [key for key, value in _ITEMS.items() if value.get("editable")]


def defaults() -> Dict[str, Any]:
    return {key: value["default"] for key, value in _ITEMS.items() if key in _GROUP_OF
            and value.get("editable")}


def _coerce(spec: Dict[str, Any], raw: Any) -> Tuple[bool, Any, str]:
    """按 kind 校验并归一。返回 (ok, value, error)。布尔不接受 "0"/"1" 以外的模糊值。"""
    kind = spec.get("kind")
    if kind == "int":
        if isinstance(raw, bool):
            return False, None, "应为整数"
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            return False, None, "应为整数"
        low, high = spec.get("min"), spec.get("max")
        if low is not None and value < low:
            return False, None, f"不能小于 {low}"
        if high is not None and value > high:
            return False, None, f"不能大于 {high}"
        return True, value, ""
    if kind == "float":
        if isinstance(raw, bool):
            return False, None, "应为数值"
        try:
            value = float(str(raw).strip())
        except (TypeError, ValueError):
            return False, None, "应为数值"
        low, high = spec.get("min"), spec.get("max")
        if low is not None and value < low:
            return False, None, f"不能小于 {low}"
        if high is not None and value > high:
            return False, None, f"不能大于 {high}"
        return True, round(value, 4), ""
    if kind == "enum":
        value = str(raw or "").strip()
        options = spec.get("options") or []
        if value not in options:
            return False, None, f"只能是 {' / '.join(options)}"
        return True, value, ""
    value = str(raw if raw is not None else "").strip()
    if not value:
        return False, None, "不能为空"
    return True, value, ""


def validate(key: str, raw: Any) -> Tuple[bool, Any, str]:
    spec = item(key)
    if not spec:
        return False, None, f"未知参数：{key}"
    if not spec.get("editable"):
        return False, None, spec.get("reason") or "该项不可修改"
    return _coerce(spec, raw)


def effective(store: Any) -> Dict[str, Any]:
    """当前生效值：注册表默认值 + 库里的覆盖项（只含可编辑项）。"""
    values = defaults()
    try:
        overrides = store.list_param_values()
    except Exception:  # noqa: BLE001 —— 参数读不出来不能让问答整体挂掉
        overrides = {}
    for key, raw in overrides.items():
        spec = item(key)
        if not spec or not spec.get("editable"):
            continue
        ok, value, _ = _coerce(spec, raw)
        if ok:
            values[key] = value
    return values


def value(store: Any, key: str, fallback: Any = None) -> Any:
    return effective(store).get(key, fallback)


def config_sha(path: Optional[Path]) -> str:
    """配置文件的校验值（前 16 位）：留痕里记“改参数时配置长什么样”。"""
    try:
        if path and Path(path).exists():
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        pass
    return ""


def apply_runtime(store: Any, gateway: Any) -> Dict[str, Any]:
    """把「下一请求生效」的参数推给网关（生成 / 超时 / 并发）。返回当前值便于日志。"""
    values = effective(store)
    gateway.configure_limits(
        temperature=values.get("generation.temperature"),
        max_tokens=values.get("generation.max_tokens"),
        timeout_s=values.get("resources.model_timeout_s"),
        concurrency=values.get("resources.model_concurrency"),
    )
    return values


def change(store: Any, key: str, raw_value: Any, user: str, note: str = "",
           config_path: Optional[Path] = None) -> Dict[str, Any]:
    """改一项参数：校验 → 落值 → 留痕。返回 {key, before, after, change}。"""
    spec = item(key)
    ok, value, error = validate(key, raw_value)
    if not ok:
        raise ValueError(error)
    before = effective(store).get(key)
    if before == value:
        raise ValueError("与当前值相同，未产生变更")
    store.set_param_value(key, value, user, spec["effect"])
    record = store.add_param_change(
        key=key, group_key=_GROUP_OF[key], label=spec["label"],
        before=before, after=value, effect=spec["effect"], changed_by=user,
        config_sha=config_sha(config_path), note=note)
    return {"key": key, "before": before, "after": value, "change": record}


def rollback(store: Any, change_id: str, user: str, note: str = "",
             config_path: Optional[Path] = None) -> Dict[str, Any]:
    """按某条变更恢复 before 值；回滚本身再记一条变更（rollback_of 指向原记录）。"""
    record = store.get_param_change(change_id)
    if not record:
        raise ValueError("变更记录不存在")
    spec = item(record["key"])
    if not spec:
        raise ValueError("该变更对应的参数已不在注册表中")
    if not spec.get("editable"):
        raise ValueError("该项不可编辑，不能回滚")
    target = record.get("before")
    ok, value, error = _coerce(spec, target)
    if not ok:
        raise ValueError(f"历史值无法恢复：{error}")
    before = effective(store).get(record["key"])
    store.set_param_value(record["key"], value, user, spec["effect"])
    new_record = store.add_param_change(
        key=record["key"], group_key=_GROUP_OF[record["key"]], label=spec["label"],
        before=before, after=value, effect=spec["effect"], changed_by=user,
        config_sha=config_sha(config_path), rollback_of=change_id,
        note=note or f"回滚到变更 {change_id}")
    return {"key": record["key"], "before": before, "after": value, "change": new_record}


def public_groups(store: Any) -> List[Dict[str, Any]]:
    """给接口用的分组视图：补上当前值、默认值、最近一次变更、是否待重启。"""
    values = effective(store)
    latest: Dict[str, Dict[str, Any]] = {}
    for record in store.list_param_changes(limit=200):
        latest.setdefault(record["key"], record)
    out = []
    for group in GROUPS:
        rows = []
        for spec in group["items"]:
            key = spec["key"]
            row = dict(spec)
            row["value"] = values.get(key, spec.get("default"))
            row["default"] = spec.get("default")
            row["latest_change"] = latest.get(key)
            row["pending_restart"] = bool(spec.get("effect") == "restart" and latest.get(key))
            rows.append(row)
        out.append({"key": group["key"], "name": group["name"], "note": group["note"], "items": rows})
    return out


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
