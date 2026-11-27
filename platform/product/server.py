"""装备数据治理 · 产品服务（FastAPI）。

一个进程 = 一个完整产品：
  * 数据面：产品自持 SQLite（数据集/文档/切片/向量/图谱/标注/工作流/会话）
  * 知识内核：RAGFlow 源码（解析、分块、分词）
  * 编排内核：Dify 的 graphon 引擎（DSL 图执行）
  * 模型：OpenAI 兼容 url + api key（嵌入/对话），可在「模型提供商」页在线配置
  * 前端：直接托管门户构建产物（dist），一个地址打开整套系统

启动：python platform/serve.py   （默认 http://127.0.0.1:8095）
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import platform as _platform
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import Body, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

HERE = Path(__file__).resolve().parent
HOME = HERE.parent
if str(HOME) not in sys.path:
    sys.path.insert(0, str(HOME))

from .embedder import ROLES, ModelError, ModelGateway  # noqa: E402
from .graphdb import GraphDB, GraphDBError  # noqa: E402
from .ingest import clean_chunk_text, ingest_document, save_upload  # noqa: E402
from . import bizquery  # noqa: E402
from . import intake  # noqa: E402
from .kernels import ENV, health as kernel_health  # noqa: E402
from .kernels import restart as restart_kernel  # noqa: E402
from .kernels import stop as stop_kernels  # noqa: E402
from .kernels import warmup as warmup_kernels  # noqa: E402
from .kernels import workers_info as kernel_workers  # noqa: E402
from .kernels import knowledge as kernel_knowledge  # noqa: E402
from .kernels import tokenize_batch  # noqa: E402
from .latency import trace_chat as trace_chat_latency  # noqa: E402
from .orchestrator import (SYSTEM_PROMPT, answer, build_prompt, ensure_default_workflow,  # noqa: E402
                           inspect_workflow, parse_dsl, run_workflow, skeleton_dsl)
from .scoring import build_gaps, coverage_miss, judge_objective, miss_answer  # noqa: E402
from .retriever import build_graph, kg_needed, retrieve  # noqa: E402
from . import secret  # noqa: E402
from .store import Store, chunk_citation, new_id, now  # noqa: E402
from .store import (SOURCE_LABELS, STATUS_LABELS, DIALOGUE_ANSWER_LIMIT,  # noqa: E402
                    MEMORY_QUOTA, MEMORY_STORE_CHARS)
from . import qachain  # noqa: E402
from . import intent as intent_router  # noqa: E402
from . import assets as assetlib  # noqa: E402
from . import params  # noqa: E402
from . import interfaces  # noqa: E402
from . import audit  # noqa: E402
from . import backup  # noqa: E402
from . import evalstats  # noqa: E402
from . import gates_api  # noqa: E402
from . import probes_api  # noqa: E402
# 公共件已拆到 `api/common.py`（ADR-D92）：会话常量、账号、鉴权依赖、统一错误体。
# 函数名不能改——接口清单的鉴权档靠依赖树里的 `call.__name__` 判定（ADR-D81）。
from .api import feedback as feedback_api  # noqa: E402
from .api.common import (SESSION_COOKIE, SESSION_MAX_AGE, SERIALIZER, ApiError,  # noqa: E402
                         current_admin, current_superadmin, current_user, fail,
                         user_secret_limit, users)
from .credentials import hash_password, plaintext_accounts, verify_password  # noqa: E402
from . import preview_render  # noqa: E402

def _backup_sampler(db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    return backup.sample_hits(Path(db_path or STORE.path))


def _graph_live() -> bool:
    """图库是否启用：关掉时图页回落到 SQLite 只读图。"""
    return GRAPH_BACKEND == "graph" and GRAPHDB.enabled


def _graph_binary() -> str:
    """找图库可执行文件：配置优先，其次开发机布局与部署包内的 bin 目录。"""
    configured = str(ENV.get("GRAPH_BIN", "") or "").strip()
    if configured and Path(configured).exists():
        return configured
    suffix = ".exe" if os.name == "nt" else ""
    candidates = [
        # 开发机：D:/app/Graph/target/release/graphctl（HOME=D:/app/dify/platform）
        HOME.parent.parent / "Graph" / "target" / "release" / ("graphctl" + suffix),
        HOME.parent / "Graph" / "target" / "release" / ("graphctl" + suffix),
        # 部署包：<数据目录>/bin/graphctl（麒麟离线包里随产品一起带）
        DATA_DIR / "bin" / ("graphctl" + suffix),
        HOME / "bin" / ("graphctl" + suffix),
        Path(__file__).resolve().parent / "bin" / ("graphctl" + suffix),
    ]
    for candidate in candidates:
        if Path(candidate).exists():
            return str(candidate)
    return shutil.which("graphctl") or ""


def _ensure_graph_service() -> None:
    """按需拉起自研图库（默认 7710）。

    与 ollama 同类：都是外置依赖，但产品要能自己把它带起来，否则"图页空白"会被当成产品缺陷。
    用户自己的实例常在 7700，所以产品默认用 7710，不抢端口；GRAPH_AUTOSTART=0 交给部署脚本管。
    """
    if not _graph_live() or GRAPHDB.health().get("reachable"):
        return
    if str(ENV.get("GRAPH_AUTOSTART", "1")).strip().lower() in ("0", "false", "off", "no"):
        print("[graph] 图库未启动，且 GRAPH_AUTOSTART=0：图页回落到 SQLite 只读图")
        return
    binary = _graph_binary()
    if not binary:
        print("[graph] 没找到 graphctl（可用 GRAPH_BIN 指定）：图页回落到 SQLite 只读图")
        return
    data_dir = Path(str(ENV.get("GRAPH_DATA_DIR") or "") or (DATA_DIR / "graphstore"))
    data_dir.mkdir(parents=True, exist_ok=True)
    command = [binary, "serve", "--addr", GRAPHDB.url.split("://", 1)[-1],
               "--bolt", "off", "--data-dir", str(data_dir)]
    options: Dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        options["creationflags"] = 0x08000000  # CREATE_NO_WINDOW：别弹出黑框
    try:
        subprocess.Popen(command, **options)
    except OSError as exc:
        print(f"[graph] 拉起图库失败：{exc}")
        return
    for _ in range(30):
        time.sleep(0.5)
        if GRAPHDB.health().get("reachable"):
            print(f"[graph] 图库已就绪：{GRAPHDB.url}（数据目录 {data_dir}）")
            return
    print("[graph] 图库拉起后 15 秒仍不可达：图页回落到 SQLite 只读图")
# 运行期全局对象与配置已集中到 `runtime.py`（ADR-D92）：STORE / GATEWAY / GRAPHDB / 各类阈值。
# 按域拆出去的路由模块也从这里取，避免 `server → router → server` 的循环依赖。
from .runtime import (AUDIT_ARCHIVE_CONFIGURED, AUDIT_ARCHIVE_DIR,  # noqa: E402
                      AUDIT_PRUNE_SPAN_LIMIT, AUDIT_RETENTION_DAYS, ASSETS_DIR,
                      BACKUP_COLUMNS, BACKUP_CONFIGURED, BACKUP_DIR, BACKUP_FULL_DAYS,
                      BACKUP_KEEP, CONFIG_PATH, DATA_DIR, ENV, FILES_DIR, GATEWAY,
                      GRAPH_BACKEND, GRAPH_EDGES_PER_NODE, GRAPH_MAX_EDGES,
                      GRAPH_MAX_NODES, GRAPHDB, INTENT_MIN_CONFIDENCE, KG_MODE,
                      STARTED_AT, STORE, USER_API_PREFIXES)

app = FastAPI(title="装备数据治理", version="1.0.0")
ensure_default_workflow(STORE)
qachain.ensure_builtin(STORE)
# 按域路由（ADR-D92）：每搬一节，接口清单必须仍是 145 条、四档鉴权逐条不变。
app.include_router(feedback_api.router)

@app.middleware("http")
async def secret_scope(request: Request, call_next):
    """把登录态的密级上限写进请求上下文（docs/16 ADR-D71）。

    检索器在打分前按这个上限裁切片，因此**任何**走 retrieve 的路径（问答 / 检索测试 /
    编排 / 内置链）都自动受控，不依赖每个端点记得传参。中间件里解析失败按最低档处理，
    宁可让问题暴露，也不能默认放宽。
    """
    limit = secret.DEFAULT_DOC_LEVEL
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        try:
            data = SERIALIZER.loads(token, max_age=SESSION_MAX_AGE)
            limit = secret.limit_for(str(data.get("u") or ""), str(data.get("r") or "user"),
                                     ENV.get("PRODUCT_USER_SECRETS", ""))
        except BadSignature:
            limit = secret.DEFAULT_DOC_LEVEL
    ctx = secret.push_limit(limit)
    try:
        return await call_next(request)
    finally:
        secret.pop_limit(ctx)


@app.middleware("http")
async def gate_business_user(request: Request, call_next):
    """业务用户接口闸门（ADR-D78）：只放行问答与应用运行，其余 403。"""
    path = request.url.path
    if not path.startswith("/api/"):
        return await call_next(request)
    token = request.cookies.get(SESSION_COOKIE)
    role = ""
    if token:
        try:
            role = str(SERIALIZER.loads(token, max_age=SESSION_MAX_AGE).get("r") or "")
        except BadSignature:
            role = ""
    if role != "user":
        return await call_next(request)
    method = request.method.upper()
    if path.startswith("/api/orchestration/apps"):
        # 应用列表/详情/工作流表单只读；运行只认 .../run
        allowed = method in ("GET", "HEAD", "OPTIONS") or (
            method == "POST" and path.rstrip("/").endswith("/run"))
    elif method in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/assets/") and path.endswith("/thumb"):
        # 业务用户要看**自己答复里的引用附件缩略图**（ADR-D73）。只放行 thumb 这一个动作，
        # 资产台账的增删改查仍然只给管理端；thumb 接口自身按密级判可见性，越权一律 404。
        allowed = True
    elif path == "/api/memory" and method in ("GET", "HEAD", "OPTIONS"):
        # 业务用户只能**读**自己的记忆清单（`memory_list` 已按归属过滤）。这里必须按
        # **method 精确判**：`/api/memory` 与 `/api/memory/mine` 同前缀，用 startswith
        # 放行会把管理端的 `POST /api/memory`（写 global/project）一起放开——
        # 那就是「业务用户能写全局记忆」，比现在这个 403 严重得多。
        allowed = True
    elif path.startswith("/api/memory/mine"):
        # 本人端：写 user / conversation 两层，归属由服务端强制（ADR-D72）
        allowed = True
    else:
        allowed = any(path.startswith(prefix) for prefix in USER_API_PREFIXES)
    if not allowed:
        # 中间件里直接返回响应，不过异常处理器——错误体必须自己按统一分档拼（ADR-D81）
        return JSONResponse(
            interfaces.error_body(403, "当前账号是业务用户，只能使用管理端已发布的应用；管理配置请使用管理员账号。"),
            status_code=403)
    return await call_next(request)


def _write_audit_row(request: Request, method: str, path: str, status: int, detail: str) -> None:
    """落一条审计记录（ADR-D82）。

    **审计失败不能连累业务请求**：写操作已经生效了，不能因为留痕写不进去就回 500；
    但也不能静默——原因打到 stderr，至少日志里能查。
    """
    try:
        username = role = ""
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            try:
                data = SERIALIZER.loads(token, max_age=SESSION_MAX_AGE)
                username = str(data.get("u") or "")
                role = str(data.get("r") or "")
            except BadSignature:
                username = role = ""
        STORE.add_audit(
            username=username, role=role,
            ip=audit.client_ip(request.scope, request.headers.get("x-forwarded-for", "")),
            method=method,
            # 动作标识取**路径模板**：id 段归一成 {id}，新增接口自动有标识，不维护第二份清单
            route=audit.template_of(path, method, app.routes),
            target=audit.target_of(request.scope.get("path_params") or {}),
            result=audit.result_of(status), status_code=status, detail=detail)
    except Exception as exc:  # noqa: BLE001
        print(f"[audit] 写审计失败（{method} {path}）：{type(exc).__name__}: {exc}", file=sys.stderr)


@app.middleware("http")
async def write_audit(request: Request, call_next):
    """操作审计（ADR-D82 / docs/16 §2-16）：写操作与审计导出一律留痕。

    挂在**路由之外**，所以「没留痕」只可能是「不是写操作」，不可能是「忘了加一行 log」。
    本中间件最后注册、处在最外层，业务用户闸门直接挡下的 403 也会被记成 `denied`——
    这一档正是安全信号，漏了它审计就只剩「成功的操作」。
    """
    method = request.method.upper()
    path = request.url.path
    if not audit.is_audited(method, path):
        return await call_next(request)
    status = 500
    detail = ""
    try:
        response = await call_next(request)
        status = int(response.status_code)
        return response
    except Exception as exc:  # noqa: BLE001
        detail = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        _write_audit_row(request, method, path, status, detail)


# 账号、鉴权依赖与统一错误体已迁到 `api/common.py`（ADR-D92）：145 个路由都要用它们，
# 留在本文件里会让按域拆出去的路由模块反过来 import server（循环依赖）。



# ================================================================ 错误码分档（ADR-D81 / docs/16 §2-15）
#
# 五档：参数（param_missing / param_invalid）、未认证、越权、不存在、服务端异常。
# 统一体 {code, message, detail, status}，**detail 必须留**——门户所有页面都读它。

@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors() or []
    missing = [str(item.get("loc", ["", ""])[-1]) for item in errors
               if item.get("type") == "missing"]
    code = "param_missing" if missing else "param_invalid"
    if missing:
        message = "缺少必填参数：" + "、".join(missing)
    else:
        first = errors[0] if errors else {}
        field = str((first.get("loc") or ["", ""])[-1])
        message = f"参数不合法：{field} — {first.get('msg', '取值不符合要求')}"
    # 参数档统一 400（docs/16 §2-15）：FastAPI 默认的 422 会让「缺字段」和「字段错了」
    # 在客户端多出一个状态码分支，而这两者的区别由 code 已经说清楚了
    return JSONResponse(status_code=400, content=interfaces.error_body(400, message, code))


@app.exception_handler(StarletteHTTPException)
async def _http_error_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    hint = str(getattr(exc, "code", "") or "")
    body = interfaces.error_body(int(exc.status_code), exc.detail, hint)
    return JSONResponse(status_code=int(exc.status_code), content=body)


@app.exception_handler(Exception)
async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # 不把堆栈吐给前端：日志里有，响应里只说「服务端异常」+ 异常类型
    print(f"[500] {request.method} {request.url.path} — {type(exc).__name__}: {exc}")
    return JSONResponse(status_code=500,
                        content=interfaces.error_body(500, f"服务端异常：{type(exc).__name__}"))


# ================================================================ 鉴权

class LoginPayload(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
async def login(payload: LoginPayload, response: Response) -> Dict[str, Any]:
    account = users().get(payload.username)
    # 口令校验走加盐哈希（ADR-D93）：明文条目仍兼容，但通过后提示升级。
    # 账号不存在时也走一次校验（stored 为空立即 False），避免「有没有这个账号」从响应时间上泄漏。
    passed, needs_upgrade = verify_password(payload.password, (account or {}).get("password") or "")
    if not account or not passed:
        raise fail("用户名或密码错误", 401)
    if needs_upgrade:
        print(f"[auth] 账号 {payload.username} 仍用明文口令：请用 tools/hash_password.py 生成哈希后替换 "
              f"PRODUCT_USERS（不自动改写配置文件，避免并发与权限问题）")
    token = SERIALIZER.dumps({"u": payload.username, "d": account["display"], "r": account["role"]})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", max_age=SESSION_MAX_AGE)
    return {"username": payload.username, "display": account["display"], "role": account["role"],
            "secret_level": secret.limit_for(payload.username, account["role"],
                                             ENV.get("PRODUCT_USER_SECRETS", ""))}


@app.post("/api/auth/logout")
async def logout(response: Response) -> Dict[str, str]:
    response.delete_cookie(SESSION_COOKIE)
    return {"status": "ok"}


@app.get("/api/auth/me")
async def me(user: Dict[str, str] = Depends(current_user)) -> Dict[str, str]:
    return {**user, "secret_level": user_secret_limit(user)}


# ================================================================ 健康与设置

@app.get("/api/health")
async def health(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """门户右上角的健康角标。

    `probe` 标明这一项的判据（ADR-D81 §2-15）：`live` = 真发请求 / 真读数据，`config` = 只看了
    配置填没填。**config 项不能写成「就绪」**——「配置了」和「能用」是两件事，端到端连通性
    归 `POST /api/interfaces/check` 负责（那里每个目标都真打一次）。
    """
    services: List[Dict[str, Any]] = []

    def probe(name: str, fn, kind: str = "live") -> None:
        started = time.perf_counter()
        try:
            detail = fn()
            services.append({"name": name, "up": True, "probe": kind, "status": str(detail)[:80],
                             "error": "", "latency_ms": int((time.perf_counter() - started) * 1000)})
        except Exception as exc:  # noqa: BLE001
            services.append({"name": name, "up": False, "probe": kind, "status": "不可用",
                             "error": str(exc)[:200],
                             "latency_ms": int((time.perf_counter() - started) * 1000)})

    kernels = await run_in_threadpool(kernel_health)
    for name, info in kernels.items():
        services.append({"name": f"引擎内核 · {name}", "up": bool(info.get("ok")), "probe": "live",
                         "status": "在线" if info.get("ok") else "不可用",
                         "error": (info.get("error") or "")[:200],
                         "url": (info.get("data") or {}).get("source", "")})

    # 这两项只查配置：每刷一次健康角标就真调一次模型太贵，真打留给「接口核验」按钮
    probe("嵌入模型", lambda: f"{GATEWAY.resolve('embedding').get('name')} 已配置（未实测）"
          if GATEWAY.resolve("embedding").get("base_url") else (_ for _ in ()).throw(RuntimeError("未配置")),
          kind="config")
    probe("对话模型", lambda: f"{GATEWAY.resolve('chat').get('name')} 已配置（未实测）"
          if GATEWAY.resolve("chat").get("base_url") else (_ for _ in ()).throw(RuntimeError("未配置")),
          kind="config")
    probe("产品数据面", lambda: f"{len(STORE.list_datasets())} 个知识库 / {STORE.path.name}")
    if GATEWAY.rerank_configured():
        # 重排角色配了就必须真的活着：这里打一次真实的重排请求（两条短文本），
        # 服务没起 / 模型没加载都会如实显示为「不可用」，而不是只看配置有没有填。
        probe("重排模型", lambda: f"{GATEWAY.resolve('rerank').get('name')} 就绪"
              f"（{len(GATEWAY.rerank('连通性测试', ['甲', '乙']).get('results') or [])} 条打分）")

    return {"services": services, "missing_keys": [], "generated_at": now()}


@app.get("/api/settings")
async def settings(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    datasets = STORE.list_datasets()
    return {
        "portal": {
            "name": "装备数据治理",
            "version": app.version,
            "runtime": f"Python {sys.version.split()[0]} · {_platform.system()}",
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(STARTED_AT)),
            "uptime_seconds": int(time.time() - STARTED_AT),
            "session_hours": SESSION_MAX_AGE // 3600,
            "config_source": str(HOME / "config" / "equipment.env"),
            "config_source_exists": (HOME / "config" / "equipment.env").exists(),
        },
        "viewer": {"username": user["username"], "display": user["display"], "role": user["role"],
                   "admin": user.get("role") in ("admin", "auditor")},
        "accounts": [{"username": name, "display": item["display"], "role": item["role"],
                      "current": name == user["username"]} for name, item in users().items()],
        "credentials": [{"key": role.upper(), "label": f"{role} 模型凭据",
                         "scope": config.get("provider", ""), "configured": bool(config.get("api_key")),
                         "source": "模型提供商", "fingerprint": config.get("key_fingerprint") or ""}
                        for role, config in GATEWAY.public_config().items()],
        "upstreams": [{"name": "引擎内核 · 知识", "url": ENV.get("KNOWLEDGE_SOURCE", "")},
                      {"name": "引擎内核 · 编排", "url": "graphon（Dify 引擎）"}],
        "models": {
            "provider": GATEWAY.resolve("chat").get("provider", ""),
            "chat": GATEWAY.resolve("chat").get("name", ""),
            "chat_fast": GATEWAY.resolve("chat").get("name", ""),
            "embedding": GATEWAY.resolve("embedding").get("name", ""),
            "embedding_dim": int(GATEWAY.resolve("embedding").get("dim") or 0),
        },
        "policy": {"current_version_only": True,
                   "retrieval_top_k": int(params.effective(STORE).get("retrieval.top_k") or 10),
                   "rating_scale": 5,
                   "receipt_channel": "满意度回执 /api/eval/receipt", "attribution_gate": "检索门控归因",
                   "defect_rules": "标注维度 D1~D8", "dqi_pass_line": 85, "csi_target": 4.3,
                   "closure_target": "缺陷整改闭环率 ≥ 90%"},
        "governance": {"eval_service_dir": str(DATA_DIR), "eval_db": str(STORE.path),
                       "eval_db_exists": STORE.path.exists()},
        "datasets": len(datasets),
        "generated_at": now(),
    }


# ================================================================ 参数中心（ADR-D80）

class ParamPatchPayload(BaseModel):
    key: str
    value: Any = None
    note: str = ""


class ParamRollbackPayload(BaseModel):
    change_id: str
    note: str = ""


# 参数运维最低角色是系统管理员（V8.3 3.14.8 表）；审核员可看不可改。
# 查档与改档都走依赖（current_admin / current_superadmin），不在函数体里判 role：
# 接口清单靠依赖树判真实鉴权档（ADR-D81），内联判等机器看不见。


def _provider_rows(groups: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """接入组的值来自模型网关（providers 页是唯一编辑入口）：只展示绑定，不在本页改。"""
    for group in groups:
        if group.get("key") != "providers":
            continue
        for row in group.get("items") or []:
            if row.get("source") != "providers":
                continue
            config = GATEWAY.resolve(str(row.get("role") or "chat"))
            if row.get("field") == "dim":
                row["value"] = int(config.get("dim") or 0)
            else:
                row["value"] = f"{config.get('provider') or '—'} / {config.get('name') or '—'}"
            row["connection"] = {
                "base_url": str(config.get("base_url") or ""),
                "api_key": _mask_key(str(config.get("api_key") or "")),
            }
    return groups


@app.get("/api/params")
async def params_list(user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    return {"groups": _provider_rows(params.public_groups(STORE)),
            "editable": params.editable_keys(),
            "config_sha": params.config_sha(CONFIG_PATH),
            "generated_at": now()}


@app.patch("/api/params")
async def params_update(payload: ParamPatchPayload,
                        user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    spec = params.item(payload.key)
    if not spec:
        raise fail(f"未知参数：{payload.key}", 404)
    if not spec.get("editable"):
        raise fail(str(spec.get("reason") or "该项不可修改"), 409)
    try:
        result = params.change(STORE, payload.key, payload.value, user["username"],
                               payload.note, CONFIG_PATH)
    except ValueError as exc:
        raise fail(str(exc), 400)
    # 生成 / 超时 / 并发是「下一请求生效」，改完立刻推给网关；检索四项与行数上限每次请求现读
    params.apply_runtime(STORE, GATEWAY)
    return {"ok": True, **result, "effective": params.effective(STORE)}


@app.post("/api/params/rollback")
async def params_rollback(payload: ParamRollbackPayload,
                          user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    try:
        result = params.rollback(STORE, payload.change_id, user["username"], payload.note, CONFIG_PATH)
    except ValueError as exc:
        raise fail(str(exc), 400)
    params.apply_runtime(STORE, GATEWAY)
    return {"ok": True, **result, "effective": params.effective(STORE)}


@app.get("/api/params/changes")
async def params_changes(key: str = "", limit: int = 50,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    return {"changes": STORE.list_param_changes(key, limit)}


# ================================================================ 接口管理（ADR-D81 / docs/16 §2-15）
#
# 三类接口：门户↔服务端、服务端↔模型端点、服务端↔业务库。
# 清单**不手写**：路由从 `app.routes` 枚举、鉴权档从依赖树判定（interfaces.auth_level），
# 所以「新加接口忘了挂鉴权」会被清单自己暴露成 `unregistered`，门禁跟着红。

def _biz_run_sql(sql: str, max_rows: int, timeout_ms: int) -> Dict[str, Any]:
    """核验用的最小只读执行入口（与业务查询同一条只读通道，不绕过它另开连接）。"""
    return bizquery.execute(sql, BIZ_DSN, max_rows, timeout_ms)


def _biz_target() -> str:
    try:
        info = bizquery.parse_dsn(BIZ_DSN)
    except Exception:  # noqa: BLE001 —— 连接串写错时清单也要能打开，如实显示原文
        return BIZ_DSN
    if info["kind"] == "sqlite":
        return str(info["path"])
    return f"{info['host']}:{info['port']}/{info['database']}"


@app.get("/api/interfaces")
async def interfaces_view(user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """三类接口清单（只读）。门户类给方法 / 路径 / 模块 / 鉴权档，模型类不含密钥。"""
    inventory = interfaces.portal_inventory(app)
    datasource = biz_datasource_status()
    checks = STORE.list_interface_checks(limit=1)
    return {
        "generated_at": now(),
        "portal": inventory,
        "models": interfaces.model_endpoints(GATEWAY),
        "biz": {
            "kind": str(datasource.get("kind") or ""),
            "target": _biz_target(),
            "readonly_user": str(datasource.get("readonly_user") or ""),
            # 只判「能不能以只读方式打开」，真实查询由核验负责——别把这里读成「已核验」
            "openable": bool(datasource.get("reachable")),
            "detail": str(datasource.get("detail") or ""),
            "limits": {"max_rows": _biz_max_rows(), "timeout_ms": BIZ_TIMEOUT_MS},
        },
        "auth_levels": [{"key": key, "label": interfaces.AUTH_LABELS.get(key, key), "count": count}
                        for key, count in sorted(inventory["levels"].items(),
                                                 key=lambda item: item[1], reverse=True)],
        "unregistered": [f"{row['method']} {row['path']}" for module in inventory["modules"]
                         for row in module["routes"] if row["auth"] == "unregistered"],
        "error_codes": [{"code": code, "label": label,
                         "status": interfaces.ERROR_STATUS.get(code, 400)}
                        for code, label in interfaces.ERROR_LABELS.items()],
        "last_check": checks[0] if checks else None,
    }


class InterfaceCheckPayload(BaseModel):
    groups: List[str] = Field(default_factory=list,
                              description="留空=全部；可选 portal / models / biz")


@app.post("/api/interfaces/check")
async def interfaces_check(payload: Optional[InterfaceCheckPayload] = None,
                          user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """连通核验：六类目标各发一次**真实请求**，逐项回 ok / latency_ms / detail，并落留痕。

    只读：不改任何配置，也不因失败而重试（报告要求「核验不改配置」）。
    """
    wanted = [g for g in ((payload.groups if payload else []) or ["portal", "models", "biz"])
              if g in ("portal", "models", "biz")]
    if not wanted:
        raise fail("groups 只接受 portal / models / biz", 400)

    batches: List[Tuple[str, List[Dict[str, Any]]]] = []
    if "portal" in wanted:
        batches.append(("portal", await run_in_threadpool(interfaces.probe_portal, STORE, DIST)))
    if "models" in wanted:
        batches.append(("models", await run_in_threadpool(interfaces.probe_models, GATEWAY)))
    if "biz" in wanted:
        batches.append(("biz", await run_in_threadpool(interfaces.probe_biz, _biz_run_sql,
                                                       _biz_max_rows(), BIZ_TIMEOUT_MS)))

    run_id = f"ifc-{time.strftime('%Y%m%d%H%M%S')}-{user['username']}"
    items: List[Dict[str, Any]] = []
    for group, rows in batches:
        for row in rows:
            item = {**row, "group_key": group}
            items.append(item)
            STORE.add_interface_check(run_id=run_id, group_key=group, target=row["target"],
                                      ok=bool(row.get("ok")), skipped=bool(row.get("skipped")),
                                      latency_ms=int(row.get("latency_ms") or 0),
                                      detail=str(row.get("detail") or ""),
                                      checked_by=user["username"])
    return {"run_id": run_id, "checked_at": now(), "checked_by": user["username"],
            "items": items, "summary": interfaces.summarize(items)}


@app.get("/api/interfaces/checks")
async def interfaces_checks(limit: int = 30, run_id: str = "",
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """核验留痕（与参数变更分账：这张表只记「谁在什么时候核验过链路」）。"""
    return {"checks": STORE.list_interface_checks(limit, run_id)}


# ================================================================ 操作审计（ADR-D82 / docs/16 §2-16）
# 记录在中间件 `write_audit` 里——这里只管**查**：四条件检索 / CSV 导出 / 过期清理。
# 权限按报告：查与导出给质量审核员及以上（业务用户 403），清理只给系统管理员。

#: 单次导出上限：**不静默截断**——超过就报错让人缩小范围，截断的 CSV 会被当成全量用
AUDIT_EXPORT_LIMIT = 20000


def _audit_query(start: str, end: str, username: str, action: str, result: str) -> Dict[str, str]:
    """四条件归一：时间补全到时刻（只写日期时补 00:00:00 / 23:59:59，否则当天全漏）。"""
    start_at, end_at = audit.normalize_range(start, end)
    return {"start": start_at, "end": end_at, "username": (username or "").strip(),
            "action": (action or "").strip(), "result": (result or "").strip()}


@app.get("/api/audit")
async def audit_list(start: str = "", end: str = "", username: str = "", action: str = "",
                     result: str = "", limit: int = 100, offset: int = 0,
                     user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """审计检索：时间范围 / 账号 / 动作 / 结果，四条件任意组合（报告 §3.14.5）。"""
    filters = _audit_query(start, end, username, action, result)
    page = max(1, min(int(limit), 500))
    skip = max(0, int(offset))
    items = STORE.list_audit(**filters, limit=page, offset=skip)
    total = STORE.count_audit(**filters)
    # 各档计数带上同样的筛选条件——筛选 chip 上的数字要和列表对得上，不能是全局数
    summary = {key: STORE.count_audit(**{**filters, "result": key}) for key in audit.RESULTS}
    summary["total"] = total
    facets = STORE.audit_facets()
    cutoff = audit.cutoff_at(AUDIT_RETENTION_DAYS)
    return {
        "items": items,
        "total": total,
        "limit": page,
        "offset": skip,
        "summary": summary,
        "filters": filters,
        "results": [{"key": key, "label": audit.RESULT_LABELS[key], "count": summary.get(key, 0)}
                    for key in audit.RESULTS],
        # 动作下拉的候选也**由数据生成**（不手写），中文标签查表、查不到显示原路径
        "actions": [{"value": row["action"], "label": audit.action_label(row["action"]),
                     "count": row["count"]} for row in facets["actions"]],
        "users": facets["users"],
        "retention": {
            "days": AUDIT_RETENTION_DAYS,
            "cutoff": cutoff,
            "first_at": facets["first_at"],
            "last_at": facets["last_at"],
            "total": facets["total"],
            # 最早一条已越过保留期 → 提示该清理了。**不自动删**：清理是人的动作，且要留记录。
            "overdue": bool(facets["first_at"]) and facets["first_at"] < cutoff,
        },
        "columns": [{"key": key, "label": label} for key, label in audit.EXPORT_COLUMNS],
    }


@app.get("/api/audit/export")
async def audit_export(start: str = "", end: str = "", username: str = "", action: str = "",
                       result: str = "",
                       user: Dict[str, str] = Depends(current_admin)) -> Response:
    """导出 CSV。**导出本身也留痕**（`audit.READ_PATHS`）：把「谁干了什么」整包带走要能查。"""
    filters = _audit_query(start, end, username, action, result)
    total = STORE.count_audit(**filters)
    if total > AUDIT_EXPORT_LIMIT:
        return JSONResponse(
            status_code=400,
            content=interfaces.error_body(
                400, f"导出范围过大：{total} 条，单次上限 {AUDIT_EXPORT_LIMIT} 条。请缩小时间范围。",
                "param_invalid"))
    rows = STORE.list_audit(**filters, limit=AUDIT_EXPORT_LIMIT, offset=0)
    # BOM + CRLF：Excel 直接打开中文不乱码
    body = "\ufeff" + "\r\n".join(audit.csv_rows(rows)) + "\r\n"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return Response(
        content=body.encode("utf-8"), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="audit-{stamp}.csv"',
                 "X-Audit-Total": str(total)})


@app.post("/api/audit/prune")
async def audit_prune(request: Request,
                      user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """清理早于保留期的记录：只按整批删，且**清理本身留一条记录**（ADR-D82 ⑦）。

    D88 起**先证后删**：待删区间每一天都要有归档台账，缺一天就整批拒绝并列出日期。
    """
    cutoff = audit.cutoff_at(AUDIT_RETENTION_DAYS)
    first_at = STORE.audit_facets().get("first_at", "")
    days: List[str] = []
    # 只有「真的有过期记录」才需要枚举待删区间。first_at 晚于 cutoff 说明一条都没过期，
    # 此时区间是反的（早于 cutoff 的记录压根不存在），硬算会误报参数错。
    if first_at and first_at < cutoff:
        try:
            days = [day for day, _lo, _hi in
                    audit.daily_ranges(first_at, cutoff, limit=AUDIT_PRUNE_SPAN_LIMIT)]
        except ValueError as exc:
            raise fail(f"归档校验区间算不出来：{exc}") from exc
    try:
        result = STORE.prune_audit(
            cutoff, days=days, by=user["username"], role=user.get("role", ""),
            ip=audit.client_ip(request.scope, request.headers.get("x-forwarded-for", "")))
    except ValueError as exc:
        # 缺归档不是「服务出错」，是操作前置条件没满足——400 让人去归档，不是 500
        raise fail(str(exc)) from exc
    return {"retention_days": AUDIT_RETENTION_DAYS, **result}


# ================================================================ 审计按日归档（ADR-D88）
#
# 报告原文：「日志只增不删，按日归档，归档产物不可就地修改」。归档是**写盘**动作，
# 与「清理」同级，限系统管理员；看台账只是读，审核员及以上即可。

class AuditArchivePayload(BaseModel):
    start: str = ""
    end: str = ""


def _archive_one(day: str, lo: str, hi: str, operator: str, ip: str) -> Dict[str, Any]:
    """归档一天：已有台账就**不重写产物**（同名不覆盖），只核对磁盘是否还和台账对得上。

    返回的 `status` 四态：
      * `created` 本次新落盘；
      * `exists`  当天已归档且磁盘文件完好（重跑只补缺的日子）；
      * `changed` 文件在但校验值不符——有人改过，台账置 0，**不覆盖、不修复**；
      * `missing` 台账有、文件没了——同样置 0，因为「那天到底记了什么」已经证明不了。
    """
    target = AUDIT_ARCHIVE_DIR / audit.archive_name(day)
    existing = STORE.get_audit_archive(day)
    if existing:
        check = audit.verify_archive(Path(existing["path"] or target), existing["sha256"])
        status = "exists" if check["ok"] else ("missing" if check["reason"] == "missing" else "changed")
        STORE.mark_audit_archive_verified(day, check["ok"], check["detail"])
        return {"day": day, "status": status, "count": existing["count"],
                "bytes": existing["bytes"], "sha256": existing["sha256"],
                "path": existing["path"], "detail": check["detail"]}
    rows = STORE.list_audit(start=lo, end=hi, limit=50000, offset=0)
    written = audit.write_archive(target, audit.archive_csv(rows))
    STORE.add_audit_archive(
        day=day, count=len(rows), size=written["bytes"], sha256=written["sha256"],
        path=written["path"], operator=operator, verify_ok=1 if written["readonly"] else -1,
        verify_detail="" if written["readonly"] else "产物未置只读（文件系统不支持或权限不足）")
    return {"day": day, "status": "created", "count": len(rows), "bytes": written["bytes"],
            "sha256": written["sha256"], "path": written["path"],
            "readonly": written["readonly"], "detail": ""}


@app.get("/api/audit/archives")
async def audit_archives(start: str = "", end: str = "", limit: int = 120, offset: int = 0,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """归档台账：一天一行（日期 / 条数 / 字节 / 校验值 / 路径 / 操作人 / 复验三态）。"""
    page = max(1, min(int(limit), 500))
    skip = max(0, int(offset))
    items = STORE.list_audit_archives(start=start, end=end, limit=page, offset=skip)
    total = STORE.count_audit_archives(start=start, end=end)
    summary = STORE.audit_archive_summary()
    # 「该归档到哪天」：保留期截止日。界面拿它跟 last_day 比，缺口一眼可见。
    cutoff = audit.cutoff_at(AUDIT_RETENTION_DAYS)
    first_at = STORE.audit_facets().get("first_at", "")
    # 待删区间 = [first_at, cutoff]；first_at 晚于 cutoff 时一条都不过期，区间为空（不是负数）
    overdue = bool(first_at) and first_at < cutoff
    covered = STORE.audit_archive_days(first_at, cutoff) if overdue else []
    required = audit.day_span(first_at, cutoff) if overdue else 0
    archived = len(covered)
    missing_days: List[str] = []
    if required:
        try:
            have = set(covered)
            missing_days = [day for day, _lo, _hi in audit.daily_ranges(first_at, cutoff)
                            if day not in have]
        except ValueError:
            # 区间超过一天一数列的上限：计数照样给准（required - archived），只是不列明细
            missing_days = []
    return {
        "items": items,
        "total": total,
        "limit": page,
        "offset": skip,
        "summary": {**summary, "required": required, "archived_days": archived,
                    "missing": max(0, required - archived), "missing_days": missing_days[:60]},
        "dir": str(AUDIT_ARCHIVE_DIR),
        "configured": AUDIT_ARCHIVE_CONFIGURED,
        "retention": {"days": AUDIT_RETENTION_DAYS, "cutoff": cutoff, "first_at": first_at},
        "columns": [{"key": key, "label": label} for key, label in (
            ("day", "日期"), ("count", "条数"), ("bytes", "字节"), ("sha256", "校验值"),
            ("created_at", "归档时间"), ("operator", "操作人"), ("verify_ok", "复验"),
            ("path", "路径"))],
    }


@app.post("/api/audit/archives")
async def audit_archives_create(payload: AuditArchivePayload, request: Request,
                                user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """按日归档：区间内**每天一个产物**，写完即只读；同名不覆盖（重跑只补缺的日子）。"""
    try:
        spans = audit.daily_ranges(payload.start, payload.end)
    except ValueError as exc:
        raise fail(str(exc)) from exc
    ip = audit.client_ip(request.scope, request.headers.get("x-forwarded-for", ""))
    results = [_archive_one(day, lo, hi, user["username"], ip)
               for day, lo, hi in spans]
    created = [item for item in results if item["status"] == "created"]
    bad = [item for item in results if item["status"] in ("changed", "missing")]
    total_rows = sum(item["count"] for item in results)
    # 归档自己也留一条带条数的记录（ADR-D88 ⑥）：静默归档等于「这批记录什么时候变成
    # 只读产物的」无人能答。中间件不记这个动作，见 audit.SKIP_ACTIONS。
    STORE.add_audit(
        username=user["username"], role=user.get("role", ""), ip=ip, method="POST",
        route="/api/audit/archives", target=f"{payload.start}~{payload.end}", result="ok",
        status_code=200,
        detail=(f"归档 {len(spans)} 天：新落盘 {len(created)} 天、已存在 {len(spans) - len(created) - len(bad)} 天、"
                f"异常 {len(bad)} 天；合计 {total_rows} 条"))
    return {"requested": [payload.start, payload.end], "days": len(spans), "created": len(created),
            "existing": len(spans) - len(created) - len(bad), "abnormal": len(bad),
            "rows": total_rows, "items": results, "dir": str(AUDIT_ARCHIVE_DIR),
            "missing": [item["day"] for item in bad]}


@app.post("/api/audit/archives/verify")
async def audit_archives_verify(payload: AuditArchivePayload,
                                user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """复验：**重算磁盘文件的 sha256** 与台账比对（拿台账值复算＝自己验自己）。"""
    if str(payload.start or "").strip() or str(payload.end or "").strip():
        try:
            spans = audit.daily_ranges(payload.start, payload.end)
        except ValueError as exc:
            raise fail(str(exc)) from exc
        return _verify_archives([day for day, _lo, _hi in spans])
    # 不给区间就验台账里的全部日子（上限一天不多于 MAX_ARCHIVE_DAYS，防误点全量）
    rows = STORE.list_audit_archives(limit=audit.MAX_ARCHIVE_DAYS, offset=0)
    return _verify_archives([row["day"] for row in rows])


def _verify_archives(days: List[str]) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    for day in days:
        row = STORE.get_audit_archive(day)
        if not row:
            items.append({"day": day, "ok": False, "reason": "unarchived",
                          "detail": "这一天还没有归档台账", "sha256": ""})
            continue
        check = audit.verify_archive(Path(row["path"]), row["sha256"])
        STORE.mark_audit_archive_verified(day, check["ok"], check["detail"])
        items.append({"day": day, "ok": check["ok"], "reason": check["reason"],
                      "detail": check["detail"], "sha256": check["sha256"],
                      "expect": row["sha256"], "bytes": check["bytes"], "path": row["path"]})
    failed = [item for item in items if not item["ok"]]
    return {"checked": len(items), "passed": len(items) - len(failed), "failed": len(failed),
            "ok": not failed, "items": items,
            "note": "" if not failed else "有产物与台账不符或缺失：先查清原因，不要试图覆盖它"}


# ================================================================ 备份与恢复（ADR-D83）

class BackupPayload(BaseModel):
    kind: str = "full"


class BackupRefPayload(BaseModel):
    id: str


@app.get("/api/backup")
async def backup_overview(user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """台账 + 策略 + 四类对象与恢复优先序（报告 §3.14.6）。"""
    summary = STORE.backup_summary()
    return {
        "items": STORE.list_backups(limit=200),
        "summary": summary,
        "columns": [{"key": key, "label": label} for key, label in BACKUP_COLUMNS],
        "policy": backup.policy(BACKUP_DIR, BACKUP_FULL_DAYS, BACKUP_KEEP, BACKUP_CONFIGURED,
                                summary["last_full"], summary["last_incremental"]),
        "objects": backup.OBJECTS,
        "samples": list(backup.SAMPLE_QUESTIONS),
    }


@app.post("/api/backup")
async def backup_create(payload: Optional[BackupPayload] = None,
                        user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """发起一次备份：目录 + manifest 落盘，台账登记，再按保留份数打轮转标记。"""
    kind = ((payload.kind if payload else "") or "full").strip().lower()
    if kind not in backup.KINDS:
        raise HTTPException(status_code=400,
                            detail=f"不支持的备份类型：{kind}（只支持 full / incremental）")
    base_manifest: Optional[Dict[str, Any]] = None
    base_id = ""
    if kind == "incremental":
        base_row = next((row for row in STORE.list_backups(kind="full") if not row["rotated"]), None)
        if not base_row:
            raise HTTPException(
                status_code=400,
                detail="还没有可用的全量备份：增量必须叠加在基线全量上，请先做一次全量备份。")
        try:
            base_manifest = backup.read_manifest(Path(base_row["path"]))
        except (OSError, ValueError) as exc:
            raise HTTPException(
                status_code=400,
                detail=f"基线全量备份不可读（{base_row['id']}）：{type(exc).__name__}") from exc
        base_id = base_row["id"]
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    manifest = backup.create_backup(
        dest_root=BACKUP_DIR, db_path=STORE.path, files_dir=FILES_DIR, assets_dir=ASSETS_DIR,
        configs=_backup_configs(), kind=kind, base=base_manifest,
        operator=user["username"], sampler=_backup_sampler)
    record = STORE.add_backup(
        ident=manifest["id"], kind=kind, created_at=manifest["created_at"],
        operator=user["username"],
        # 「对象范围」答的是「这份备份含哪些对象」，不是「这次拷了几个文件」：
        # 增量没变化的原始文件是靠继承基线才含进来的，也得算在内，否则读起来像把原文丢了。
        objects=[row["key"] for row in backup.OBJECTS
                 if (manifest["objects"].get(row["key"]) or {}).get("files")
                 or (manifest["objects"].get(row["key"]) or {}).get("inherited")],
        base=base_id, file_count=manifest["file_count"], size_bytes=manifest["size_bytes"],
        checksum=manifest["checksum"], path=manifest["path"])
    # 轮转只打标记不删文件：删不删是运维决定，台账必须留着「这份去哪了」
    rotated = STORE.mark_rotated(backup.keep_plan(STORE.list_backups(), BACKUP_KEEP, kind))
    return {"record": record, "rotated": rotated}


@app.post("/api/backup/verify")
async def backup_verify(payload: BackupRefPayload,
                        user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """校验：逐文件重算 sha256 + 复算整体校验值。**不做这一步的备份不能算数**。"""
    record = STORE.get_backup(payload.id)
    if not record:
        raise HTTPException(status_code=404, detail=f"没有这份备份：{payload.id}")
    try:
        result = backup.verify_backup(Path(record["path"]))
    except (OSError, ValueError) as exc:
        STORE.mark_verified(record["id"], False)
        raise HTTPException(status_code=400,
                            detail=f"备份目录不可读：{type(exc).__name__}：{exc}") from exc
    STORE.mark_verified(record["id"], result["ok"], at=result["verified_at"])
    return {"record": STORE.get_backup(record["id"]), **result}


@app.post("/api/backup/drill")
async def backup_drill(payload: BackupRefPayload,
                       user: Dict[str, str] = Depends(current_superadmin)) -> Dict[str, Any]:
    """恢复演练：**只还原到临时目录**，验三项判据后即清理，绝不覆盖运行数据。

    三项判据（docs/16 §2-17）：配置可读 / 关键表条数一致 / 抽样检索命中与引用元数据一致。
    「问答带引用」在这里只验到检索与引用装配，不调模型——演练不该依赖模型在线。
    """
    record = STORE.get_backup(payload.id)
    if not record:
        raise HTTPException(status_code=404, detail=f"没有这份备份：{payload.id}")
    work = Path(tempfile.mkdtemp(prefix="bkp-drill-"))
    try:
        # 增量要叠在基线全量上：基线目录就在同一备份根下，按台账的 base 定位
        base_folder = (Path(record["path"]).parent / record["base"]) if record["base"] else None
        restored = backup.restore_to(Path(record["path"]), work / "restore",
                                     base_folder=base_folder)
        manifest = restored["manifest"]
        objects = manifest.get("objects") or {}
        configs = [row["path"] for row in (objects.get("config") or {}).get("files") or []]
        config_ok = all((work / "restore" / rel).exists() for rel in configs)
        counts = backup.compare_counts((objects.get("db") or {}).get("counts") or {},
                                       restored["db_path"])
        sample = backup.compare_sample(manifest.get("sample") or [],
                                       backup.sample_hits(restored["db_path"]))
        inherited_ok = (not restored["missing_inherited"]
                        and (not record["base"] or restored["base_restored"] > 0))
        ok = bool(config_ok and counts["ok"] and counts["key_ok"] and sample["ok"] and inherited_ok)
        STORE.mark_drill(record["id"], ok)
        return {
            "record": STORE.get_backup(record["id"]),
            "ok": ok,
            "config": {"ok": config_ok, "files": len(configs)},
            "counts": counts,
            "sample": sample,
            "base": {"id": record["base"], "restored": restored["base_restored"],
                     "ok": inherited_ok,
                     "missing_inherited": restored["missing_inherited"]},
            "restored_files": restored["restored"],
            "target": "临时目录（演练结束即清理，未触碰运行数据）",
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ================================================================ 知识库（门户资料页）

class DatasetPayload(BaseModel):
    name: str
    description: str = ""
    chunk_method: str = "naive"
    parser_config: Optional[Dict[str, Any]] = None


@app.get("/api/kb/datasets")
async def kb_datasets(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"datasets": STORE.list_datasets()}


@app.post("/api/kb/datasets")
async def kb_create_dataset(payload: DatasetPayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    name = (payload.name or "").strip()
    if not name:
        raise fail("知识库名称不能为空")
    return {"dataset": STORE.create_dataset(name, payload.description, payload.chunk_method or "naive",
                                            parser_config=payload.parser_config)}


@app.post("/api/kb/datasets/{dataset_id}/upload")
async def kb_upload(dataset_id: str, files: List[UploadFile] = File(...), parse: bool = True,
                    secret_level: str = "",
                    user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    dataset = STORE.get_dataset(dataset_id)
    if not dataset:
        raise fail("知识库不存在", 404)
    level = secret.parse_level(secret_level)
    if secret_level and not level:
        raise fail("密级必须是 公开 / 内部 / 秘密 / 机密")
    uploaded: List[Dict[str, Any]] = []
    failed: List[Dict[str, str]] = []
    for item in files:
        # 采集门禁（ADR-D79）：先判收不收，再落盘。展示名与异常兜底一律用清洗后的名字
        name = intake.sanitize_name(item.filename or "")
        try:
            content = await item.read()
            # 传原始名字，让门禁自己判「没有文件名」（code=name）；落盘一律用清洗后的 verdict.name
            verdict = intake.inspect_upload(item.filename or "", content)
            if not verdict.ok:
                failed.append(verdict.as_failed())
                continue
            stored = save_upload(FILES_DIR / dataset_id, verdict.name, content)
            document = STORE.add_document(dataset_id, verdict.name, str(stored), len(content))
            if level:
                # 上传时人工定级：解析阶段不得覆盖（secret_source=manual）
                STORE.update_document(document["id"], {"meta_fields": {
                    "secret_level": level, "secret_source": "manual",
                    "secret_updated_by": user["username"], "secret_updated_at": now()}})
            uploaded.append({"name": name, "id": document["id"], "size": len(content),
                             "secret_level": level or secret.DEFAULT_DOC_LEVEL})
        except Exception as exc:  # noqa: BLE001
            failed.append({"name": name, "error": str(exc)[:200]})
    parsed = False
    if parse and uploaded:
        for item in uploaded:
            await run_in_threadpool(ingest_document, STORE, GATEWAY, item["id"])
        parsed = True
    return {"uploaded": uploaded, "failed": failed, "parsed": parsed}


class DocumentSecretPayload(BaseModel):
    secret_level: str


@app.patch("/api/kb/documents/{document_id}/secret")
async def kb_set_document_secret(document_id: str, payload: DocumentSecretPayload,
                                 user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """人工定级/改密级（docs/16 ADR-D71）：立即生效，检索下一次请求就按新密级过滤。"""
    document = STORE.get_document(document_id)
    if not document:
        raise fail("文档不存在", 404)
    level = secret.parse_level(payload.secret_level)
    if not level:
        raise fail("密级必须是 公开 / 内部 / 秘密 / 机密")
    meta = dict(document.get("meta_fields") or {})
    before = secret.doc_level(meta.get("secret_level"))
    meta.update({"secret_level": level, "secret_source": "manual",
                 "secret_updated_by": user["username"], "secret_updated_at": now()})
    STORE.update_document(document_id, {"meta_fields": meta})
    return {"document_id": document_id, "secret_level": level, "secret_before": before,
            "secret_source": "manual"}


async def _graphdb_stats(dataset_id: str) -> Dict[str, Any]:
    """图库侧统计（不可达时返回 ok=False，不影响页面其余部分）。"""
    if not _graph_live():
        return {"backend": "sqlite", "ok": True}
    try:
        stats = await run_in_threadpool(GRAPHDB.stats, dataset_id)
        return {"backend": "graph", "ok": True, **stats}
    except GraphDBError as exc:
        return {"backend": "graph", "ok": False, "error": str(exc)[:200]}


@app.get("/api/graph/status")
async def graph_status(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """图数据库状态（页面顶部展示）：自研图库 + 各库图规模。"""
    if not _graph_live():
        return {"backend": "sqlite", "reachable": True, "detail": "本地 SQLite 只读图（GRAPH_BACKEND=sqlite）"}
    health = await run_in_threadpool(GRAPHDB.health)
    totals = {"nodes": 0, "relationships": 0}
    composition: Dict[str, Any] = {"by_label": [], "by_relationship_type": []}
    if health.get("reachable"):
        try:
            # 取样库要挑「第一个真有图的」：自检会在最前面留下一张空库（条款切片），
            # 按 active[0] 取样会让图模型面板对着一张空库统计，页面上看起来像"图没建起来"。
            sample_id = ""
            for dataset in STORE.list_datasets():
                stats = await run_in_threadpool(GRAPHDB.stats, dataset["id"])
                nodes = int(stats.get("nodes") or 0)
                totals["nodes"] += nodes
                totals["relationships"] += int(stats.get("relationships") or 0)
                if nodes and not sample_id:
                    sample_id = dataset["id"]
            if sample_id:
                composition = await run_in_threadpool(GRAPHDB.composition, sample_id)
        except GraphDBError:
            pass
    return {"backend": "graph", **health, **totals, "composition": composition}


@app.get("/api/graph/model")
async def graph_model(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """图模型自述（自研图库）：标签 / 关系类型 / 约束 / 索引。"""
    if not _graph_live():
        return {"backend": "sqlite", "labels": [], "relationship_types": [],
                "constraints": [], "indexes": [], "detail": "GRAPH_BACKEND=sqlite，未连图库"}
    try:
        model = await run_in_threadpool(GRAPHDB.model)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", **model}


@app.get("/api/graph/versions")
async def graph_versions(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """资料—版本—状态：用关系类型（CURRENT_VERSION / OBSOLETE）一次查清版本陷阱。"""
    if not _graph_live():
        return {"backend": "sqlite", "rows": []}
    try:
        rows = await run_in_threadpool(GRAPHDB.version_board, dataset_id)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", "rows": rows}


@app.get("/api/graph/central")
async def graph_central(dataset_id: str, limit: int = 20,
                        user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """度中心性排名（Cypher 现场算，不依赖图算法插件）。"""
    if not _graph_live():
        return {"backend": "sqlite", "entities": []}
    try:
        rows = await run_in_threadpool(GRAPHDB.central_entities, dataset_id, limit)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", "entities": rows}


@app.get("/api/graph/entities")
async def graph_entities(dataset_id: str, q: str = "", limit: int = 50,
                         user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """在图库里按名称检索实体（Cypher 查询，返回度数与权重）。"""
    if not _graph_live():
        nodes = STORE.get_graph(dataset_id)["nodes"]
        return {"backend": "sqlite", "entities": [{"id": n["id"], "name": n["name"],
                                                   "category": n.get("category"),
                                                   "weight": n["weight"], "degree": None}
                                                  for n in nodes if not q or q in n["name"]][:limit]}
    try:
        rows = await run_in_threadpool(GRAPHDB.search_entities, dataset_id, q, limit)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", "entities": rows}


@app.get("/api/graph/neighbours")
async def graph_neighbours(dataset_id: str, entity: str, limit: int = 30,
                           user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """某实体的邻居（关系 + 共现强度）。"""
    if not _graph_live():
        graph = STORE.get_graph(dataset_id)
        rows = [{"name": e["target"] if e["source"] == entity else e["source"],
                 "relation": e["relation"], "weight": e.get("weight")}
                for e in graph["edges"] if entity in (e["source"], e["target"])]
        return {"backend": "sqlite", "neighbours": rows[:limit]}
    try:
        rows = await run_in_threadpool(GRAPHDB.neighbours, dataset_id, entity, limit)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", "neighbours": rows}


def _snippet_around(content: str, at: int, length: int, width: int = 60) -> str:
    """截命中处前后各一段当出处摘要：两头截断处用 … 标出，中间一个字不改。"""
    left = max(0, at - width)
    right = min(len(content), at + length + width)
    text = re.sub(r"\s+", " ", content[left:right]).strip()
    return ("…" if left > 0 else "") + text + ("…" if right < len(content) else "")


@app.get("/api/graph/node")
async def graph_node(dataset_id: str, name: str, limit: int = 20,
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """点节点看「它从哪来」：这个实体在哪几片资料里出现过，逐条给可核对的定位。

    图库只回答「谁和谁有关系」，回答不了「这句话写在哪」，所以出处一律回产品库
    （chunks）查——图跑在图库还是 SQLite 上，出处口径都一样。
    实体名在图上是别名或概括词时可能一片都命中不到：那不是故障，如实返回 0 条 + 提示。
    """
    name = (name or "").strip()
    if not name:
        raise fail("缺少实体名（name）")
    limit = min(max(int(limit or 20), 1), 50)

    # LIKE 只当粗筛（实体名里的 % 和 _ 会被当成通配符），真正的判定是下面的 find。
    rows = await run_in_threadpool(STORE.list_chunks, dataset_id, "", name, limit * 5, 0)
    documents = {item["id"]: item for item in STORE.list_documents(dataset_id)}

    refs: List[Dict[str, Any]] = []
    for row in rows:
        content = row.get("content") or ""
        at = content.find(name)
        if at < 0:
            continue
        document = documents.get(row.get("document_id") or "") or {}
        meta = document.get("meta_fields") or {}
        doc_no = row.get("doc_no") or meta.get("doc_no") or ""
        version = row.get("version") or meta.get("version") or ""
        title_path = row.get("title_path") or ""
        # 页码与文档级字符偏移产品库不记录（docx / md / txt 本就无固定分页），
        # 如实给 0；能高亮的是「这一片里的第几个字起」，那是真值，口径不同不要混用。
        citation = chunk_citation({"doc_no": doc_no, "version": version,
                                   "clause_no": row.get("clause_no") or "",
                                   "part_index": row.get("part_index"),
                                   "part_total": row.get("part_total")})
        locate = "｜".join(part for part in (
            f"{document.get('name') or row.get('document_id')}（{citation}）" if citation
            else str(document.get("name") or row.get("document_id") or ""),
            title_path, "无页码", f"第 {at}-{at + len(name)} 字") if part)
        refs.append({
            "document_id": row.get("document_id") or "",
            "document_name": document.get("name") or "",
            "doc_no": doc_no, "version": version,
            "clause_no": row.get("clause_no") or "", "title_path": title_path,
            "chunk_id": row.get("id") or "", "seq": int(row.get("seq") or 0),
            "page": 0, "page_end": 0, "char_start": 0, "char_end": 0,
            "hit_start": at, "hit_end": at + len(name),
            "snippet": _snippet_around(content, at, len(name)),
            "locate": locate,
        })
        if len(refs) >= limit:
            break

    node = next((item for item in (STORE.get_graph(dataset_id).get("nodes") or [])
                 if item.get("name") == name), None)
    if node is None and _graph_live():
        try:
            found = await run_in_threadpool(GRAPHDB.search_entities, dataset_id, name, 5)
            node = next((item for item in found if item.get("name") == name), None)
        except GraphDBError:
            node = None
    node = node or {}
    return {"data": {
        "node": {"id": node.get("id") or name, "name": name,
                 "category": node.get("category") or "",
                 "value": float(node.get("weight") or node.get("degree") or 0),
                 "community": node.get("community") or ""},
        "refs": refs, "ref_count": len(refs),
        "hint": "" if refs else
                f"产品库里没有逐字出现「{name}」的切片：图上的关系来自共现统计，"
                "这个实体可能是别名或概括词，不是故障。",
    }}


@app.get("/api/graph/path")
async def graph_path(dataset_id: str, left: str, right: str,
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """两个实体之间的最短路径（跨资料关联查询）。"""
    if not _graph_live():
        raise fail("最短路径查询需要图数据库（当前为本地 SQLite 图）", 501)
    try:
        rows = await run_in_threadpool(GRAPHDB.path_between, dataset_id, left, right)
    except GraphDBError as exc:
        raise fail(str(exc), 502)
    return {"backend": "graph", "paths": rows}


# ================================================================ 精确查询（规则抽取链，docs/18 §6.1.1）

class RulePayload(BaseModel):
    id: str = ""
    name: str
    kind: str = "param"
    enabled: bool = True
    config: Dict[str, Any] = Field(default_factory=dict)
    note: str = ""


class ExtractPayload(BaseModel):
    query: str
    mode: str = "auto"
    top_k: int = 10
    threshold: float = 0.2
    use_kg: bool = False
    dataset_ids: List[str] = Field(default_factory=list)


def _rule_summary(rule: Dict[str, Any]) -> str:
    """留痕里给人看的一句话：叫什么、开没开、关键词有哪些。"""
    words = qachain.ask_words(rule)
    return (f"{rule.get('name') or ''}｜{'启用' if rule.get('enabled') else '停用'}"
            f"｜关键词 {'、'.join(words) if words else '—'}")


@app.get("/api/qa/rules")
async def qa_rules(kind: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """规则清单（内置三类 + 管理员自建）+ 四类字典 + 最近变更留痕。"""
    return {"data": STORE.list_rules(kind), "kinds": qachain.KINDS, "labels": qachain.LABELS,
            "audits": STORE.list_rule_audits(50)}


@app.post("/api/qa/rules")
async def qa_save_rule(payload: RulePayload,
                       user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """新增或修改一条规则。每次改动都留痕：谁、改了什么（before → after）、影响多少历史抽取。"""
    if payload.kind not in qachain.KINDS:
        raise fail("规则类型只能是：" + "、".join(qachain.KINDS))
    if not (payload.name or "").strip():
        raise fail("规则名不能为空")
    before_rule = STORE.get_rule(payload.id) if payload.id else None
    rule = await run_in_threadpool(STORE.save_rule, {
        "id": payload.id, "name": payload.name, "kind": payload.kind,
        "enabled": payload.enabled, "config": payload.config, "note": payload.note})
    await run_in_threadpool(STORE.add_rule_audit, rule["id"], "create" if before_rule is None else "update",
                            _rule_summary(before_rule) if before_rule else "",
                            _rule_summary(rule), user["username"],
                            STORE.count_rule_uses(rule["name"]))
    return {"rule": rule, "audits": STORE.list_rule_audits(50)}


@app.delete("/api/qa/rules/{rule_id}")
async def qa_delete_rule(rule_id: str,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """删自建规则。内置规则拒绝删除——删了历史留痕就没人能解释当时为什么这么答。"""
    rule = STORE.get_rule(rule_id)
    if not rule:
        raise fail("规则不存在", 404)
    if rule.get("builtin"):
        raise fail("内置规则不可删（删了历史留痕就没人能解释当时为什么这么答）；可以停用它", 400)
    await run_in_threadpool(STORE.delete_rule, rule_id)
    await run_in_threadpool(STORE.add_rule_audit, rule_id, "delete", _rule_summary(rule), "",
                            user["username"], STORE.count_rule_uses(rule["name"]))
    return {"ok": True, "audits": STORE.list_rule_audits(50)}


@app.get("/api/qa/rules/audits")
async def qa_rule_audits(limit: int = 50,
                         user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"data": STORE.list_rule_audits(limit)}


@app.get("/api/qa/rule-logs")
async def qa_rule_logs(limit: int = 50, day: str = "", only_hit: bool = False,
                       user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """抽取留痕：问题 → 命中规则 → 命中的文件与位置 → 输出。"""
    return {"data": STORE.list_rule_logs(limit, day, only_hit)}


@app.post("/api/qa/extract")
async def qa_extract(payload: ExtractPayload,
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """试跑一次精确查询：要么抽出结构化结果（逐条带出处），要么如实说未命中。"""
    question = (payload.query or "").strip()
    if not question:
        raise fail("问题不能为空")
    dataset_ids = payload.dataset_ids or [item["id"] for item in STORE.list_datasets()]
    if not dataset_ids:
        raise fail("还没有知识库：请先在「装备数据治理」里创建知识库并上传资料")
    result = await run_in_threadpool(
        qachain.run_extract, STORE, GATEWAY, question, dataset_ids,
        mode=payload.mode, top_k=max(1, min(payload.top_k, 50)),
        threshold=payload.threshold, use_kg=payload.use_kg, user=user["username"],
        max_secret=user_secret_limit(user))
    return {"data": result}


# ================================================================ 对话日志与统计（docs/18 §6.4.3 / §6.4.4）

#: 导出列（中文表头，口径与页面列一致；日志只读，导出是唯一的取全量方式）。
LOG_EXPORT_COLUMNS = [
    ("at", "时间"), ("day", "日期"), ("user", "用户"), ("app", "应用"), ("source_label", "来源"),
    ("chain", "链路"), ("routed_by", "路由"), ("status_label", "状态"), ("hit_knowledge", "命中知识库"),
    ("first_answer_ms", "首答(ms)"), ("run_ms", "运行(ms)"), ("tokens_per_s", "Tokens/s"),
    ("total_tokens", "词元"), ("model", "模型"), ("doc_count", "引用资料"), ("chunk_count", "引用切片"),
    ("feedback", "反馈"), ("feedback_score", "评分"), ("feedback_status", "处理状态"),
    ("feedback_note", "处理备注"), ("feedback_by", "处理人"), ("bad_case", "坏例"),
    ("trace_id", "链路号"), ("question", "问题"), ("answer", "回答"),
]


@app.get("/api/logs/dialogue/meta")
async def dialogue_meta(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """筛选项字典：来源 / 反馈处理状态 / 状态标签 / 导出上限。"""
    return {"sources": [{"value": key, "label": label} for key, label in SOURCE_LABELS.items()],
            "feedback_states": ["待处理", "已处理", "已忽略"],
            "statuses": dict(STATUS_LABELS),
            "export_limit": 50000,
            "backfill_status": "日志从本次升级后开始逐条记录；升级前的问答只在会话历史里，没有留痕。"}


@app.get("/api/logs/dialogue")
async def dialogue_logs(day: str = "", date_from: str = "", date_to: str = "", source: str = "",
                        status: str = "", feedback: str = "", feedback_status: str = "",
                        keyword: str = "", only_bad_case: bool = False, limit: int = 20, offset: int = 0,
                        user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """对话日志列表（详设 §6.4.3 筛选口径）。日志只读：没有编辑与删除接口。"""
    return await run_in_threadpool(
        STORE.list_dialogue_logs, day=day, date_from=date_from, date_to=date_to, source=source,
        status=status, feedback=feedback, feedback_status=feedback_status, keyword=keyword,
        only_bad_case=only_bad_case, limit=limit, offset=offset)


@app.get("/api/logs/dialogue/export")
async def dialogue_export(format: str = "csv", day: str = "", date_from: str = "", date_to: str = "",
                          source: str = "", status: str = "", feedback: str = "",
                          feedback_status: str = "", keyword: str = "", only_bad_case: bool = False,
                          limit: int = 50000, user: Dict[str, str] = Depends(current_user)):
    """导出留痕（只读日志唯一的取全量方式）：xlsx 优先，没装 openpyxl 就回落 csv。"""
    rows = await run_in_threadpool(
        STORE.dialogue_logs_for_export, day=day, date_from=date_from, date_to=date_to, source=source,
        status=status, feedback=feedback, feedback_status=feedback_status, keyword=keyword,
        only_bad_case=only_bad_case, limit=limit)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if format == "xlsx":
        try:
            from openpyxl import Workbook  # 装了才出表格，没装不报错、回落 csv
            book = Workbook()
            sheet = book.active
            sheet.title = "对话日志"
            sheet.append([label for _, label in LOG_EXPORT_COLUMNS])
            for row in rows:
                sheet.append([_export_cell(row.get(key)) for key, _ in LOG_EXPORT_COLUMNS])
            buffer = io.BytesIO()
            book.save(buffer)
            return Response(content=buffer.getvalue(),
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": f'attachment; filename="dialogue-logs-{stamp}.xlsx"'})
        except ImportError:
            format = "csv"
    buffer = io.StringIO()
    buffer.write("\ufeff")          # Excel 打开 CSV 不乱码
    writer = csv.writer(buffer)
    writer.writerow([label for _, label in LOG_EXPORT_COLUMNS])
    for row in rows:
        writer.writerow([_export_cell(row.get(key)) for key, _ in LOG_EXPORT_COLUMNS])
    return Response(content=buffer.getvalue().encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="dialogue-logs-{stamp}.csv"'})


def _export_cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    return value


@app.get("/api/logs/dialogue/{log_id}")
async def dialogue_detail(log_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """一条日志的详情：执行步骤 / 引用资料 / 检索口径 / 反馈。"""
    item = await run_in_threadpool(STORE.get_dialogue_log, log_id)
    if not item:
        raise fail("日志不存在", 404)
    return {"data": item}


class FeedbackStatusPayload(BaseModel):
    status: str
    note: str = ""


@app.post("/api/logs/dialogue/{log_id}/feedback-status")
async def dialogue_feedback_status(log_id: str, payload: FeedbackStatusPayload,
                                   user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """反馈处理状态——详设允许改日志的两处之一。"""
    if payload.status not in ("待处理", "已处理", "已忽略"):
        raise fail("处理状态只能是：待处理 / 已处理 / 已忽略")
    item = await run_in_threadpool(STORE.set_dialogue_feedback_status, log_id, payload.status,
                                   payload.note, user["username"])
    if not item:
        raise fail("日志不存在", 404)
    return {"ok": True, "data": item}


class BadCasePayload(BaseModel):
    bad_case: bool = True


@app.post("/api/logs/dialogue/{log_id}/bad-case")
async def dialogue_bad_case(log_id: str, payload: BadCasePayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """标记坏例——详设允许改日志的另一处。"""
    item = await run_in_threadpool(STORE.set_dialogue_bad_case, log_id, payload.bad_case)
    if not item:
        raise fail("日志不存在", 404)
    return {"ok": True, "data": item}


@app.get("/api/logs/stats")
async def dialogue_stats(days: int = 14, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """统计日志（详设 §6.4.4）：总览 / 趋势 / 应用 / 耗时分布 / 失败 / 反馈 / 热门 / 成本 / 链路，九块一次给全。"""
    return {"data": await run_in_threadpool(STORE.dialogue_stats, days)}


class ChunkOpsPayload(BaseModel):
    action: str
    document_ids: List[str] = Field(default_factory=list)
    rule: Dict[str, Any] = Field(default_factory=dict)


@app.get("/api/kb/datasets/{dataset_id}/chunk-overview")
async def kb_chunk_overview(dataset_id: str, keywords: str = "",
                            user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """预处理 / 分片总览：**一份文档一行**（文档 × 规则 × 分片数 × 状态），供列表页直接渲染。

    口径对齐两阶段模型：`draft_count` 是还没提交的草稿批次数，`committed_count` 是已提交的批次数，
    `preprocess_count` 是这份文档产出的块序列版本数（同一份原件可以用不同规则反复预处理）。
    """
    dataset = await run_in_threadpool(STORE.get_dataset, dataset_id)
    if not dataset:
        raise fail("知识库不存在", 404)
    documents = await run_in_threadpool(STORE.list_documents, dataset_id, keywords)
    method = dataset.get("chunk_method") or "naive"
    items = []
    for document in documents:
        batches = await run_in_threadpool(STORE.list_chunk_batches, document["id"], "", "")
        committed = [row for row in batches if str(row.get("status")) == "committed"]
        drafts = [row for row in batches if str(row.get("status")) == "draft"]
        latest = (committed or batches or [{}])[0]
        split = ((latest.get("rule") or {}).get("split_rule") or {})
        versions = await run_in_threadpool(STORE.list_preprocess_docs, document["id"])
        items.append({
            "document_id": document["id"], "name": document["name"], "size": document.get("size") or 0,
            "status": str(document.get("status") or ""), "message": document.get("message") or "",
            "chunk_count": int(document.get("chunk_count") or 0),
            "rule_method": str(split.get("split_method") or method),
            "rule_state": "committed" if committed else ("draft" if drafts else ""),
            "rule_max_token_size": int(split.get("max_token_size") or 0),
            "preprocess_count": len(versions), "draft_count": len(drafts),
            "committed_count": len(committed), "batch_id": str(latest.get("id") or ""),
            "updated_at": document.get("updated_at") or document.get("created_at") or "",
        })
    return {"items": items, "total": len(items),
            "dataset": {"id": dataset["id"], "name": dataset["name"], "chunk_method": method}}


@app.post("/api/kb/datasets/{dataset_id}/chunks/ops")
async def kb_chunk_ops(dataset_id: str, payload: ChunkOpsPayload,
                       user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """批量操作（两阶段之上的运维入口）：

    - `repreprocess`：对每份文档重跑第一阶段（重出块序列，不碰分片，不嵌向量）；
    - `oneclick`（一键更新）：重出块序列 → 按给定规则（缺省用知识库当前规则）试切并**直接提交**；
    - `remove`：清空这些文档的分片（不删文档、不删预处理版本）。
    """
    if payload.action not in ("repreprocess", "oneclick", "remove"):
        raise fail("动作只能是：repreprocess / oneclick / remove")
    if not payload.document_ids:
        raise fail("请先选择文档")
    dataset = await run_in_threadpool(STORE.get_dataset, dataset_id)
    if not dataset:
        raise fail("知识库不存在", 404)
    footer_rule = int((dataset.get("parser_config") or {}).get("footer_rule") or 0)
    rule = payload.rule or {"split_rule": {"split_method": dataset.get("chunk_method") or "title"}}
    results: List[Dict[str, Any]] = []
    for document_id in payload.document_ids:
        document = await run_in_threadpool(STORE.get_document, document_id)
        name = str((document or {}).get("name") or "")
        if not document or document.get("dataset_id") != dataset_id:
            results.append({"document_id": document_id, "name": name, "ok": False,
                            "error": "文档不存在或不属于该知识库"})
            continue
        entry: Dict[str, Any] = {"document_id": document_id, "name": name}
        try:
            if payload.action == "remove":
                await run_in_threadpool(STORE.replace_chunks, dataset_id, document_id, [])
                await run_in_threadpool(STORE.update_document, document_id,
                                        {"message": "已移除分片（文档与预处理版本保留）"})
                entry.update({"ok": True, "removed": True})
                results.append(entry)
                continue
            pre = await run_in_threadpool(
                kernel_knowledge, "preprocess", path=document.get("stored_path") or None,
                name=name, footer_rule=footer_rule)
            if not pre.get("ok"):
                entry.update({"ok": False, "error": pre.get("error") or "预处理失败"})
                results.append(entry)
                continue
            data = pre.get("data") or {}
            pre_id = str(data.get("doc_id") or "")
            await run_in_threadpool(STORE.save_preprocess_doc, {
                "id": pre_id, "dataset_id": dataset_id, "document_id": document_id,
                "name": name, "suffix": data.get("suffix") or "",
                "blocks": data.get("blocks") or [], "outline": data.get("outline") or [],
                "meta": data.get("meta") or {}, "source_hash": data.get("source_hash") or ""})
            entry["preprocess"] = {"doc_id": pre_id, "block_count": len(data.get("blocks") or [])}
            if payload.action == "repreprocess":
                entry.update({"ok": True})
                results.append(entry)
                continue
            cut = await run_in_threadpool(
                kernel_knowledge, "chunks", blocks=data.get("blocks") or [], rule=rule,
                name=name, doc_no=str((data.get("meta") or {}).get("doc_no") or ""),
                version=str((data.get("meta") or {}).get("version") or ""))
            if not cut.get("ok"):
                entry.update({"ok": False,
                              "error": "；".join(cut.get("errors") or [cut.get("error") or "分片失败"])})
                results.append(entry)
                continue
            chunks = (cut.get("data") or {}).get("chunks") or []
            batch = await run_in_threadpool(STORE.save_chunk_batch, {
                "id": new_id("cb"), "dataset_id": dataset_id, "document_id": document_id,
                "doc_id": pre_id,
                "rule": (cut.get("data") or {}).get("meta", {}).get("rule") or rule,
                "status": "draft", "chunk_count": len(chunks),
                "meta": (cut.get("data") or {}).get("meta") or {}})
            committed = await _commit_batch(batch["id"])
            entry.update({"ok": True, "batch_id": batch["id"], "chunks": committed.get("chunks")})
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001 —— 单份失败不拖垮整批，逐份报错
            entry.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
        results.append(entry)
    ok_count = len([row for row in results if row.get("ok")])
    return {"ok": ok_count == len(results), "action": payload.action, "total": len(results),
            "succeeded": ok_count, "failed": len(results) - ok_count, "results": results}


# ================================================================ 预处理工作台（两阶段：块序列 → 草稿批次 → 提交）
# 第一阶段只出块序列（落 preprocess_docs），不分片、不向量化；第二阶段按规则试切成「草稿批次」，
# 人工校对通过后再提交（提交才替换该文档的生效分片）。这样同一份原件可以用不同规则反复切。


class ChunkRulePayload(BaseModel):
    rule: Dict[str, Any] = Field(default_factory=dict, description="三层分片规则（扁平或 split_rule/clean_rule/image_rule）")
    doc_id: str = Field(default="", description="复用哪份预处理文档；空则用该文档最新一份，没有就先跑预处理")


class BlockEditPayload(BaseModel):
    action: str = Field(description="update=改文本 / delete=删块 / insert=在其后插入一段")
    text: str = ""
    note: str = ""


def _pdf_lib() -> Any:
    """惰性取 PyMuPDF（可选依赖）。没装就返回 None，调用方如实退化成文本视图，不假装有页图。"""
    try:
        import pymupdf as lib  # type: ignore[import-not-found]
        return lib
    except Exception:  # noqa: BLE001
        try:
            import fitz as lib  # type: ignore[import-not-found,no-redef]
            return lib
        except Exception:  # noqa: BLE001
            return None


@app.post("/api/kb/documents/{document_id}/preprocess")
async def kb_preprocess_document(document_id: str,
                                 user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """第一阶段：原件 → 块序列（落 preprocess_docs），**不分片、不向量化**。"""
    document = await run_in_threadpool(STORE.get_document, document_id)
    if not document:
        raise fail("文档不存在", 404)
    dataset = await run_in_threadpool(STORE.get_dataset, document["dataset_id"]) or {}
    footer_rule = int((dataset.get("parser_config") or {}).get("footer_rule") or 0)
    result = await run_in_threadpool(
        kernel_knowledge, "preprocess", path=document.get("stored_path") or None,
        name=document["name"], footer_rule=footer_rule)
    if not result.get("ok"):
        raise fail(result.get("error") or "预处理失败")
    data = result.get("data") or {}
    payload = {
        "id": data.get("doc_id"), "dataset_id": document["dataset_id"], "document_id": document_id,
        "name": document["name"], "suffix": data.get("suffix") or "",
        "blocks": data.get("blocks") or [], "outline": data.get("outline") or [],
        "meta": data.get("meta") or {}, "source_hash": data.get("source_hash") or "",
    }
    if not payload["id"]:
        raise fail("预处理没有产出 doc_id，拒绝落库")
    await run_in_threadpool(STORE.save_preprocess_doc, payload)
    return {"ok": True, "doc_id": payload["id"], "outline": payload["outline"],
            "meta": payload["meta"], "block_count": len(payload["blocks"])}


@app.get("/api/kb/documents/{document_id}/preprocess")
async def kb_list_preprocess(document_id: str,
                             user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"items": await run_in_threadpool(STORE.list_preprocess_docs, document_id)}


@app.get("/api/kb/preprocess/{doc_id}")
async def kb_get_preprocess(doc_id: str, offset: int = 0, limit: int = 200,
                            user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """读**某一版**预处理产物：概览 + 标题树 + 分页的块序列。

    块正文可能含表格 HTML，整份一次返回会很大，所以正文按 offset/limit 分页取；
    概览与标题树一次给全。
    """
    pre = await run_in_threadpool(STORE.get_preprocess_doc, doc_id)
    if not pre:
        raise fail("预处理文档不存在", 404)
    blocks = pre.get("blocks") or []
    meta = pre.get("meta") or {}
    outline = pre.get("outline") or []
    size = max(1, min(int(limit), 3000))
    start = max(0, int(offset))
    return {"doc_id": pre["id"], "document_id": pre.get("document_id") or "",
            "name": pre.get("name") or "", "suffix": pre.get("suffix") or "",
            "source_hash": pre.get("source_hash") or "", "created_at": pre.get("created_at") or "",
            "overview": {"block_count": len(blocks),
                         "heading_count": meta.get("heading_count") or len(outline),
                         "chars": meta.get("chars") or 0,
                         "tables": meta.get("tables") or 0,
                         "images": meta.get("images") or 0,
                         "doc_no": meta.get("doc_no") or "",
                         "version": meta.get("version") or "",
                         "dropped_header_footer": meta.get("dropped_header_footer") or 0,
                         "dropped_duplicates": meta.get("dropped_duplicates") or 0},
            "outline": outline,
            "offset": start, "limit": size, "total": len(blocks),
            # meta 里带校对留痕（edits）与最近一次校对时间/人，工作台要显示"这一版被谁改过什么"
            "meta": meta,
            "blocks": blocks[start:start + size]}


@app.patch("/api/kb/preprocess/{doc_id}/blocks/{index}")
async def kb_edit_block(doc_id: str, index: int, payload: BlockEditPayload,
                        user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """**校对预处理块序列**：改文本 / 删块 / 其后插入一段。

    口径：改的是**预处理产物**（第一阶段），不碰已提交的分片；改完要生效得再点「保存（重切并提交）」。
    每次改动都写进该版本的 `meta.edits`（谁、什么时候、改前 → 改后），**留痕不可绕过**。
    """
    pre = await run_in_threadpool(STORE.get_preprocess_doc, doc_id)
    if not pre:
        raise fail("预处理文档不存在", 404)
    blocks = pre.get("blocks") or []
    if payload.action not in ("update", "delete", "insert"):
        raise fail("action 只允许 update / delete / insert")
    if index < 0 or index >= len(blocks):
        raise fail(f"元素序号超出范围（0 ~ {len(blocks) - 1}）", 404)
    if payload.action != "delete" and not (payload.text or "").strip():
        raise fail("内容不能为空")
    target = blocks[index]
    entry: Dict[str, Any] = {"index": index, "action": payload.action, "by": user["username"],
                             "at": now(), "note": payload.note or "",
                             "kind": target.get("kind") or "", "page": target.get("page") or 0,
                             "before": str(target.get("text") or "")[:800]}
    if payload.action == "update":
        target["text"] = payload.text
        entry["after"] = payload.text[:800]
    elif payload.action == "delete":
        blocks.pop(index)
        entry["after"] = ""
    else:  # insert：插在目标元素之后，沿用它的页码与层级，类型按段落
        new_block = {"kind": "paragraph", "text": payload.text, "level": 0,
                     "style": target.get("style") or "", "page": target.get("page") or 0,
                     "header": False}
        blocks.insert(index + 1, new_block)
        entry["after"] = payload.text[:800]
        entry["inserted_at"] = index + 1

    meta = dict(pre.get("meta") or {})
    edits = list(meta.get("edits") or [])
    edits.append(entry)
    meta["edits"] = edits[-300:]
    meta["edited_at"] = entry["at"]
    meta["edited_by"] = entry["by"]
    # 目录跟着块序列走（删/插/改标题后，目录不能还是旧的）
    outline = []
    for position, block in enumerate(blocks):
        if block.get("kind") != "heading":
            continue
        outline.append({"index": position, "level": int(block.get("level") or 1),
                        "text": str(block.get("text") or "").strip()})
    await run_in_threadpool(STORE.save_preprocess_doc, {
        "id": pre["id"], "dataset_id": pre.get("dataset_id") or "",
        "document_id": pre.get("document_id") or "",
        "name": pre.get("name") or "", "suffix": pre.get("suffix") or "", "blocks": blocks,
        "outline": outline, "meta": meta, "source_hash": pre.get("source_hash") or "",
        "created_at": pre.get("created_at") or now()})
    return {"ok": True, "action": payload.action, "block_count": len(blocks),
            "edited_at": meta["edited_at"], "edited_by": meta["edited_by"], "edits": meta["edits"][-20:]}


@app.get("/api/kb/preprocess/{doc_id}/page-rects")
async def kb_page_rects(doc_id: str, page: int = 1,
                        user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """把**某一页上的元素**在原件页图里的矩形框找出来（归一化 0~1 坐标）。

    做法：用 PyMuPDF 在该页按元素文本检索（取文本前 60 字，去掉空白），命中就回框。
    找不到框的元素**如实缺席**（扫描件、跨行断裂、表格内文字都可能搜不到），前端就只列在右栏、不画框。
    """
    pre = await run_in_threadpool(STORE.get_preprocess_doc, doc_id)
    if not pre:
        raise fail("预处理文档不存在", 404)
    document = await run_in_threadpool(STORE.get_document, pre.get("document_id") or "")
    if not document:
        raise fail("文档不存在", 404)
    path = Path(str(document.get("stored_path") or ""))
    if path.suffix.lower() != ".pdf" or not path.exists():
        return {"renderable": False, "reason": "该类原件没有版面坐标（按页取框不适用）", "items": []}
    pdf_lib = _pdf_lib()
    if pdf_lib is None:
        raise fail("没装 PyMuPDF，无法定位元素框（可选依赖）", 501)
    blocks = pre.get("blocks") or []
    targets = [(index, block) for index, block in enumerate(blocks)
               if int(block.get("page") or 0) == int(page)]
    items: List[Dict[str, Any]] = []
    with pdf_lib.open(str(path)) as pdf:
        if int(page) < 1 or int(page) > pdf.page_count:
            raise fail(f"这份文件只有 {pdf.page_count} 页", 404)
        target_page = pdf.load_page(int(page) - 1)
        width, height = target_page.rect.width, target_page.rect.height
        for index, block in targets:
            text = " ".join(str(block.get("text") or "").split())
            if len(text) < 2:
                continue
            rects: List[Dict[str, float]] = []
            # 长段落整段搜不到（换行会断开），按 30 字一段逐段试，命中即收
            probes = [text[:60]]
            if len(text) > 30:
                probes += [text[position:position + 30] for position in range(0, min(len(text), 240), 30)]
            for probe in probes:
                if len(probe.strip()) < 2:
                    continue
                for rect in target_page.search_for(probe):
                    box = {"x0": round(rect.x0 / width, 5), "y0": round(rect.y0 / height, 5),
                           "x1": round(rect.x1 / width, 5), "y1": round(rect.y1 / height, 5)}
                    if box not in rects:
                        rects.append(box)
                if rects:
                    break
            if rects:
                items.append({"index": index, "kind": block.get("kind") or "",
                              "label": (block.get("text") or "")[:40], "rects": rects})
    return {"renderable": True, "page": int(page), "total": len(targets), "located": len(items), "items": items}


@app.get("/api/kb/documents/{document_id}/page.png")
async def kb_document_page(document_id: str, page: int = 1, scale: float = 1.4,
                           user: Dict[str, str] = Depends(current_user)) -> Response:
    """把**原件某一页**渲染成 PNG（预处理工作台的「原件预览」用）。

    只对真有固定分页的格式有效（PDF）。渲染用 PyMuPDF；**没装就如实回 501**，
    前端会退回到文本版原件视图 —— 不假装有页图。
    """
    document = await run_in_threadpool(STORE.get_document, document_id)
    if not document:
        raise fail("文档不存在", 404)
    path = Path(str(document.get("stored_path") or ""))
    if not path.exists():
        raise fail("原件不在磁盘上", 404)
    if path.suffix.lower() != ".pdf":
        raise fail("该格式没有固定分页，无法出页图（" + path.suffix + "）", 400)
    pdf_lib = _pdf_lib()
    if pdf_lib is None:
        raise fail("没装 PyMuPDF，无法渲染页图（可选依赖）", 501)
    page_no = max(1, int(page))
    zoom = max(0.5, min(float(scale), 3.0))
    try:
        with pdf_lib.open(str(path)) as pdf:
            if page_no > pdf.page_count:
                raise fail(f"这份文件只有 {pdf.page_count} 页", 404)
            pixmap = pdf.load_page(page_no - 1).get_pixmap(matrix=pdf_lib.Matrix(zoom, zoom))
            image = pixmap.tobytes("png")
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise fail(f"渲染第 {page_no} 页失败：{exc}") from exc
    return Response(content=image, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/kb/documents/{document_id}/page-meta")
async def kb_document_page_meta(document_id: str,
                                user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """原件分页信息：有几页、能否出页图（不能则前端走文本版原件视图）。"""
    document = await run_in_threadpool(STORE.get_document, document_id)
    if not document:
        raise fail("文档不存在", 404)
    path = Path(str(document.get("stored_path") or ""))
    suffix = path.suffix.lower()
    payload: Dict[str, Any] = {"suffix": suffix, "renderable": False, "pages": 0, "reason": ""}
    if suffix != ".pdf":
        payload["reason"] = "该类文件没有固定分页（按页渲染不适用）"
        return payload
    pdf_lib = _pdf_lib()
    if pdf_lib is None:
        payload["reason"] = "没装 PyMuPDF，页图不可用（可选依赖）"
        return payload
    if not path.exists():
        payload["reason"] = "原件不在磁盘上"
        return payload
    try:
        with pdf_lib.open(str(path)) as pdf:
            payload["pages"] = pdf.page_count
            payload["renderable"] = True
    except Exception as exc:  # noqa: BLE001
        payload["reason"] = f"打不开 PDF：{exc}"
    return payload


# ================================================================ 原件在线预览（自带渲染）


def _preview_document(document_id: str) -> Dict[str, Any]:
    document = STORE.get_document(document_id)
    if not document:
        raise fail("文档不存在", 404)
    path = Path(str(document.get("stored_path") or ""))
    if not path.exists():
        raise fail("原件不在磁盘上", 404)
    return document


def _preview_level(document: Dict[str, Any]) -> str:
    """原件密级：与切片同口径，一律取所属文档（ADR-D71）。"""
    return secret.doc_level((document.get("meta_fields") or {}).get("secret_level"))


@app.get("/api/kb/documents/{document_id}/preview")
async def kb_document_preview(document_id: str,
                              user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """门户「在线预览」：把原件**在本服务里**渲染成可显示的样子。

    不调用任何外部预览服务：docx / pptx 用标准库解 zip+xml，xlsx 用 openpyxl，
    pdf 走 `page.png` 逐页出图。返回 `{kind, html, pages, truncated, note}`，
    正文一律 escape 过（见 `preview_render`），密级先判后渲染。
    """
    document = await run_in_threadpool(_preview_document, document_id)
    if not secret.visible(_preview_level(document), user_secret_limit(user)):
        raise fail("密级不足，无法预览这份原件", 403)
    path = Path(str(document["stored_path"]))
    rendered = await run_in_threadpool(preview_render.render_document, path,
                                       str(document.get("name") or path.name))
    return {"name": document.get("name") or path.name,
            "suffix": path.suffix.lower(), "document_id": document_id, **rendered}


@app.post("/api/kb/documents/{document_id}/chunks")
async def kb_cut_document(document_id: str, payload: ChunkRulePayload,
                          user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """第二阶段：用一套规则切一次，落**草稿**批次并返回预览。不覆盖任何已提交分片。"""
    document = await run_in_threadpool(STORE.get_document, document_id)
    if not document:
        raise fail("文档不存在", 404)
    doc_id = payload.doc_id
    if doc_id:
        pre = await run_in_threadpool(STORE.get_preprocess_doc, doc_id)
        if not pre:
            raise fail(f"预处理文档不存在：{doc_id}", 404)
    else:
        listed = await run_in_threadpool(STORE.list_preprocess_docs, document_id)
        pre = await run_in_threadpool(STORE.get_preprocess_doc, listed[0]["id"]) if listed else None
        if pre is None:
            result = await run_in_threadpool(
                kernel_knowledge, "preprocess", path=document.get("stored_path") or None,
                name=document["name"])
            if not result.get("ok"):
                raise fail(result.get("error") or "预处理失败")
            data = result.get("data") or {}
            pre = {"id": data.get("doc_id"), "blocks": data.get("blocks") or [],
                   "meta": data.get("meta") or {}}
            await run_in_threadpool(STORE.save_preprocess_doc, {
                "id": pre["id"], "dataset_id": document["dataset_id"],
                "document_id": document_id, "name": document["name"],
                "suffix": data.get("suffix") or "", "blocks": pre["blocks"],
                "outline": data.get("outline") or [], "meta": pre["meta"],
                "source_hash": data.get("source_hash") or ""})
        doc_id = pre["id"]

    meta = pre.get("meta") or {}
    result = await run_in_threadpool(
        kernel_knowledge, "chunks", blocks=pre.get("blocks") or [], rule=payload.rule,
        name=document["name"], doc_no=str(meta.get("doc_no") or ""),
        version=str(meta.get("version") or ""))
    if not result.get("ok"):
        raise fail("；".join(result.get("errors") or [result.get("error") or "分片失败"]))
    data = result.get("data") or {}
    chunks = data.get("chunks") or []
    batch = await run_in_threadpool(STORE.save_chunk_batch, {
        "id": new_id("cb"), "dataset_id": document["dataset_id"], "document_id": document_id,
        "doc_id": doc_id, "rule": (data.get("meta") or {}).get("rule") or payload.rule,
        "status": "draft", "chunk_count": len(chunks), "meta": data.get("meta") or {}})
    preview = [{"seq": item["seq"], "clause_no": item.get("clause_no"),
                "title_path": item.get("title_path"), "tokens": item.get("tokens"),
                "part_index": item.get("part_index"),
                "content": str(item.get("content"))[:200]} for item in chunks[:5]]
    return {"ok": True, "batch_id": batch["id"], "doc_id": doc_id, "count": len(chunks),
            "meta": data.get("meta") or {}, "preview": preview}


@app.get("/api/kb/batches")
async def kb_list_batches(document_id: str = "", status: str = "",
                          user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"batches": await run_in_threadpool(STORE.list_chunk_batches, document_id, "", status)}


@app.post("/api/kb/batches/{batch_id}/commit")
async def kb_commit_batch(batch_id: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """提交草稿批次：按批次规则重切 → 逐片嵌入 → 替换该文档的分片（历史批次不覆盖）。"""
    return await _commit_batch(batch_id)


async def _commit_batch(batch_id: str) -> Dict[str, Any]:
    """提交草稿批次的实现（接口与「一键更新」批量操作共用同一份逻辑）。"""
    batch = await run_in_threadpool(STORE.get_chunk_batch, batch_id)
    if not batch:
        raise fail("批次不存在", 404)
    if str(batch.get("status")) == "committed":
        raise fail("该批次已提交", 409)
    document = await run_in_threadpool(STORE.get_document, batch["document_id"])
    if not document:
        raise fail("文档不存在", 404)
    pre = await run_in_threadpool(STORE.get_preprocess_doc, batch["doc_id"])
    if not pre:
        raise fail("预处理文档不存在，无法提交", 404)
    meta = pre.get("meta") or {}
    result = await run_in_threadpool(
        kernel_knowledge, "chunks", blocks=pre.get("blocks") or [], rule=batch.get("rule") or {},
        name=document["name"], doc_no=str(meta.get("doc_no") or ""),
        version=str(meta.get("version") or ""))
    if not result.get("ok"):
        raise fail("；".join(result.get("errors") or [result.get("error") or "分片失败"]))
    chunks = (result.get("data") or {}).get("chunks") or []
    if not chunks:
        raise fail("分片结果为空，拒绝提交")
    texts = [clean_chunk_text(item.get("content") or "") for item in chunks]
    tokens = await run_in_threadpool(tokenize_batch, texts)
    vectors = await run_in_threadpool(GATEWAY.embed, texts)
    payload_chunks = []
    for index, item in enumerate(chunks):
        payload_chunks.append({
            "content": texts[index],
            "tokens": tokens[index] if index < len(tokens) else "",
            "keywords": [kw for kw in (item.get("clause_no"), item.get("doc_no")) if kw],
            "embedding": vectors[index] if index < len(vectors) else None,
            "clause_no": item.get("clause_no") or "", "title_path": item.get("title_path") or "",
            "doc_no": item.get("doc_no") or "", "version": item.get("version") or "",
            "part_index": item.get("part_index") or 1, "part_total": item.get("part_total") or 1,
            "slice_meta": {"split_method": item.get("split_method") or "", "batch_id": batch_id},
        })
    await run_in_threadpool(STORE.replace_chunks, batch["dataset_id"], batch["document_id"], payload_chunks)
    await run_in_threadpool(STORE.commit_chunk_batch, batch_id)
    return {"ok": True, "batch_id": batch_id, "chunks": len(payload_chunks)}


@app.get("/api/kb/datasets/{dataset_id}/documents")
async def kb_documents(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"data": {"docs": [_portal_document(item) for item in STORE.list_documents(dataset_id)]}}


@app.get("/api/kb/datasets/{dataset_id}/documents/{document_id}/chunks")
async def kb_chunks(dataset_id: str, document_id: str,
                    user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    chunks = STORE.list_chunks(dataset_id=dataset_id, document_id=document_id, limit=500)
    # 切片不单独定级，一律继承所属文档（ADR-D71）——同一份资料里出现两套密级，用户无法理解
    document = STORE.get_document(document_id) or {}
    chunk_level = secret.doc_level((document.get("meta_fields") or {}).get("secret_level"))
    out: List[Dict[str, Any]] = []
    cursor = 0
    for item in chunks:
        body = item["content"] or ""
        # 页码产品库不记录（docx / md / txt 本就无固定分页），如实给 0；
        # 字符区间按切片顺序累加得到，与落库的切片序列同口径，不等于原始文件的字节偏移。
        out.append({"id": item["id"], "content": body,
                    "clause": item.get("clause_no") or "",
                    "title_path": item.get("title_path") or "",
                    "citation": item.get("citation") or "",
                    "status": "effective" if item["available"] else "disabled",
                    "secret_level": chunk_level,
                    "tokens": len((item.get("tokens") or "").split()),
                    "page": 0, "page_end": 0,
                    "char_start": cursor, "char_end": cursor + len(body)})
        cursor += len(body)
    return {"data": {"chunks": out}}


def _portal_document(item: Dict[str, Any]) -> Dict[str, Any]:
    meta = item.get("meta_fields") or {}
    return {"id": item["id"], "name": item["name"], "size": item["size"],
            "chunk_count": item["chunk_count"], "run": item["status"], "create_date": item["created_at"],
            "version": meta.get("version") or "", "doc_no": meta.get("doc_no") or "",
            # 密级（ADR-D71）：未显式定级的按默认档兜底并标 auto，界面据此提示「待人工确认」
            "secret_level": secret.doc_level(meta.get("secret_level")),
            "secret_source": str(meta.get("secret_source") or "") or "auto"}


class RetrievalPayload(BaseModel):
    question: str
    dataset_ids: List[str]
    top_k: int = 10
    similarity_threshold: float = 0.2
    vector_weight: float = 0.3
    include_obsolete: bool = False
    use_kg: Optional[bool] = None
    use_rerank: Optional[bool] = None
    keyword: bool = False


@app.post("/api/kb/retrieval-test")
async def kb_retrieval_test(payload: RetrievalPayload,
                            user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    try:
        use_kg = kg_needed(payload.question, KG_MODE) if payload.use_kg is None else bool(payload.use_kg)
        result = await run_in_threadpool(
            retrieve, STORE, GATEWAY, payload.question, payload.dataset_ids, payload.top_k,
            payload.similarity_threshold, payload.vector_weight, use_kg, None, payload.use_rerank,
            user_secret_limit(user))
    except (ModelError, ValueError) as exc:
        raise fail(str(exc))
    chunks = [{"content": item["content"], "score": item["similarity"],
               "rerank_score": item.get("rerank_score"),
               "citation": item.get("citation")
                           or " ".join(part for part in [item.get("doc_no"), item.get("version")] if part)
                           or item["document_name"],
               "clause_no": item.get("clause_no") or "",
               "title_path": item.get("title_path") or "",
               "part_index": item.get("part_index") or 1,
               "part_total": item.get("part_total") or 1,
               "status": "effective", "doc_no": item.get("doc_no") or "",
               "version": item.get("version") or "",
               "secret_level": item.get("secret_level") or ""} for item in result["chunks"]]
    return {"total": result["total"], "chunks": chunks, "blocked": [], "blocked_total": 0,
            "elapsed_ms": result["elapsed_ms"], "mode": result["mode"],
            "reranked": result.get("reranked", 0),
            "secret": result.get("secret") or {}}


@app.get("/api/kb/datasets/{dataset_id}/graph")
async def kb_graph(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """图谱数据面：**图库在场就用 Cypher 读图**，读不到再回落到产品库里的只读图。

    返回结构对前端保持不变（nodes/edges/stats），额外给出 data_source 与边的关系类型。
    """
    categories: Dict[str, int] = {}
    communities: Dict[str, int] = {}
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []
    data_source = "sqlite"

    if _graph_live():
        try:
            payload = await run_in_threadpool(GRAPHDB.graph_payload, dataset_id)
            for item in payload.get("nodes") or []:
                category = item.get("category") or "术语"
                community = item.get("community") or ""
                categories[category] = categories.get(category, 0) + 1
                if community:
                    communities[community] = communities.get(community, 0) + 1
                nodes.append({"id": item["id"], "name": item["name"], "category": category,
                              "community": community, "value": item.get("value") or 0,
                              "degree": item.get("degree")})
            for item in payload.get("edges") or []:
                edges.append({"source": item["source"], "target": item["target"],
                              "relation": item.get("relation"), "type": item.get("type"),
                              "weight": item.get("weight")})
            if nodes:
                data_source = "graph"
        except GraphDBError:
            nodes, edges, categories, communities = [], [], {}, {}

    if data_source == "sqlite":
        graph = STORE.get_graph(dataset_id)
        for node in graph["nodes"]:
            category = node.get("category") or "术语"
            community = node.get("community") or ""
            categories[category] = categories.get(category, 0) + 1
            if community:
                communities[community] = communities.get(community, 0) + 1
            nodes.append({"id": node["id"], "name": node["name"], "category": category,
                          "community": community, "value": node["weight"]})
        edges = [{"source": edge["source"], "target": edge["target"], "relation": edge["relation"],
                  "weight": edge.get("weight")} for edge in graph["edges"]]

    database = await _graphdb_stats(dataset_id)
    return {"nodes": nodes, "edges": edges,
            "entity_count": len(nodes), "relation_count": len(edges),
            "stats": {"categories": categories, "communities": communities, "chunks": 0, "noise_filtered": 0},
            "graph_backend": GRAPH_BACKEND, "data_source": data_source,
            "graphdb": database,
            # 门户"最近构建时间"卡片：图库 (:Dataset).updated_at；回落 SQLite 时不带时间戳。
            "built_at": (database or {}).get("built_at") or "",
            "status": "ready" if nodes else "empty"}


@app.post("/api/kb/datasets/{dataset_id}/graph/build")
async def kb_graph_build(dataset_id: str,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    backend = GRAPHDB if _graph_live() else None
    result = await run_in_threadpool(build_graph, STORE, dataset_id, GRAPH_MAX_NODES,
                                     GRAPH_MAX_EDGES, backend, GATEWAY, GRAPH_EDGES_PER_NODE)
    return {"nodes": [{"id": node["id"], "name": node["name"],
                       "category": node.get("category") or "术语",
                       "value": node.get("value") or node.get("weight") or 0,
                       "community": node.get("community") or "",
                       "aliases": node.get("aliases") or [],
                       "coverage": node.get("coverage"), "occurrences": node.get("occurrences")}
                      for node in result["nodes"]],
            "edges": result["edges"], "entity_count": result["entity_count"],
            "relation_count": result["relation_count"], "stats": result.get("stats") or {},
            "graphdb": result.get("graphdb"), "graph_backend": GRAPH_BACKEND,
            # 与 GET /graph 契约保持一致：门户"最近构建时间"卡片直接读顶层 built_at，
            # 缺了它会导致刚构建完仍显示"未构建"（实测 2026-09-28）。
            "built_at": (result.get("graphdb") or {}).get("built_at") or "",
            "status": "ready"}


# ================================================================ 智能问答

def _usage_estimate(question: str, answer: str, hits: List[Dict[str, Any]], run_ms: int) -> Dict[str, Any]:
    """词元用量：模型侧走流式 SSE，服务端不回 usage，所以用知识内核的分词器数一遍。

    如实标 `estimated`；分词器不可用就标 `unavailable` 并给 0，不拿假数把统计页填满。
    """
    model = str(GATEWAY.resolve("chat").get("name") or "")
    try:
        prompt_text = question + "\n" + "\n".join(str(hit.get("content") or "") for hit in hits[:10])
        prompt_tokens = len([word for word in (tokenize_batch([prompt_text])[0] or "").split() if word])
        completion_tokens = len([word for word in (tokenize_batch([answer])[0] or "").split() if word])
    except Exception:  # noqa: BLE001 —— 估不出不影响问答，只是这一列空着
        return {"model": model, "usage_source": "unavailable", "prompt_tokens": 0,
                "completion_tokens": 0, "total_tokens": 0, "tokens_per_s": None}
    seconds = max(int(run_ms), 1) / 1000
    return {"model": model, "usage_source": "estimated", "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens,
            "tokens_per_s": round(completion_tokens / seconds, 3) if completion_tokens else None}


def _write_dialogue_log(*, user: str, question: str, answer: str, conversation_id: str, message_id: str,
                        hits: List[Dict[str, Any]], retrieval: Dict[str, Any],
                        steps: List[Dict[str, Any]], resources: List[Dict[str, Any]], status: str,
                        error: str = "", hit_knowledge: bool = False,
                        first_answer_ms: Optional[int] = None, started: float = 0.0,
                        chain: str = "llm", routed_by: str = "auto",
                        app: str = "内置问答链") -> Dict[str, Any]:
    """写一条对话日志（docs/18 §6.4.3）。只增不改：能改的只有反馈处理状态与坏例标记。"""
    run_ms = max(0, int((time.perf_counter() - started) * 1000))
    usage = _usage_estimate(question, answer, hits, run_ms)
    docs = {str(hit.get("document_id") or "") for hit in hits if hit.get("document_id")}
    try:
        return STORE.add_dialogue_log({
            "trace_id": new_id("tr"), "user": user, "app": app, "source": "web",
            "conversation_id": conversation_id, "message_id": message_id,
            "chain": chain, "routed_by": routed_by, "status": status, "error": error,
            "hit_knowledge": hit_knowledge, "first_answer_ms": first_answer_ms, "run_ms": run_ms,
            "doc_count": len(docs), "chunk_count": len(hits),
            "question": question, "answer": answer, "resources": resources,
            "retrieval": retrieval, "steps": steps, **usage})
    except Exception as exc:  # noqa: BLE001 —— 留痕写不进去也不能把已经给出的回答打断
        print(f"[dialogue-log] 留痕失败（不影响回答）：{exc}", flush=True)
        return {}


class ChatPayload(BaseModel):
    query: str
    conversation_id: str = ""
    inputs: Dict[str, Any] = Field(default_factory=dict)
    files: List[Any] = Field(default_factory=list)
    #: 用户端从某个应用进入时带上，用来限定知识库范围与系统提示词（ADR-D78）
    app_id: str = ""


def _memory_echo(memories: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """本次实际注入提示词的长期记忆（回显用，docs/21 P0）。

    **只带定位信息，不带正文**：正文已经在 memories 表里，重复一份只会让消息表膨胀，
    而且用户改完记忆后历史消息里的副本会和现行内容打架。截断标记要留着——
    "用到了但被截断"和"没用到"是两件不同的事，不能混成一句话。
    """
    out: List[Dict[str, Any]] = []
    for item in memories or []:
        out.append({
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or ""),
            "scope": str(item.get("scope") or ""),
            "project": str(item.get("project") or ""),
            "chars": int(item.get("chars") or 0),
            "truncated": bool(item.get("truncated")),
        })
    return out


@app.post("/api/chat/stream")
async def chat_stream(payload: ChatPayload, user: Dict[str, str] = Depends(current_user)):
    question = (payload.query or "").strip()
    if not question:
        raise fail("问题不能为空")
    dataset_rows = STORE.list_datasets()
    datasets = [item["id"] for item in dataset_rows]
    if not datasets:
        raise fail("还没有知识库：请先在「装备数据治理」里创建知识库并上传资料")
    # 应用上下文：用户端问答必须落在该应用绑定的知识库范围内，
    # 提示词也换成管理端为这个应用配置的那份（未配置则沿用内置问答提示词）。
    if user.get("role") == "user" and not payload.app_id:
        # 业务用户不能绕过应用直接问答，否则「只能用管理端配置的应用」就是句空话
        raise fail("请先在应用中心打开一个应用再提问", 403)
    app_label = "内置问答链"
    system_prompt = SYSTEM_PROMPT
    if payload.app_id:
        workflow = STORE.get_workflow(payload.app_id)
        if not workflow:
            raise fail("应用不存在", 404)
        if user.get("role") not in ("admin", "auditor") and not _app_visible(workflow, user.get("role") or "user"):
            raise fail("该应用未发布或未对当前账号开放", 403)
        if (workflow.get("mode") or "") == "workflow":
            raise fail("该应用是工作流应用，请在应用页填写输入后运行", 422)
        app_label = workflow["name"] or app_label
        allowed_datasets = [str(item) for item in (workflow["config"].get("dataset_ids") or [])]
        if allowed_datasets:
            datasets = [item for item in datasets if item in allowed_datasets]
            if not datasets:
                raise fail("该应用绑定的知识库已被删除或停用，请联系管理员重新配置")
        system_prompt = (workflow["config"].get("system_prompt") or "").strip() or SYSTEM_PROMPT
    dataset_names = {item["id"]: str(item["name"]) for item in dataset_rows}
    # 长期记忆按「项目」生效：项目记忆只在同名知识库参与检索时注入（全局记忆始终生效）
    project_names = [dataset_names[item] for item in datasets if item in dataset_names]

    async def generator():
        conversation_id = payload.conversation_id or new_id("conv")
        STORE.ensure_conversation(conversation_id, user["username"], question)
        # 评价类意图需要知道有没有上一轮可评价；必须在写入本轮提问之前数
        has_previous = bool(STORE.list_messages(conversation_id, 1))
        STORE.add_message(conversation_id, "user", question)
        full = ""
        gaps: List[Dict[str, Any]] = []
        # 本次真正注入提示词的记忆（只有大模型链会用；其余分支保持空数组，前端不用判两套）
        used_memories: List[Dict[str, Any]] = []
        started = time.perf_counter()
        first_answer_ms: Optional[int] = None

        # 统一入口四类分流（V8.3 3.7.2 / G1）：业务库、评价、其他、澄清在检索前处理；
        # 知识库问答继续走原「规则链 / 大模型链」二路，既有行为不变。
        route = intent_router.classify(question, has_previous=has_previous)
        intent_note = (f"统一入口：{route['intent']}（置信度 {route['confidence']:.2f}）"
                       + ("；待澄清" if route["ambiguous"] else ""))

        if (route["intent"] == "biz" and not route["ambiguous"]
                and route["confidence"] >= INTENT_MIN_CONFIDENCE):
            try:
                biz_out = await run_in_threadpool(
                    bizquery.ask, question, role=user.get("role") or "user",
                    chat=lambda messages: GATEWAY.chat(messages), schema=biz_schema(),
                    dsn=BIZ_DSN, max_rows=_biz_max_rows(), timeout_ms=BIZ_TIMEOUT_MS,
                    sink=STORE.log_biz_query, user=user["username"])
            except Exception as exc:  # noqa: BLE001 —— 模型/库不可用时不能让 SSE 断在半路
                biz_out = {"ok": False, "stage": "generate", "code": "generator_unavailable",
                           "message": str(exc), "answer": f"业务库查询未执行成功：{exc}"}
            # 业务库服务自己判「不是查库问题」时，交回知识库链路；其余失败照实说，不拿资料硬答
            if not (biz_out.get("ok") is False and biz_out.get("stage") == "intent"):
                ok = bool(biz_out.get("ok"))
                full = str(biz_out.get("answer") or ("业务库查询未执行成功" if not ok else ""))
                size = max(40, len(full) // 6 or 40)
                first_answer_ms = int((time.perf_counter() - started) * 1000)
                for start_at in range(0, len(full), size):
                    yield "event: message\ndata: " + json.dumps(
                        {"answer": full[start_at:start_at + size]}, ensure_ascii=False) + "\n\n"
                message = STORE.add_message(conversation_id, "assistant", full, [],
                                            chain="biz", routed_by="intent",
                                            route_reason=intent_note + "；转业务库查询")
                STORE.save_objective(message["id"], None, None, None, False,
                                     "业务库查询，不参与知识库客观评分", "auto")
                _write_dialogue_log(
                    user=user["username"], question=question, answer=full,
                    conversation_id=conversation_id, message_id=message["id"],
                    hits=[], retrieval={"mode": "biz", "intent": route},
                    steps=[{"seq": 1, "node_name": "意图分流", "node_type": "intent",
                            "status": "ok", "output": intent_note},
                           {"seq": 2, "node_name": "业务库查询", "node_type": "biz",
                            "status": "ok" if ok else "failed",
                            "output": str(biz_out.get("message") or "")[:200],
                            "elapsed_ms": biz_out.get("elapsed_ms")}],
                    resources=[], status="succeeded" if ok else "failed",
                    error="" if ok else str(biz_out.get("message") or ""),
                    hit_knowledge=False, first_answer_ms=first_answer_ms,
                    started=started, chain="biz", routed_by="intent", app=app_label)
                yield "event: message_end\ndata: " + json.dumps({
                    "message_id": message["id"], "conversation_id": conversation_id,
                    "metadata": {
                        "retriever_resources": [], "intent": route,
                        "memories": _memory_echo(used_memories),
                        "biz": {"ok": ok, "columns": biz_out.get("columns") or [],
                                "data": (biz_out.get("data") or [])[:200],
                                "row_count": biz_out.get("row_count") or 0,
                                "truncated": bool(biz_out.get("truncated")),
                                "scope_text": biz_out.get("scope_text") or "",
                                "sql_preview": biz_out.get("sql_preview") or "",
                                "code": biz_out.get("code") or "",
                                "message": biz_out.get("message") or ""},
                        "retrieval": {"mode": "biz", "chain": "biz", "routed_by": "intent",
                                      "route_reason": intent_note},
                        "evaluation": {"no_hit": False,
                                       "objective": {"fa": None, "kc": None, "re": None, "cl": None,
                                                     "source": "auto",
                                                     "reason": "业务库查询，不参与知识库客观评分"},
                                       "subjective": {"satisfaction": None, "usefulness": None,
                                                      "experience": None},
                                       "gaps": []}},
                }, ensure_ascii=False) + "\n\n"
                return

        # 评价 / 其他 / 待澄清：给出明确指引，不检索、不编答案
        guidance, guide_chain = "", ""
        if route["ambiguous"] and route["clarify"]:
            guidance, guide_chain = route["clarify"], "clarify"
        elif route["intent"] == "eval":
            guidance = ("请在对应回答下方直接打分（1–5 分）并填写意见；"
                        "评分会进入评价库，由审核员复核。")
            guide_chain = "eval"
        elif route["intent"] == "other":
            guidance = ("我主要负责装备资料问答与业务数据查询。请把问题说得具体一些，"
                        "例如某型装备的参数、规程，或某单位的台账统计。")
            guide_chain = "other"
        if guidance:
            size = max(40, len(guidance) // 3 or 40)
            first_answer_ms = int((time.perf_counter() - started) * 1000)
            for start_at in range(0, len(guidance), size):
                yield "event: message\ndata: " + json.dumps(
                    {"answer": guidance[start_at:start_at + size]}, ensure_ascii=False) + "\n\n"
            message = STORE.add_message(conversation_id, "assistant", guidance, [],
                                        chain=guide_chain, routed_by="intent",
                                        route_reason=intent_note)
            STORE.save_objective(message["id"], None, None, None, False,
                                 "引导性回复，不参与知识库客观评分", "auto")
            _write_dialogue_log(
                user=user["username"], question=question, answer=guidance,
                conversation_id=conversation_id, message_id=message["id"],
                hits=[], retrieval={"mode": guide_chain, "intent": route},
                steps=[{"seq": 1, "node_name": "意图分流", "node_type": "intent",
                        "status": "ok", "output": intent_note}],
                resources=[], status="succeeded", hit_knowledge=False,
                first_answer_ms=first_answer_ms, started=started,
                chain=guide_chain, routed_by="intent", app=app_label)
            yield "event: message_end\ndata: " + json.dumps({
                "message_id": message["id"], "conversation_id": conversation_id,
                "metadata": {"retriever_resources": [], "intent": route,
                             "memories": _memory_echo(used_memories),
                             "retrieval": {"mode": guide_chain, "chain": guide_chain,
                                           "routed_by": "intent", "route_reason": intent_note},
                             "evaluation": {"no_hit": False,
                                            "objective": {"fa": None, "kc": None, "re": None, "cl": None,
                                                          "source": "auto",
                                                          "reason": "引导性回复，不参与知识库客观评分"},
                                            "subjective": {"satisfaction": None, "usefulness": None,
                                                           "experience": None},
                                            "gaps": []}},
            }, ensure_ascii=False) + "\n\n"
            return

        # 三条路由（docs/18 §6.1.1）：用户显式选 → 按问句强信号自动判 → 规则链抽不到回落大模型链并标注。
        # mode 由调用方给（门户默认 auto）；exact = 只走规则链，smart = 只走大模型链。
        mode = str((payload.inputs or {}).get("mode") or "auto")
        decision = qachain.route_question(question, STORE.list_rules(), mode)
        rule_hit: Dict[str, Any] = {}
        fallback_note = ""
        stream = None

        # 检索只做一次：两条链吃同一批片段，覆盖率判定也只看这一批（口径一致，也不重复算向量）
        # 四个检索参数来自参数中心（ADR-D80）：默认值与改造前逐字一致（10 / 0.2 / 0.3 / auto）
        tuning = params.effective(STORE)
        rerank_pref = str(tuning.get("retrieval.rerank") or "auto")
        use_rerank = None if rerank_pref == "auto" else rerank_pref == "on"
        try:
            result = await run_in_threadpool(
                retrieve, STORE, GATEWAY, question, datasets,
                int(tuning.get("retrieval.top_k") or 10),
                float(tuning.get("retrieval.threshold") or 0.0),
                float(tuning.get("retrieval.vector_weight") or 0.0),
                kg_needed(question, KG_MODE), None, use_rerank, user_secret_limit(user))
        except (ModelError, ValueError) as exc:
            _write_dialogue_log(user=user["username"], question=question, answer="",
                                conversation_id=conversation_id, message_id="", hits=[],
                                retrieval={}, steps=[], resources=[], status="failed",
                                error=str(exc), started=started,
                                chain=decision["chain"], routed_by=decision["routed_by"], app=app_label)
            yield "event: error\ndata: " + json.dumps({"message": str(exc)}, ensure_ascii=False) + "\n\n"
            return
        hits: List[Dict[str, Any]] = result.get("chunks") or []
        generated_at = time.perf_counter()
        # 未命中优先：两条链都不给"看起来正常"的答案（ADR-D25）。检索器总会返回 top_k 条，
        # 所以用「要素覆盖率」判定未命中，而不是只看 hits 是否为空。
        coverage = await run_in_threadpool(coverage_miss, question, hits)

        if not coverage["miss"] and decision["chain"] == "rule":
            rule_hit = await run_in_threadpool(qachain.extract_with_hits, question,
                                               decision.get("kind") or "", hits)
            if not rule_hit.get("items"):
                if mode == "exact":
                    # 用户明确要求「只走规则链」：不回落大模型，如实说没抽到（与试跑页 exact 模式同一口径）
                    rule_hit = {"items": [], "conflicts": [],
                                "answer": "规则链未命中：库里没有能直接抽成结构化结果的片段。\n"
                                          "当前模式为「只走规则链」，按设定不回落大模型；"
                                          "需要大模型组织语言，请把模式设为「自动」或「智能问答」。"}
                else:
                    # 抽不到不报错：落回大模型链，并在答案上明确标注这条是模型归纳的
                    decision = {**decision, "chain": "llm", "routed_by": "fallback",
                                "reason": "规则链未命中，回落大模型链"}
                    fallback_note = "规则未命中，以下为模型归纳。\n\n"
        if not coverage["miss"] and decision["chain"] == "llm":
            try:
                # 四层分管（ADR-D72）：把「谁在问、哪个会话、检索了哪些库」传进去，
                # 否则 user / conversation 两层无从归属，只剩 global 生效。
                memories = await run_in_threadpool(
                    STORE.memories_for_chat, project_names,
                    user=str(user.get("username") or ""), conversation_id=conversation_id,
                    dataset_ids=list(datasets))
                used_memories = memories
                stream = GATEWAY.chat_stream([
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": build_prompt(question, hits, memories)}])
            except (ModelError, ValueError) as exc:
                _write_dialogue_log(user=user["username"], question=question, answer="",
                                    conversation_id=conversation_id, message_id="", hits=hits,
                                    retrieval={}, steps=[], resources=[], status="failed",
                                    error=str(exc), started=started,
                                    chain=decision["chain"], routed_by=decision["routed_by"], app=app_label)
                yield "event: error\ndata: " + json.dumps({"message": str(exc)}, ensure_ascii=False) + "\n\n"
                return

        if coverage["miss"]:
            gaps = await run_in_threadpool(build_gaps, STORE, datasets, question, hits,
                                           coverage["reason"], "文档", coverage.get("rate"))
            miss_dataset_names = [dataset_names[item] for item in datasets if item in dataset_names]
            full = miss_answer(question, gaps, miss_dataset_names)
            chunk = max(40, len(full) // 6)
            first_answer_ms = int((time.perf_counter() - started) * 1000)
            for start in range(0, len(full), chunk):
                yield "event: message\ndata: " + json.dumps(
                    {"answer": full[start:start + chunk]}, ensure_ascii=False) + "\n\n"
            message = STORE.add_message(conversation_id, "assistant", full, [],
                                        chain="", routed_by=decision["routed_by"],
                                        route_reason="未检索到资料，两条链均未作答")
            STORE.save_objective(message["id"], None, None, None, True,
                                 "本次未命中资料（" + coverage["reason"] + "），客观三项不适用（不参与均值）",
                                 "auto", gaps=gaps)
            for gap in gaps:
                STORE.add_gap(gap.get("dataset_id") or (datasets[0] if datasets else ""), question,
                              [gap["term"]], gap["missing"], gap["suggestion"], gap.get("dimension") or "D1",
                              message["id"])
            _write_dialogue_log(user=user["username"], question=question, answer=full,
                                conversation_id=conversation_id, message_id=message["id"],
                                hits=hits, retrieval={"mode": result.get("mode"),
                                                      "elapsed_ms": result.get("elapsed_ms"),
                                                      "coverage": coverage,
                                                      "secret": result.get("secret") or {}},
                                steps=[{"seq": 1, "node_name": "混合检索", "node_type": "retrieval",
                                        "elapsed_ms": result.get("elapsed_ms"), "status": "ok"},
                                       {"seq": 2, "node_name": "覆盖判定", "node_type": "judge",
                                        "output": coverage.get("reason"), "status": "no_hit"}],
                                resources=[], status="no_hit", hit_knowledge=False,
                                first_answer_ms=first_answer_ms, started=started,
                                # 未命中的答复不是任何一条链给的（两条链都没跑），chain 留空如实记
                                chain="", routed_by=decision["routed_by"], app=app_label)
            yield "event: message_end\ndata: " + json.dumps({
                "message_id": message["id"], "conversation_id": conversation_id,
                "metadata": {"retriever_resources": [],
                             "intent": route,
                             "memories": _memory_echo(used_memories),
                             "retrieval": {"mode": result.get("mode"), "elapsed_ms": result.get("elapsed_ms"),
                                           "coverage": coverage,
                                           "secret": result.get("secret") or {},
                                           "intent": route["intent"],
                                           "intent_confidence": route["confidence"]},
                             "evaluation": {"no_hit": True, "objective": {"fa": None, "kc": None, "re": None, "cl": None,
                                            "source": "auto",
                                            "reason": "本次未检索到任何资料片段，客观三项不适用"},
                                            "subjective": {"satisfaction": None, "usefulness": None,
                                                           "experience": None},
                                            "gaps": gaps}},
            }, ensure_ascii=False) + "\n\n"
            return

        if stream is None:
            # 规则链：整段原文直出（不改写、不换算），逐块推给前端保持同样的流式手感
            full = str(rule_hit.get("answer") or "")
            piece = max(40, len(full) // 6)
            first_answer_ms = int((time.perf_counter() - started) * 1000)
            for start_at in range(0, len(full), piece):
                yield "event: message\ndata: " + json.dumps(
                    {"answer": full[start_at:start_at + piece]}, ensure_ascii=False) + "\n\n"
            generated_at = time.perf_counter()
        else:
            if fallback_note:
                yield "event: message\ndata: " + json.dumps({"answer": fallback_note}, ensure_ascii=False) + "\n\n"
            try:
                while True:
                    delta = await run_in_threadpool(next, stream, None)
                    if delta is None:
                        break
                    full += delta
                    if first_answer_ms is None:
                        first_answer_ms = int((time.perf_counter() - started) * 1000)
                    yield "event: message\ndata: " + json.dumps({"answer": delta}, ensure_ascii=False) + "\n\n"
            except StopIteration:
                pass
            except ModelError as exc:
                _write_dialogue_log(user=user["username"], question=question, answer=full,
                                    conversation_id=conversation_id, message_id="", hits=hits,
                                    retrieval={"mode": result.get("mode"), "elapsed_ms": result.get("elapsed_ms"),
                                               "secret": result.get("secret") or {}},
                                    steps=[{"seq": 1, "node_name": "混合检索", "node_type": "retrieval",
                                            "elapsed_ms": result.get("elapsed_ms"), "status": "ok"},
                                           {"seq": 2, "node_name": "生成回答", "node_type": "llm",
                                            "status": "failed", "error": str(exc)}],
                                    resources=[], status="failed", error=str(exc),
                                    hit_knowledge=bool(hits), first_answer_ms=first_answer_ms, started=started,
                                    app=app_label)
                yield "event: error\ndata: " + json.dumps({"message": str(exc)}, ensure_ascii=False) + "\n\n"
                return
            generated_at = time.perf_counter()

        resources = [{"document_name": item["document_name"], "score": item["similarity"],
                      "content": item["content"][:1200], "document_id": item["document_id"],
                      # 带 dataset_id + 切片 id，前端才能从引用直接跳到知识库里的那一片原文
                      "dataset_id": item.get("dataset_id") or (datasets[0] if datasets else ""),
                      "chunk_id": item.get("id") or item.get("chunk_id") or "",
                      "doc_no": item.get("doc_no") or "", "version": item.get("version") or "",
                      "clause_no": item.get("clause_no") or "",
                      "title_path": item.get("title_path") or "",
                      "citation": item.get("citation") or "",
                      "secret_level": item.get("secret_level") or "",
                      "metadata": item.get("metadata") or {}} for item in hits[:6]]
        # 引用附件（ADR-D73 / docs/11 §3.4.4(3)）：按 chunk_id 批量取该片段挂的图片/视频，
        # 密级不够的不挂；只给定位锚点与预览地址，**不在正文里解释附件内容**。
        assetlib.attach_to_resources(resources, STORE, visible=_asset_visible)
        message = STORE.add_message(conversation_id, "assistant", full, resources,
                                    chain=decision["chain"], routed_by=decision["routed_by"],
                                    rule_items=len(rule_hit.get("items") or []),
                                    route_reason=str(decision.get("reason") or ""),
                                    memories=_memory_echo(used_memories))

        # 客观三项：系统自动算（人工可在门户复核覆盖）；KC 偏低时同时记入覆盖缺口
        objective = await run_in_threadpool(judge_objective, GATEWAY, question, full, hits)
        judged_at = time.perf_counter()
        if objective.get("kc") is not None and int(objective["kc"]) <= 2:
            # 归因：资料检索到了、只是规则链没抽出来 → 系统侧（补规则）；否则才是资料侧（补文档）。
            # 一律记「资料覆盖缺口」会把路由/抽取能力问题伪装成资料问题，整改方向直接错。
            system_side = bool(hits) and decision.get("routed_by") == "fallback"
            blame = "系统" if system_side else "文档"
            reason_text = ("已检索到 " + str(len(hits)) + " 片资料，规则链未抽出结构化条目，回落大模型归纳"
                           if system_side else
                           "命中片段未覆盖问题要点（KC=" + str(objective["kc"]) + "）")
            gaps = await run_in_threadpool(build_gaps, STORE, datasets, question, hits, reason_text, blame)
            for gap in gaps:
                STORE.add_gap(datasets[0] if datasets else "", question, [gap["term"]],
                              gap["missing"], gap["suggestion"], gap.get("dimension") or "D1",
                              message["id"], blame=blame)
        STORE.save_objective(message["id"], objective.get("fa"), objective.get("kc"),
                             objective.get("re") if objective.get("re") is not None else objective.get("cl"),
                             bool(objective.get("no_hit")),
                             str(objective.get("reason") or ""), str(objective.get("source") or "auto"),
                             cl=objective.get("cl"),
                             gaps=gaps)
        if decision["chain"] == "rule":
            # 规则链作答另记一条抽取留痕（问题 → 规则 → 命中位置 → 输出），与试跑页同一张表
            qachain.record_rule_run(
                STORE, question=question, user=user["username"], mode=mode,
                routed_by=decision["routed_by"], chain="rule", kind=decision.get("kind") or "",
                rule=str((decision.get("rule") or {}).get("name") or ""),
                items=rule_hit.get("items") or [], conflicts=rule_hit.get("conflicts") or [],
                hits=hits, answer=full, hit=bool(rule_hit.get("items")),
                elapsed_ms=int((time.perf_counter() - started) * 1000))
        _write_dialogue_log(
            user=user["username"], question=question, answer=full,
            conversation_id=conversation_id, message_id=message["id"], hits=hits,
            retrieval={"mode": result.get("mode"), "elapsed_ms": result.get("elapsed_ms"),
                       "reranked": result.get("reranked", 0),
                       "secret": result.get("secret") or {}},
            steps=[{"seq": 1, "node_name": "混合检索", "node_type": "retrieval",
                    "elapsed_ms": result.get("elapsed_ms"), "status": "ok",
                    "output": f"{result.get('mode')} · 命中 {len(hits)} 片"},
                   {"seq": 2, "node_name": "规则抽取" if stream is None else "生成回答",
                    "node_type": "rule" if stream is None else "llm",
                    "elapsed_ms": int((generated_at - started) * 1000) - int(result.get("elapsed_ms") or 0),
                    "status": "ok",
                    "output": (f"抽出 {len(rule_hit.get('items') or [])} 条" if stream is None
                               else (fallback_note.strip() or "大模型组织语言"))},
                   {"seq": 3, "node_name": "客观评分", "node_type": "judge",
                    "elapsed_ms": int((judged_at - generated_at) * 1000), "status": "ok",
                    "output": str(objective.get("reason") or "")[:200]}],
            resources=resources, status="succeeded", hit_knowledge=bool(hits),
            first_answer_ms=first_answer_ms, started=started,
            chain=decision["chain"], routed_by=decision["routed_by"], app=app_label)
        yield "event: message_end\ndata: " + json.dumps({
            "message_id": message["id"], "conversation_id": conversation_id,
            "metadata": {"retriever_resources": resources,
                         "intent": route,
                         "memories": _memory_echo(used_memories),
                         "retrieval": {"mode": result.get("mode"), "elapsed_ms": result.get("elapsed_ms"),
                                       "chain": decision["chain"], "routed_by": decision["routed_by"],
                                       "route_reason": decision.get("reason"),
                                       "rule_items": len(rule_hit.get("items") or []),
                                       "intent": route["intent"],
                                       "intent_confidence": route["confidence"]},
                         "evaluation": {"no_hit": bool(objective.get("no_hit")),
                                        "objective": {"fa": objective.get("fa"), "kc": objective.get("kc"),
                                                      "re": objective.get("re"),
                                                      "cl": objective.get("cl"),
                                                      "source": objective.get("source"),
                                                      "reason": objective.get("reason")},
                                        "subjective": {"satisfaction": None, "usefulness": None,
                                                       "experience": None},
                                        "gaps": gaps}},
        }, ensure_ascii=False) + "\n\n"

    # 首字埋点（P1「首字 ≤10s」口径）：包一层 SSE 透传，顺手把首字延迟写进
    # <数据目录>/metrics/chat_latency.jsonl。口径与汇总见 platform/product/latency.py。
    return StreamingResponse(trace_chat_latency(generator(), question, DATA_DIR),
                             media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/conversations")
async def conversations(limit: int = 30, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"data": STORE.list_conversations(user["username"], limit)}


@app.get("/api/conversations/{conversation_id}/messages")
async def conversation_messages(conversation_id: str, limit: int = 50,
                                user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """会话消息（ADR-D93 越权修复）：**必须校验归属**。

    原先直接按 id 读消息，任何登录用户都能读他人会话正文（上线前全检已取证：
    `role=user` 的账号拿到别人的 conversation_id 即返回 200 与问答正文）。
    管理员/审核员保留跨账号查看能力（管理端排查需要），普通用户只能看自己的。
    """
    conversation = STORE.get_conversation(conversation_id)
    if not conversation:
        raise fail("会话不存在", 404)
    if user.get("role") not in ("admin", "auditor") \
            and str(conversation.get("user") or "") != str(user.get("username") or ""):
        raise fail("只能查看自己的会话", 403)
    return {"data": STORE.list_messages(conversation_id, limit)}


class FeedbackPayload(BaseModel):
    rating: str
    content: str = ""


@app.post("/api/messages/{message_id}/feedback")
async def message_feedback(message_id: str, payload: FeedbackPayload,
                           user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    STORE.set_feedback(message_id, payload.rating)
    # 顺手回填到那条对话日志：日志本身不可改，反馈是用户自己给的信息，属于回填不属于篡改。
    STORE.set_dialogue_feedback(message_id, payload.rating)
    return {"ok": True}


class ReceiptPayload(BaseModel):
    """门户回执：主观三项（满意度 / 有用性 / 体验感），1–5；缺项留空不补默认值（docs/01）。"""

    satisfaction: Optional[int] = None
    usefulness: Optional[int] = None
    experience: Optional[int] = None
    comment: str = ""
    conversation_id: str = ""
    message_id: str = ""
    # 兼容旧版单分回执
    score: Optional[float] = None
    suggestion: str = ""


@app.post("/api/eval/receipt")
async def eval_receipt(payload: ReceiptPayload, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    satisfaction = payload.satisfaction if payload.satisfaction is not None else (
        int(payload.score) if payload.score is not None else None)
    comment = payload.comment or payload.suggestion or ""
    if payload.message_id:
        STORE.save_subjective(payload.message_id, satisfaction, payload.usefulness, payload.experience, comment)
        # 主观三项的平均分回填到对话日志的「评分」列；「反馈」列只认显式的赞/踩，
        # 不把 1–5 分自行折算成赞踩（口径由用户给，系统不替他表态）。
        scores = [value for value in (satisfaction, payload.usefulness, payload.experience) if value is not None]
        if scores:
            STORE.set_dialogue_feedback(payload.message_id, "", round(sum(scores) / len(scores), 2))
    STORE.add_receipt(payload.conversation_id, payload.message_id, float(satisfaction or 0), comment)
    view = None
    if payload.message_id:
        record = STORE.get_evaluation(payload.message_id)
        view = _evaluation_view(record) if record else None
    return {"ok": True, "evaluation": view,
            "summary": evalstats.summary(STORE.assistant_eval_rows())}


class ObjectiveOverride(BaseModel):
    """人工复核覆盖自动客观三项（ADR-D25：自动先算、人工可覆盖）；CL 为诊断项可选。"""

    fa: Optional[int] = None
    kc: Optional[int] = None
    re: Optional[int] = None
    cl: Optional[int] = None
    note: str = ""


@app.get("/api/eval/dimensions/{message_id}")
async def eval_dimensions(message_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """取一条回答的 3 主观 + 3 客观（含未命中状态、判据与覆盖缺口）。"""
    item = STORE.get_evaluation(message_id)
    if not item:
        raise fail("评价记录不存在", 404)
    return _evaluation_view(item)


@app.put("/api/eval/dimensions/{message_id}")
async def eval_override(message_id: str, payload: ObjectiveOverride,
                        user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """人工复核覆盖客观三项，覆盖后 obj_source=human，原判据与复核人一并留痕。"""
    item = STORE.get_evaluation(message_id)
    if not item:
        raise fail("评价记录不存在", 404)
    STORE.override_objective(message_id, payload.fa, payload.kc,
                             payload.re if payload.re is not None else payload.cl,
                             user["display"], payload.note, cl=payload.cl)
    return _evaluation_view(STORE.get_evaluation(message_id) or {})


@app.get("/api/eval/summary")
async def eval_summary(period: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """3 主观 + 3 客观 → SSI / OSI / CSI / 四档 / badcase + 日报告警线（ADR-D84 / D85）。

    算法唯一来源是 `eval_service.metrics`（`derive` + `aggregate` + `evaluate_alerts`），产品侧只做字段映射：
    这里返回的 `csi.mean` 与 `/api/gov/summary` 的 `csi_mean` 是**同一个数**，
    不再出现「评价页一个均值、治理页另一个均值」。未命中（`no_hit`）与客观缺项
    （判分未完成）**不进任何均值与占比**，分别单列在 `no_hit` / `unjudged`。

    :param period: `day` / `week` / `month` / `all`（滚动窗口）；不传 = all。未知取值 400。
    """
    try:
        return evalstats.summary(STORE.assistant_eval_rows(), period or None)
    except ValueError as exc:  # 未知周期不静默当 all，否则现场按「今天」看的是全量
        raise fail(str(exc), 400) from exc


@app.get("/api/eval/evaluations")
async def eval_list(limit: int = 100, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"evaluations": [_evaluation_view(item) for item in STORE.list_evaluations(limit)]}


@app.get("/api/eval/gaps")
async def eval_gaps(status: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """覆盖缺口清单（"这份资料缺了什么"）。"""
    return {"gaps": STORE.list_gaps(status)}


class GapStatusPayload(BaseModel):
    status: str
    owner: str = ""


@app.post("/api/eval/gaps/{gap_id}/status")
async def eval_gap_status(gap_id: str, payload: GapStatusPayload,
                          user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    STORE.update_gap(gap_id, payload.status, payload.owner)
    return {"ok": True}


def _evaluation_view(item: Dict[str, Any]) -> Dict[str, Any]:
    """统一的评价视图：主观三项 + 客观三项 + 未命中标记 + 缺口。"""
    return {
        "message_id": item.get("id"),
        "conversation_id": item.get("conversation_id"),
        "question": item.get("question") or "",
        "answer": item.get("content"),
        "created_at": item.get("created_at"),
        "no_hit": bool(item.get("no_hit")),
        "subjective": {
            "satisfaction": item.get("us_satisfaction"),
            "usefulness": item.get("us_usefulness"),
            "experience": item.get("us_experience"),
        },
        "objective": {
            "fa": item.get("obj_fa"), "kc": item.get("obj_kc"), "re": item.get("obj_re"),
            "source": item.get("obj_source") or "",
            "reason": item.get("obj_reason") or "",
            "applicable": not bool(item.get("no_hit")),
        },
        # 诊断项：不进综合指数（docs/01 §8.11）
        "diagnostic": {"cl": item.get("obj_cl")},
        "review": {"by": item.get("review_by") or "", "at": item.get("review_at") or "",
                   "note": item.get("review_note") or ""},
        "gaps": item.get("gaps") or [],
    }


# ================================================================ 数据治理台（/api/rf）

class DatasetPatch(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    chunk_method: Optional[str] = None
    parser_config: Optional[Dict[str, Any]] = None
    embedding_model: Optional[str] = None


class IdsPayload(BaseModel):
    ids: List[str] = Field(default_factory=list)


class DocumentIds(BaseModel):
    document_ids: List[str] = Field(default_factory=list)


class DocumentPatch(BaseModel):
    name: Optional[str] = None
    meta_fields: Optional[Dict[str, Any]] = None
    enabled: Optional[int] = None
    chunk_method: Optional[str] = None


class ChunkCreate(BaseModel):
    content: str
    important_keywords: List[str] = Field(default_factory=list)
    questions: List[str] = Field(default_factory=list)


class ChunkIds(BaseModel):
    chunk_ids: List[str] = Field(default_factory=list)


@app.get("/api/rf/system")
async def rf_system(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    started = time.perf_counter()
    datasets = STORE.list_datasets()
    return {"base": "产品内置知识引擎（RAGFlow 源码内核）", "reachable": True,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "dataset_count": len(datasets),
            "document_count": sum(item["document_count"] for item in datasets),
            "chunk_count": sum(item["chunk_count"] for item in datasets),
            "default_embedding_model": GATEWAY.resolve("embedding").get("name", ""),
            "datasets": [{"id": item["id"], "name": item["name"],
                          "document_count": item["document_count"], "chunk_count": item["chunk_count"],
                          "embedding_model": GATEWAY.resolve("embedding").get("name", ""),
                          "chunk_method": item["chunk_method"]} for item in datasets]}


@app.get("/api/rf/datasets")
async def rf_datasets(name: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    items = STORE.list_datasets(name)
    for item in items:
        item["embedding_model"] = GATEWAY.resolve("embedding").get("name", "")
        item["create_date"] = item["created_at"]
        item["update_date"] = item["updated_at"]
    return {"datasets": items}


@app.post("/api/rf/datasets")
async def rf_dataset_create(payload: DatasetPayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    return await kb_create_dataset(payload, user)


@app.get("/api/rf/datasets/{dataset_id}")
async def rf_dataset_detail(dataset_id: str,
                            user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    item = STORE.get_dataset(dataset_id)
    if not item:
        raise fail("知识库不存在", 404)
    item["embedding_model"] = GATEWAY.resolve("embedding").get("name", "")
    item["create_date"] = item["created_at"]
    item["update_date"] = item["updated_at"]
    return {"dataset": item}


@app.put("/api/rf/datasets/{dataset_id}")
async def rf_dataset_update(dataset_id: str, payload: DatasetPatch,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    patch = {key: value for key, value in payload.model_dump().items() if value is not None}
    if not patch:
        raise fail("没有需要修改的字段")
    STORE.update_dataset(dataset_id, patch)
    return await rf_dataset_detail(dataset_id, user)


@app.delete("/api/rf/datasets")
async def rf_dataset_delete(payload: IdsPayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.ids:
        raise fail("请至少选择一个知识库")
    STORE.delete_datasets(payload.ids)
    if _graph_live():
        for dataset_id in payload.ids:
            try:
                await run_in_threadpool(GRAPHDB.delete_dataset, dataset_id)
            except GraphDBError:
                pass
    return {"ok": True, "deleted": payload.ids}


@app.get("/api/rf/datasets/{dataset_id}/documents")
async def rf_documents(dataset_id: str, keywords: str = "", page: int = 1, page_size: int = 200,
                       user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    items = STORE.list_documents(dataset_id, keywords)
    docs = []
    for item in items:
        docs.append({"id": item["id"], "name": item["name"], "size": item["size"],
                     "chunk_count": item["chunk_count"], "run": item["status"],
                     "progress": item["progress"], "progress_msg": item["message"],
                     "status": "1" if item.get("enabled", 1) else "0", "chunk_method": item["chunk_method"],
                     "meta_fields": item["meta_fields"], "create_date": item["created_at"],
                     "update_date": item["updated_at"],
                     "secret_level": secret.doc_level((item.get("meta_fields") or {}).get("secret_level")),
                     "secret_source": str((item.get("meta_fields") or {}).get("secret_source") or "") or "auto"})
    return {"docs": docs, "total": len(docs)}


@app.post("/api/rf/datasets/{dataset_id}/documents")
async def rf_document_upload(dataset_id: str, files: List[UploadFile] = File(...), parse: bool = False,
                             secret_level: str = "",
                             user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    # 上传即定级（ADR-D71）：产品入口原先漏了这个参数，等于只能事后逐份改
    result = await kb_upload(dataset_id, files, parse, secret_level, user)
    docs = [{"id": item["id"], "name": item["name"]} for item in result["uploaded"]]
    return {"documents": docs, "parsed": result["parsed"], "failed": result["failed"]}


@app.get("/api/rf/datasets/{dataset_id}/documents/{document_id}")
async def rf_document_detail(dataset_id: str, document_id: str,
                             user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    item = STORE.get_document(document_id)
    if not item:
        raise fail("文档不存在", 404)
    return {"document": {"id": item["id"], "name": item["name"], "chunk_count": item["chunk_count"],
                         "run": item["status"], "progress": item["progress"],
                         "progress_msg": item["message"], "meta_fields": item["meta_fields"],
                         "size": item["size"], "status": "1" if item.get("enabled", 1) else "0"}}


@app.put("/api/rf/datasets/{dataset_id}/documents/{document_id}")
async def rf_document_update(dataset_id: str, document_id: str, payload: DocumentPatch,
                             user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    patch = {key: value for key, value in payload.model_dump().items() if value is not None}
    if not patch:
        raise fail("没有需要修改的字段")
    STORE.update_document(document_id, patch)
    return {"ok": True}


@app.delete("/api/rf/datasets/{dataset_id}/documents")
async def rf_document_delete(dataset_id: str, payload: DocumentIds,
                             user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.document_ids:
        raise fail("请至少选择一份文档")
    STORE.delete_documents(payload.document_ids)
    return {"ok": True}


@app.post("/api/rf/datasets/{dataset_id}/parse")
async def rf_parse(dataset_id: str, payload: DocumentIds,
                   user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.document_ids:
        raise fail("请至少选择一份文档")
    results = []
    for document_id in payload.document_ids:
        result = await run_in_threadpool(ingest_document, STORE, GATEWAY, document_id)
        results.append(result)
    return {"ok": True, "results": results}


@app.delete("/api/rf/datasets/{dataset_id}/parse")
async def rf_parse_stop(dataset_id: str, payload: DocumentIds,
                        user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    for document_id in payload.document_ids:
        STORE.update_document(document_id, {"status": "CANCEL", "message": "用户取消"})
    return {"ok": True}


@app.get("/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks")
async def rf_chunks(dataset_id: str, document_id: str, keywords: str = "", page: int = 1,
                    page_size: int = 200, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    items = STORE.list_chunks(dataset_id=dataset_id, document_id=document_id,
                              keywords=keywords, limit=page_size, offset=(page - 1) * page_size)
    document = STORE.get_document(document_id) or {}
    chunk_level = secret.doc_level((document.get("meta_fields") or {}).get("secret_level"))
    return {"chunks": [{"id": item["id"], "content": item["content"], "document_id": item["document_id"],
                        "secret_level": chunk_level,
                        "important_keywords": item["important_keywords"], "questions": [],
                        "clause_no": item.get("clause_no") or "",
                        "title_path": item.get("title_path") or "",
                        "doc_no": item.get("doc_no") or "", "version": item.get("version") or "",
                        "part_index": item.get("part_index") or 1, "part_total": item.get("part_total") or 1,
                        "citation": item.get("citation") or "",
                        "available": item["available"]} for item in items],
            "total": len(items)}


@app.post("/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks")
async def rf_chunk_add(dataset_id: str, document_id: str, payload: ChunkCreate,
                       user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.content.strip():
        raise fail("切片内容不能为空")
    try:
        vector = await run_in_threadpool(GATEWAY.embed_one, payload.content)
    except ModelError as exc:
        vector = []
        if not vector:
            raise fail(str(exc))
    from . import kernels as _kernels
    tokens = (await run_in_threadpool(_kernels.tokenize_batch, [payload.content]))[0]
    chunk = STORE.add_chunk(dataset_id, document_id, payload.content, vector,
                            payload.important_keywords, tokens)
    return {"chunk": {"id": chunk["id"], "content": chunk["content"]}}


@app.put("/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks/{chunk_id}")
async def rf_chunk_update(dataset_id: str, document_id: str, chunk_id: str, payload: Dict[str, Any],
                          user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    patch: Dict[str, Any] = {}
    if "content" in payload:
        patch["content"] = payload["content"]
        try:
            patch["embedding"] = await run_in_threadpool(GATEWAY.embed_one, payload["content"])
        except ModelError as exc:
            raise fail(str(exc))
    if "available" in payload:
        patch["available"] = bool(payload["available"])
    if "important_keywords" in payload:
        patch["important_keywords"] = payload["important_keywords"]
    if not patch:
        raise fail("没有需要修改的字段")
    STORE.update_chunk(chunk_id, patch)
    return {"ok": True}


@app.delete("/api/rf/datasets/{dataset_id}/documents/{document_id}/chunks")
async def rf_chunk_delete(dataset_id: str, document_id: str, payload: ChunkIds,
                          user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    ids = payload.chunk_ids or [item["id"] for item in
                               STORE.list_chunks(document_id=document_id, limit=10000)]
    STORE.delete_chunks(ids)
    return {"ok": True, "deleted": len(ids)}


class RfRetrieval(BaseModel):
    question: str
    dataset_ids: List[str]
    top_k: int = 10
    page_size: int = 10
    similarity_threshold: float = 0.2
    vector_similarity_weight: float = 0.3
    keyword: bool = False
    highlight: bool = False
    use_kg: bool = False
    use_rerank: Optional[bool] = None


@app.post("/api/rf/retrieval")
async def rf_retrieval(payload: RfRetrieval, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    if not payload.question.strip():
        raise fail("问题不能为空")
    if not payload.dataset_ids:
        raise fail("请至少选择一个知识库")
    try:
        result = await run_in_threadpool(
            retrieve, STORE, GATEWAY, payload.question, payload.dataset_ids,
            payload.page_size or payload.top_k, payload.similarity_threshold,
            payload.vector_similarity_weight, payload.use_kg, None, payload.use_rerank,
            user_secret_limit(user))
    except (ModelError, ValueError) as exc:
        raise fail(str(exc))
    return {"total": result["total"],
            "chunks": [{"id": item["id"], "content": item["content"],
                        "document_id": item["document_id"], "document_name": item["document_name"],
                        "dataset_id": item["dataset_id"], "similarity": item["similarity"],
                        "vector_similarity": item["vector_similarity"],
                        "term_similarity": item["term_similarity"],
                        "rerank_score": item.get("rerank_score"),
                        "clause_no": item.get("clause_no") or "",
                        "title_path": item.get("title_path") or "",
                        "doc_no": item.get("doc_no") or "",
                        "version": item.get("version") or "",
                        "citation": item.get("citation") or "",
                        "secret_level": item.get("secret_level") or "",
                        "highlight": _highlight(item["content"], payload.question) if payload.highlight else "",
                        "important_keywords": item["important_keywords"]} for item in result["chunks"]],
            "elapsed": result["elapsed_ms"], "mode": result.get("mode"),
            "reranked": result.get("reranked", 0),
            "secret": result.get("secret") or {}}


def _highlight(content: str, question: str, window: int = 60) -> str:
    import re
    for term in re.findall(r"[0-9A-Za-z_]+|[\u4e00-\u9fff]{2,}", question or ""):
        index = content.find(term)
        if index >= 0:
            start = max(0, index - window)
            snippet = content[start:index + len(term) + window]
            escaped = snippet.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            return escaped.replace(term, "<em>" + term + "</em>")
    escaped = content[:200].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return escaped


async def _graph_scale(dataset_id: str) -> Dict[str, int]:
    """图谱规模（权威计数）：图库在场用图库的 count，否则用 SQLite 的 COUNT。

    页面上的"实体/关系"必须用它，而不是返回数组的长度——返回体里的边是带 LIMIT 的，
    拿长度当规模会少报（2026-09-28 实测：治理台显示"关系 128"，图谱页显示"关系 280"）。
    """
    if _graph_live():
        try:
            stats = await run_in_threadpool(GRAPHDB.stats, dataset_id)
            return {"node_count": int(stats.get("nodes") or 0),
                    "edge_count": int(stats.get("relationships") or 0)}
        except GraphDBError:
            pass
    counts = await run_in_threadpool(STORE.graph_counts, dataset_id)
    return {"node_count": counts["nodes"], "edge_count": counts["edges"]}


@app.get("/api/rf/datasets/{dataset_id}/graph")
async def rf_graph(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    graph = STORE.get_graph(dataset_id)
    return {"graph": {"nodes": [{"id": node["id"], "name": node["name"],
                                 "category": node.get("category") or "术语",
                                 "pagerank": node["weight"]} for node in graph["nodes"]],
                      "edges": [{"source": edge["source"], "target": edge["target"],
                                 "weight": edge["weight"]} for edge in graph["edges"]]},
            "mind_map": {},
            **(await _graph_scale(dataset_id))}


@app.post("/api/rf/datasets/{dataset_id}/graph")
async def rf_graph_build(dataset_id: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    backend = GRAPHDB if _graph_live() else None
    result = await run_in_threadpool(build_graph, STORE, dataset_id, GRAPH_MAX_NODES,
                                     GRAPH_MAX_EDGES, backend, GATEWAY, GRAPH_EDGES_PER_NODE)
    return {"graphrag_task_id": new_id("kg"), **result}


@app.get("/api/rf/datasets/{dataset_id}/graph/trace")
async def rf_graph_trace(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    scale = await _graph_scale(dataset_id)
    return {"progress": 1.0 if scale["node_count"] else 0.0,
            "progress_msg": f"实体 {scale['node_count']} / 关系 {scale['edge_count']}"}


@app.delete("/api/rf/datasets/{dataset_id}/graph")
async def rf_graph_delete(dataset_id: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    STORE.replace_graph(dataset_id, [], [])
    if _graph_live():
        try:
            await run_in_threadpool(GRAPHDB.delete_dataset, dataset_id)
        except GraphDBError:
            pass
    return {"ok": True}


#: 内核能力开关：声明"哪些能力本产品内核没有实现"。
#: 前端据此**把入口置灰并写明原因**，而不是点下去收一个 501 报错——
#: 接口本身保留（POST /raptor 仍在），只是不再让用户撞墙。
#: 判据见 docs/16 §7 D37（2026-09-28 甲方口径："RAPTOR 摘要树在本产品内核中未启用（保留接口，避免前端报错）"）。
RAPTOR_UNAVAILABLE = "RAPTOR 摘要树在本产品内核中未启用（保留接口，避免前端报错）"
CAPABILITIES: Dict[str, Dict[str, Any]] = {
    "raptor": {"enabled": False, "reason": RAPTOR_UNAVAILABLE},
}


@app.get("/api/rf/capabilities")
async def rf_capabilities(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """内核能力清单（当前只有 RAPTOR 一项需要前端置灰）。"""
    return {"capabilities": CAPABILITIES}


@app.post("/api/rf/datasets/{dataset_id}/raptor")
async def rf_raptor(dataset_id: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    raise fail(RAPTOR_UNAVAILABLE, 501)


@app.get("/api/rf/datasets/{dataset_id}/raptor/trace")
async def rf_raptor_trace(dataset_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {}


# ================================================================ 模型提供商

class ProviderPayload(BaseModel):
    provider: str
    name: str
    base_url: str
    api_key: str = ""
    extra: Dict[str, Any] = Field(default_factory=dict)
    provider_id: str = ""


class RoleBindingPayload(BaseModel):
    role: str
    provider_id: str = ""
    extra: Dict[str, Any] = Field(default_factory=dict)


VENDORS = [
    {"provider": "ollama", "label": "Ollama（本地 / GPU）", "roles": ["chat", "embedding", "rerank"],
     "default_base_url": "http://127.0.0.1:11434/v1", "needs_key": False},
    {"provider": "deepseek", "label": "DeepSeek", "roles": ["chat"],
     "default_base_url": "https://api.deepseek.com/v1", "needs_key": True},
    {"provider": "openai", "label": "OpenAI", "roles": ["chat", "embedding"],
     "default_base_url": "https://api.openai.com/v1", "needs_key": True},
    {"provider": "azure_openai", "label": "Azure OpenAI", "roles": ["chat", "embedding"],
     "default_base_url": "", "needs_key": True},
    {"provider": "qwen", "label": "通义千问（DashScope 兼容模式）", "roles": ["chat", "embedding"],
     "default_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "needs_key": True},
    {"provider": "zhipu", "label": "智谱 AI", "roles": ["chat", "embedding"],
     "default_base_url": "https://open.bigmodel.cn/api/paas/v4", "needs_key": True},
    {"provider": "moonshot", "label": "月之暗面 Kimi", "roles": ["chat"],
     "default_base_url": "https://api.moonshot.cn/v1", "needs_key": True},
    {"provider": "baichuan", "label": "百川智能", "roles": ["chat"],
     "default_base_url": "https://api.baichuan-ai.com/v1", "needs_key": True},
    {"provider": "minimax", "label": "MiniMax", "roles": ["chat"],
     "default_base_url": "https://api.minimax.chat/v1", "needs_key": True},
    {"provider": "xinference", "label": "Xinference（自部署）", "roles": ["chat", "embedding", "rerank"],
     "default_base_url": "http://127.0.0.1:9997/v1", "needs_key": False},
    {"provider": "vllm", "label": "vLLM / LMDeploy（OpenAI 兼容）", "roles": ["chat", "embedding"],
     "default_base_url": "http://127.0.0.1:8000/v1", "needs_key": False},
    {"provider": "openai_compatible", "label": "OpenAI 兼容（自填 url）", "roles": ["chat", "embedding", "rerank"],
     "default_base_url": "", "needs_key": False},
]


def _mask_key(value: str) -> str:
    value = value or ""
    return (value[:4] + "****" + value[-4:]) if len(value) > 8 else ("****" if value else "")


def _provider_summary(record: Optional[Dict[str, Any]]) -> str:
    """接入配置的可留痕摘要：**密钥只留指纹**，不把明文写进变更表。"""
    if not record:
        return ""
    return (f"{record.get('provider') or '—'} / {record.get('name') or '—'} @ "
            f"{record.get('base_url') or '—'}（key {_mask_key(str(record.get('api_key') or '')) or '未填'}）")


def _audit_provider_change(before: Optional[Dict[str, Any]], after: Optional[Dict[str, Any]],
                           user: Dict[str, str], action: str) -> None:
    """ADR-D80 第 7 条：模型接入配置的增改删也进参数变更表（接入组在参数中心只读）。"""
    if not before and not after:
        return
    try:
        STORE.add_param_change(
            key="providers.config", group_key="providers", label="模型接入配置",
            before=_provider_summary(before), after=_provider_summary(after) or "（已删除）",
            effect="restart", changed_by=user.get("username") or "", config_sha="",
            note=action)
    except Exception as exc:  # noqa: BLE001 —— 留痕失败不能把保存动作回滚成 500
        print(f"[params] 接入配置留痕失败：{exc}")


@app.get("/api/models/providers")
async def models_providers(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """模型厂商目录 + 接入配置（providers）+ 角色绑定 + 角色生效配置。"""
    return {"vendors": VENDORS, "roles": GATEWAY.public_config(),
            "bindings": STORE.list_role_bindings(),
            "providers": [{**item, "api_key": _mask_key(item.get("api_key") or "")}
                          for item in STORE.list_providers()],
            "local_models": await run_in_threadpool(_ollama_models)}


def _ollama_models() -> Dict[str, Any]:
    base = (ENV.get("OLLAMA_BASE") or "http://127.0.0.1:11434").rstrip("/")
    out: Dict[str, Any] = {"reachable": False, "installed": [], "loaded": []}
    try:
        with httpx.Client(timeout=10.0) as client:
            tags = client.get(base + "/api/tags").json()
            ps = client.get(base + "/api/ps").json()
        out["reachable"] = True
        out["installed"] = [{"name": item.get("name"), "size_mb": round(int(item.get("size") or 0) / 1048576)}
                            for item in (tags.get("models") or [])]
        out["loaded"] = [{"name": item.get("name"),
                          "size_vram_mb": round(int(item.get("size_vram") or 0) / 1048576)}
                         for item in (ps.get("models") or [])]
    except Exception as exc:  # noqa: BLE001
        out["error"] = str(exc)[:200]
    return out


@app.post("/api/models/providers")
async def models_provider_save(payload: ProviderPayload,
                               user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.base_url.strip():
        raise fail("请填写模型服务的 base url（例如 http://127.0.0.1:11434/v1）")
    if not payload.name.strip():
        raise fail("请填写模型名称")
    before = STORE.get_provider(payload.provider_id) if payload.provider_id else None
    record = STORE.upsert_provider(payload.provider.strip() or "openai_compatible",
                                   payload.name.strip(), payload.base_url.strip(),
                                   payload.api_key.strip(), payload.extra, payload.provider_id)
    _audit_provider_change(before, record, user, "保存")
    return {"provider": record}


@app.post("/api/models/roles")
async def models_role_bind(payload: RoleBindingPayload,
                           user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """把模型角色绑定到某条接入配置（provider_id 为空表示回退配置文件默认值）。"""
    if payload.role not in ROLES:
        raise fail(f"未知模型角色：{payload.role}")
    if payload.provider_id and not STORE.get_provider(payload.provider_id):
        raise fail("请选择已保存的模型接入配置")
    return {"binding": STORE.set_role_binding(payload.role, payload.provider_id, payload.extra)}


@app.delete("/api/models/providers/{provider_id}")
async def models_provider_delete(provider_id: str,
                                 user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    before = STORE.get_provider(provider_id)
    STORE.delete_provider(provider_id)
    _audit_provider_change(before, None, user, "删除")
    return {"ok": True}


class ModelTestPayload(BaseModel):
    role: str


@app.post("/api/models/test")
async def models_test(payload: ModelTestPayload, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return await run_in_threadpool(GATEWAY.test, payload.role)


# ================================================================ 长期记忆（四层分管，ADR-D72）

#: 四层的展示口径。**顺序即优先级**（与 `store.MEMORY_SCOPES` 一致）：上层用满预算即停。
MEMORY_SCOPE_META = [
    {"value": "conversation", "label": "会话记忆", "hint": "只在本会话生效，仅本人可写"},
    {"value": "user", "label": "我的记忆", "hint": "只对本人生效，跨会话复用"},
    {"value": "project", "label": "项目记忆", "hint": "仅当该知识库参与本次检索时生效"},
    {"value": "global", "label": "全局记忆", "hint": "对所有问答生效（管理员维护）"},
]
MEMORY_SCOPES = MEMORY_SCOPE_META  # 旧名保留：前端与自检都读这个名字
#: 管理端能写的两层（其余两层由本人端写，见 `/api/memory/mine`）
MEMORY_ADMIN_SCOPES = ("global", "project")
#: 本人端能写的两层
MEMORY_MINE_SCOPES = ("user", "conversation")


class MemoryPayload(BaseModel):
    id: str = ""
    scope: str = "global"
    project: str = ""
    dataset_id: str = ""
    title: str = ""
    content: str = ""
    tags: str = ""
    enabled: bool = True
    expires_at: str = ""


def _memory_write(scope: str, payload: MemoryPayload, user: Dict[str, str],
                  owner_id: str = "", dataset_id: str = "",
                  allowed_scopes: Tuple[str, ...] = MEMORY_ADMIN_SCOPES) -> Dict[str, Any]:
    """管理端与本人端共用的写入：校验 + 归属 + 配额 + 落库 + 留痕。

    `owner_id` / `dataset_id` **只由服务端决定**（本人端强制归属），客户端传什么都不认——
    归属能被客户端指定，四层分管就等于没有。

    更新路径**必须校验归属**（上线前全检里已取证的越权）：原先只按 `payload.id` 取行就改，
    于是「带别人记忆的 id 调本人端」就能把那条记忆改写为自己的、`scope` 也一并改掉，
    已删除的行还会被复活、配额也被绕过。
    """
    title = payload.title.strip()
    content = payload.content.strip()
    if not title:
        raise fail("请填写记忆标题")
    if not content:
        raise fail("请填写记忆内容")
    if len(content) > MEMORY_STORE_CHARS:
        raise fail(f"记忆内容最多 {MEMORY_STORE_CHARS} 字（当前 {len(content)} 字）")
    if scope == "project" and not dataset_id:
        raise fail("项目记忆需要选择所属知识库（项目）")
    existing = STORE.get_memory(payload.id) if payload.id else None
    if existing:
        # 三层校验：① 该接口能写这一层 ② 归属是本人的（user/conversation）③ 行没被删掉
        if existing["scope"] not in allowed_scopes:
            raise fail(f"该接口不能修改 {existing['scope']} 层的记忆", 403)
        if existing["scope"] in ("user", "conversation") and existing.get("owner_id") != owner_id:
            raise fail("只能修改自己的记忆", 403)
        if existing.get("deleted"):
            raise fail("该记忆已删除：请先由管理员恢复，或新建一条", 400)
    if not existing:
        used = STORE.count_memories(scope, owner_id=owner_id, dataset_id=dataset_id)
        quota = MEMORY_QUOTA.get(scope, 200)
        if used >= quota:
            raise fail(f"该层记忆已达上限 {quota} 条，请先清理（{scope} 层）", 400)
    # 过期时间必须归一成 `YYYY-MM-DD HH:MM:SS` 再落库：注入侧是**字符串比较**，
    # 只写日期（`2026-10-22`）会在当天就判成过期；写成 `2026/10/22` 则永远比不过、永不过期。
    expires = payload.expires_at.strip()
    if expires:
        if len(expires) == 10:
            expires += " 23:59:59"          # 只给日期 → 当天结束前有效
        elif len(expires) == 16:
            expires += ":00"                # 给到分钟 → 补秒
        if not re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", expires):
            raise fail("过期时间格式应为 YYYY-MM-DD 或 YYYY-MM-DD HH:MM:SS")
    record = STORE.upsert_memory(
        scope, title, content, payload.project.strip() if scope == "project" else "",
        payload.tags.strip(), (existing or {}).get("source") or "manual", payload.enabled,
        payload.id, owner_id=owner_id, dataset_id=dataset_id if scope == "project" else "",
        expires_at=expires)
    STORE.log_memory(record.get("id") or "", scope, "update" if existing else "create",
                     owner_id=owner_id, user=str(user.get("username") or ""),
                     detail=f"{title[:60]}")
    return record


@app.get("/api/memory")
async def memory_list(scope: str = "", project: str = "", keyword: str = "",
                      user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """四层记忆清单。管理员看全部；普通用户只看「全局 / 项目 + 自己的两层」。"""
    is_admin = user.get("role") in ("admin", "auditor")
    if is_admin:
        memories = STORE.list_memories(scope=scope, project=project, keyword=keyword)
    else:
        name = str(user.get("username") or "")
        mine = [item for item in STORE.list_memories(scope=scope, project=project, keyword=keyword)
                if item["scope"] in ("global", "project")
                or (item["scope"] in ("user", "conversation") and item.get("owner_id") == name)]
        memories = mine
    return {"scopes": MEMORY_SCOPE_META,
            "admin_scopes": list(MEMORY_ADMIN_SCOPES),
            "projects": [item["name"] for item in STORE.list_datasets()],
            "datasets": [{"id": item["id"], "name": item["name"]} for item in STORE.list_datasets()],
            "memories": memories,
            "stats": STORE.memory_stats(str(user.get("username") or "")),
            "can_admin": is_admin}


@app.post("/api/memory")
async def memory_save(payload: MemoryPayload, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """管理端写入：只能写 `global` / `project`（`user` / `conversation` 走 `/api/memory/mine`）。"""
    scope = payload.scope if payload.scope in MEMORY_ADMIN_SCOPES else "global"
    dataset_id = ""
    if scope == "project":
        if payload.dataset_id:
            dataset_id = payload.dataset_id.strip()
        elif payload.project.strip():
            # 兼容旧调用：只传了知识库名就按名反查 id（同名多库时不猜，直接要求传 id）
            hits = [item for item in STORE.list_datasets() if item["name"] == payload.project.strip()]
            if len(hits) != 1:
                raise fail("项目记忆请传知识库 id（同名知识库无法唯一确定）", 400)
            dataset_id = hits[0]["id"]
    record = _memory_write(scope, payload, user, dataset_id=dataset_id)
    return {"memory": record, "stats": STORE.memory_stats(str(user.get("username") or ""))}


@app.post("/api/memory/mine")
async def memory_save_mine(payload: MemoryPayload,
                           user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """本人端写入：只能写 `user` / `conversation`，**归属由服务端强制**。

    单独开一个接口而不是在 `/api/memory` 里判 role：接口清单的鉴权档靠依赖树判定
    （ADR-D81），内联判等机器看不见，会把「本人可写」误报成管理员档。
    """
    scope = payload.scope if payload.scope in MEMORY_MINE_SCOPES else "user"
    name = str(user.get("username") or "")
    if scope == "user":
        owner_id = name
    else:
        # 会话层归属**必须由服务端核验**：原先直接取客户端传的 `project` 当 owner_id，
        # 于是随便填一个别人的 conversation_id 就能往那个会话里塞记忆
        # （上线前全检已取证：`owner_id` 原样落库为攻击者指定值，且能注入他人提示词）。
        owner_id = str(payload.project or "").strip()
        if not owner_id:
            raise fail("会话记忆需要指定会话（conversation_id）", 400)
        conversation = STORE.get_conversation(owner_id)
        if not conversation:
            raise fail("会话不存在", 404)
        if str(conversation.get("user") or "") != name:
            raise fail("只能给本人的会话写记忆", 403)
    record = _memory_write(scope, payload, user, owner_id=owner_id,
                           allowed_scopes=MEMORY_MINE_SCOPES)
    return {"memory": record, "stats": STORE.memory_stats(name)}


@app.delete("/api/memory/{memory_id}")
async def memory_delete(memory_id: str,
                        user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """软删（可恢复）。管理员可删任意条；本人只能删自己的两层。"""
    record = STORE.get_memory(memory_id)
    if not record:
        raise fail("记忆不存在", 404)
    is_admin = user.get("role") in ("admin", "auditor")
    if not is_admin:
        owned = (record["scope"] in MEMORY_MINE_SCOPES
                 and record.get("owner_id") == str(user.get("username") or ""))
        if not owned:
            raise fail("只能删除自己的记忆", 403)
    STORE.delete_memory(memory_id)
    STORE.log_memory(memory_id, record["scope"], "delete",
                     owner_id=str(record.get("owner_id") or ""),
                     user=str(user.get("username") or ""))
    return {"ok": True, "stats": STORE.memory_stats(str(user.get("username") or ""))}


@app.post("/api/memory/{memory_id}/restore")
async def memory_restore(memory_id: str,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """恢复软删的记忆（管理员）。"""
    record = STORE.get_memory(memory_id)
    if not record:
        raise fail("记忆不存在", 404)
    STORE.restore_memory(memory_id)
    STORE.log_memory(memory_id, record["scope"], "restore", user=str(user.get("username") or ""))
    return {"ok": True, "memory": STORE.get_memory(memory_id)}


@app.get("/api/memory/logs")
async def memory_logs(limit: int = 100,
                      user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """记忆使用与变更留痕（不记正文）。"""
    return {"items": STORE.list_memory_logs(limit)}


# ================================================================ 算力与显存

@app.get("/api/platform/vram")
async def platform_vram(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    gpu = await run_in_threadpool(_gpu_info)
    ollama = await run_in_threadpool(_ollama_models)
    plans = [
        {"key": "A", "name": "质量优先", "allocation": "对话 32B 级 INT4 + 嵌入 + 重排全部常驻",
         "peak_gb": [26, 29], "scene": "问答质量优先，并发中等", "cost": "上下文与并发预算较紧，首字延迟略高"},
        {"key": "B", "name": "余量优先（推荐起步）", "allocation": "对话 14B INT8 + 嵌入 + 重排全部常驻",
         "peak_gb": [23, 25], "scene": "并发与上下文优先", "cost": "对话能力较方案 A 低一档"},
    ]
    fits = [plan["key"] for plan in plans if (gpu.get("memory_total_gb") or 0) >= plan["peak_gb"][0]]
    if not gpu.get("available"):
        verdict = "未检测到 NVIDIA 显卡，按 CPU 推理运行（问答与嵌入仍可用，速度受限）"
    elif fits:
        verdict = "当前显卡 " + str(gpu["memory_total_gb"]) + " GB，满足方案 " + " / ".join(fits) + " 的显存要求"
    else:
        verdict = ("当前显卡 " + str(gpu.get("memory_total_gb")) + " GB，低于表 46 任一方案的峰值下限 23 GB："
                   "按 16GB 档位裁剪对话模型规模与上下文预算，或更换 32GB 加速卡")
    return {
        "gpu": gpu, "ollama": ollama,
        "budget_rows": [
            {"model": "对话与生成模型（14B 级）", "precision": "INT8", "weights": "约 15 GB",
             "runtime": "KV 缓存与激活 2~4 GB", "total": "约 17~19 GB"},
            {"model": "嵌入模型", "precision": "FP16", "weights": "约 2.3 GB", "runtime": "0.5 GB",
             "total": "约 2.8 GB"},
            {"model": "重排模型", "precision": "FP16", "weights": "约 2.3 GB", "runtime": "0.5 GB",
             "total": "约 2.8 GB"},
            {"model": "合计（14B 方案，全部常驻显卡）", "precision": "—", "weights": "—", "runtime": "—",
             "total": "约 23~25 GB，余量 7~9 GB"},
            {"model": "合计（32B 级 INT4 方案，全部常驻显卡）", "precision": "—", "weights": "—",
             "runtime": "—", "total": "约 26~29 GB，余量 3~6 GB"},
        ],
        "plans": plans, "fits": fits, "verdict": verdict,
        "source": "docs/11 §3.10 表 45 / 表 46（32GB 单卡显存预算与部署组合方案）",
        "role_plan": [
            {"role": "对话与生成", "plan_a": "32B 级 INT4 常驻（约 19~21 GB）",
             "plan_b": "14B 级 INT8 常驻（约 17~19 GB）",
             "current": GATEWAY.public_config()["chat"].get("name") or "未配置"},
            {"role": "嵌入", "plan_a": "FP16 常驻（约 2.8 GB）", "plan_b": "FP16 常驻（约 2.8 GB）",
             "current": GATEWAY.public_config()["embedding"].get("name") or "未配置"},
            {"role": "重排", "plan_a": "FP16 常驻（约 2.8 GB）", "plan_b": "FP16 常驻（约 2.8 GB）",
             "current": GATEWAY.public_config()["rerank"].get("name") or "未部署（首条命中率的最大杠杆）"},
        ],
        "effect_knobs": [
            {"name": "检索 top_k 6 → 10", "where": "产品检索默认值（可改）",
             "effect": "真实文档 10 题：全集命中 50%→60%、至少命中一条 90%→100%", "status": "已落地"},
            {"name": "重排（rerank）", "where": "模型提供商 · rerank 角色",
             "effect": "把「第一条就是对的」概率拉起来（当前集首条命中 0/10）", "status": "待部署"},
            {"name": "混合检索权重（向量 + 词项）", "where": "检索测试页 vector_weight",
             "effect": "条款编号、代号类问题提高词项权重更稳", "status": "已落地"},
            {"name": "嵌入批量与常驻", "where": "OLLAMA_KEEP_ALIVE / 批量 16",
             "effect": "嵌入吞吐提升约 40 倍，避免每轮重载模型", "status": "已落地"},
            {"name": "解析并行", "where": "知识内核并发（单进程串行，可多开）",
             "effect": "真实交付文档 11 份 / 2490 切片可在数分钟内建索引", "status": "已落地"},
        ],
    }


def _gpu_info() -> Dict[str, Any]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "error": "未找到 nvidia-smi（按 CPU 推理运行）"}
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=15)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": str(exc)[:200]}
    if out.returncode != 0 or not (out.stdout or "").strip():
        return {"available": False, "error": (out.stderr or "nvidia-smi 无输出").strip()[:200]}
    parts = [part.strip() for part in out.stdout.strip().splitlines()[0].split(",")]
    total = int(float(parts[1]))
    used = int(float(parts[2]))
    return {"available": True, "name": parts[0], "memory_total_mb": total, "memory_used_mb": used,
            "memory_free_mb": int(float(parts[3])), "memory_total_gb": round(total / 1024, 1),
            "memory_used_gb": round(used / 1024, 1),
            "utilization": int(float(parts[4])) if parts[4] else None,
            "temperature_c": int(float(parts[5])) if len(parts) > 5 and parts[5] else None}


# ================================================================ 进程资源管理器

#: 产品相关的外部依赖服务（按监听端口探测 PID），仅列本产品用到的这些
PROCESS_SERVICES = [
    {"key": "graph", "name": "自研图数据库（Graph）", "ports": [7710]},
    {"key": "ollama", "name": "Ollama 模型服务", "ports": [11434]},
    {"key": "rerank", "name": "本地重排服务（BGE Reranker）", "ports": [8196]},
    {"key": "sandbox", "name": "沙箱执行 shim", "ports": [8194]},
    {"key": "plugin-daemon", "name": "插件守护进程", "ports": [5002]},
    {"key": "dify-api", "name": "Dify API", "ports": [5001]},
]

#: CPU 采样的上一次快照（pid → (monotonic 时间, 累计 CPU 秒)），用于算增量
_CPU_SAMPLE: Dict[int, tuple] = {}


def _process_thresholds(cpu: Optional[float] = None, mem: Optional[float] = None) -> Dict[str, Any]:
    """进程告警阈值：请求参数优先，其次 equipment.env，最后内置默认值。"""
    cpu_value = float(ENV.get("EQUIPMENT_PROCESS_CPU_THRESHOLD", "80"))
    mem_value = float(ENV.get("EQUIPMENT_PROCESS_MEM_THRESHOLD_MB", "4096"))
    source = "env"
    if cpu is not None:
        cpu_value = float(cpu)
        source = "request"
    if mem is not None:
        mem_value = float(mem)
        source = "request"
    return {"cpu_percent": cpu_value, "mem_mb": mem_value, "source": source}


def _listening_pids_windows() -> Dict[int, int]:
    """端口 → 监听进程 PID（Windows，解析 netstat -ano）。

    不能用 `text=True`：本项目 venv 开了 UTF-8 模式，而 netstat 的本地化输出是 OEM/ANSI 代码页，
    解码会抛 UnicodeDecodeError → 整张端口表变空 → 依赖服务全被误判为"未运行"
    （实测 Ollama/重排/图库都显示 stopped）。这里按字节收，再用 mbcs 显式解码。
    """
    try:
        completed = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, timeout=20)
    except Exception:  # noqa: BLE001
        return {}
    raw = completed.stdout or b""
    try:
        text = raw.decode("mbcs", errors="replace")
    except LookupError:  # 非 Windows 上跑（理论上不会到这里）
        text = raw.decode("utf-8", errors="replace")
    mapping: Dict[int, int] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[0].upper() != "TCP" or parts[3].upper() != "LISTENING":
            continue
        try:
            port = int(parts[1].rsplit(":", 1)[1])
            pid = int(parts[4])
        except (ValueError, IndexError):
            continue
        mapping.setdefault(port, pid)
    return mapping


def _listening_pids_linux() -> Dict[int, int]:
    """端口 → 监听进程 PID（Linux，解析 /proc/net/tcp 与 /proc/*/fd）。"""
    inode_port: Dict[str, int] = {}
    for proto in ("tcp", "tcp6"):
        path = Path(f"/proc/net/{proto}")
        if not path.exists():
            continue
        for raw in path.read_text(errors="ignore").splitlines()[1:]:
            cols = raw.split()
            if len(cols) < 10 or cols[3] != "0A":  # 0A = LISTEN
                continue
            try:
                inode_port[cols[9]] = int(cols[1].rsplit(":", 1)[1], 16)
            except (ValueError, IndexError):
                continue
    mapping: Dict[int, int] = {}
    if not inode_port:
        return mapping
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            for fd in (entry / "fd").iterdir():
                target = os.readlink(fd)
                if target.startswith("socket:["):
                    port = inode_port.get(target[8:-1])
                    if port is not None:
                        mapping.setdefault(port, int(entry.name))
        except OSError:
            continue
    return mapping


def _listening_pids() -> Dict[int, int]:
    return _listening_pids_windows() if os.name == "nt" else _listening_pids_linux()


def _sample_windows(pids: List[int]) -> Dict[int, Dict[str, Any]]:
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe or not pids:
        return {}
    ids = ",".join(str(p) for p in pids)
    script = (f"Get-Process -Id {ids} -ErrorAction SilentlyContinue | ForEach-Object "
              "{ \"{0}|{1}|{2}|{3}\" -f $_.Id,$_.ProcessName,$_.WorkingSet64,$_.CPU }")
    try:
        out = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script],
                             capture_output=True, text=True, timeout=25)
    except Exception:  # noqa: BLE001
        return {}
    result: Dict[int, Dict[str, Any]] = {}
    for line in (out.stdout or "").splitlines():
        parts = line.strip().split("|")
        if len(parts) != 4 or not parts[0].strip().isdigit():
            continue
        try:
            pid = int(parts[0])
            mem_mb = round(int(parts[2]) / 1024 / 1024, 1) if parts[2].strip() else None
            cpu_seconds = float(parts[3]) if parts[3].strip() else None
        except ValueError:
            continue
        result[pid] = {"name": parts[1].strip(), "mem_mb": mem_mb, "cpu_seconds": cpu_seconds}
    return result


def _sample_linux(pids: List[int]) -> Dict[int, Dict[str, Any]]:
    try:
        clk = os.sysconf("SC_CLK_TCK")
    except (ValueError, OSError):
        clk = 100
    result: Dict[int, Dict[str, Any]] = {}
    for pid in pids:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(errors="ignore")
            rp = stat.rindex(")")
            fields = stat[rp + 2:].split()
            cpu_seconds = (int(fields[11]) + int(fields[12])) / clk
        except (OSError, ValueError, IndexError):
            continue
        name, mem_mb = str(pid), None
        try:
            name = Path(f"/proc/{pid}/comm").read_text(errors="ignore").strip() or str(pid)
        except OSError:
            pass
        try:
            for raw in Path(f"/proc/{pid}/status").read_text(errors="ignore").splitlines():
                if raw.startswith("VmRSS:"):
                    mem_mb = round(int(raw.split()[1]) / 1024, 1)
                    break
        except OSError:
            pass
        result[pid] = {"name": name, "mem_mb": mem_mb, "cpu_seconds": cpu_seconds}
    return result


def _sample_processes(pids: List[int]) -> Dict[int, Dict[str, Any]]:
    """采样指定 PID 的内存与 CPU 占用；CPU% 由两次快照差值算出。"""
    unique = sorted({int(p) for p in pids if p})
    raw = _sample_windows(unique) if os.name == "nt" else _sample_linux(unique)
    now_ts = time.monotonic()
    result: Dict[int, Dict[str, Any]] = {}
    for pid, info in raw.items():
        cpu_seconds = info.get("cpu_seconds")
        cpu_percent = None
        prev = _CPU_SAMPLE.get(pid)
        if prev is not None and cpu_seconds is not None:
            elapsed = now_ts - prev[0]
            if elapsed > 0.05:
                cpu_percent = round(max(0.0, (cpu_seconds - prev[1]) / elapsed * 100), 1)
        if cpu_seconds is not None:
            _CPU_SAMPLE[pid] = (now_ts, cpu_seconds)
        result[pid] = {"name": info.get("name"), "mem_mb": info.get("mem_mb"), "cpu_percent": cpu_percent}
    if len(_CPU_SAMPLE) > 512:
        for stale in list(_CPU_SAMPLE.keys())[:-256]:
            _CPU_SAMPLE.pop(stale, None)
    return result


def _process_alert(item: Dict[str, Any], thresholds: Dict[str, Any]) -> Optional[str]:
    if item["status"] != "running":
        return "status" if item["kind"] == "kernel" else None
    cpu = item.get("cpu_percent")
    mem = item.get("mem_mb")
    if cpu is not None and cpu > thresholds["cpu_percent"]:
        return "cpu"
    if mem is not None and mem > thresholds["mem_mb"]:
        return "mem"
    return None


def _process_snapshot(cpu: Optional[float] = None, mem: Optional[float] = None) -> Dict[str, Any]:
    """采集产品相关进程快照：内核 worker + 产品服务自身 + 外部依赖服务。"""
    thresholds = _process_thresholds(cpu, mem)
    listening = _listening_pids()
    items: List[Dict[str, Any]] = []

    for info in kernel_workers():
        pid = info.get("pid")
        label = "知识内核" if info.get("name") == "knowledge" else "编排内核"
        items.append({
            "pid": pid, "name": label, "kind": "kernel", "kernel": info.get("name"),
            "status": "running" if info.get("alive") else "stopped", "restarts": info.get("restarts"),
            "ports": [], "killable": bool(pid),
        })

    self_pid = os.getpid()
    items.append({
        "pid": self_pid, "name": "产品服务", "kind": "product",
        "kernel": None, "status": "running", "restarts": 0, "ports": [8095],
        "killable": False,
    })

    for svc in PROCESS_SERVICES:
        pid = next((listening[p] for p in svc["ports"] if p in listening), None)
        items.append({
            "pid": pid, "name": svc["name"], "kind": "service", "kernel": None,
            "status": "running" if pid else "stopped", "restarts": None, "ports": list(svc["ports"]),
            "killable": bool(pid),
        })

    sample = _sample_processes([it["pid"] for it in items if it.get("pid")])
    for item in items:
        measured = sample.get(item.get("pid") or -1, {})
        item["cpu_percent"] = measured.get("cpu_percent")
        item["mem_mb"] = measured.get("mem_mb")
        item["alert"] = _process_alert(item, thresholds)

    alerts: List[Dict[str, Any]] = []
    for item in items:
        metric = item.get("alert")
        if not metric:
            continue
        if metric == "status":
            alerts.append({"pid": item["pid"], "name": item["name"], "metric": "status", "value": "stopped",
                           "threshold": "running", "level": "warn", "message": f"{item['name']} 未运行"})
            continue
        value = item["cpu_percent"] if metric == "cpu" else item["mem_mb"]
        limit = thresholds["cpu_percent"] if metric == "cpu" else thresholds["mem_mb"]
        unit = "%" if metric == "cpu" else " MB"
        note = f"（累计重启 {item['restarts']} 次，持续超限可能被内核自动重建）" if item["kind"] == "kernel" else ""
        alerts.append({
            "pid": item["pid"], "name": item["name"], "metric": metric, "value": value, "threshold": limit,
            "level": "crit" if value > limit * 1.5 else "warn",
            "message": f"{item['name']} {metric.upper()} 占用 {value}{unit}，超过阈值 {limit}{unit}{note}",
        })

    return {"processes": items, "thresholds": thresholds, "alerts": alerts, "count": len(items),
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "host": _platform.node()}


@app.get("/api/platform/processes")
async def platform_processes(cpu: Optional[float] = None, mem: Optional[float] = None,
                             user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return await run_in_threadpool(_process_snapshot, cpu, mem)


@app.get("/api/platform/processes/export")
async def platform_processes_export(format: str = "csv", cpu: Optional[float] = None, mem: Optional[float] = None,
                                    user: Dict[str, str] = Depends(current_user)) -> PlainTextResponse:
    snapshot = await run_in_threadpool(_process_snapshot, cpu, mem)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if format.lower() == "json":
        body = json.dumps(snapshot, ensure_ascii=False, indent=2)
        media, ext = "application/json", "json"
    else:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["pid", "name", "kind", "status", "cpu_percent", "mem_mb", "restarts", "ports"])
        for item in snapshot["processes"]:
            writer.writerow([item.get("pid"), item.get("name"), item.get("kind"),
                             item.get("status"), item.get("cpu_percent"), item.get("mem_mb"),
                             item.get("restarts"), "/".join(str(p) for p in item.get("ports") or [])])
        body = buf.getvalue()
        media, ext = "text/csv", "csv"
    return PlainTextResponse(body, media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="processes-{stamp}.{ext}"'})


@app.post("/api/platform/kernels/{name}/restart")
async def platform_kernel_restart(name: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if name not in ("knowledge", "orchestration"):
        raise fail("未知内核：仅支持 knowledge / orchestration", 404)
    result = await run_in_threadpool(restart_kernel, name)
    return {"ok": True, **result}


@app.post("/api/platform/processes/{pid}/kill")
async def platform_process_kill(pid: int, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    snapshot = await run_in_threadpool(_process_snapshot, None, None)
    target = next((it for it in snapshot["processes"] if it.get("pid") == pid), None)
    if target is None:
        raise fail("该 PID 不在产品相关进程白名单内，拒绝结束", 403)
    if pid == os.getpid():
        raise fail("禁止结束产品服务自身进程", 400)
    if not target.get("killable"):
        raise fail(f"{target['name']} 不允许在此结束", 400)
    try:
        os.kill(pid, signal.SIGTERM)
    except Exception as exc:  # noqa: BLE001
        raise fail(f"结束进程失败：{exc}", 500)
    return {"ok": True, "pid": pid, "name": target["name"]}


# ================================================================ 数据标注

ANNO_DIMENSIONS = [
    {"code": "D1", "name": "覆盖完备性", "hint": "该有的知识没有：问题在资料中无对应条款"},
    {"code": "D2", "name": "内容准确性", "hint": "写了的内容不对：与权威值不符"},
    {"code": "D3", "name": "一致性", "hint": "文档内或跨文档自相矛盾"},
    {"code": "D4", "name": "版本时效性", "hint": "非现行有效：作废版本仍被引用"},
    {"code": "D5", "name": "术语规范性", "hint": "术语不统一、缩略语未展开"},
    {"code": "D6", "name": "安全完备性", "hint": "安全警示缺失：操作步骤未带前置条件与禁止事项"},
    {"code": "D7", "name": "结构可检索性", "hint": "无标题层级 / 编号断裂 / 表格跨页错乱"},
    {"code": "D8", "name": "引用可追溯性", "hint": "命中片段无法定位到条款号与页码"},
]
ANNO_COMPLETENESS = [{"value": "complete", "label": "健全"}, {"value": "partial", "label": "部分缺失"},
                     {"value": "missing", "label": "缺失"}]
ANNO_COMPLIANCE = [{"value": "compliant", "label": "合规"}, {"value": "doubtful", "label": "存疑"},
                   {"value": "violation", "label": "不合规"}]


@app.get("/api/anno/schema")
async def anno_schema(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"defect_dimensions": ANNO_DIMENSIONS, "completeness": ANNO_COMPLETENESS,
            "compliance": ANNO_COMPLIANCE, "db": str(STORE.path)}


class AnnoTaskPayload(BaseModel):
    name: str
    dataset_id: str = ""
    note: str = ""


class AnnoSeedPayload(BaseModel):
    limit: int = 20
    dataset_id: str = ""


class AnnoItemPayload(BaseModel):
    status: str = "done"
    defect_dimensions: List[str] = Field(default_factory=list)
    severity: str = "none"
    completeness: str = ""
    compliance: str = ""
    comment: str = ""


@app.get("/api/anno/tasks")
async def anno_tasks(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"tasks": STORE.list_anno_tasks()}


@app.post("/api/anno/tasks")
async def anno_task_create(payload: AnnoTaskPayload,
                           user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    if not payload.name.strip():
        raise fail("任务名称不能为空")
    return {"task": STORE.create_anno_task(payload.name.strip(), payload.dataset_id, payload.note,
                                           user["username"])}


@app.delete("/api/anno/tasks/{task_id}")
async def anno_task_delete(task_id: str, user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    STORE.delete_anno_task(task_id)
    return {"ok": True}


@app.post("/api/anno/tasks/{task_id}/seed")
async def anno_task_seed(task_id: str, payload: AnnoSeedPayload,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    task = STORE.get_anno_task(task_id)
    if not task:
        raise fail("标注任务不存在", 404)
    dataset_id = payload.dataset_id or task["dataset_id"]
    if not dataset_id:
        raise fail("请先指定知识库")
    added = STORE.seed_anno_items(task_id, dataset_id, max(1, min(payload.limit, 500)))
    return {"added": added, **STORE.anno_progress(task_id)}


@app.get("/api/anno/tasks/{task_id}/items")
async def anno_items(task_id: str, status: str = "", limit: int = 50,
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"items": STORE.list_anno_items(task_id, status, limit), **STORE.anno_progress(task_id)}


@app.put("/api/anno/items/{item_id}")
async def anno_item_save(item_id: str, payload: AnnoItemPayload,
                         user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    labels = {"defect_dimensions": payload.defect_dimensions, "severity": payload.severity,
              "completeness": payload.completeness, "compliance": payload.compliance}
    STORE.save_anno_item(item_id, payload.status or "done", labels, payload.comment, user["username"])
    return {"ok": True, "labels": labels}


@app.get("/api/anno/tasks/{task_id}/stats")
async def anno_stats(task_id: str, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return STORE.anno_stats(task_id)


@app.get("/api/anno/tasks/{task_id}/export", response_class=PlainTextResponse)
async def anno_export(task_id: str, only_done: bool = True,
                      user: Dict[str, str] = Depends(current_user)) -> PlainTextResponse:
    lines = []
    for item in STORE.anno_export_rows(task_id, only_done):
        lines.append(json.dumps({"task_id": item["task_id"], "item_id": item["id"],
                                 "chunk_id": item["chunk_id"], "document_id": item["document_id"],
                                 "doc_name": item["doc_name"], "content": item["content"],
                                 "labels": item["labels"], "comment": item["comment"],
                                 "annotator": item["annotator"], "updated_at": item["updated_at"]},
                                ensure_ascii=False))
    return PlainTextResponse("\n".join(lines) + ("\n" if lines else ""), media_type="application/x-ndjson")


# ================================================================ 业务库查询（v2.0 五期）
# 自然语言 → 只读查询的安全实现：语义层精简推送、四道校验、独立只读账号、行数上限与超时、口径复述、审计。
# 口径与边界见 platform/product/bizquery.py 的模块说明与 docs/16 D67。

BIZ_DSN = ENV.get("BIZ_DB_DSN", bizquery.DEFAULT_DSN)
BIZ_MAX_ROWS = int(ENV.get("BIZ_QUERY_MAX_ROWS", str(bizquery.DEFAULT_MAX_ROWS)))
BIZ_TIMEOUT_MS = int(ENV.get("BIZ_QUERY_TIMEOUT_MS", str(bizquery.DEFAULT_TIMEOUT_MS)))


def _biz_max_rows() -> int:
    """业务库行数上限：env 是初始默认值，运行期以参数中心为准（ADR-D80，§2 第 11 条）。"""
    try:
        value = int(params.effective(STORE).get("resources.biz_max_rows") or 0)
    except Exception:  # noqa: BLE001 —— 参数读不出来不能把查询本身拦死
        value = 0
    return value or BIZ_MAX_ROWS
BIZ_SCHEMA_PATH = ENV.get("BIZ_SCHEMA_PATH", "")


def biz_schema() -> bizquery.Schema:
    """语义层（按文件 mtime 缓存，改 biz_schema.yml 即生效）。"""
    return bizquery.load_schema(BIZ_SCHEMA_PATH or None)


def biz_datasource_status() -> Dict[str, Any]:
    """业务库只读连通性：只看能不能以只读方式打开，不执行任何业务查询。"""
    try:
        info = bizquery.parse_dsn(BIZ_DSN)
    except Exception as exc:  # noqa: BLE001
        return {"kind": "unknown", "reachable": False, "detail": f"{type(exc).__name__}: {exc}"}
    if info["kind"] == "sqlite":
        path = Path(info["path"])
        if not path.exists():
            return {"kind": "sqlite", "target": str(path), "reachable": False,
                    "detail": "库文件不存在（演示库用 tools/make_demo_business_db.py 生成）"}
        try:
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            conn.execute("PRAGMA query_only=ON")
            conn.close()
            return {"kind": "sqlite", "target": str(path), "reachable": True, "detail": "以 mode=ro 只读方式可打开"}
        except Exception as exc:  # noqa: BLE001
            return {"kind": "sqlite", "target": str(path), "reachable": False, "detail": str(exc)}
    readonly_user = ENV.get("BIZ_DB_READONLY_USER", "")
    try:
        import pymysql
        raw = pymysql.connect(host=info["host"], port=info["port"], user=info["user"],
                              password=info["password"], database=info["database"], connect_timeout=5)
        raw.close()
        return {"kind": "mysql", "target": f"{info['host']}:{info['port']}/{info['database']}",
                "user": info["user"], "readonly_user": readonly_user,
                "reachable": True, "detail": "只读账号可连接"}
    except Exception as exc:  # noqa: BLE001
        return {"kind": "mysql", "target": f"{info['host']}:{info['port']}/{info['database']}",
                "user": info["user"], "readonly_user": readonly_user,
                "reachable": False, "detail": f"{type(exc).__name__}: {exc}"}


class BizQueryPayload(BaseModel):
    question: str = ""
    sql: str = ""
    role: str = Field(default="", description="仅管理员可用于试跑他人角色的权限边界")


class BizAskPayload(BaseModel):
    question: str


@app.get("/api/biz/schema")
async def biz_schema_view(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """语义层视图：表/字段语义、同义词、典型问题、白名单，以及当前角色的可查表范围。"""
    schema = biz_schema()
    role = user.get("role") or "user"
    return {
        "datasource": biz_datasource_status(),
        "limits": {"max_rows": BIZ_MAX_ROWS, "timeout_ms": BIZ_TIMEOUT_MS},
        "role": role,
        "allowed_tables": schema.allowed_tables(role),
        **schema.summary(),
    }


@app.get("/api/biz/samples")
async def biz_samples(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"samples": biz_schema().samples}


@app.post("/api/biz/query")
async def biz_query(payload: BizQueryPayload, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """执行一次业务库查询。

    给了 sql 就直接走四道校验 + 只读执行；没给则由对话模型按**精简表结构**生成候选语句。
    无论通过还是被拒，都落一条审计（stages/code 指明被哪道防线拦下）。
    """
    role = user.get("role") or "user"
    wanted = (payload.role or "").strip()
    if wanted and wanted != role:
        if role != "admin":
            raise fail("只有管理员可以指定查询角色", 403)
        role = wanted
    schema = biz_schema()
    chat = None if (payload.sql or "").strip() else (lambda messages: GATEWAY.chat(messages))
    result = await run_in_threadpool(
        bizquery.run, payload.question, role=role, sql=(payload.sql or "").strip() or None,
        schema=schema, dsn=BIZ_DSN, max_rows=_biz_max_rows(), timeout_ms=BIZ_TIMEOUT_MS,
        chat=chat, sink=STORE.log_biz_query, user=user["username"],
    )
    return result


@app.post("/api/biz/ask")
async def biz_ask(payload: BizAskPayload, user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """带意图确认的入口：判不是查库问题就明确交回知识库链路，不猜、不硬查。"""
    schema = biz_schema()
    result = await run_in_threadpool(
        bizquery.ask, payload.question, role=user.get("role") or "user",
        chat=lambda messages: GATEWAY.chat(messages), schema=schema, dsn=BIZ_DSN,
        max_rows=_biz_max_rows(), timeout_ms=BIZ_TIMEOUT_MS,
        sink=STORE.log_biz_query, user=user["username"],
    )
    return result


@app.get("/api/biz/logs")
async def biz_logs(limit: int = 50, only_rejected: bool = False,
                   user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """查询审计：原始问题、生成的语句、判定结果、返回行数与耗时（保留不少于 6 个月）。"""
    return {"logs": STORE.list_biz_query_logs(limit, only_rejected), "stats": STORE.biz_query_stats()}


# ================================================================ 图片/视频资产（ADR-D73）
# 只登记、只检索、不理解：不 OCR、不做画面语义、不抽帧、不转写。
# 契约字段由 eval_service/asset_index.py 的 Asset 唯一定义（docs/11 表 17），本段只做 HTTP 接入与落盘；
# 资产的**唯一**被检索途径是文本型元数据（名称 / 图注 / 标签 / 章节 / 图号 / 资料编号），
# 所以图注与标签的完整度直接决定召回 —— 未标注的资产在列表里单列出来提示补录。

def _asset_visible(level: str) -> bool:
    """密级判定统一走 D71 的秩比较，不在这里另写一套。"""
    return secret.visible(level, secret.current_limit())


def _asset_or_404(asset_id: str) -> Dict[str, Any]:
    row = STORE.get_asset(asset_id)
    if not row:
        raise fail("资产不存在", 404)
    # 越权与不存在回同一句话：不让人靠 404/403 的差别探出"有没有这个资产"
    if not _asset_visible(str(row.get("security") or secret.DEFAULT_DOC_LEVEL)):
        raise fail("资产不存在或无权查看", 404)
    return row


def _clean_name(name: str) -> str:
    """只取basename，挡住 `../` 这类目录穿越；文件重名由 assets.unique_name 处理。"""
    return Path(str(name or "")).name.strip() or "未命名资产"


class AssetPatchPayload(BaseModel):
    """补录元数据 / 关联片段 / 改密级。**只改传入的字段**，未传的保持原值。"""

    name: Optional[str] = None
    doc_no: Optional[str] = None
    doc_version: Optional[str] = None
    section: Optional[str] = None
    page: Optional[str] = None
    figure_no: Optional[str] = None
    chunk_id: Optional[str] = None
    caption: Optional[str] = None
    tags: Optional[str] = Field(default=None, description="逗号分隔的人工标签")
    security: Optional[str] = None


@app.post("/api/assets")
async def asset_register(
    file: UploadFile = File(...),
    name: str = Form(""),
    doc_no: str = Form(""),
    doc_version: str = Form(""),
    section: str = Form(""),
    page: str = Form(""),
    figure_no: str = Form(""),
    chunk_id: str = Form(""),
    caption: str = Form(""),
    tags: str = Form(""),
    security: str = Form(""),
    user: Dict[str, str] = Depends(current_admin),
) -> Dict[str, Any]:
    """登记一个图片或视频资产：格式与完整性校验 → 算指纹 → 落盘 → 生成缩略图 → 写资产台账。

    同一内容指纹重复登记**不写第二行**，直接回既有记录并标 `duplicated=true`（幂等键）。
    """
    original = _clean_name(file.filename or "")
    suffix = Path(original).suffix.lower()
    asset_type = assetlib.asset_type_of(suffix)
    if not asset_type:
        raise fail("不支持的资产格式：%s（支持 %s）" % (suffix or "无后缀",
                                                 "、".join(assetlib.allowed_suffixes())))
    if file.size is not None and file.size > assetlib.MAX_ASSET_BYTES:
        raise fail("资产超过 %d MB 上限" % (assetlib.MAX_ASSET_BYTES // (1024 * 1024)))
    content = await file.read()
    if not content:
        raise fail("资产内容为空")
    if len(content) > assetlib.MAX_ASSET_BYTES:
        raise fail("资产超过 %d MB 上限" % (assetlib.MAX_ASSET_BYTES // (1024 * 1024)))
    # 文件头 / 容器结构校验（V8.3 表 9：图片「格式校验」、视频「可播放性验证」）。
    # 只判结构不解码——挡住改后缀、半截文件与自相矛盾的容器（ADR-D73 边界不变）。
    ok, why = assetlib.verify_media(content, suffix)
    if not ok:
        raise fail("资产校验未通过：%s" % why)

    level = secret.parse_level(security)
    if security and not level:
        raise fail("密级必须是 公开 / 内部 / 秘密 / 机密")
    level = level or secret.DEFAULT_DOC_LEVEL

    target_chunk = (chunk_id or "").strip()
    if target_chunk and not STORE.get_chunk(target_chunk):
        raise fail("关联片段不存在：请先确认该切片已入库")

    fingerprint = assetlib.fingerprint_bytes(content)
    existing = STORE.get_asset_by_fingerprint(fingerprint)
    if existing:
        return {"asset": assetlib.public_view(
                    assetlib.row_to_asset(existing), has_file=bool(existing.get("stored_path"))),
                "duplicated": True,
                "message": "同一内容指纹已登记，未重复写入"}

    asset_id = assetlib.new_asset_id()
    stored = assetlib.unique_name(ASSETS_DIR, f"{asset_id}{suffix}")
    stored.write_bytes(content)
    thumb = assetlib.make_thumb(stored, ASSETS_DIR, asset_id)
    asset = assetlib.Asset(
        asset_id=asset_id, name=(name or "").strip() or original,
        asset_type=asset_type, suffix=suffix, size=len(content), fingerprint=fingerprint,
        doc_no=(doc_no or "").strip(), doc_version=(doc_version or "").strip(),
        section=(section or "").strip(), page=str(page or "").strip(),
        figure_no=(figure_no or "").strip(), chunk_id=target_chunk,
        caption=(caption or "").strip(),
        tags=[item.strip() for item in (tags or "").split(",") if item.strip()],
        thumb=thumb, security=level, path=str(stored),
    )
    row = STORE.add_asset(assetlib.asset_to_row(asset, uploaded_by=user["username"], at=now()))
    return {"asset": assetlib.public_view(assetlib.row_to_asset(row), has_file=True),
            "duplicated": False}


@app.get("/api/assets")
async def asset_list(keyword: str = "", asset_type: str = "", doc_no: str = "",
                     section: str = "", page: str = "", tags: str = "", chunk_id: str = "",
                     limit: int = 200,
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """按元数据检索资产台账（T4/T6 的可检索维度），并给出未标注清单提示补录。"""
    everything = [assetlib.row_to_asset(row) for row in STORE.list_assets()]
    visible = [item for item in everything if _asset_visible(item.security)]
    hits = assetlib.search(
        visible, keyword=keyword, asset_type=asset_type, doc_no=doc_no, section=section,
        page=page, chunk_id=chunk_id,
        tags=[item.strip() for item in (tags or "").split(",") if item.strip()])
    size = max(1, min(int(limit), 1000))
    return {
        "assets": [assetlib.public_view(item, has_file=bool(item.path)) for item in hits[:size]],
        "total": len(hits),
        "limit": size,
        "secret_limit": secret.current_limit(),
        "summary": assetlib.summarize(visible),
        "asset_types": ["image", "video"],
        "suffixes": assetlib.allowed_suffixes(),
    }


@app.patch("/api/assets/{asset_id}")
async def asset_patch(asset_id: str, payload: AssetPatchPayload,
                      user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """补录图注 / 标签 / 定位锚点，或把资产挂到某个切片上（关联片段 = `chunk_id`）。"""
    row = _asset_or_404(asset_id)
    updates: Dict[str, Any] = {}
    for name in ("name", "doc_no", "doc_version", "section", "page", "figure_no", "caption"):
        value = getattr(payload, name)
        if value is not None:
            updates[name] = value.strip()
    if payload.tags is not None:
        updates["tags"] = json.dumps(
            [item.strip() for item in payload.tags.split(",") if item.strip()], ensure_ascii=False)
    if payload.chunk_id is not None:
        target = payload.chunk_id.strip()
        if target and not STORE.get_chunk(target):
            raise fail("关联片段不存在：请先确认该切片已入库")
        updates["chunk_id"] = target
    if payload.security is not None:
        level = secret.parse_level(payload.security)
        if not level:
            raise fail("密级必须是 公开 / 内部 / 秘密 / 机密")
        updates["security"] = level
    updates["updated_at"] = now()
    updated = STORE.update_asset(asset_id, updates) or row
    return {"asset": assetlib.public_view(
        assetlib.row_to_asset(updated), has_file=bool(updated.get("stored_path")))}


@app.delete("/api/assets/{asset_id}")
async def asset_delete(asset_id: str,
                       user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """删除登记，并尽力清掉落盘文件与缩略图（文件不在资产目录内则不动）。"""
    row = STORE.get_asset(asset_id)
    if not row:
        raise fail("资产不存在", 404)
    STORE.delete_asset(asset_id)
    root = ASSETS_DIR.resolve()
    for raw in (row.get("stored_path") or "", row.get("thumb") or ""):
        try:
            path = Path(str(raw)).resolve()
            if raw and root in path.parents and path.is_file():
                path.unlink()
        except OSError:
            pass  # 文件删不掉不影响台账：下次补录会覆盖同 id 的缩略图
    return {"ok": True, "asset_id": asset_id}


@app.get("/api/assets/{asset_id}/thumb")
async def asset_thumb(asset_id: str, user: Dict[str, str] = Depends(current_user)):
    """缩略图：鉴权后读文件，**不把源文件绝对路径暴露给前端**。无缩略图（视频/PDF/生成失败）回 404。"""
    row = _asset_or_404(asset_id)
    raw = str(row.get("thumb") or "")
    if not raw:
        raise fail("该资产没有缩略图（视频不抽帧，界面上用占位图）", 404)
    path = Path(raw)
    if not path.is_file():
        raise fail("缩略图文件缺失", 404)
    media = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(str(path), media_type=media, headers={"Cache-Control": "private, max-age=600"})


# ================================================================ 编排工作台

#: DSL 节点类型 → 运行所需凭据角色（产品没有 per-app 密钥，凭据统一来自「模型提供商」配置）
APP_CREDENTIAL_ROLES = {
    "llm": "chat",
    "agent": "chat",
    "question-classifier": "chat",
    "parameter-extractor": "chat",
    "knowledge-retrieval": "embedding",
}


def _app_node_types(dsl: Any) -> List[str]:
    graph = ((dsl.get("workflow") or {}).get("graph") or {}) if isinstance(dsl, dict) else {}
    return [str((node.get("data") or {}).get("type") or "") for node in (graph.get("nodes") or [])]


def _app_credentials(dsl: Any) -> bool:
    """应用所需凭据是否齐备（门户据此显示「密钥已配置 / 缺少密钥」）。

    只按节点实际用到的东西判定：模型节点看统一模型配置、代码节点看统一沙箱地址。
    示例链「开始 → 提示词组装 → 结束」不依赖任何凭据，因此判定为就绪。
    """
    node_types = set(_app_node_types(dsl))
    for node_type, role in APP_CREDENTIAL_ROLES.items():
        if node_type in node_types:
            try:
                if not GATEWAY.resolve(role).get("base_url"):
                    return False
            except ModelError:
                return False
    if "code" in node_types and not ENV.get("CODE_EXEC_ENDPOINT"):
        return False
    return True


@app.get("/api/engine/health")
async def engine_health(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"gateway": "ok", "kernels": await run_in_threadpool(kernel_health)}


@app.get("/api/orchestration/apps")
async def orchestration_apps(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """应用列表：管理端看全部（含草稿），用户端只看已发布且角色命中。

    用户端不调 inspect 内核（每个应用都要起一次子进程，列表会明显变慢），
    只回应用自身字段；能否运行由 /run 端点再校验一次。
    """
    is_admin = user.get("role") in ("admin", "auditor")
    workflows = STORE.list_workflows() if is_admin else STORE.visible_workflows(user.get("role") or "user")
    apps = []
    for workflow in workflows:
        if is_admin:
            info = inspect_workflow(workflow["dsl_parsed"])
            load_status = info.get("load_status") or "unknown"
        else:
            info = {}
            load_status = workflow["status"]
        apps.append({"id": workflow["id"], "name": workflow["name"], "mode": workflow["mode"],
                     "status": load_status,
                     "publish_status": workflow["status"],
                     "roles": workflow["roles"],
                     "config": {"dataset_ids": workflow["config"].get("dataset_ids") or [],
                                "greeting": workflow["config"].get("greeting") or "",
                                "has_prompt": bool(workflow["config"].get("system_prompt"))},
                     "description": workflow.get("note") or "",
                     "updated_at": workflow["updated_at"],
                     "has_api_key": _app_credentials(workflow["dsl_parsed"]),
                     "nodes": info.get("node_count"), "edges": info.get("edge_count")})
    return {"apps": apps}


def _app_visible(workflow: Dict[str, Any], role: str) -> bool:
    """用户端可见性：已发布 + 角色命中（roles 空 = 不限角色）。"""
    if (workflow.get("status") or "published") != "published":
        return False
    roles = workflow.get("roles") or []
    return not roles or role in roles


@app.get("/api/orchestration/apps/{app_id}")
async def orchestration_app_detail(app_id: str,
                                   user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    workflow = STORE.get_workflow(app_id)
    if not workflow:
        raise fail("工作流不存在", 404)
    if user.get("role") not in ("admin", "auditor") and not _app_visible(workflow, user.get("role") or "user"):
        raise fail("该应用未发布或未对当前账号开放", 403)
    graph = _flow_graph(workflow["dsl_parsed"])
    return {"app": {"id": workflow["id"], "name": workflow["name"], "mode": workflow["mode"],
                    "status": workflow["status"], "publish_status": workflow["status"],
                    "roles": workflow["roles"],
                    "config": workflow["config"],
                    "description": workflow.get("note") or "",
                    "updated_at": workflow["updated_at"],
                    "has_api_key": _app_credentials(workflow["dsl_parsed"]),
                    "nodes": len(graph["nodes"]), "edges": len(graph["edges"])},
            "dsl": workflow["dsl_parsed"],
            **graph}


@app.get("/api/orchestration/apps/{app_id}/graph")
async def orchestration_app_graph(app_id: str,
                                  user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    workflow = STORE.get_workflow(app_id)
    if not workflow:
        raise fail("工作流不存在", 404)
    return _flow_graph(workflow["dsl_parsed"])


def _flow_graph(dsl: Dict[str, Any]) -> Dict[str, Any]:
    graph = ((dsl.get("workflow") or {}).get("graph") or {}) if isinstance(dsl, dict) else {}
    raw_nodes = graph.get("nodes") or []
    raw_edges = graph.get("edges") or []
    nodes = []
    for index, node in enumerate(raw_nodes):
        data = node.get("data") or {}
        nodes.append({"id": node.get("id") or f"node{index}", "type": data.get("type") or "custom",
                      "category": data.get("type") or "",
                      "title": data.get("title") or data.get("type") or "",
                      "desc": (data.get("desc") or data.get("template") or "")[:120],
                      "x": float(((node.get("position") or {}).get("x")) or 120 + index * 220),
                      "y": float(((node.get("position") or {}).get("y")) or 120)})
    edges = [{"id": edge.get("id") or f"e{index}", "source": edge.get("source"),
              "target": edge.get("target"), "label": ""} for index, edge in enumerate(raw_edges)]
    start = next((node for node in raw_nodes if (node.get("data") or {}).get("type") == "start"), None)
    variables = []
    for item in ((start or {}).get("data") or {}).get("variables") or []:
        variables.append({"variable": item.get("variable"), "label": item.get("label") or item.get("variable"),
                          "type": item.get("type") or "text-input", "required": bool(item.get("required")),
                          "default": item.get("default")})
    return {"nodes": nodes, "edges": edges, "variables": variables}


@app.get("/api/orchestration/apps/{app_id}/runs")
async def orchestration_app_runs(app_id: str,
                                 user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    runs = []
    for item in STORE.list_runs(app_id):
        runs.append({"id": item["id"], "status": item["status"], "triggered_from": "portal",
                     "created_at": item["created_at"], "elapsed_time": item["elapsed_ms"] / 1000.0,
                     "total_tokens": 0, "error": item.get("error") or "",
                     "inputs": item.get("inputs") or {}, "outputs": item.get("outputs") or {},
                     "events": item.get("events") or []})
    return {"runs": runs}


class RunPayload(BaseModel):
    inputs: Dict[str, Any] = Field(default_factory=dict)


@app.post("/api/orchestration/apps/{app_id}/run")
async def orchestration_app_run(app_id: str, payload: RunPayload,
                                user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    workflow = STORE.get_workflow(app_id)
    if not workflow:
        raise fail("工作流不存在", 404)
    if user.get("role") not in ("admin", "auditor") and not _app_visible(workflow, user.get("role") or "user"):
        raise fail("该应用未发布或未对当前账号开放", 403)
    record = await run_in_threadpool(run_workflow, STORE, workflow, payload.inputs)
    return {"status": record["status"], "http_status": 200,
            "elapsed_time": record["elapsed_ms"] / 1000.0, "total_tokens": 0,
            "outputs": record["outputs"], "error": record.get("error") or "",
            "events": record.get("events") or []}


class PublishPayload(BaseModel):
    status: str = "published"


@app.post("/api/orchestration/apps/{app_id}/publish")
async def orchestration_app_publish(app_id: str, payload: PublishPayload,
                                    user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """发布 / 停用应用：用户端只显示已发布、且角色命中的应用（ADR-D78）。"""
    workflow = STORE.get_workflow(app_id)
    if not workflow:
        raise fail("工作流不存在", 404)
    status = (payload.status or "").strip().lower()
    if status not in ("published", "draft"):
        raise fail("状态只能是 published（已发布）或 draft（草稿）", 422)
    updated = STORE.set_workflow_status(app_id, status)
    return {"app": {"id": updated["id"], "name": updated["name"], "status": updated["status"],
                    "publish_status": updated["status"], "roles": updated["roles"]}}


class WorkflowPayload(BaseModel):
    name: str
    mode: str = "workflow"
    dsl: Any = None
    note: str = ""
    workflow_id: str = ""
    status: str = ""
    roles: Optional[List[str]] = None
    config: Optional[Dict[str, Any]] = None



def _normalize_mode(mode: str) -> str:
    """graphon 只执行 workflow / advanced-chat；「对话流」统一归一为 advanced-chat。"""
    mode = (mode or "").strip() or "workflow"
    return "advanced-chat" if mode == "chat" else mode


APP_ROLES = ("admin", "auditor", "user")


def _clean_app_meta(payload: "WorkflowPayload") -> Dict[str, Any]:
    """收紧应用发布字段：角色只认三个内置角色，config 只留三类已知键。"""
    meta: Dict[str, Any] = {}
    status = (payload.status or "").strip().lower()
    if status in ("draft", "published"):
        meta["status"] = status
    if payload.roles is not None:
        roles: List[str] = []
        for role in payload.roles:
            role = str(role or "").strip()
            if role in APP_ROLES and role not in roles:
                roles.append(role)
        meta["roles"] = roles
    if payload.config is not None:
        config = payload.config if isinstance(payload.config, dict) else {}
        dataset_ids = config.get("dataset_ids")
        if not isinstance(dataset_ids, list):
            dataset_ids = []
        meta["config"] = {
            "dataset_ids": [str(item) for item in dataset_ids if str(item or "").strip()][:50],
            "system_prompt": str(config.get("system_prompt") or "")[:4000],
            "greeting": str(config.get("greeting") or "")[:300],
        }
    return meta


@app.post("/api/orchestration/workflows")
async def orchestration_workflow_save(payload: WorkflowPayload,
                                      user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    name = payload.name or "未命名工作流"
    mode = _normalize_mode(payload.mode)
    dsl = payload.dsl if payload.dsl is not None else skeleton_dsl(mode, name)
    text = dsl if isinstance(dsl, str) else json.dumps(dsl, ensure_ascii=False)
    meta = _clean_app_meta(payload)
    if not payload.workflow_id:
        # 新建默认草稿：没点「发布」之前用户端看不到，避免建到一半就被业务用户使用
        meta.setdefault("status", "draft")
    return {"workflow": STORE.save_workflow(
        name, text, mode=mode, note=payload.note, workflow_id=payload.workflow_id,
        status=meta.get("status"), roles=meta.get("roles"), config=meta.get("config"))}


class ImportPayload(BaseModel):
    name: str = ""
    note: str = ""
    content: str = ""
    mode: str = ""


@app.post("/api/orchestration/workflows/import")
async def orchestration_workflow_import(payload: ImportPayload,
                                        user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """导入外部 Dify DSL（.yml/.yaml/.json）：解析 → 严格校验 → 通过才落库。

    严格版口径（甲方 2026-09-28 确认）：yaml 解析 + graphon inspect 必须可加载且含节点，
    否则直接报错、**不落库**（不在应用列表里留半成品）。YAML 解析由编排内核代劳（带 PyYAML）。
    """
    content = (payload.content or "").strip()
    if not content:
        raise fail("请提供 DSL 内容：上传 .yml/.yaml/.json 文件，或直接粘贴文本", 400)
    try:
        parsed = await run_in_threadpool(parse_dsl, content)
    except ValueError as exc:
        raise fail(f"DSL 解析失败，已拒收（未落库）：{exc}", 400)
    dsl_obj = parsed.get("dsl")
    if not isinstance(dsl_obj, dict):
        raise fail("DSL 顶层必须是映射对象（key: value），已拒收（未落库）", 400)
    kind = str(parsed.get("kind") or "")
    if kind != "app":
        raise fail(f"仅支持 Dify 应用 DSL（kind: app），收到 kind={kind or '空'}，已拒收（未落库）", 422)
    mode = _normalize_mode(payload.mode or str(parsed.get("mode") or ""))
    info = await run_in_threadpool(inspect_workflow, dsl_obj)
    if str(info.get("load_status") or "").strip().lower() != "loadable":
        raise fail(f"DSL 校验未通过，已拒收（未落库）：{info.get('reason') or '结构不可加载'}", 422)
    if int(info.get("node_count") or 0) <= 0:
        raise fail("DSL 校验未通过，已拒收（未落库）：图中没有可执行节点", 422)
    app = dsl_obj.get("app") or {}
    name = (payload.name or "").strip() or str(app.get("name") or "").strip() or "导入工作流"
    note = (payload.note or "").strip() or str(app.get("description") or "").strip()
    workflow = STORE.save_workflow(name, json.dumps(dsl_obj, ensure_ascii=False),
                                   mode=mode, note=note)
    return {"workflow": workflow,
            "inspect": {"load_status": info.get("load_status"), "kind": info.get("kind"),
                        "mode": mode, "node_count": info.get("node_count"),
                        "edge_count": info.get("edge_count")}}


@app.delete("/api/orchestration/workflows/{workflow_id}")
async def orchestration_workflow_delete(workflow_id: str,
                                        user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    STORE.delete_workflow(workflow_id)
    return {"ok": True}


# ================================================================ 质量治理

@app.get("/api/gov/summary")
async def gov_summary(period: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """治理看板汇总。`period` 与 `/api/eval/summary` 同一套换算（ADR-D85），同周期必须同数。"""
    try:
        return _gov_summary(period or None)
    except ValueError as exc:
        raise fail(str(exc), 400) from exc


@app.get("/api/gov/scorecard")
async def gov_scorecard(period: str = "", user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """文档质量记分卡。带 `period` 时探针只算该周期内被引用的问答（探针变少可能全是「—」，这是如实结果）。"""
    try:
        rows = _gov_rows(evalstats.filter_messages(STORE.assistant_eval_rows(), period or None))
    except ValueError as exc:
        raise fail(str(exc), 400) from exc
    return {"rows": rows, "metric_source": evalstats.METRIC_SOURCE,
            "min_samples": evalstats.MIN_SAMPLES,
            "object": "DQI = 100 × (1 − min(1, Σ(权重×缺陷数) / 探针数))，权重 P0=5 / P1=2 / P2=1"}


@app.get("/api/gov/gates")
async def gov_gates(user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """发布卡点：最近一次评估快照 + 历史 + 证据来源状态（ADR-D86）。

    **只读快照，不现场重算**。七条卡点里的「黄金集回归」要跑 12 条问答、「资料入库门禁」
    要扫 6 份资料，产品进程跑不了也不该跑；评估由 `python eval_service\\cli.py gates`
    在发布流程里跑完落库（`release_gate_runs`），这里只负责把结论与证据时间露出来。
    """
    return gates_api.overview()


class GateEvaluatePayload(BaseModel):
    """重新评估：只读已有证据重算七条，不跑回归、不扫语料。"""

    baseline_gap: Optional[float] = None
    note: Optional[str] = None


@app.post("/api/gov/gates/evaluate")
async def gov_gates_evaluate(payload: Optional[GateEvaluatePayload] = Body(None),
                             user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    data = payload or GateEvaluatePayload()
    if data.baseline_gap is not None and not (0 <= data.baseline_gap <= 1):
        raise fail("baseline_gap 必须是 0~1 之间的比例（0.133 表示 13.3%）", 400)
    try:
        return gates_api.evaluate(baseline_gap=data.baseline_gap, note=data.note)
    except ValueError as exc:
        raise fail(str(exc), 400) from exc


class GateSignoffPayload(BaseModel):
    """人工抽样签核（第七条卡点，报告要求人工确认，系统不代劳）。"""

    sample_size: int
    conclusion: str
    reviewer: str
    note: Optional[str] = None


@app.post("/api/gov/gates/signoff")
async def gov_gates_signoff(payload: GateSignoffPayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    try:
        return gates_api.signoff(payload.sample_size, payload.conclusion,
                                 payload.reviewer, payload.note)
    except ValueError as exc:
        raise fail(str(exc), 400) from exc


class ProbeGeneratePayload(BaseModel):
    """生成覆盖探针：可限定数据集或点名资料，缺省全库（ADR-D87）。"""

    dataset_id: Optional[str] = None
    document_ids: Optional[List[str]] = None
    min_masters: Optional[int] = None


@app.get("/api/gov/probes")
async def gov_probes(dataset_id: str = "",
                     user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """覆盖探针总览：每份资料的条款数 / 已探针条款 / 覆盖率 / 三条硬约束状态。

    **探针问句由 `eval_service.probe` 生成**，这里只做 `chunk → Clause` 适配与统计；
    「无条款号」的资料会显式标 `no_clause`（需重解析），不给「覆盖率 0%」。
    """
    return probes_api.overview(STORE, dataset_id=dataset_id)


@app.post("/api/gov/probes/generate")
async def gov_probes_generate(payload: Optional[ProbeGeneratePayload] = Body(None),
                              user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    """为资料生成探针（整份替换）。只读切片、不调模型，能在请求里跑完。"""
    data = payload or ProbeGeneratePayload()
    if data.min_masters is not None and not (1 <= data.min_masters <= 100):
        raise fail("min_masters 必须在 1~100 之间（默认 8）", 400)
    try:
        return probes_api.generate(
            STORE,
            dataset_id=str(data.dataset_id or ""),
            document_ids=data.document_ids,
            min_masters=int(data.min_masters or probes_api.MIN_MASTERS),
            operator=str(user.get("username") or ""),
        )
    except ValueError as exc:
        raise fail(str(exc), 400) from exc


@app.get("/api/gov/probes/{document_id}")
async def gov_probe_detail(document_id: str, category: str = "",
                           include_variants: bool = True, limit: int = 500,
                           user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    """一份资料的探针清单（含覆盖率、类别分布、三条硬约束的当场结论）。"""
    try:
        return probes_api.detail(STORE, document_id, category=category,
                                 include_variants=include_variants,
                                 limit=max(1, min(int(limit), 2000)))
    except ValueError as exc:
        raise fail(str(exc), 404) from exc


@app.get("/api/gov/defects")
async def gov_defects(blame: str = "", status: str = "",
                      user: Dict[str, str] = Depends(current_user)) -> Dict[str, Any]:
    return {"defects": _gov_defects()}


class DefectStatusPayload(BaseModel):
    status: str
    owner: str = ""
    due_date: str = ""


@app.post("/api/gov/defects/{defect_id}/status")
async def gov_defect_status(defect_id: str, payload: DefectStatusPayload,
                            user: Dict[str, str] = Depends(current_admin)) -> Dict[str, Any]:
    status = payload.status or "待整改"
    STORE.upsert_defect_state(defect_id, status, payload.owner, payload.due_date)
    return {"defect_id": defect_id, "status": status, "owner": payload.owner,
            "due_date": payload.due_date}


def _gov_defects() -> List[Dict[str, Any]]:
    """缺陷整改单：来源 = 覆盖缺口（D1）+ 人工标注（严重度 P0/P1/P2）。

    整改处置（状态/责任单位/期限）以 defect_states 表为准，未登记时回落到来源默认值。
    """
    states = STORE.defect_states()
    # 覆盖缺口是按知识库登记的，没有具体文档：用知识库名代替原始 id 展示
    dataset_names = {item["id"]: item["name"] for item in STORE.list_datasets()}
    out: List[Dict[str, Any]] = []
    for gap in STORE.list_gaps():
        dataset_id = gap.get("dataset_id") or ""
        blame = gap.get("blame") or "文档"
        out.append({
            "defect_id": gap["id"],
            # 系统侧缺陷（资料有、规则链抽不出）优先级高于资料补齐：不补规则会一直错
            "severity": "P0" if blame == "系统" else "P1",
            "doc_no": (dataset_names.get(dataset_id) or ("（知识库已删除）" if dataset_id else ""))[:40],
            "doc_version": "",
            "defect_label": ("规则抽取：" if blame == "系统" else "覆盖缺口：")
                            + "、".join(gap.get("keywords") or [])[:60],
            "blame": blame,
            "occurrences": int(gap.get("occurrences") or 1),
            "question": gap.get("last_question") or gap.get("question") or "",
            "action": gap.get("suggestion") or "补充对应条款后重新入库",
            "status": gap.get("status") or "待整改",
            "owner": gap.get("owner") or "",
            "due_date": "",
            "task": ("规则/抽取能力缺陷（规则链未抽出条目，已回落大模型）" if blame == "系统"
                     else "覆盖缺口（问答未命中自动登记）"),
            "completeness": "missing",
            "compliance": "",
            "dataset_id": dataset_id,
        })
    for task in STORE.list_anno_tasks():
        for item in STORE.list_anno_items(task["id"], status="done", limit=1000):
            labels = item["labels"] or {}
            severity = labels.get("severity") or "none"
            dims = labels.get("defect_dimensions") or []
            if severity == "none" and not dims:
                continue
            out.append({
                "defect_id": item["id"],
                "severity": severity if severity != "none" else "P2",
                "doc_no": (item.get("doc_name") or "")[:60],
                "doc_version": "",
                "defect_label": "、".join(dims) or "标注缺陷",
                "blame": "文档",
                "occurrences": 1,
                "question": "",
                "action": item.get("comment") or "按标注意见整改并复核",
                "status": "待整改",
                "owner": item.get("annotator") or "",
                "due_date": "",
                "task": task["name"],
                "completeness": labels.get("completeness") or "",
                "compliance": labels.get("compliance") or "",
                # 归属到具体资料：有 document_id 就按 id 认（跨库同名不会被记两遍），
                # 否则退回「库 + 文档名」。缺这两个字段的老数据只能按名字匹配。
                "document_id": item.get("document_id") or "",
                "dataset_id": item.get("dataset_id") or "",
            })
    for item in out:
        state = states.get(item["defect_id"])
        if state:
            item["status"] = state["status"]
            if state["owner"]:
                item["owner"] = state["owner"]
            item["due_date"] = state["due_date"]
    return out


def _defect_on_document(item: Dict[str, Any], document: Dict[str, Any], dataset_id: str) -> bool:
    """一条缺陷是否属于这份资料。

    优先按 `document_id` 认（人工标注条目带 id）：同名文档分布在不同知识库时，
    按名字匹配会把一条缺陷同时记到两份资料上，两份 DQI 一起被拉低。
    没有 id 的老数据退回「库 + 文档名」；再没有库就只有文档名（最弱，但历史数据只能这样）。
    """
    doc_id = str(item.get("document_id") or "").strip()
    if doc_id:
        return doc_id == document["id"]
    if item.get("doc_no") != document["name"][:60]:
        return False
    owner = str(item.get("dataset_id") or "").strip()
    return (not owner) or owner == dataset_id


def _gov_rows(messages: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """文档质量记分卡（DQI 口径 = docs/10 §6，算法在 `eval_service.metrics`，ADR-D84）。

    三个口径必须守住，否则记分卡会说谎：
      * **探针 = 引用该资料的已判分问答条数**（从 `messages.resources` 的 `document_id` 归集，
        缺 id 时按文档名兜底）。此前把缺陷条数当探针、把切片数当分母，
        `DQI = 100×(1−缺陷数/切片数)` 在 4000 片的资料上几乎扣不动分（实测恒 100.0），
        反而奖励「切得细」，与报告 3.13.2 的 DQI 完全不是一回事；
      * 未取样（probes < MIN_SAMPLES）时 DQI 不适用，返回 None 由前端显示「—」，
        不能拿「零缺陷」冒充「质量满分」；
      * 探针只算**已判分**的问答：没打分的那条既不能算命中也算不了缺陷，进分母只会稀释。
    跨库同名文档按「库名 / 文档名」消歧，避免两行同一个资料编号。
    """
    messages = STORE.assistant_eval_rows() if messages is None else messages
    probes_index = evalstats.doc_stats(messages)
    defects = _gov_defects()
    raw: List[Dict[str, Any]] = []
    for dataset in STORE.list_datasets():
        for document in STORE.list_documents(dataset["id"]):
            related = [item for item in defects
                       if _defect_on_document(item, document, dataset["id"])]
            p0 = sum(1 for item in related if item["severity"] == "P0")
            p1 = sum(1 for item in related if item["severity"] == "P1")
            p2 = sum(1 for item in related if item["severity"] == "P2")
            stat = (probes_index.get(document["id"]) or probes_index.get(document["name"])
                    or {"probes": 0, "csi_mean": None})
            probes = int(stat.get("probes") or 0)
            formula = evalstats.dqi_from_counts(p0, p1, p2, probes)
            lo, hi = evalstats.wilson_interval(p0 + p1 + p2, probes)
            raw.append({
                "dataset_name": dataset["name"],
                "doc_no": (document["meta_fields"] or {}).get("doc_no") or document["name"][:40],
                "name": document["name"], "version": (document["meta_fields"] or {}).get("version") or "",
                "probes": probes,
                "csi_mean": stat.get("csi_mean"),
                "clause_total": document["chunk_count"], "p0": p0, "p1": p1, "p2": p2,
                "density": evalstats.defect_density(p0, p1, p2, probes),
                "dqi": formula,
                "ci95": ([round(lo, 3), round(hi, 3)] if lo is not None else None),
                "sample_ok": probes >= evalstats.MIN_SAMPLES,
                "top_defect": related[0]["defect_label"] if related else "",
            })
    # 编号去重分两步：同一库内重复上传的同名文档加 #2/#3；跨库同名再带库名。
    # 只做跨库消歧时，产品自检库里两篇 06_开发计划.docx 仍会同号，前端 key 冲突、表格错乱。
    same_ds: Dict[Any, int] = {}
    for row in raw:
        key = (row["dataset_name"], row["doc_no"])
        same_ds[key] = same_ds.get(key, 0) + 1
        if same_ds[key] > 1:
            row["doc_no"] = row["doc_no"] + " #" + str(same_ds[key])
    seen: Dict[str, int] = {}
    for row in raw:
        seen[row["doc_no"]] = seen.get(row["doc_no"], 0) + 1
    for row in raw:
        if seen.get(row["doc_no"], 0) > 1:
            row["doc_no"] = row["doc_no"] + "（" + row["dataset_name"] + "）"
    return raw


def _gov_summary(period: Optional[str] = None) -> Dict[str, Any]:
    defects = _gov_defects()
    # 评价侧的数字与 `/api/eval/summary` 同源（ADR-D84）：一次取数、一份汇总，两边不可能对不上。
    messages = evalstats.filter_messages(STORE.assistant_eval_rows(), period)
    stats = evalstats.summary(messages, period)
    return {
        # 「已提交评价条数」按可算 CSI 的口径给，并另附总条数与未命中条数——
        # 回执条数（receipts）只代表用户点过「有用/没用」，不是评价样本。
        "evaluations": stats["scored"],
        "evaluations_total": stats["total"],
        "evaluations_no_hit": stats["no_hit"],
        "evaluations_unjudged": stats["unjudged"],
        "csi_mean": (stats.get("csi") or {}).get("mean"),
        "csi": stats.get("csi"),
        "verdict_distribution": stats.get("verdict_distribution"),
        "verdict_ratio": stats.get("verdict_ratio"),
        "badcase_rate": stats.get("badcase_rate"),
        "pass_rate_35": stats.get("pass_rate_35"),
        "metric_source": evalstats.METRIC_SOURCE,
        # 日报告警线（ADR-D85）：与 `/api/eval/summary` 同一份 `alerts`，不另算
        "alerts": stats.get("alerts"),
        "alert_summary": stats.get("alert_summary"),
        "period": stats.get("period"),
        "period_start": stats.get("period_start"),
        "defects": {"doc": sum(1 for item in defects if item["blame"] == "文档"),
                    "corpus": sum(1 for item in defects if item["blame"] == "语料"),
                    "system": sum(1 for item in defects if item["blame"] == "系统")},
        # 闭环率 = 已关闭 / 缺陷总数（分母剔除已驳回）。判据是「已整改并关闭」，
        # 不是「有人点过按钮」——数字直接来自 defect_states，不做装饰。
        "closure_rate": _gov_closure_rate(defects),
        "doc_feedback": STORE.doc_feedback_summary(),
        "scorecard": _gov_rows(messages),
    }


def _gov_closure_rate(defects: List[Dict[str, Any]]) -> float:
    """闭环率：已关闭缺陷数 / 缺陷总数（剔除已驳回；无缺陷时为 0.0）。"""
    considered = [item for item in defects if str(item.get("status") or "") != "已驳回"]
    if not considered:
        return 0.0
    closed = sum(1 for item in considered if str(item.get("status") or "") in ("已关闭", "closed"))
    return round(closed / len(considered), 4)


# ================================================================ 静态前端

DIST = Path(ENV.get("PORTAL_DIST", r"D:\llm-stack\src\portal\web-modao\equipment-portal.vue\dist"))


class PortalFiles(StaticFiles):
    """门户静态资源：index.html 每次回源校验，带内容哈希的 assets 才可长缓存。

    不设缓存头时浏览器按启发式规则长期复用 index.html —— 前端已经重建、
    用户却一直看到旧包（2026-09-28 实际踩到：页面还停在旧版图例与旧提示文案）。
    """

    async def get_response(self, path: str, scope):  # type: ignore[override]
        response = await super().get_response(path, scope)
        # 用请求路径判断，而不是 StaticFiles 解析后的 path（"/" 会解析成 index.html，语义丢失）
        request_path = str(scope.get("path") or "").lower()
        tail = request_path.rsplit("/", 1)[-1]
        if tail == "" or tail.endswith(".html") or "." not in tail:
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        else:
            # dist 里的 js/css 都带内容哈希，可放心长期缓存
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


if DIST.exists():
    app.mount("/", PortalFiles(directory=str(DIST), html=True), name="portal")


@app.on_event("startup")
async def _startup() -> None:
    # 明文口令告警（ADR-D93）：只提示、**不擅自改写配置文件**——改文件要处理并发、权限与回滚，
    # 静默改配置比不改更危险（现场会以为「已经加密了」，实际文件里还是明文）。
    plain = plaintext_accounts(ENV.get("PRODUCT_USERS", ""))
    if plain:
        print(f"[auth] 检测到 {len(plain)} 个账号仍用明文口令（{'、'.join(plain)}）："
              f"请用 tools/hash_password.py 生成哈希后替换 PRODUCT_USERS 中对应字段")
    # 两个内核按需常驻：启动时在后台线程预拉起，避免首次调用才出现进程，同时不阻塞 uvicorn 启动
    threading.Thread(target=warmup_kernels, daemon=True, name="kernel-warmup").start()
    # 图库同理：没起就拉起，起不来也不影响主服务（图页自动回落 SQLite 只读图）
    threading.Thread(target=_ensure_graph_service, daemon=True, name="graph-boot").start()


@app.on_event("shutdown")
async def _shutdown() -> None:
    stop_kernels()
