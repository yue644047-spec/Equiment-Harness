#!/usr/bin/env python3
"""部署自检（v2.0 六期 ③，依据 `docs/19` §4 六期）。

一条命令把**全链路**走一遍，逐项给通过 / 不通过 / 未验证，并落一份可归档的报告：

  S0 环境      Python 版本 / 平台 / 磁盘余量
  S1 登录      账号密码登录 → 取回身份（产品鉴权链路）
  S2 模型连通  对话 / 嵌入 / 重排 三个角色各真打一次端点
  S3 知识库构建 新建知识库
  S4 资料入库   上传自检样本 → 等解析完成 → 切片数 > 0
  S5 检索问答   检索测试命中 + 问答链带引用（并记首字延迟）
  S6 评价全链路 客观三项落库 + 主观回执 + 评价汇总 + 覆盖缺口
  S7 平台与图库 健康探针 / 显存预算 / 进程 / 内核 / 图库
  S8 清理       删除自检知识库（`--keep` 可保留）

**设计约束**：只用标准库——目标机（银河麒麟）上系统 python3 可直接跑，
不依赖产品 venv；所有写操作都发生在**自检专用知识库**里，最后默认清理。

用法：
  python deploy/d3000/selfcheck.py                       # 本机默认 http://127.0.0.1:8095
  python deploy/d3000/selfcheck.py --base http://127.0.0.1:8095 --keep
  python deploy/d3000/selfcheck.py --list                # 只列检查项
  python deploy/d3000/selfcheck.py --selftest            # 不联网，验报告渲染与判定逻辑

报告归档目录：`deploy/d3000/reports/selfcheck-<时间>/`（selfcheck.md / selfcheck.json）。
退出码：0 = 全通过；其它 = 失败项数（>100 时取 100），方便脚本判断。
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import platform
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_OUT = ROOT / "deploy" / "d3000" / "reports"
DEFAULT_BASE = os.environ.get("EQUIPMENT_SELFCHECK_BASE", "http://127.0.0.1:8095")
SELFCHECK_DATASET_PREFIX = "自检知识库"
SAMPLE_FILENAME = "自检样本.md"
SAMPLE_TEXT = """# 自检样本（部署自检专用，非交付资料）

## ZJ-001 滤芯更换周期
滤芯更换周期为每 500 工作小时或 12 个月，以先到为准。油液污染严重或压差报警时应提前更换。

## ZJ-002 更换滤芯前的安全准备
更换滤芯前必须先将系统泄压至 0 MPa，并确认蓄能器已卸压；禁止带压拆卸滤芯壳体。

## ZJ-003 缸盖螺栓拧紧力矩
缸盖螺栓 M16 的拧紧力矩为 180 N·m，分三次拧紧：60 N·m → 120 N·m → 180 N·m，按对角交叉顺序进行。
"""
SAMPLE_QUESTION = "自检样本 ZJ-001 规定的滤芯更换周期是多少？"

CHECK_PLAN = [
    ("S0", "环境", "Python / 平台 / 磁盘余量"),
    ("S1", "登录", "账号密码登录并取回身份"),
    ("S2", "模型连通", "对话 / 嵌入 / 重排三角色各真打一次"),
    ("S3", "知识库构建", "新建知识库"),
    ("S4", "资料入库", "上传自检样本 → 解析 → 切片数 > 0"),
    ("S5", "检索问答", "检索命中 + 问答链带引用"),
    ("S6", "评价全链路", "客观三项落库 + 主观回执 + 汇总 + 缺口"),
    ("S7", "平台与图库", "健康探针 / 显存 / 进程 / 内核 / 图库"),
    ("S8", "清理", "删除自检知识库"),
]


# ----------------------------------------------------------------- HTTP 客户端

class Client:
    def __init__(self, base: str, timeout: int = 300):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def _open(self, request: urllib.request.Request):
        return self.opener.open(request, timeout=self.timeout)

    def get_json(self, path: str) -> Dict[str, Any]:
        with self._open(urllib.request.Request(self.base + path)) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))

    def post_json(self, path: str, payload: Dict[str, Any], method: str = "POST") -> Dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=body, method=method,
                                         headers={"Content-Type": "application/json"})
        with self._open(request) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))

    def status(self, path: str) -> int:
        try:
            with self._open(urllib.request.Request(self.base + path)) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code

    def upload(self, path: str, filename: str, content: bytes) -> Dict[str, Any]:
        boundary = "----selfcheck" + uuid.uuid4().hex
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        head = ("--%s\r\nContent-Disposition: form-data; name=\"files\"; filename=\"%s\"\r\n"
                "Content-Type: %s\r\n\r\n" % (boundary, filename, content_type)).encode("utf-8")
        tail = ("\r\n--%s--\r\n" % boundary).encode("utf-8")
        body = head + content + tail
        request = urllib.request.Request(self.base + path, data=body, method="POST",
                                         headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
        with self._open(request) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))

    def stream_chat(self, question: str) -> Dict[str, Any]:
        body = json.dumps({"query": question, "conversation_id": ""}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + "/api/chat/stream", data=body,
                                         headers={"Content-Type": "application/json",
                                                  "Accept": "text/event-stream"})
        out: Dict[str, Any] = {"ttft_ms": None, "total_ms": None, "chars": 0, "message_id": "",
                               "conversation_id": "", "resources": [], "no_hit": None, "error": "",
                               "mode": ""}
        event = ""
        started = time.perf_counter()
        with self._open(request) as response:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event: "):
                    event = line[len("event: "):].strip()
                    continue
                if not line.startswith("data: "):
                    continue
                try:
                    data = json.loads(line[len("data: "):])
                except json.JSONDecodeError:
                    continue
                if event == "message":
                    delta = data.get("answer") or ""
                    if delta and out["ttft_ms"] is None:
                        out["ttft_ms"] = int((time.perf_counter() - started) * 1000)
                    out["chars"] += len(delta)
                elif event == "message_end":
                    out["message_id"] = data.get("message_id") or ""
                    out["conversation_id"] = data.get("conversation_id") or ""
                    meta = data.get("metadata") or {}
                    out["resources"] = meta.get("retriever_resources") or []
                    retrieval = meta.get("retrieval") or {}
                    out["mode"] = str(retrieval.get("mode") or "")
                    out["no_hit"] = bool((meta.get("evaluation") or {}).get("no_hit"))
                elif event == "error":
                    out["error"] = str(data.get("message") or "链路报错")
        out["total_ms"] = int((time.perf_counter() - started) * 1000)
        return out


# ----------------------------------------------------------------- 检查框架

class Report:
    def __init__(self) -> None:
        self.items: List[Dict[str, Any]] = []

    def add(self, code: str, name: str, status: str, detail: str,
            evidence: Optional[Dict[str, Any]] = None, elapsed_ms: Optional[int] = None) -> Dict[str, Any]:
        item = {"code": code, "name": name, "status": status, "detail": detail,
                "evidence": evidence or {}, "elapsed_ms": elapsed_ms}
        self.items.append(item)
        mark = {"pass": "[ok]", "fail": "[FAIL]", "skip": "[skip]"}.get(status, "[?]")
        print("  %-6s %-10s %s %s" % (mark, code, name, detail[:110]))
        return item

    @property
    def failures(self) -> List[Dict[str, Any]]:
        return [item for item in self.items if item["status"] == "fail"]

    def counts(self) -> Dict[str, int]:
        counts = {"pass": 0, "fail": 0, "skip": 0}
        for item in self.items:
            counts[item["status"]] = counts.get(item["status"], 0) + 1
        return counts


def extract_docs(listing: Dict[str, Any]) -> List[Dict[str, Any]]:
    """文档列表接口的形态兼容：`{"documents": [...]}` 与 `{"data": {"docs": [...]}}` 都吃。"""
    items = listing.get("documents")
    if items is None:
        data = listing.get("data")
        if isinstance(data, dict):
            items = data.get("docs") or data.get("documents") or []
        elif isinstance(data, list):
            items = data
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def run_checks(client: Client, report: Report, args: argparse.Namespace) -> None:
    # ---------------- S0 环境
    started = time.perf_counter()
    usage = shutil.disk_usage(str(Path(args.out).anchor or "/"))
    free_gb = usage.free / (1 << 30)
    status = "pass" if free_gb >= 5 else "fail"
    report.add("S0", "环境", status,
               "python %s / %s / 磁盘余量 %.1f GB" % (platform.python_version(), platform.platform(), free_gb),
               {"python": platform.python_version(), "platform": platform.platform(),
                "machine": platform.machine(), "disk_free_gb": round(free_gb, 1),
                "hostname": socket.gethostname()},
               int((time.perf_counter() - started) * 1000))

    # ---------------- S1 登录
    started = time.perf_counter()
    try:
        me = client.post_json("/api/auth/login", {"username": args.user, "password": args.password})
        who = client.get_json("/api/auth/me")
        ok = bool(who.get("username"))
        report.add("S1", "登录", "pass" if ok else "fail",
                   "登录成功：%s（%s / %s）" % (who.get("username"), who.get("display"), who.get("role")),
                   {"login": me, "me": who}, int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S1", "登录", "fail", "登录失败：%s" % exc)
        return  # 后面全都依赖登录，直接停

    # ---------------- S2 模型连通
    roles = {"chat": "对话", "embedding": "嵌入", "rerank": "重排"}
    detail_rows: Dict[str, Any] = {}
    failed_roles: List[str] = []
    for role, label in roles.items():
        started = time.perf_counter()
        try:
            result = client.post_json("/api/models/test", {"role": role})
            ok = bool(result.get("ok"))
            detail_rows[role] = result
            if not ok:
                failed_roles.append(label)
            report.add("S2.%s" % role, "模型连通 · " + label, "pass" if ok else "fail",
                       "%s：%s" % (label, str(result.get("detail") or result.get("error") or result)[:120]),
                       {"role": role, "result": result},
                       int((time.perf_counter() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            failed_roles.append(label)
            report.add("S2.%s" % role, "模型连通 · " + label, "fail", "%s 探针异常：%s" % (label, exc))

    # ---------------- S3 知识库构建
    started = time.perf_counter()
    dataset_id = ""
    dataset_name = "%s-%s" % (SELFCHECK_DATASET_PREFIX, time.strftime("%Y%m%d-%H%M%S"))
    try:
        created = client.post_json("/api/kb/datasets", {"name": dataset_name,
                                                        "description": "部署自检专用（可删除）"})
        dataset_id = str((created.get("dataset") or {}).get("id") or "")
        ok = bool(dataset_id)
        report.add("S3", "知识库构建", "pass" if ok else "fail",
                   "已建知识库 %s（id=%s）" % (dataset_name, dataset_id[:12]),
                   {"name": dataset_name, "dataset_id": dataset_id},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S3", "知识库构建", "fail", "建库失败：%s" % exc)
        return

    # ---------------- S4 资料入库
    started = time.perf_counter()
    document_id = ""
    chunk_count = 0
    doc_status = ""
    try:
        uploaded = client.upload("/api/kb/datasets/%s/upload" % dataset_id, SAMPLE_FILENAME,
                                 SAMPLE_TEXT.encode("utf-8"))
        document_id = str((uploaded.get("uploaded") or [{}])[0].get("id") or "")
        if uploaded.get("failed"):
            report.add("S4", "资料入库", "fail", "上传失败：%s" % uploaded["failed"])
        else:
            deadline = time.time() + args.parse_timeout
            while time.time() < deadline:
                listing = client.get_json("/api/kb/datasets/%s/documents" % dataset_id)
                docs = extract_docs(listing)
                target = next((item for item in docs if item.get("id") == document_id), None)
                if target:
                    doc_status = str(target.get("status") or target.get("run") or "")
                    chunk_count = int(target.get("chunk_count") or 0)
                    if doc_status.upper() in ("DONE", "FAIL", "FAILED", "ERROR") or chunk_count > 0:
                        break
                time.sleep(3)
            ok = chunk_count > 0 and doc_status.upper() not in ("FAIL", "FAILED", "ERROR")
            report.add("S4", "资料入库", "pass" if ok else "fail",
                       "状态 %s / 切片 %d（样本 %d 字）" % (doc_status or "未知", chunk_count, len(SAMPLE_TEXT)),
                       {"document_id": document_id, "status": doc_status, "chunk_count": chunk_count},
                       int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S4", "资料入库", "fail", "入库异常：%s" % exc)

    # ---------------- S5 检索问答
    started = time.perf_counter()
    hits = 0
    first_hit = ""
    try:
        retrieval = client.post_json("/api/kb/retrieval-test",
                                     {"question": SAMPLE_QUESTION, "dataset_ids": [dataset_id], "top_k": 5})
        chunks = retrieval.get("chunks") or retrieval.get("data") or []
        hits = len(chunks)
        first_hit = (chunks[0].get("content") or "")[:60] if chunks else ""
        ok = hits > 0 and any(keyword in (first_hit + "".join(
            (item.get("content") or "") for item in chunks[:3])) for keyword in ("500 工作小时", "500"))
        report.add("S5.1", "检索命中", "pass" if ok else "fail",
                   "命中 %d 条；首条：%s" % (hits, first_hit.replace("\n", " ")),
                   {"hits": hits, "first": first_hit, "mode": retrieval.get("mode")},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S5.1", "检索命中", "fail", "检索异常：%s" % exc)

    started = time.perf_counter()
    answer: Dict[str, Any] = {}
    try:
        answer = client.stream_chat(SAMPLE_QUESTION)
        resources = answer.get("resources") or []
        with_citation = [item for item in resources if item.get("document_name")]
        ok = bool(answer.get("message_id")) and answer.get("chars", 0) > 0 and len(with_citation) > 0
        report.add("S5.2", "检索问答（带引用）", "pass" if ok else "fail",
                   "首字 %sms / 总 %sms / 答案 %d 字 / 引用 %d 条%s" % (
                       answer.get("ttft_ms"), answer.get("total_ms"), answer.get("chars"),
                       len(with_citation), "（未命中）" if answer.get("no_hit") else ""),
                   {"ttft_ms": answer.get("ttft_ms"), "total_ms": answer.get("total_ms"),
                    "chars": answer.get("chars"), "mode": answer.get("mode"),
                    "resources": [{"document_name": item.get("document_name"),
                                   "doc_no": item.get("doc_no"), "version": item.get("version"),
                                   "clause_no": item.get("clause_no")} for item in with_citation[:3]],
                    "no_hit": answer.get("no_hit"), "error": answer.get("error")},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S5.2", "检索问答（带引用）", "fail", "问答异常：%s" % exc)

    # ---------------- S6 评价全链路
    message_id = answer.get("message_id") or ""
    started = time.perf_counter()
    if not message_id:
        report.add("S6.1", "客观三项落库", "skip", "上一步没拿到 message_id，无法验证")
    else:
        try:
            view = client.get_json("/api/eval/dimensions/%s" % message_id)
            objective = view.get("objective") or {}
            # 客观三项口径 = FA/KC/RE（docs/01 V2.2 与 docs/16 ADR-D66：CL 已退出权重，
            # 落到 diagnostic）。此前这里读的是 cl，只有跑在四期之前的旧进程上才会绿。
            scored = [key for key in ("fa", "kc", "re") if objective.get(key) is not None]
            ok = len(scored) == 3 or bool(view.get("no_hit"))
            report.add("S6.1", "客观三项落库", "pass" if ok else "fail",
                       "FA/KC/RE = %s/%s/%s（来源 %s）%s" % (
                           objective.get("fa"), objective.get("kc"), objective.get("re"),
                           objective.get("source"), "未命中（客观三项不适用）" if view.get("no_hit") else ""),
                       {"message_id": message_id, "objective": objective,
                        "diagnostic": view.get("diagnostic"),
                        "no_hit": view.get("no_hit"), "gaps": len(view.get("gaps") or [])},
                       int((time.perf_counter() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            report.add("S6.1", "客观三项落库", "fail", "取评价维度失败：%s" % exc)

    started = time.perf_counter()
    try:
        receipt = client.post_json("/api/eval/receipt", {"message_id": message_id,
                                                         "conversation_id": answer.get("conversation_id") or "",
                                                         "satisfaction": 5, "usefulness": 5, "experience": 4,
                                                         "comment": "部署自检样本回执"})
        summary = receipt.get("summary") or {}
        ok = bool(receipt.get("ok")) and bool(summary)
        report.add("S6.2", "主观回执 + 评价汇总", "pass" if ok else "fail",
                   "回执 ok=%s；汇总键 %s" % (receipt.get("ok"), ",".join(sorted(summary.keys()))[:80]),
                   {"ok": receipt.get("ok"), "summary": summary},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S6.2", "主观回执 + 评价汇总", "fail", "回执失败：%s" % exc)

    started = time.perf_counter()
    try:
        feedback = client.post_json("/api/messages/%s/feedback" % message_id,
                                    {"rating": "like", "content": "部署自检样本"})
        gaps = client.get_json("/api/eval/gaps")
        report.add("S6.3", "评价反馈与覆盖缺口", "pass" if feedback.get("ok") else "fail",
                   "反馈 ok=%s；缺口清单 %d 条" % (feedback.get("ok"), len(gaps.get("gaps") or [])),
                   {"ok": feedback.get("ok"), "gaps": len(gaps.get("gaps") or [])},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S6.3", "评价反馈与覆盖缺口", "fail", "反馈或缺口接口异常：%s" % exc)

    # ---------------- S7 平台与图库
    started = time.perf_counter()
    try:
        health = client.get_json("/api/health")
        services = health.get("services") or []
        down = [item["name"] for item in services if not item.get("up")]
        report.add("S7.1", "健康探针", "pass" if not down else "fail",
                   "探针 %d 项，异常 %d 项%s" % (len(services), len(down), ("：" + "、".join(down[:5])) if down else ""),
                   {"services": services}, int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S7.1", "健康探针", "fail", "健康接口异常：%s" % exc)

    started = time.perf_counter()
    try:
        vram = client.get_json("/api/platform/vram")
        report.add("S7.2", "显存预算", "pass", "显存视图已返回（%s）" % str(vram)[:100],
                   {"vram": vram}, int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S7.2", "显存预算", "fail", "显存接口异常：%s" % exc)

    started = time.perf_counter()
    try:
        processes = client.get_json("/api/platform/processes")
        kernels = client.get_json("/api/engine/health")
        graph = client.get_json("/api/graph/status")
        rows = processes.get("processes") or processes.get("data") or []
        report.add("S7.3", "进程 / 内核 / 图库", "pass",
                   "进程 %d 个；内核 %s；图库 backend=%s reachable=%s" % (
                       len(rows), str(kernels)[:60], graph.get("backend"), graph.get("reachable")),
                   {"processes": len(rows), "kernels": kernels, "graph": graph},
                   int((time.perf_counter() - started) * 1000))
    except Exception as exc:  # noqa: BLE001
        report.add("S7.3", "进程 / 内核 / 图库", "fail", "平台接口异常：%s" % exc)

    # ---------------- S8 清理
    started = time.perf_counter()
    if args.keep:
        report.add("S8", "清理", "skip", "按 --keep 保留自检知识库 %s（记得人工删除）" % dataset_name)
    else:
        try:
            client.post_json("/api/rf/datasets", {"ids": [dataset_id]}, method="DELETE")
            listing = client.get_json("/api/kb/datasets")
            left = [item for item in (listing.get("datasets") or []) if item.get("id") == dataset_id]
            report.add("S8", "清理", "pass" if not left else "fail",
                       "自检知识库已删除" if not left else "自检知识库仍在，请人工清理",
                       {"dataset_id": dataset_id}, int((time.perf_counter() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            report.add("S8", "清理", "fail", "删除自检知识库失败（请人工清理）：%s" % exc)


# ----------------------------------------------------------------- 报告

def render_md(report: Report, args: argparse.Namespace, started_at: str,
              elapsed_ms: int) -> str:
    counts = report.counts()
    lines = ["# 部署自检报告（v2.0 六期 ③）", "",
             "| 项 | 内容 |", "| --- | --- |",
             "| 生成时间 | %s |" % started_at,
             "| 被测地址 | %s |" % args.base,
             "| 结论标签 | **%s** |" % ("本机验证（开发机）" if sys.platform.startswith("win")
                                     else "目标机验证"),
             "| 执行机 | %s / %s / %s / python %s |" % (
                 socket.gethostname(), platform.platform(), platform.machine(),
                 platform.python_version()),
             "| 结果 | 通过 %d / 失败 %d / 跳过 %d，用时 %.1fs |" % (
                 counts.get("pass", 0), counts.get("fail", 0), counts.get("skip", 0), elapsed_ms / 1000.0),
             "| 总体判定 | **%s** |" % ("通过" if not report.failures else "不通过"),
             "",
             "## 1 检查项", "",
             "| 编号 | 检查项 | 结果 | 说明 |", "| --- | --- | --- | --- |"]
    for item in report.items:
        mark = {"pass": "通过", "fail": "**不通过**", "skip": "跳过"}.get(item["status"], item["status"])
        lines.append("| %s | %s | %s | %s |" % (item["code"], item["name"], mark,
                                                item["detail"].replace("\n", " ").replace("|", "/")))
    lines += ["", "## 2 逐项证据", ""]
    for item in report.items:
        if not item.get("evidence"):
            continue
        lines.append("**%s %s**" % (item["code"], item["name"]))
        lines.append("")
        lines.append("```json")
        lines.append(json.dumps(item["evidence"], ensure_ascii=False, indent=2)[:4000])
        lines.append("```")
        lines.append("")
    fails = report.failures
    lines += ["## 3 处置", ""]
    if not fails:
        lines += ["- 全部检查项通过。",
                  "- 目标机（ARM64）仍需按 `deploy/d3000/ACCEPTANCE.md` 复跑本脚本并存档。"]
    else:
        lines += ["- 以下项未通过，**先解决再继续**："]
        for item in fails:
            lines += ["  - `%s %s`：%s" % (item["code"], item["name"], item["detail"])]
        lines += ["- 若失败项属「模型未切换 / 权重未摆渡 / 目标机未装」，这是**部署问题**，不是产品缺陷；"
                  "修完重跑本脚本。"]
    lines += ["", "> 判据来源：`docs/19` §4 六期 ③、`docs/16` ADR-D65；口径不在这里定义，脚本只做取证。", ""]
    return "\n".join(lines) + "\n"


def cmd_selftest(_args: argparse.Namespace) -> int:
    """不联网自测：报告渲染 / 判定 / 退出码逻辑。"""
    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    report = Report()
    report.add("S0", "环境", "pass", "ok")
    report.add("S1", "登录", "fail", "账号密码错误")
    report.add("S2", "模型连通", "skip", "未配置")
    expect(len(report.failures) == 1, "失败项应计为 1")
    expect(report.counts()["pass"] == 1, "通过项应计为 1")

    class FakeArgs:
        base = "http://127.0.0.1:8095"
        user = "admin"
        password = "admin123"

    text = render_md(report, FakeArgs(), "2026-10-09T00:00:00", 1234)
    expect("部署自检报告" in text, "报告应有标题")
    expect("**不通过**" in text, "有失败项时总体判定应为不通过")
    expect("S1 登录" in text and "账号密码错误" in text, "失败项应进处置清单")
    expect("本机验证" in text or "目标机验证" in text, "报告应带结论标签")

    empty = Report()
    empty.add("S0", "环境", "pass", "ok")
    text2 = render_md(empty, FakeArgs(), "2026-10-09T00:00:00", 10)
    expect("全部检查项通过" in text2, "全通过时应给通过结论")
    expect(len(CHECK_PLAN) == 9, "检查计划应为 9 组")
    expect(any(code == "S5" for code, _n, _d in CHECK_PLAN), "检查计划应含检索问答")

    for label in failures:
        print("  [FAIL] " + label)
    print("部署自检脚本自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="部署自检：登录 / 模型 / 建库 / 入库 / 检索问答 / 评价 全链路")
    parser.add_argument("--base", default=DEFAULT_BASE, help="产品地址（默认 http://127.0.0.1:8095）")
    parser.add_argument("--user", default=os.environ.get("EQUIPMENT_SELFCHECK_USER", "admin"))
    parser.add_argument("--password", default=os.environ.get("EQUIPMENT_SELFCHECK_PASSWORD", "admin123"))
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="报告输出目录")
    parser.add_argument("--timeout", type=int, default=300, help="单次请求超时（秒）")
    parser.add_argument("--parse-timeout", dest="parse_timeout", type=int, default=180,
                        help="等待解析完成的最长时间（秒）")
    parser.add_argument("--keep", action="store_true", help="保留自检知识库（默认跑完删除）")
    parser.add_argument("--list", action="store_true", help="只列检查项")
    parser.add_argument("--selftest", action="store_true", help="自测（不联网）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    if args.list:
        for code, name, detail in CHECK_PLAN:
            print("  %-6s %-12s %s" % (code, name, detail))
        return 0

    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    print("部署自检开始：%s（%s）" % (started_at, args.base))
    print("-" * 78)
    report = Report()
    started = time.perf_counter()
    try:
        client = Client(args.base, timeout=args.timeout)
        run_checks(client, report, args)
    except Exception as exc:  # noqa: BLE001
        report.add("SX", "自检中断", "fail", "自检过程异常终止：%s" % exc)
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    counts = report.counts()
    print("-" * 78)
    print("结果：通过 %d / 失败 %d / 跳过 %d（%.1fs）" % (
        counts.get("pass", 0), counts.get("fail", 0), counts.get("skip", 0), elapsed_ms / 1000.0))

    out_dir = Path(args.out) / ("selfcheck-" + time.strftime("%Y%m%d-%H%M%S"))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "selfcheck.md").write_text(render_md(report, args, started_at, elapsed_ms), encoding="utf-8")
    (out_dir / "selfcheck.json").write_text(json.dumps(
        {"generated_at": started_at, "base": args.base, "counts": counts, "elapsed_ms": elapsed_ms,
         "overall": "pass" if not report.failures else "fail", "items": report.items},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("报告已归档：%s" % out_dir)
    if not report.failures:
        print("部署自检：全部通过。")
        return 0
    print("部署自检：未通过 %d 项，见报告第 3 节。" % len(report.failures))
    return min(len(report.failures), 100)


if __name__ == "__main__":
    raise SystemExit(main())
