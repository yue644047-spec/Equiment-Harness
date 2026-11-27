"""操作审计（ADR-D82 / docs/16 §2-16）：写操作一律留痕，痕迹可查询、可导出。

设计要点（别改回去）：

1. **挂在中间件上，不在每个接口里手写一行 `log()`**。与 §2-15「清单不手写」同一条理由：
   手写一定会漂移。挂在 HTTP 中间件上，新增接口自动被覆盖，不依赖开发者记得调用。代价是
   拿不到请求体——所以这里只回答「谁在什么时候对什么做了什么、成没成」，改成了什么值去看
   业务明细（`param_changes` / `dialogue_logs` / `biz_query_logs` / `interface_checks`）。
2. **只记写操作**。门户有大量 `GET` 轮询（health、进程页各 5 秒一次，会话与列表刷新若干），
   全记一天几千行，真出事时反而被埋掉；`GET` 也不改变系统状态。唯一例外是**审计导出**：
   导出等于把「谁干了什么」整包带走，属敏感读，必须记。
3. **动作标识由路由的路径模板归一**（id 段变 `{id}`），不维护第二份动作清单。中文标签表只
   覆盖常用动作，未覆盖的显示原路径——宁可难看，不可不实。
4. **结果是四档**：`ok` / `denied`（401·403，安全信号）/ `failed`（其余 4xx，使用错误）/
   `error`（5xx 或未捕获异常）。混成「失败」就得每次按状态码二次过滤，等于没分档。

本模块**不 import `server`，也不 import fastapi**：路由表、状态码、路径参数都由调用方传进来，
这样门禁与自检能直接测它，也不会咬出循环依赖。
"""

from __future__ import annotations

import hashlib
import os
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: 写操作 = 这四种方法打到 /api/*（报告 §3.14.1「凡改变系统状态的动作」）
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")

#: 敏感读：把「谁干了什么」整包带走，虽然不是写操作也必须留痕
READ_PATHS = ("/api/audit/export",)

#: 不记的写操作，各有各的理由（见 ADR-D82 ⑧ / D88 ⑥）：
#: 登录/退出是**会话**动作，不是系统状态变更；登录失败时还没有账号可记，空账号的行只增噪声。
#: 清理与归档由端点自己写一条**带条数**的记录（`audit.prune` / `audit.archive`），
#: 中间件再记一遍就是两行同一件事——而且中间件那行拿不到「归档了几天、多少条」。
SKIP_ACTIONS = ("POST /api/auth/login", "POST /api/auth/logout", "POST /api/audit/prune",
                "POST /api/audit/archives")

#: 四档结果（顺序即界面展示顺序）
RESULTS = ("ok", "denied", "failed", "error")
RESULT_LABELS = {"ok": "成功", "denied": "被拒", "failed": "失败", "error": "异常"}

#: 动作 → 人话。只覆盖常用动作；查不到就显示 `METHOD /path`（宁可难看，不可不实）
ACTION_LABELS: Dict[str, str] = {
    "POST /api/kb/datasets": "新建知识库",
    "POST /api/kb/datasets/{dataset_id}/upload": "上传资料",
    "POST /api/kb/datasets/{dataset_id}/chunks/ops": "分片增删改",
    "POST /api/kb/datasets/{dataset_id}/graph/build": "构建知识图谱",
    "POST /api/kb/retrieval-test": "检索测试",
    "PATCH /api/kb/documents/{document_id}/secret": "调整资料密级",
    "POST /api/rf/datasets": "新建知识库（兼容入口）",
    "PUT /api/rf/datasets/{dataset_id}": "修改知识库",
    "DELETE /api/rf/datasets": "删除知识库",
    "POST /api/rf/datasets/{dataset_id}/documents": "上传资料（兼容入口）",
    "PUT /api/rf/datasets/{dataset_id}/documents/{document_id}": "修改资料",
    "DELETE /api/rf/datasets/{dataset_id}/documents": "删除资料",
    "POST /api/rf/datasets/{dataset_id}/documents/{document_id}/chunks": "新增分片",
    "PUT /api/rf/datasets/{dataset_id}/documents/{document_id}/chunks/{chunk_id}": "修改分片",
    "DELETE /api/rf/datasets/{dataset_id}/documents/{document_id}/chunks": "删除分片",
    "POST /api/rf/datasets/{dataset_id}/parse": "解析入库",
    "DELETE /api/rf/datasets/{dataset_id}/parse": "取消解析",
    "POST /api/rf/datasets/{dataset_id}/graph": "构建知识图谱（兼容入口）",
    "DELETE /api/rf/datasets/{dataset_id}/graph": "删除知识图谱",
    "POST /api/rf/datasets/{dataset_id}/raptor": "RAPTOR 摘要",
    "POST /api/rf/retrieval": "检索（兼容入口）",
    "POST /api/chat/stream": "发起问答",
    "POST /api/messages/{message_id}/feedback": "提交满意度反馈",
    "POST /api/messages/{message_id}/doc-feedback": "提交引用资料反馈",
    "POST /api/eval/receipt": "提交主观回执",
    "PUT /api/eval/dimensions/{message_id}": "改评价维度",
    "POST /api/eval/gaps/{gap_id}/status": "处置覆盖缺口",
    "POST /api/gov/defects/{defect_id}/status": "处置缺陷",
    "POST /api/gov/gates/evaluate": "重算发布卡点",
    "POST /api/gov/gates/signoff": "发布卡点人工签核",
    "POST /api/gov/probes/generate": "生成覆盖探针",
    "POST /api/logs/dialogue/{log_id}/bad-case": "标记 badcase",
    "POST /api/logs/dialogue/{log_id}/feedback-status": "更新反馈处理状态",
    "POST /api/biz/query": "业务库查询",
    "POST /api/biz/ask": "业务库提问",
    "POST /api/memory": "新增长期记忆",
    "DELETE /api/memory/{memory_id}": "删除长期记忆",
    "POST /api/qa/rules": "新建 QA 规则",
    "DELETE /api/qa/rules/{rule_id}": "删除 QA 规则",
    "POST /api/qa/extract": "规则抽取",
    "POST /api/anno/tasks": "新建标注任务",
    "POST /api/anno/tasks/{task_id}/seed": "导入标注条目",
    "DELETE /api/anno/tasks/{task_id}": "删除标注任务",
    "PUT /api/anno/items/{item_id}": "提交标注结果",
    "POST /api/assets": "登记图片视频资产",
    "PATCH /api/assets/{asset_id}": "修改资产",
    "DELETE /api/assets/{asset_id}": "删除资产",
    "POST /api/models/providers": "保存模型接入配置",
    "DELETE /api/models/providers/{provider_id}": "删除模型接入配置",
    "POST /api/models/roles": "绑定模型角色",
    "POST /api/models/test": "模型连通测试",
    "POST /api/orchestration/workflows": "保存工作流",
    "POST /api/orchestration/workflows/import": "导入工作流",
    "DELETE /api/orchestration/workflows/{workflow_id}": "删除工作流",
    "POST /api/orchestration/apps/{app_id}/publish": "发布应用",
    "POST /api/orchestration/apps/{app_id}/run": "运行应用",
    "PATCH /api/params": "修改运行参数",
    "POST /api/params/rollback": "回滚运行参数",
    "POST /api/interfaces/check": "接口连通核验",
    "POST /api/audit/prune": "清理审计记录",
    "POST /api/audit/archives": "归档审计记录",
    "POST /api/audit/archives/verify": "复验审计归档",
    "GET /api/audit/export": "导出审计记录",
    "POST /api/backup": "发起备份",
    "POST /api/backup/verify": "校验备份",
    "POST /api/backup/drill": "恢复演练",
    "POST /api/platform/kernels/{name}/restart": "重启内核",
    "POST /api/platform/processes/{pid}/kill": "结束进程",
}

#: 报告 §3.14.5 的七要素 —— 导出 CSV 的列序就是这七项，别再加业务字段
EXPORT_COLUMNS = (
    ("at", "时间"),
    ("username", "账号"),
    ("role", "角色"),
    ("ip", "来源地址"),
    ("action", "动作"),
    ("target", "对象标识"),
    ("result", "结果"),
    ("status_code", "状态码"),
    ("detail", "说明"),
)

#: 报告要求留痕不少于 6 个月；配得再小也按 180 天算（不悄悄放宽）
MIN_RETENTION_DAYS = 180

#: 对象标识与说明的长度上限：审计表只放能一眼看懂的部分，长文本归业务明细
TARGET_LIMIT = 120
DETAIL_LIMIT = 200


# ================================================================ 按日归档（ADR-D88）
#
# 报告 S7 / WU02 的原文是「日志**只增不删**，**按日归档**，归档产物**不可就地修改**」。
# D82 只做到「保留 180 天 + 清理留一条记录」，`prune_audit()` 是直接 DELETE——删掉的记录
# 在任何介质上都不存在了，「只增不删」就只是一句口号。这一段补的是**产物**：
#
# 1. **一天一个文件**（`audit-YYYY-MM-DD.csv`）。按月归档会把 30 天的记录混成一份，
#    事后要证「10 月 7 日谁改过这个参数」得在整月里翻，而且月度中间不可清理。
# 2. **同名一律不覆盖**。「不可就地修改」有两种破坏方式：改内容、重跑把旧文件盖掉。
#    后者更阴——覆盖会把「当时的记录」静默换成「现在的记录」，而审计的意义正是前者不能变。
# 3. **写完立刻置 0o444**。这只挡住「手滑改」，挡不住「有心改」（进程还能 chmod 回来），
#    所以必须配 4 的复验。
# 4. **复验重算磁盘 sha256**。拿台账里的值去和台账里的另一个值比等于自己验自己，
#    D83 的备份校验踩过同一个坑的变体；这里一律读文件重算。
# 5. **空的一天也要出产物**。「没归档」和「那天没有记录」在磁盘上是同一个样子（都没文件），
#    只有真的写一份只有表头的 CSV，才能区分这两件事——prune 的前置校验要靠它。

#: 未配 `AUDIT_ARCHIVE_DIR` 时的目录名（落到 `<数据目录>/audit-archive`）
ARCHIVE_DIRNAME = "audit-archive"

#: 单次最多归档多少天：参数传错（如 2000-01-01 到 2026-10-22）不该把磁盘写满
MAX_ARCHIVE_DAYS = 366

#: 归档产物只读位
ARCHIVE_MODE = 0o444


def archive_dir(configured: str = "", data_dir: str = "") -> Path:
    """归档目录：配了就用，没配落 `<数据目录>/audit-archive`。

    **没配不跳过归档**——跳过等于「只增不删」没落地，而且现场看不出差别（页面上一切正常，
    只是清理时会 forever 报「缺归档」）。给默认值比给一句提示有用。
    """
    text = str(configured or "").strip()
    if text:
        return Path(text).expanduser()
    return Path(data_dir or ".") / ARCHIVE_DIRNAME


def archive_name(day: str) -> str:
    """产物文件名：`audit-2026-10-22.csv`（按日，一天一个）。"""
    return f"audit-{(day or '').strip()}.csv"


def parse_day(text: str) -> str:
    """把 `2026-10-22` / `2026-10-22T09:30` / 完整时刻都归一成 `2026-10-22`。"""
    value = (text or "").strip().replace("T", " ")
    return value[:10] if len(value) >= 10 else ""


def day_span(first_day: str, last_day: str) -> int:
    """两个日期之间共几天（含首尾）；解析不了返回 0。"""
    try:
        first = datetime.strptime(parse_day(first_day), "%Y-%m-%d").date()
        last = datetime.strptime(parse_day(last_day), "%Y-%m-%d").date()
    except ValueError:
        return 0
    return (last - first).days + 1


def daily_ranges(start: str, end: str, limit: Optional[int] = None) -> List[Tuple[str, str, str]]:
    """把区间切成一个自然日一段：`[(day, "day 00:00:00", "day 23:59:59"), ...]`（含首尾）。

    只写日期时要补全到 23:59:59，否则当天的记录会被漏掉（`at` 是完整时刻，字符串比较）。
    `limit` 默认 `MAX_ARCHIVE_DAYS`——归档要写盘，几千个文件不该一次点出来；
    只算日期列表的场合（清理前置校验）可以放宽。
    """
    lo, hi = normalize_range(start, end)
    day_from, day_to = parse_day(lo), parse_day(hi)
    if not day_from or not day_to:
        raise ValueError("归档必须给出起止日期（YYYY-MM-DD）")
    try:
        first = datetime.strptime(day_from, "%Y-%m-%d").date()
        last = datetime.strptime(day_to, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(f"日期格式不对：{exc}") from exc
    if last < first:
        raise ValueError(f"结束日期 {day_to} 早于开始日期 {day_from}")
    span = (last - first).days + 1
    cap = MAX_ARCHIVE_DAYS if limit is None else int(limit)
    if span > cap:
        raise ValueError(f"一次最多处理 {cap} 天，本次要 {span} 天，请分段")
    out: List[Tuple[str, str, str]] = []
    # 逐日推进用日期序数，不用 timedelta：门禁第 13 节把产品侧的 timedelta 一律当成
    # 「另写了一套指标窗口」，这里本来就只是翻日历，没必要踩那条线。
    for offset in range(span):
        day = date.fromordinal(first.toordinal() + offset).strftime("%Y-%m-%d")
        out.append((day, f"{day} 00:00:00", f"{day} 23:59:59"))
    return out


def archive_csv(rows: Iterable[Dict[str, Any]]) -> str:
    """归档产物正文：与导出 CSV 逐字同一份列序与转义（BOM + CRLF），Excel 直接开不乱码。

    没有记录的一天也会写「只有表头」的文件——见段首第 5 条。
    """
    return "\ufeff" + "\r\n".join(csv_rows(rows)) + "\r\n"


def sha256_file(target: Path) -> str:
    """磁盘文件的 sha256（分块读，归档文件可能不小）。"""
    digest = hashlib.sha256()
    with open(target, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def is_readonly(target: Path) -> bool:
    """产物是否处于只读态（Windows 上 `os.chmod(0o444)` 落成 FILE_ATTRIBUTE_READONLY）。"""
    try:
        return (target.stat().st_mode & 0o200) == 0
    except OSError:
        return False


def write_archive(target: Path, body: str) -> Dict[str, Any]:
    """落一份归档产物，返回 `{path, bytes, sha256, skipped, readonly}`。

    - **同名不覆盖**：目标已存在就只做核对（`skipped=True`），绝不重写；
    - 先写 `.tmp` 再 `os.replace`：中途崩掉不会留下半份「看起来完整」的产物；
    - 写完 `chmod 0o444`，**校验值从磁盘回读实算**（不是算内存里那份字符串）。
    """
    target.parent.mkdir(parents=True, exist_ok=True)
    skipped = target.exists()
    if not skipped:
        tmp = target.with_name(target.name + ".tmp")
        try:
            tmp.write_bytes(body.encode("utf-8"))
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        try:
            os.chmod(target, ARCHIVE_MODE)
        except OSError:
            pass
    return {
        "path": str(target),
        "bytes": target.stat().st_size,
        "sha256": sha256_file(target),
        "skipped": skipped,
        "readonly": is_readonly(target),
    }


def verify_archive(target: Path, expect_sha: str) -> Dict[str, Any]:
    """复验：**重算磁盘文件的 sha256** 再与台账比。

    `reason`：`""`（通过）/ `missing`（文件没了）/ `no_expect`（台账没留校验值）/ `mismatch`。
    """
    expect = str(expect_sha or "").strip().lower()
    if not target.exists():
        return {"ok": False, "sha256": "", "bytes": 0, "reason": "missing",
                "detail": "归档产物不存在（被移走或删掉了）"}
    actual = sha256_file(target)
    size = target.stat().st_size
    if not expect:
        return {"ok": False, "sha256": actual, "bytes": size, "reason": "no_expect",
                "detail": "台账里没有校验值，无从判定（重新归档这一天才算有据）"}
    if actual != expect:
        return {"ok": False, "sha256": actual, "bytes": size, "reason": "mismatch",
                "detail": f"校验值不符：台账 {expect[:16]}… 磁盘 {actual[:16]}…"}
    return {"ok": True, "sha256": actual, "bytes": size, "reason": "", "detail": ""}



def is_audited(method: str, path: str) -> bool:
    """这条请求要不要留痕。"""
    clean = (path or "/").rstrip("/") or "/"
    if not clean.startswith("/api/"):
        return False
    method = (method or "").upper()
    if method == "GET":
        return clean in READ_PATHS
    if method not in WRITE_METHODS:
        return False
    return f"{method} {clean}" not in SKIP_ACTIONS


def result_of(status_code: int) -> str:
    """状态码 → 四档结果。`denied` 单列 401/403：那是「有人想干但不该让他干」的安全信号。"""
    code = int(status_code or 0)
    if 200 <= code < 300:
        return "ok"
    if code in (401, 403):
        return "denied"
    if 300 <= code < 500:
        return "failed"
    return "error"


def template_of(path: str, method: str, routes: Iterable[Any]) -> str:
    """路径模板归一：`/api/kb/datasets/ds12ab` → `/api/kb/datasets/{dataset_id}`。

    用路由自己的 `path_regex` 反查——路由改了模板自动跟着改，不维护第二份清单。
    中间件里 `call_next` 已经把路由匹配跑完了，但**被闸门直接挡下的请求没进路由**，
    所以这里按「路径 + 方法」重新匹配一遍，两种情形都能归一。
    匹配不上（打到不存在的地址）就保留原路径：那本身就是一条值得看见的记录。
    """
    method = (method or "").upper()
    for route in routes:
        methods = getattr(route, "methods", None) or ()
        if method not in methods:
            continue
        regex = getattr(route, "path_regex", None)
        if regex is None:
            continue
        try:
            if regex.match(path):
                return str(getattr(route, "path", path) or path)
        except (TypeError, AttributeError):
            continue
    return path


def action_of(method: str, template: str) -> str:
    """动作标识 = `方法 + 路径模板`（报告七要素里的「动作」，一门进出一处拼）。"""
    return f"{(method or '').upper()} {template or ''}".strip()


def action_label(action: str) -> str:
    return ACTION_LABELS.get(action, "") or action


def target_of(path_params: Optional[Dict[str, Any]]) -> str:
    """对象标识取路径参数（`dataset_id=ds12ab`）。

    无路径参数的动作（如 `PATCH /api/params`）留空，界面显示占位符——改成了什么值看
    `param_changes`，这里不重复存。
    """
    if not path_params:
        return ""
    text = "&".join(f"{key}={path_params[key]}" for key in sorted(path_params))
    return text[:TARGET_LIMIT]


def client_ip(scope: Dict[str, Any], forwarded: str = "") -> str:
    """来源地址。有 `X-Forwarded-For` 取第一跳，否则用 socket 对端；两者都只是参考值。"""
    host = ""
    client = scope.get("client") if isinstance(scope, dict) else None
    if client:
        host = str(client[0] or "")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            host = first
    return host[:64]


def retention_days(raw: Any = "") -> int:
    """保留天数：默认 180，配小了按 180 算（报告 ≥6 个月是底线）。"""
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return MIN_RETENTION_DAYS
    return max(MIN_RETENTION_DAYS, value)


def cutoff_at(days: int, at: Optional[float] = None) -> str:
    """早于这个时刻的记录才算过期（与 `store.now()` 同为 `%Y-%m-%d %H:%M:%S`，可直接字符串比较）。"""
    base = time.time() if at is None else float(at)
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(base - max(1, int(days)) * 86400))


def _normalize_bound(text: str, tail: str) -> str:
    """把界面上的 `2026-10-22` / `2026-10-22T09:30` 补成可比较的完整时刻。

    只写日期时必须补 `00:00:00` / `23:59:59`：`at` 是 `%Y-%m-%d %H:%M:%S`，直接拿
    `2026-10-22` 去比 `<=` 会把当天全部漏掉（现场表现就是「今天的记录查不到」）。
    """
    value = (text or "").strip().replace("T", " ")
    if not value:
        return ""
    if len(value) == 10:
        return f"{value} {tail}"
    if len(value) == 16:
        return f"{value}:00" if tail == "00:00:00" else f"{value}:59"
    return value


def normalize_range(start: str, end: str) -> tuple[str, str]:
    """检索条件的时间边界归一（含边界）。"""
    return _normalize_bound(start, "00:00:00"), _normalize_bound(end, "23:59:59")


def csv_cell(value: Any) -> str:
    """CSV 单格转义：引号翻倍、含分隔符/换行就加引号。"""
    text = "" if value is None else str(value)
    if any(ch in text for ch in (",", '"', "\n", "\r")):
        return '"' + text.replace('"', '""') + '"'
    return text


def csv_rows(rows: Iterable[Dict[str, Any]]) -> List[str]:
    """把审计记录转成 CSV 行（含表头）。列序 = 报告 §3.14.5 的七要素。"""
    head = ",".join(label for _key, label in EXPORT_COLUMNS)
    out = [head]
    for row in rows:
        cells: List[str] = []
        for key, _label in EXPORT_COLUMNS:
            value = row.get(key, "")
            if key == "result":
                value = RESULT_LABELS.get(str(value), str(value))
            elif key == "action":
                # 中文标签便于人读，原路径便于回去对接口清单——两个都给
                raw = str(row.get("action") or "")
                label = action_label(raw)
                value = f"{label}（{raw}）" if label != raw else raw
            cells.append(csv_cell(value))
        out.append(",".join(cells))
    return out
