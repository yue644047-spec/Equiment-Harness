"""产品运行期的全局对象与配置（ADR-D92）。

为什么单独成模块
    `server.py` 原来在自己这里建 `STORE` / `GATEWAY` / `GRAPHDB` 并读一堆 env。
    按域拆路由时，每个路由模块都要用这几个对象；若从 `server` 里 import，
    依赖就变成 `server → router → server`（循环）。集中到本模块后，
    **server 与各 router 都从这里取**，依赖方向单一。

导入副作用（与改造前一致）
    导入本模块就会真正打开数据库、建网关、应用参数中心的值、建图库客户端。
    这与改造前「server 模块导入期」做的事完全相同，只是换了文件；
    因此它必须**先于任何路由模块**被导入——`api/*` 里只 import 它，不要自己再造一份。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
HOME = HERE.parent
if str(HOME) not in sys.path:
    sys.path.insert(0, str(HOME))

from . import audit  # noqa: E402
from . import params  # noqa: E402
from .embedder import ModelGateway  # noqa: E402
from .graphdb import GraphDB  # noqa: E402
from .kernels import ENV  # noqa: E402
from .store import Store  # noqa: E402

#: 统一入口：低于该置信度不抢原链路，宁可走知识库问答（W1 / V8.3 G1）
INTENT_MIN_CONFIDENCE = 0.60

DATA_DIR = Path(ENV.get("EQUIPMENT_DATA", HOME / "data"))
FILES_DIR = DATA_DIR / "files"
#: 资产落盘目录（ADR-D73）。缩略图在 assets/thumbs/ 下，接口不暴露这两个绝对路径。
ASSETS_DIR = DATA_DIR / "assets"
STORE = Store(DATA_DIR / "equipment.db")
GATEWAY = ModelGateway(ENV, STORE)
# 参数中心（ADR-D80）：启动时把「下一请求生效」的参数推给网关；改参数后同样调用一次。
# 参数读不出来时 configure_limits 不调用，网关保持改造前的默认值（0.2 / 2048 / 300 s / 32 路）。
CONFIG_PATH = HOME / "config" / "equipment.env"
try:
    params.apply_runtime(STORE, GATEWAY)
except Exception as _exc:  # noqa: BLE001
    print(f"[params] 启动时应用参数失败，沿用默认值：{_exc}")
# 图数据库：自研 Rust 图库（HTTP/Cypher，见 graphdb.py）。
# 默认连产品专用实例 7710（由 serve.py 按需拉起），也可用 GRAPH_URL 指向已有实例；
# GRAPH_BACKEND=sqlite 可强制走产品库里的只读图（排障用，不必改代码）。
GRAPHDB = GraphDB(ENV.get("GRAPH_URL", "http://127.0.0.1:7710"))
GRAPH_BACKEND = ENV.get("GRAPH_BACKEND", "graph")

#: 操作审计保留期（ADR-D82）：报告要求不少于 6 个月，配小了按 180 天算（audit.retention_days 兜底）
AUDIT_RETENTION_DAYS = audit.retention_days(ENV.get("AUDIT_RETENTION_DAYS", ""))

#: 审计归档目录（ADR-D88）：没配就落 `<数据目录>/audit-archive`——**不跳过归档**，
#: 跳过等于「只增不删」没落地，而且现场看不出来（页面正常，只是清理时永远报缺归档）。
AUDIT_ARCHIVE_CONFIGURED = bool(str(ENV.get("AUDIT_ARCHIVE_DIR") or "").strip())
AUDIT_ARCHIVE_DIR = audit.archive_dir(ENV.get("AUDIT_ARCHIVE_DIR", ""), str(DATA_DIR))

#: 清理前置校验要枚举「待删区间的每一天」，比归档的写盘上限宽——只算日期列表，不写文件
AUDIT_PRUNE_SPAN_LIMIT = 3660


def _env_int(key: str, default: int) -> int:
    """配置里的整数兜底：现场改配置打错字，不该让服务起不来。"""
    try:
        return int(str(ENV.get(key) or default).strip() or default)
    except (TypeError, ValueError):
        return default


#: 备份目录与策略（ADR-D83 / docs/16 §2-17）：目录**应与运行介质分离**；
#: 没配 BACKUP_DIR 就落到数据目录下，并在界面上明确标注「同盘」（不装作分离了）。
BACKUP_CONFIGURED = bool(str(ENV.get("BACKUP_DIR") or "").strip())
BACKUP_DIR = Path(str(ENV.get("BACKUP_DIR") or "").strip() or (DATA_DIR / "backup"))
BACKUP_FULL_DAYS = max(1, _env_int("BACKUP_FULL_DAYS", 7))
BACKUP_KEEP = max(1, _env_int("BACKUP_KEEP", 5))
#: 台账列（报告要求「备份时间 / 对象范围 / 体积 / 校验值 / 存放位置」五项一条不少）
BACKUP_COLUMNS = (("created_at", "备份时间"), ("kind", "类型"), ("objects", "对象范围"),
                  ("size_bytes", "体积"), ("checksum", "校验值"), ("path", "存放位置"))

#: 图谱启用策略：off/never 关、on/always 开、auto（默认）只对跨文档·多跳类问题启用（docs/16 D9·D15）
KG_MODE = ENV.get("KG_MODE", "auto")
#: 建图规模（可调）：原来写死 80/160 把图谱抽干成稀疏网，实测语料 2206 切片可抽 484 实体 / 508 边
GRAPH_MAX_NODES = int(ENV.get("GRAPH_MAX_NODES", "400"))
GRAPH_MAX_EDGES = int(ENV.get("GRAPH_MAX_EDGES", "800"))
GRAPH_EDGES_PER_NODE = int(ENV.get("GRAPH_EDGES_PER_NODE", "6"))
STARTED_AT = time.time()

#: 业务用户（role=user）可调用的接口白名单。双端分离不能只靠前端藏菜单：
#: 业务用户即使直接敲接口，也只能碰问答与应用运行，碰不到知识库/日志/模型/运维。
USER_API_PREFIXES = (
    "/api/auth/", "/api/health", "/api/chat/stream",
    "/api/conversations", "/api/messages/", "/api/eval/dimensions/",
    "/api/eval/receipt", "/api/doc-feedback",
)


def _backup_configs() -> List[Path]:
    """要备的配置：产品 env 与部署模板，存在几个备几个（缺的不编造）。

    只备**运行配置**——验收清单、说明文档不在此列：它们丢了不影响系统起不来，
    塞进「配置」类只会让「配置可读」这条判据失焦。
    """
    return [path for path in (CONFIG_PATH, HOME / "config" / "equipment.d3000.env.template")
            if Path(path).exists()]
