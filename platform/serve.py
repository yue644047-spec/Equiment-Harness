"""一键启动：装备数据治理（完整产品）。

  python platform/serve.py            # 默认 http://127.0.0.1:8095
  python platform/serve.py --port 9000

启动后同一地址既是前端门户，也是后端 API；两个引擎内核（RAGFlow 源码 / Dify graphon）
由产品服务自动作为子进程拉起，无需手工准备任何上游服务。
"""

from __future__ import annotations

# 启动期环境修正：本机 NO_PROXY 里的 IPv6 回环写法会让 httpx 初始化即崩，
# 必须在任何网络库之前 import。详见 platform/envfix.py。
import os as _os
import sys as _sys

for _p in (_os.path.dirname(_os.path.abspath(__file__)),
           _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))):
    if _p not in _sys.path:
        _sys.path.insert(0, _p)
import envfix  # noqa: E402,F401

import argparse
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "product"))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass


def load_env() -> dict:
    values = {}
    env_file = Path(os.environ.get("EQUIPMENT_ENV", HERE / "config" / "equipment.env"))
    if env_file.exists():
        for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


#: 单份日志上限：超过就轮转一份 `.1`，避免长期运行把盘写满
_LOG_MAX_BYTES = 10 * 1024 * 1024


class _Tee:
    """把 stdout/stderr 同时写进日志文件（ADR-D96）。

    为什么要包 stream 而不是配 logging：uvicorn 自带 `log_config`，`dictConfig` 会重置
    所有 logger 的 handler，我们加的 FileHandler 会被它覆盖掉；而它的 StreamHandler
    最终都写 `sys.stdout`/`sys.stderr`——包一层反而最稳，且 `print` 的启动横幅也一并落盘。
    """

    def __init__(self, stream, handle) -> None:
        self._stream = stream
        self._handle = handle

    def write(self, data):
        text = data if isinstance(data, str) else str(data)
        try:
            self._stream.write(text)
        except Exception:  # noqa: BLE001  控制台可能已断开（nssm / 计划任务）
            pass
        try:
            self._handle.write(text)
            self._handle.flush()
        except Exception:  # noqa: BLE001
            pass
        return len(text)

    def flush(self):
        for target in (self._stream, self._handle):
            try:
                target.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self) -> bool:
        return bool(getattr(self._stream, "isatty", lambda: False)())

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _setup_log_file(env: dict) -> "object":
    """日志落盘：返回文件句柄；失败时返回 None（不能因为写不了日志就起不来）。"""
    from pathlib import Path

    try:
        log_dir = Path(env.get("PRODUCT_LOG_DIR") or (HERE / "logs"))
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "serve.log"
        if log_file.exists() and log_file.stat().st_size > _LOG_MAX_BYTES:
            backup = log_dir / "serve.log.1"
            if backup.exists():
                backup.unlink()
            log_file.rename(backup)
        handle = open(log_file, "a", encoding="utf-8", buffering=1)
        sys.stdout = _Tee(sys.stdout, handle)
        sys.stderr = _Tee(sys.stderr, handle)
        print(f"  日志文件    : {log_file}")
        return handle
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 日志落盘失败（不影响服务运行）：{type(exc).__name__}: {exc}")
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="装备数据治理 · 产品服务")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    env = load_env()
    host = args.host or env.get("PRODUCT_HOST", "127.0.0.1")
    port = args.port or int(env.get("PRODUCT_PORT", "8095"))

    import uvicorn

    _setup_log_file(env)

    print("=" * 68)
    print("  装备数据治理 · 产品服务")
    print("=" * 68)
    print(f"  地址        : http://{host}:{port}")
    print(f"  统一配置    : {HERE / 'config' / 'equipment.env'}")
    print(f"  数据目录    : {env.get('EQUIPMENT_DATA', HERE / 'data')}")
    print(f"  知识内核    : RAGFlow 源码  {env.get('KNOWLEDGE_SOURCE', '')}")
    print(f"  编排内核    : Dify graphon {env.get('ORCHESTRATION_PYTHON', '')}")
    print(f"  前端产物    : {env.get('PORTAL_DIST', '')}")
    print("=" * 68)

    uvicorn.run("product.server:app", host=host, port=port, log_level="info", app_dir=str(HERE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
