# -*- coding: utf-8 -*-
r"""v2.0 二期自检：模型接口本地化 + 出站白名单（对应 docs/19 §4 二期验收）。

四节，可单跑也可全跑：
  1. --keys    三类模型配置就位：`MODEL_*_BASE_URL` + 模型名齐备（对话 / 嵌入 / 重排）
  2. --egress  出站白名单：除三个模型端点外，只允许回环（本机服务）；公网地址即失败
  3. --align   配置模板逐键对齐：equipment.env ↔ equipment.d3000.env.template（56 键）
  4. --switch  切换验证：本地起 OpenAI 兼容桩，**只改 MODEL_*_BASE_URL**，
               验三类调用全部命中桩；同时记录全部出站目标，断言无公网连接
               （= 断网后除模型外无外呼）。需要 httpx，用产品 venv 跑。

用法：
    python tools/check_model_offline.py                  # 四节全跑（--switch 缺依赖时自动跳过）
    python tools/check_model_offline.py --keys --egress  # 只跑静态两节（纯标准库）

产品 venv（含 httpx）：
    & "D:\llm-stack\src\portal\bff\.venv\Scripts\python.exe" tools\check_model_offline.py
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import socket
import sys
import threading
import warnings
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / "platform" / "config" / "equipment.env"
TPL_FILE = ROOT / "platform" / "config" / "equipment.d3000.env.template"

# Windows 控制台默认 GBK，中文与箭头符号会直接抛 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

#: 基线键数（docs/16 D54 / D64 / D93 / D97）：两文件必须逐键对齐且同为 62 键。
#: 70 → 62 是凭据拆分（D97）把 8 个 KEY/SECRET/USERS 键移到 secrets.env。
#: 56 → 61 是 v2.0 五期（业务库只读查询）加的 5 个 BIZ_* 键（docs/16 D67）。
#: 61 → 62 是密级过滤（docs/16 D71）加的 PRODUCT_USER_SECRETS。
#: 62 → 66 是系统管理四件套（D82 审计保留期 / D83 备份六键）。
#: 66 → 68 是发布卡点（D86）加的 EVAL_DB_PATH / EVAL_OUT_DIR。
#: 68 → 69 是审计按日归档（D88）加的 AUDIT_ARCHIVE_DIR；69 → 70 是凭据加固（D93）
#: 加的 PRODUCT_SECRET_REQUIRED（弱密钥/缺失时拒绝启动）。增键须同步改文档。
BASELINE_KEYS = 62

#: 三类模型角色 → 配置前缀（与 platform/product/embedder.py 的 ROLES 同口径）
ROLES = {"chat": "MODEL_CHAT", "embedding": "MODEL_EMBEDDING", "rerank": "MODEL_RERANK"}

#: 出站白名单：允许出现的公网 host（模型端点除外）。目前为空——公网只允许模型。
PUBLIC_ALLOWED: set[str] = set()

#: XML 命名空间标识，**不是网络端点**：只作为字符串写进 OOXML / SVG 的 xmlns 属性，
#: 不会被请求（httpx 也不会去解析它）。自检要手工生成最小 xlsx/pptx 夹具，必然带这些串；
#: 若按「公网目标」判违规，就是扫描器的误报。这里单列豁免并**写进 exemptions**（输出可见），
#: 不放宽任何真实出站：凡不属于这三个前缀的 host 仍然判违规。
NAMESPACE_HOSTS = {"schemas.openxmlformats.org", "www.w3.org", "purl.org"}

#: 回环与保留地址写法（本机服务不算外呼）
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "host.docker.internal"}
URL_RE = re.compile(r"https?://[^\s\"'`,;)\]}>]+")
KEY_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=")
#: 模型调用路径字面量只允许出现在唯一出口 embedder.py（rerank_server.py 是服务端实现，不是调用方）
MODEL_PATH_LITERALS = ("/chat/completions", "/embeddings", "/rerank")
GATEWAY_FILE = "platform/product/embedder.py"
SERVER_IMPL_FILE = "platform/rerank_server.py"
#: 离线自检的 mock 网关（ADR-D89）：与 rerank_server 同理，它是**服务端实现**（被调用方），
#: 实现 /chat/completions、/embeddings、/rerank 正是它的职责，故路径字面量出现在这里不是旁路。
#: 放行的前提由第 17 节「产品代码不得引用 mock」守住——mock 只许被 tools/ 下的门禁入口加载，
#: 一旦被 platform/ 引用，就说明假模型混进了产品链路，那条断言会当场变红。
MOCK_SERVER_FILE = "tools/mock_model_gateway.py"

#: 标定/自检工具：必须**裸 HTTP 直连**模型端点才能量到模型本身的首 token 与吞吐（不能经产品问答链）。
#: 放行不是"按文件名开白名单"，而是**条件成立才放行**：文件里必须出现 `MODEL_*_BASE_URL`
#: ——即它的端点地址仍由配置决定，换配置就换端点，唯一出口的口径没被绕开。
#: （文件里出现公网 URL 字面量（例如报告文本里写一句 `https://api.deepseek.com/v1`）由第 2 节
#:  出站白名单负责判定，不归本节管；本节只管"模型调用是不是只有一条已配置的出口"。）
BENCH_CALLER_FILES = ("tools/bench_calibration.py",)
MODEL_BASE_KEYS = ("MODEL_CHAT_BASE_URL", "MODEL_EMBEDDING_BASE_URL", "MODEL_RERANK_BASE_URL")

#: 静态扫描范围：交付树里会真正发网络请求的自研代码
SCAN_DIRS = ("platform", "kb_bridge", "eval_service", "tools")
SCAN_SKIP_PARTS = ("__pycache__", "engine_knowledge", "engine_orchestration", "engine_source")
SCAN_SKIP_FILES = {"check_model_offline.py"}   # 本文件自身含桩服务与示例 URL

ok_count = 0
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    global ok_count
    if ok:
        ok_count += 1
        print(f"  [OK]   {name}" + (f"  {detail}" if detail else ""))
    else:
        failures.append(name)
        print(f"  [FAIL] {name}  {detail}")
    return ok


# ------------------------------------------------------------------ 配置解析
def parse_keys(path: Path) -> list[str]:
    """取文件里的有效键（跳过注释行），保持出现顺序。"""
    keys: list[str] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if raw.strip().startswith("#"):
            continue
        match = KEY_RE.match(raw)
        if match:
            keys.append(match.group(1))
    return keys


def parse_env(path: Path = ENV_FILE) -> dict[str, str]:
    """极简 .env 解析（与运行期同一套规则：注释与空行跳过，值取等号右侧）。"""
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env[key.strip()] = value.strip()
    return env


def host_of(url: str) -> str:
    """取 URL 的 host；下划线写法与占位符原样返回，交给分类逻辑判断。"""
    text = (url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = "http://" + text
    return (urlsplit(text).hostname or "").lower()


def classify(url: str, model_hosts: set[str]) -> tuple[str, str]:
    """把出站地址分类为 模型 / 本机 / 占位 / 公网（违规）。"""
    host = host_of(url)
    if not host:
        return "空值", host
    if "{" in host or "<" in host or host.startswith("$"):
        return "占位（配置期替换）", host
    if host in LOOPBACK_HOSTS or host.endswith(".local") or host.startswith("127."):
        return "本机（回环）", host
    if host in model_hosts or host in PUBLIC_ALLOWED:
        return "模型端点（白名单）", host
    return "公网（违规）", host


# ------------------------------------------------------------------ 1 三角色就位
def role_gaps(env: dict[str, str] | None = None) -> list[str]:
    """三类模型的配置缺口 + 模型调用旁路。返回空列表即通过（供门禁复用）。"""
    env = env or parse_env()
    gaps: list[str] = []
    for role, prefix in ROLES.items():
        if not env.get(f"{prefix}_BASE_URL", "").strip():
            gaps.append(f"{prefix}_BASE_URL 为空")
        if not env.get(f"{prefix}_NAME", "").strip():
            gaps.append(f"{prefix}_NAME 为空")
    gaps += stray_model_paths()
    return gaps


def stray_model_paths() -> list[str]:
    """模型路径字面量（/chat/completions、/embeddings、/rerank）只允许出现在唯一出口。

    允许四个位置：
      * `platform/product/embedder.py`（调用方）；
      * `platform/rerank_server.py`（重排服务的服务端实现，是被调用方）；
      * `tools/mock_model_gateway.py`（离线自检的 mock 网关，同样是服务端实现，ADR-D89）；
      * `BENCH_CALLER_FILES` 里列出的标定工具 —— 且**必须**从 `MODEL_*_BASE_URL` 取端点，
        否则照样判为旁路（端点是写死的就说明它绕开了配置切换）。
    """
    allowed = (GATEWAY_FILE, SERVER_IMPL_FILE, MOCK_SERVER_FILE)
    stray: list[str] = []
    for path in _scan_py_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel in allowed:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if rel in BENCH_CALLER_FILES and any(key in text for key in MODEL_BASE_KEYS):
            continue
        for literal in MODEL_PATH_LITERALS:
            if literal in text:
                stray.append(f"{rel}: {literal}")
    return stray


def check_roles(env: dict[str, str] | None = None) -> None:
    env = env or parse_env()
    print("\n=== 1. 三类模型统一走 MODEL_*_BASE_URL ===")
    for role, prefix in ROLES.items():
        base = env.get(f"{prefix}_BASE_URL", "").strip()
        name = env.get(f"{prefix}_NAME", "").strip()
        check(f"{role}：{prefix}_BASE_URL 已配置", bool(base), base or "（空）")
        check(f"{role}：{prefix}_NAME 已配置", bool(name), name or "（空）")
    stray = stray_model_paths()
    check("模型调用只有 ModelGateway 一个出口（无旁路 URL 拼接）", not stray,
          "；".join(stray[:5]) if stray else f"唯一出口 {GATEWAY_FILE}")


# ------------------------------------------------------------------ 2 出站白名单
def _scan_py_files():
    for sub in SCAN_DIRS:
        base = ROOT / sub
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if any(part in SCAN_SKIP_PARTS for part in path.parts):
                continue
            if path.name in SCAN_SKIP_FILES:
                continue
            yield path


def _string_urls(path: Path) -> list[tuple[int, str]]:
    """AST 取字符串常量里的 URL——注释与文档字符串天然被排除。"""
    source = path.read_text(encoding="utf-8", errors="ignore")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)   # 存量文件里非 raw 的 Windows 路径会报警
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                docstrings.add(id(body[0].value))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            for url in URL_RE.findall(node.value):
                found.append((node.lineno, url))
    return found


def _catalog_urls(path: Path) -> set[str]:
    """模块级厂商目录（VENDORS）里的 URL：门户下拉框的预设值，不是运行期必发的外呼。

    只有确认它们确实只出现在该常量里，才豁免——避免用"豁免名单"把真实外呼藏起来。
    """
    try:
        source = path.read_text(encoding="utf-8", errors="ignore")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError:
        return set()
    urls: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "VENDORS" for t in node.targets):
            for inner in ast.walk(node):
                if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                    urls.update(URL_RE.findall(inner.value))
    return urls


def _portal_providers(env: dict[str, str]) -> list[tuple[str, str, bool]]:
    """门户「模型提供商」页写进产品库的接入配置（(名称, url, 是否启用)）。

    这是除 equipment.env 之外**唯一能引入新出站地址**的地方（用户在界面上填的），
    所以白名单审计必须把它一起清点，不能只看配置文件。
    """
    import sqlite3  # noqa: PLC0415

    data_dir = Path(env.get("EQUIPMENT_DATA") or (ROOT / "platform" / "data"))
    db = data_dir / "equipment.db"
    if not db.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=3)
        rows = conn.execute("SELECT name, base_url, enabled FROM providers").fetchall()
        conn.close()
    except sqlite3.Error:
        return []
    return [(str(name or ""), str(url or ""), bool(enabled)) for name, url, enabled in rows]


def egress_audit(env: dict[str, str] | None = None):
    """清点所有出站目标并分类。返回 (model_hosts, rows, exemptions, violations)。"""
    env = env or parse_env()
    model_hosts = {host_of(env.get(f"{prefix}_BASE_URL", "")) for prefix in ROLES.values()}
    model_hosts.discard("")
    rows: list[tuple[str, str, str, str]] = []

    # 配置里的出站地址
    for key, value in env.items():
        if "://" not in value:
            continue
        kind, _host = classify(value, model_hosts)
        rows.append(("配置", key, value, kind))

    # 门户绑定的模型接入配置（产品库 providers 表）
    for name, url, enabled in _portal_providers(env):
        if not url:
            continue
        if "://" not in url:
            url = "http://" + url
        kind, host = classify(url, model_hosts)
        if enabled and kind == "公网（违规）":
            kind = "模型端点（门户绑定）"       # 门户里填的接入地址按定义就是模型端点
        elif not enabled:
            kind = "已停用（不生效）"
        rows.append(("门户", name or "未命名", url, kind))
        if enabled:
            model_hosts.add(host)

    # 代码里的 URL 字面量
    exemptions: dict[str, str] = {}
    for path in _scan_py_files():
        rel = path.relative_to(ROOT).as_posix()
        catalog = _catalog_urls(path) if path.name == "server.py" else set()
        for lineno, url in _string_urls(path):
            if url in catalog:
                exemptions[url] = f"{rel}:{lineno} 厂商目录预设（门户下拉框，未配置不调用）"
                continue
            kind, host = classify(url, model_hosts)
            if host in NAMESPACE_HOSTS:
                exemptions[url] = f"{rel}:{lineno} XML 命名空间标识（不发起请求）"
                continue
            rows.append(("代码", f"{rel}:{lineno}", url, kind))

    violations = [row for row in rows if row[3] == "公网（违规）"]
    return model_hosts, rows, exemptions, violations


def check_egress(env: dict[str, str] | None = None) -> None:
    print("\n=== 2. 出站白名单（除模型外只允许本机）===")
    model_hosts, rows, exemptions, violations = egress_audit(env)
    print(f"  模型端点白名单：{sorted(model_hosts) or '（无）'}")
    local = [row for row in rows if row[3].startswith("本机")]
    model = [row for row in rows if row[3].startswith("模型")]
    for source, where, url, kind in rows:
        print(f"  {kind:<20} {source:<4} {where:<46} {url}")
    for url, why in sorted(exemptions.items()):
        print(f"  {'豁免':<20} 代码 {why:<46} {url}")
    check("除模型端点外无公网出站目标", not violations,
          "；".join(f"{row[1]} → {row[2]}" for row in violations[:4]) if violations
          else f"共 {len(rows)} 个目标：模型 {len(model)} / 本机 {len(local)} / 公网 0")


# ------------------------------------------------------------------ 3 逐键对齐
def env_alignment(env_path: Path = ENV_FILE, tpl_path: Path = TPL_FILE) -> tuple[bool, dict]:
    """比对 equipment.env 与 d3000 模板的键：数量、集合、顺序三者都要一致。"""
    if not env_path.exists() or not tpl_path.exists():
        return False, {"count": 0, "message": f"配置文件缺失：{env_path.name} / {tpl_path.name}"}
    left, right = parse_keys(env_path), parse_keys(tpl_path)
    missing = [key for key in left if key not in set(right)]
    extra = [key for key in right if key not in set(left)]
    same_order = left == right
    ok = not missing and not extra and same_order and len(left) == len(right)
    detail = {
        "count": len(left),
        "template_count": len(right),
        "missing_in_template": missing,
        "extra_in_template": extra,
        "same_order": same_order,
    }
    if ok and len(left) != BASELINE_KEYS:
        return False, {**detail, "message": f"键数 {len(left)} ≠ 基线 {BASELINE_KEYS}；"
                                          "确需增键请同步 docs/16 D54/D64 与 deploy/d3000/ACCEPTANCE.md G3"}
    parts = [f"env {len(left)} 键 / 模板 {len(right)} 键"]
    if missing:
        parts.append(f"模板缺：{missing}")
    if extra:
        parts.append(f"模板多：{extra}")
    if not same_order:
        parts.append("键序不一致")
    detail["message"] = "；".join(parts)
    return ok, detail


def check_alignment() -> None:
    print("\n=== 3. 配置模板逐键对齐 ===")
    ok, detail = env_alignment()
    check(f"equipment.env ↔ equipment.d3000.env.template 逐键对齐（{detail['count']} 键）",
          ok, detail["message"])


# ------------------------------------------------------------------ 4 切换 + 断网自检
class _StubHandler:
    """本地 OpenAI 兼容桩：/v1/chat/completions、/v1/embeddings、/v1/rerank。"""

    seen: list[str] = []
    dim = 1024

    @classmethod
    def embed(cls, text: str) -> list[float]:
        """按字符散列出的确定性向量：同一段文本必然同向量，用于验证"检索 → 对话"链路。

        这不是可用的嵌入模型（本机没有 bge-m3 权重），只保证链路与接口形态正确。
        """
        vector = [0.0] * cls.dim
        for char in text:
            vector[hash(char) % cls.dim] += 1.0
        norm = sum(value * value for value in vector) ** 0.5 or 1.0
        return [round(value / norm, 8) for value in vector]

    @classmethod
    def make(cls):
        from http.server import BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            # HTTP/1.0 = 每次响应即关连接：否则 keep-alive 会让 HTTPServer 卡在
            # 同一连接的下一次请求读取上，server.shutdown() 永不返回（实测踩过）。
            protocol_version = "HTTP/1.0"

            def log_message(self, *args):  # 保持输出干净
                pass

            def _json(self, payload: dict) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                cls.seen.append(f"GET {self.path}")
                self._json({"object": "list", "data": [{"id": "stub-model", "object": "model"}]})

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except ValueError:
                    payload = {}
                cls.seen.append(f"POST {self.path}")
                if self.path.endswith("/chat/completions"):
                    content = "就绪"
                    if payload.get("stream"):
                        chunks = [
                            "data: " + json.dumps(
                                {"choices": [{"delta": {"content": content}}]}, ensure_ascii=False) + "\n\n",
                            "data: [DONE]\n\n",
                        ]
                        body = "".join(chunks).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    self._json({"choices": [{"message": {"role": "assistant", "content": content},
                                             "finish_reason": "stop"}]})
                elif self.path.endswith("/embeddings"):
                    items = payload.get("input") or []
                    if isinstance(items, str):
                        items = [items]
                    self._json({"data": [{"object": "embedding", "index": index,
                                          "embedding": cls.embed(str(text))}
                                         for index, text in enumerate(items)]})
                elif self.path.endswith("/rerank"):
                    docs = payload.get("documents") or []
                    self._json({"model": payload.get("model") or "stub",
                                "results": [{"index": index, "relevance_score": round(1.0 - index * 0.1, 4),
                                             "document": {"text": str(doc)}}
                                            for index, doc in enumerate(docs)]})
                else:
                    self._json({"error": "unknown path"})

        return Handler


def _run_chain(gateway) -> dict:
    """在**临时库**上跑一遍产品自己的问答链（检索 → 提示词 → 对话），全程走桩模型。

    用临时库与临时目录，不碰 platform/data 的正式数据。
    """
    import tempfile  # noqa: PLC0415

    from product.orchestrator import answer  # noqa: PLC0415
    from product.retriever import retrieve  # noqa: PLC0415
    from product.store import Store  # noqa: PLC0415

    text = "离线自检切片：资料编号 JJ-006，版本 V1.0。"
    # ignore_cleanup_errors：数据面用 WAL，Windows 上连接句柄可能还没被回收，
    # 清理失败不该让自检报错（临时目录留在系统 temp，不碰交付树）。
    with tempfile.TemporaryDirectory(prefix="model-offline-", ignore_cleanup_errors=True) as tmp:
        store = Store(Path(tmp) / "chain.db")
        dataset = store.create_dataset("离线自检库（临时）")
        document = store.add_document(dataset["id"], "离线自检.md", "inline", 0)
        store.add_chunk(dataset["id"], document["id"], text, gateway.embed_one(text), tokens=text)
        result = retrieve(store, gateway, text, [dataset["id"]], top_k=5, use_kg=False, use_rerank=False)
        hits, _retrieval, reply = answer(store, gateway, text, [dataset["id"]], top_k=5, use_kg=False)
    return {"chain.hits": len(hits), "chain.answer": str(reply).strip(),
            "chain.mode": str(result.get("mode"))}


def check_switch() -> None:
    print("\n=== 4. 切换验证（只改 MODEL_*_BASE_URL）+ 断网自检 ===")
    try:
        import httpx  # noqa: F401,PLC0415
    except ImportError:
        print("  [skip] 当前解释器没有 httpx——用产品 venv 跑本节：")
        print(r'         & "D:\llm-stack\src\portal\bff\.venv\Scripts\python.exe" tools\check_model_offline.py --switch')
        return

    sys.path.insert(0, str(ROOT / "platform"))
    import envfix  # noqa: PLC0415,F401  （必须先于 httpx 使用：本机 NO_PROXY 含 IPv6 回环会让 httpx 崩）
    from http.server import HTTPServer  # noqa: PLC0415

    from product.embedder import ModelGateway  # noqa: PLC0415

    handler = _StubHandler.make()
    _StubHandler.seen = []
    server = HTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # 出站记录器：凡是解析过的目标地址都留痕，非回环即判失败
    contacted: list[str] = []
    real_getaddrinfo = socket.getaddrinfo

    def recording_getaddrinfo(host, *args, **kwargs):
        contacted.append(str(host))
        return real_getaddrinfo(host, *args, **kwargs)

    socket.getaddrinfo = recording_getaddrinfo  # type: ignore[assignment]

    # 只改配置：三个角色一并指向本地桩
    env = parse_env()
    env["MODEL_CHAT_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    env["MODEL_CHAT_NAME"] = "stub-chat"
    env["MODEL_EMBEDDING_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    env["MODEL_EMBEDDING_NAME"] = "stub-embedding"
    env["MODEL_RERANK_BASE_URL"] = f"http://127.0.0.1:{port}/v1"
    env["MODEL_RERANK_NAME"] = "stub-rerank"

    results: dict[str, str] = {}
    try:
        gateway = ModelGateway(env, None)   # store=None：不读门户绑定，纯看配置
        resolved = gateway.public_config()
        for role in ROLES:
            results[f"{role}.base_url"] = resolved[role]["base_url"]
        check("三个角色都解析到新配置的 base_url",
              all(str(resolved[role]["base_url"]).startswith(f"http://127.0.0.1:{port}")
                  for role in ROLES),
              "；".join(f"{role}={resolved[role]['base_url']}" for role in ROLES))

        vector = gateway.embed_one("滤芯更换周期")
        results["embedding.dim"] = str(len(vector))
        check("嵌入：改 url 即命中本地桩（维度 1024）", len(vector) == _StubHandler.dim,
              f"维度 {len(vector)}")

        answer = gateway.chat([{"role": "user", "content": "只回复两个字：就绪"}], max_tokens=16)
        results["chat.answer"] = answer
        check("对话：改 url 即命中本地桩", answer.strip() == "就绪", f"回答「{answer.strip()}」")

        streamed = "".join(gateway.chat_stream([{"role": "user", "content": "你好"}]))
        results["chat.stream"] = streamed
        check("对话（流式）：改 url 即命中本地桩", streamed.strip() == "就绪", f"增量「{streamed.strip()}」")

        reranked = gateway.rerank("滤芯更换", ["滤芯每 250 小时更换", "液压泵站保养"])
        top = (reranked.get("results") or [{}])[0]
        results["rerank.top"] = str(top.get("relevance_score"))
        check("重排：改 url 即命中本地桩", len(reranked.get("results") or []) == 2,
              f"{len(reranked.get('results') or [])} 条打分，最高 {top.get('relevance_score')}")

        for role in ROLES:
            probe = gateway.test(role)
            results[f"{role}.test"] = str(probe.get("ok"))
            check(f"{role}：门户「连通性测试」路径同样切到桩", bool(probe.get("ok")),
                  str(probe.get("detail"))[:70])

        # 整条问答链（检索 → 提示词 → 对话）跑在同一组"只改过 url"的配置上：
        # 证明切换不只是三个探针能通，产品自己的链路也跟着走新端点。
        chain = _run_chain(gateway)
        results.update(chain)
        check("整条问答链在桩上跑通（混合检索 → 对话）", chain["chain.hits"] > 0 and chain["chain.answer"] == "就绪",
              f"命中 {chain['chain.hits']} 条 / 答案「{chain['chain.answer']}」 / 模式 {chain['chain.mode']}")
    finally:
        socket.getaddrinfo = real_getaddrinfo  # type: ignore[assignment]
        server.shutdown()
        server.server_close()

    contacted_hosts = {host for host in contacted if host}
    outside = {host for host in contacted_hosts
               if host not in LOOPBACK_HOSTS and not host.startswith("127.")}
    print(f"  出站目标（socket 层实测）：{sorted(contacted_hosts)}")
    check("全程无公网连接（断网后除模型外无外呼）", not outside,
          "；".join(sorted(outside)) if outside else f"只访问 {sorted(contacted_hosts)}")

    seen = list(_StubHandler.seen)
    check("桩收到三类模型的真实调用", any("/chat/completions" in item for item in seen)
          and any("/embeddings" in item for item in seen) and any("/rerank" in item for item in seen),
          f"{len(seen)} 次：{sorted(set(seen))}")
    print("  解析结果：", json.dumps(results, ensure_ascii=False))


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="v2.0 二期：模型接口本地化 + 出站白名单自检")
    parser.add_argument("--keys", action="store_true", help="只跑：三类模型角色就位")
    parser.add_argument("--egress", action="store_true", help="只跑：出站白名单")
    parser.add_argument("--align", action="store_true", help="只跑：配置模板逐键对齐")
    parser.add_argument("--switch", action="store_true", help="只跑：切换验证 + 断网自检")
    args = parser.parse_args(argv)
    only = args.keys or args.egress or args.align or args.switch

    print("=" * 78)
    print("v2.0 二期自检：模型接口本地化（三类模型统一走 MODEL_*_BASE_URL）")
    print(f"配置：{ENV_FILE}")
    print("=" * 78)

    plan: list[tuple[str, object]] = []
    if not only or args.keys:
        plan.append(("三角色就位", check_roles))
    if not only or args.align:
        plan.append(("配置逐键对齐", check_alignment))
    if not only or args.egress:
        plan.append(("出站白名单", check_egress))
    if not only or args.switch:
        plan.append(("切换 + 断网自检", check_switch))

    report: list[tuple[str, int, int]] = []
    for label, func in plan:
        before_ok, before_fail = ok_count, len(failures)
        func()  # type: ignore[operator]
        report.append((label, ok_count - before_ok, len(failures) - before_fail))

    print("\n" + "-" * 78)
    for label, passed, failed in report:
        print(f"  {label:<16} 通过 {passed} 项" + (f"，失败 {failed} 项" if failed else ""))
    if failures:
        print(f"自检未通过：失败 {len(failures)} 项 → " + "、".join(failures))
        return 1
    print(f"自检通过：{ok_count} 项全绿。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
