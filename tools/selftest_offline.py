# -*- coding: utf-8 -*-
"""离线自检（门禁第 9 套件，ADR-D89）。

跑的还是 **同一份** ``platform/product/selftest.py::main()``，只替换外部依赖：

  * 模型：起 ``tools/mock_model_gateway.py``（只绑 127.0.0.1、随机端口），对话/嵌入/重排都指过去；
  * 数据：``EQUIPMENT_DATA`` 指临时目录（不动 ``platform/data``，跑完即删）；
  * 图库：默认 ``GRAPH_BACKEND=sqlite``（只读图，图库写断言按环境跳过）；
    若本机有自研图库二进制（``GRAPHCTL_BIN`` 或 ``D:\\app\\Graph\\target\\release\\graphctl.exe``），
    则起一个临时实例，图库断言照跑。

用法：
    python tools/selftest_offline.py            # 跑完清理
    python tools/selftest_offline.py --keep     # 保留临时目录，便于排查
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(REPO / "platform"))

from mock_model_gateway import serve  # noqa: E402

BASE_ENV = REPO / "platform" / "config" / "equipment.env"
#: 图库二进制候选：环境变量优先，其次仓库同级的自研图库构建产物
GRAPHCTL_CANDIDATES = [
    os.environ.get("GRAPHCTL_BIN", ""),
    r"D:\app\Graph\target\release\graphctl.exe",
]


def _overrides(port: int, root: Path) -> Dict[str, str]:
    """把环境切到「全 mock + 全临时目录」。键名与 equipment.env 一一对应。"""
    base = f"http://127.0.0.1:{port}/v1"
    return {
        "MODEL_CHAT_PROVIDER": "mock",
        "MODEL_CHAT_NAME": "mock-chat",
        "MODEL_CHAT_BASE_URL": base,
        "MODEL_CHAT_API_KEY": "mock",
        "MODEL_CHAT_MAX_TOKENS": "1024",
        "MODEL_EMBEDDING_PROVIDER": "mock",
        "MODEL_EMBEDDING_NAME": "mock-embed",
        "MODEL_EMBEDDING_BASE_URL": base,
        # 凭据（ADR-D97）：已从 equipment.env 移到 secrets.env，自检的临时环境必须自带，
        # 否则没有账号可登录。口令仍是 admin123/audit123/guest123（自检专用），
        # 但**存的是哈希**——自检里有「运行配置不得含明文口令」的断言，明文会当场判红。
        "PRODUCT_SECRET": "selftest-only-secret-0000000000000000000000000000",
        "PRODUCT_USERS": (
            "admin:pbkdf2_sha256$600000$XpHnRahRcCjh0QTjTXK-Tg$Y3rQyXsgWDAl92NNvRS9UUr-lvnp5wXx-mMWC_7Cmdo:系统管理员:admin,"
            "auditor:pbkdf2_sha256$600000$INMZARWNE9RY1T9oAfjZCg$Nuo1f99TKgdvSEOGhfnBf28SwIBj9UAd2Lgj9L7EoIk:质量审核员:auditor,"
            "guest:pbkdf2_sha256$600000$wHfEd9lPw5mlR9U3zO76Hw$bBuZ4JRVtYfnZ6DjuRQkuId4_Li6dJs6Z4OVUiSMRB4:业务用户:user"),
        "SLIM_DAEMON_KEY": "mock-slim",
        "CODE_EXEC_API_KEY": "dify-sandbox",
        "MODEL_EMBEDDING_API_KEY": "mock",
        "MODEL_EMBEDDING_DIM": "1024",
        "MODEL_RERANK_PROVIDER": "openai_compatible",
        "MODEL_RERANK_NAME": "mock-rerank",
        "MODEL_RERANK_BASE_URL": base,
        "MODEL_RERANK_API_KEY": "mock",
        "EQUIPMENT_DATA": str(root / "data"),
        "BACKUP_DIR": str(root / "backup"),
        "AUDIT_ARCHIVE_DIR": str(root / "audit-archive"),
        "EVAL_DB_PATH": str(root / "eval.db"),
        "EVAL_OUT_DIR": str(root / "eval-out"),
        "GRAPH_BACKEND": "sqlite",
    }


def write_env(path: Path, values: Dict[str, str]) -> None:
    """以 equipment.env 为底稿，覆盖外部依赖相关的键；其余（用户、保留期等）原样保留。"""
    keep: List[str] = []
    for raw in BASE_ENV.read_text(encoding="utf-8", errors="ignore").splitlines():
        key = raw.split("=", 1)[0].strip()
        if not key or key.startswith("#") or "=" not in raw:
            keep.append(raw)
            continue
        if key in values:
            continue
        keep.append(raw)
    keep.extend(f"{key}={value}" for key, value in values.items())
    path.write_text("\n".join(keep) + "\n", encoding="utf-8")


def find_graphctl() -> str:
    for candidate in GRAPHCTL_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return candidate
    return ""


def start_graph(root: Path) -> Tuple[Optional[subprocess.Popen], str]:
    """起一个临时图库实例；没有二进制就返回空（图库断言按环境跳过）。"""
    binary = find_graphctl()
    if not binary:
        return None, ""
    port = _free_port()
    data_dir = root / "graphstore"
    data_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [binary, "serve", "--addr", f"127.0.0.1:{port}", "--bolt", "off", "--data-dir", str(data_dir)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 15
    import urllib.request
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as response:
                if response.status == 200:
                    return proc, f"http://127.0.0.1:{port}"
        except Exception:  # noqa: BLE001
            time.sleep(0.3)
    proc.terminate()
    return None, ""


def _free_port() -> int:
    import socket
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def main() -> int:
    parser = argparse.ArgumentParser(description="离线自检（mock 模型 + 临时数据目录）")
    parser.add_argument("--keep", action="store_true", help="保留临时目录（排查用）")
    parser.add_argument("--graph", choices=("auto", "sqlite"), default="auto",
                        help="auto=有图库二进制就起，否则 sqlite；sqlite=强制只读图")
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="product-selftest-offline-"))
    server = None
    graph_proc = None
    try:
        server, _thread, port = serve(0)
        graph_proc, graph_url = (None, "")
        if args.graph == "auto":
            graph_proc, graph_url = start_graph(root)

        values = _overrides(port, root)
        if graph_url:
            values.pop("GRAPH_BACKEND", None)
            values["GRAPH_URL"] = graph_url
        env_file = root / "equipment.env"
        write_env(env_file, values)

        # 必须在 import product.server 之前落环境：ENV 在模块导入时读取一次
        os.environ["EQUIPMENT_ENV"] = str(env_file)
        os.environ["EQUIPMENT_DATA"] = values["EQUIPMENT_DATA"]
        os.environ["GRAPH_BACKEND"] = values.get("GRAPH_BACKEND", "graph")
        if graph_url:
            os.environ["GRAPH_URL"] = graph_url
        for key, value in values.items():
            if key.startswith("MODEL_"):
                os.environ[key] = value

        print(f"离线自检：mock 网关 127.0.0.1:{port}；"
              f"图库 {'临时实例 ' + graph_url if graph_url else 'sqlite 只读'}；"
              f"数据目录 {root / 'data'}")
        print("-" * 78)

        from product import selftest  # noqa: E402  （导入即读 ENV，必须放在环境就绪之后）
        code = selftest.main()
        print("-" * 78)
        print("离线自检" + ("通过" if code == 0 else "未通过") + f"（临时目录 {root}）")
        return int(code)
    finally:
        if server is not None:
            server.shutdown()
        if graph_proc is not None:
            graph_proc.terminate()
            try:
                graph_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                graph_proc.kill()
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
        else:
            print(f"[keep] 临时目录保留：{root}")


if __name__ == "__main__":
    raise SystemExit(main())
