"""桌面启动器：一次拉起整套系统（重排 8196 / 图库 7710 / 门户 8095 / 治理看板 8848）。

为什么要一个启动器：目标机是离线单机，运维记不住「先起哪个、起没起、日志在哪」。
双击后它按依赖顺序把缺的组件补上，全部就绪再打开门户，缺哪个就在弹窗里说清哪个。

组件与依赖（端口来自 `platform/config/equipment.env`，读不到用默认值）：

    rerank 8196   可选，不起则检索自动回落纯混合排序（不报错，只是排序差一点）
    product 8095  必需，`platform/serve.py`；它会自己拉起图库 7710（GRAPH_AUTOSTART=1）
    dashboard 8848 可选，`eval_service/cli.py dashboard`，库缺失就跳过（不替你造演示数据）

设计取舍：
  * **不再经过 .bat**：批处理受代码页与行尾影响（LF 行尾会把中文注释半截当命令执行，
    2026-10-27 实测事故），启动器直接起 python 进程，绕开整类问题。
  * **子进程一律无窗口 + 落日志**：门户/重排/看板都不弹控制台，日志在 `platform/logs/`；
    启动失败时弹窗给出退出码与日志尾部，不让用户对着黑屏猜。
  * **快速失败**：轮询端口的同时看子进程是否已退出，崩了立刻报错，不等满超时。

自检（不启动任何组件）：
    启动装备数据治理.exe --check[=输出路径]
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

#: 项目根：默认值优先；找不到再按 exe 所在目录向上找 `platform/serve.py`
DEFAULT_ROOT = Path(r"D:\app\dify")
#: 产品服务（门户）
DEFAULT_PRODUCT_PYTHON = Path(r"D:\llm-stack\src\portal\bff\.venv\Scripts\python.exe")
#: 重排服务（bge-reranker-v2-m3）；`pythonw` 无控制台，日志重定向到文件
DEFAULT_RERANK_PYTHON = Path(r"E:\llm-stack\src\rerank-py\.venv\Scripts\pythonw.exe")
#: 治理看板用的解释器（纯标准库，不挑 venv）
DEFAULT_TOOLS_PYTHON = Path(r"D:\ProgramData\anaconda3\python.exe")
#: 等待上限（首次启动重排要加载模型，门户要建索引/连内核）
WAIT_RERANK = 120
WAIT_PRODUCT = 180
WAIT_DASHBOARD = 30
#: 看板端口（`eval_service/dashboard.py` 的 DEFAULT_PORT）
DASHBOARD_PORT = 8848
#: 批处理模式：不弹窗、不开浏览器，只把结果打到 stdout（自检/无人值守用）
BATCH = "--batch" in sys.argv[1:]


# ---------------------------------------------------------------- 基础设施


def project_root() -> Path | None:
    if (DEFAULT_ROOT / "platform" / "serve.py").is_file():
        return DEFAULT_ROOT
    here = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "platform" / "serve.py").is_file():
            return parent
    return None


def read_env(root: Path) -> dict:
    """读 `platform/config/equipment.env`：只取 `KEY=VALUE`，注释与空行跳过。"""
    path = root / "platform" / "config" / "equipment.env"
    values: dict = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    except OSError:
        pass
    return values


def port_open(port: int, host: str = "127.0.0.1", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def port_of(url: str, default: int) -> int:
    text = (url or "").strip()
    if ":" not in text.rsplit("/", 1)[-1]:
        return default
    try:
        return int(text.rsplit(":", 1)[-1].split("/")[0])
    except ValueError:
        return default


def notify(message: str, title: str = "装备数据治理") -> None:
    if BATCH:
        print(f"[{title}] {message}")
        return
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x40)
    except Exception:  # noqa: BLE001
        pass


def tail(path: Path, lines: int = 12) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "（日志不存在）"
    return "\n".join(text[-lines:]) if text else "（日志为空）"


class Log:
    """启动器自己的流水：既落盘也留着给弹窗用。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lines: list = []
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        except OSError:
            pass

    def add(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.lines.append(f"[{stamp}] {text}")
        try:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(self.lines[-1] + "\n")
        except OSError:
            pass


def spawn(argv: list, cwd: Path, log_path: Path, env_extra: dict | None = None) -> subprocess.Popen:
    """起一个**完全脱离**启动器的子进程，stdout/stderr 落到日志文件。

    必须 DETACHED_PROCESS：早期版本只加 CREATE_NO_WINDOW，子进程仍挂在启动器所在的控制台上，
    启动器一退出（双击场景下进程结束），控制台关闭会把子进程一起带走——实测三个服务
    日志都显示「已监听」，几秒后端口全空。CREATE_BREAKAWAY_FROM_JOB 是防备外层 Job 对象
    （IDE/终端常把子进程放进 kill-on-close 的 Job）；若该 Job 不允许 breakaway，
    CreateProcess 会直接报错，这时退回不加该标志。
    另：剥掉 IDE/终端注入的 HTTP(S)_PROXY —— 本机服务不出网，代理只会让 httpx 初始化卡住
    （docs/16 §5 记过：重排服务在代理环境下启动即挂）。
    """
    env = dict(os.environ)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    if env_extra:
        env.update(env_extra)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handle = log_path.open("w", encoding="utf-8", errors="replace")
    base = (getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    detach = base | getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0)
    kwargs = dict(cwd=str(cwd), env=env, stdout=handle, stderr=subprocess.STDOUT,
                  stdin=subprocess.DEVNULL)
    try:
        return subprocess.Popen(argv, creationflags=detach, **kwargs)
    except OSError:
        return subprocess.Popen(argv, creationflags=base, **kwargs)


def wait_ready(name: str, port: int, proc: subprocess.Popen, seconds: int,
               log: Log, log_path: Path) -> dict:
    """等端口就绪；子进程提前退出就立刻判失败（不等满超时）。"""
    started = time.time()
    while time.time() - started < seconds:
        if port_open(port):
            return {"name": name, "port": port, "ok": True, "state": "started",
                    "elapsed": round(time.time() - started, 1), "pid": proc.pid}
        code = proc.poll()
        if code is not None:
            log.add(f"{name} 进程退出（code={code}），日志尾部：{tail(log_path, 3)}")
            return {"name": name, "port": port, "ok": False, "state": "exited",
                    "code": code, "log": str(log_path)}
        time.sleep(1.0)
    log.add(f"{name} 等 {seconds}s 仍未监听 {port}")
    return {"name": name, "port": port, "ok": False, "state": "timeout",
            "elapsed": seconds, "log": str(log_path)}


# ---------------------------------------------------------------- 各组件


def start_rerank(root: Path, env: dict, log: Log) -> dict:
    port = int(env.get("RERANK_PORT") or 8196)
    if port_open(port):
        return {"name": "重排服务", "port": port, "ok": True, "state": "running"}
    python = Path(env.get("RERANK_PYTHON") or DEFAULT_RERANK_PYTHON)
    if not python.is_file():
        log.add(f"重排 venv 不存在：{python}（跳过，检索走纯混合排序）")
        return {"name": "重排服务", "port": port, "ok": False, "state": "skipped",
                "reason": f"未找到 {python}"}
    log_path = root / "platform" / "logs" / "launcher-rerank.log"
    proc = spawn([str(python), str(root / "platform" / "rerank_server.py")], root, log_path,
                 {"PYTHONIOENCODING": "utf-8"})
    log.add(f"重排服务已拉起：pid={proc.pid} → {log_path}")
    return wait_ready("重排服务", port, proc, WAIT_RERANK, log, log_path)


def start_product(root: Path, env: dict, log: Log) -> dict:
    port = int(env.get("PRODUCT_PORT") or 8095)
    if port_open(port):
        return {"name": "产品门户", "port": port, "ok": True, "state": "running"}
    python = Path(env.get("PRODUCT_PYTHON") or DEFAULT_PRODUCT_PYTHON)
    if not python.is_file():
        return {"name": "产品门户", "port": port, "ok": False, "state": "failed",
                "reason": f"未找到产品 venv：{python}"}
    log_path = root / "platform" / "logs" / "launcher-product.log"
    proc = spawn([str(python), str(root / "platform" / "serve.py")], root, log_path)
    log.add(f"产品服务已拉起：pid={proc.pid} → {log_path}")
    return wait_ready("产品门户", port, proc, WAIT_PRODUCT, log, log_path)


def start_dashboard(root: Path, env: dict, log: Log) -> dict:
    if port_open(DASHBOARD_PORT):
        return {"name": "治理看板", "port": DASHBOARD_PORT, "ok": True, "state": "running"}
    db = root / "eval_service" / "data" / "eval.db"
    if not db.is_file():
        log.add("治理看板跳过：eval_service/data/eval.db 不存在（不替你造演示数据）")
        return {"name": "治理看板", "port": DASHBOARD_PORT, "ok": False, "state": "skipped",
                "reason": "eval.db 不存在"}
    python = Path(env.get("TOOLS_PYTHON") or DEFAULT_TOOLS_PYTHON)
    if not python.is_file():
        return {"name": "治理看板", "port": DASHBOARD_PORT, "ok": False, "state": "skipped",
                "reason": f"未找到解释器：{python}"}
    log_path = root / "platform" / "logs" / "launcher-dashboard.log"
    proc = spawn([str(python), str(root / "eval_service" / "cli.py"), "dashboard",
                  "--db", str(db), "--port", str(DASHBOARD_PORT)], root, log_path)
    log.add(f"治理看板已拉起：pid={proc.pid} → {log_path}")
    return wait_ready("治理看板", DASHBOARD_PORT, proc, WAIT_DASHBOARD, log, log_path)


def wait_graph(env: dict, log: Log, seconds: int = 25) -> dict:
    """图库由产品服务在启动线程里自拉（server.py `_ensure_graph_service`），只等不拉。

    等不到不算失败：`GRAPH_BACKEND=sqlite` 时本来就该是只读兜底，图页会明说。
    """
    port = port_of(env.get("GRAPH_URL", ""), 7710)
    if port_open(port):
        return {"name": "图库", "port": port, "ok": True, "state": "running"}
    started = time.time()
    while time.time() - started < seconds:
        if port_open(port):
            return {"name": "图库", "port": port, "ok": True, "state": "started",
                    "elapsed": round(time.time() - started, 1)}
        time.sleep(1.0)
    log.add(f"图库 {seconds}s 内未监听 {port}（产品服务会自动兜底到 SQLite 只读图）")
    return {"name": "图库", "port": port, "ok": False, "state": "timeout", "elapsed": seconds}


# ---------------------------------------------------------------- 入口


def check_target(argv: list) -> Path | None:
    for arg in argv:
        if arg == "--check":
            base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()
            return base / "launcher-check.txt"
        if arg.startswith("--check="):
            return Path(arg.split("=", 1)[1])
    return None


def check_report(target: Path) -> int:
    root = project_root()
    env = read_env(root) if root else {}
    ports = {
        "product": int(env.get("PRODUCT_PORT") or 8095),
        "rerank": int(env.get("RERANK_PORT") or 8196),
        "graph": port_of(env.get("GRAPH_URL", ""), 7710),
        "dashboard": DASHBOARD_PORT,
    }
    python = Path(env.get("PRODUCT_PYTHON") or DEFAULT_PRODUCT_PYTHON)
    payload = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "exe": sys.executable,
        "root": str(root or ""),
        "serve_exists": bool(root and (root / "platform" / "serve.py").is_file()),
        "product_python": str(python),
        "product_python_exists": python.is_file(),
        "ports": ports,
        "listening": {name: port_open(port) for name, port in ports.items()},
        "url": f"http://127.0.0.1:{ports['product']}/",
        "dashboard_url": f"http://127.0.0.1:{ports['dashboard']}/",
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if payload["serve_exists"] and payload["product_python_exists"] else 1


def main() -> int:
    target = check_target(sys.argv[1:])
    if target is not None:
        return check_report(target)

    root = project_root()
    if root is None:
        notify("找不到项目目录（D:\\app\\dify）。\n请确认产品已安装，或把本启动器放回项目目录后再试。")
        return 2
    env = read_env(root)
    port = int(env.get("PRODUCT_PORT") or 8095)
    url = f"http://127.0.0.1:{port}/"
    log = Log(root / "platform" / "logs" / "launcher.log")
    log.add(f"启动请求：root={root} port={port}")

    if port_open(port):
        log.add("产品服务已在运行，直接打开门户")
        if not BATCH:
            webbrowser.open(url)
        return 0

    results = [start_rerank(root, env, log), start_product(root, env, log)]
    if results[-1]["ok"]:
        results.append(wait_graph(env, log))
        results.append(start_dashboard(root, env, log))
    log.add("结果：" + json.dumps(results, ensure_ascii=False))

    if not results[1]["ok"]:
        failed = results[1]
        detail = (f"门户没能起来（{failed.get('state')}）。\n\n"
                  f"日志：{failed.get('log') or 'platform\\logs\\serve.log'}\n\n"
                  f"最后几行：\n{tail(Path(str(failed.get('log') or root / 'platform' / 'logs' / 'serve.log')), 10)}")
        notify(detail)
        return 3

    if not BATCH:
        webbrowser.open(url)
    problems = [item for item in results if not item["ok"] and item["state"] != "running"]
    if problems:
        lines = [f"{item['name']}（{item['port']}）：{item['state']} {item.get('reason') or item.get('code') or ''}"
                 for item in problems]
        notify("门户已打开，但以下组件没起来：\n\n" + "\n".join(lines) +
               "\n\n不影响门户主流程；日志在 platform\\logs\\launcher-*.log。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
