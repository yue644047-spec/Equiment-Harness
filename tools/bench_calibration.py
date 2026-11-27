"""参数标定（v2.0 六期 ①，依据 `docs/19` §4 六期）。

标定什么：
  * **首 token 响应**（首字延迟，ms）—— 端到端（含检索）与模型端点两路；
  * **输出吞吐** —— 端到端记 字符/秒；模型端点记 token/秒（用返回的 usage）；
  * **显存占用** —— 采样前 / 采样中 / 采样后，并给出占用 TOP 进程。

为什么要有这个东西：`docs/01` 的 P1 要求「首字 ≤ 10s」，但此前**没有固定题集的可复现记录**。
本工具用**已版本化的固定题集**（默认 `eval_service/golden_set.jsonl`，12 条装备域题，
见 `docs/01` §12.2）跑一轮，把数字与报告落盘，供复核与跨版本对比。

判读纪律（`docs/16` R6）：
  * 本机是 **RTX 4060 Ti 16GB 开发机**，对话模型走**公网 DeepSeek**，与目标机
    （智盒 d3000 / 32GB 国产 GPGPU / Qwen3-30B-A3B-W4A8）**不是一回事**；
  * 本机跑出来的数一律标注「本机验证」，**不得据此写「已适配」**；目标机须重跑。

用法：
  python tools/bench_calibration.py --list                      # 看固定题集
  python tools/bench_calibration.py --run                       # 本机跑一轮（端到端 + 模型端点）
  python tools/bench_calibration.py --run --engine product      # 只跑端到端
  python tools/bench_calibration.py --from-log                  # 只用首字埋点汇总
  python tools/bench_calibration.py --selftest                  # 算法自测（不联网、不起服务）
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _shared_stats import (fmt, iso_now, mean_stats, percentile, rate_stats,  # noqa: E402
                           rel, sha256_file, stamp, verdict_mark, write_json)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SET = ROOT / "eval_service" / "golden_set.jsonl"
DEFAULT_ENV_FILE = ROOT / "platform" / "config" / "equipment.env"
DEFAULT_OUT = ROOT / "deploy" / "d3000" / "reports"
DEFAULT_BASE = "http://127.0.0.1:8095"
LATENCY_LOG = ROOT / "platform" / "data" / "metrics" / "chat_latency.jsonl"
GPU_TOOLS = [
    ("nvidia-smi", ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader"]),
    ("mx-smi", ["mx-smi"]),
    ("ixsmi", ["ixsmi"]),
    ("cnmon", ["cnmon", "info"]),
    ("brsmi", ["brsmi"]),
]
GPU_APPS = ("nvidia-smi", ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                           "--format=csv,noheader"])


# ----------------------------------------------------------------- 基础工具

def load_env_file(path: Path) -> Dict[str, str]:
    """读 KEY=VALUE 配置（`platform/config/equipment.env`）——只读，不改。"""
    values: Dict[str, str] = {}
    if not Path(path).exists():
        return values
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def run_cmd(argv: List[str], timeout: int = 20) -> Optional[str]:
    """跑一条采样命令并把 stdout 读回来。

    刻意**不用管道**：DSH 的受限模式下子进程开不了命名管道（piped stdio 会 EPERM），
    所以这里把 stdout 落到临时文件再读——在 Windows 与银河麒麟上都成立。
    """
    import tempfile

    handle = tempfile.NamedTemporaryFile("w+", suffix=".out", delete=False, encoding="utf-8")
    handle.close()
    try:
        with open(handle.name, "w", encoding="utf-8") as sink:
            done = subprocess.run(argv, stdout=sink, stderr=subprocess.DEVNULL, timeout=timeout)
        if done.returncode != 0:
            return None
        text = Path(handle.name).read_text(encoding="utf-8", errors="replace")
        return text
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            Path(handle.name).unlink()
        except OSError:
            pass


def gpu_snapshot() -> Dict[str, Any]:
    """显存快照。国产 GPGPU 的厂商工具名先自动探测，探不到就如实记「未验证」。"""
    for name, argv in GPU_TOOLS:
        if shutil.which(argv[0]) is None:
            continue
        out = run_cmd(argv)
        if not out:
            continue
        text = out.strip().splitlines()[0] if out.strip() else ""
        parts = [item.strip() for item in text.split(",")]
        numbers = [int(item.replace("MiB", "").replace("MB", "").strip())
                   for item in parts if item.replace("MiB", "").replace("MB", "").strip().isdigit()]
        snapshot: Dict[str, Any] = {"tool": name, "raw": text.strip()}
        if len(numbers) >= 2:
            snapshot["memory_total_mb"] = numbers[-2]
            snapshot["memory_used_mb"] = numbers[-1]
        apps = run_cmd(list(GPU_APPS[1])) if shutil.which(GPU_APPS[0]) else None
        if apps:
            snapshot["processes"] = [line.strip() for line in apps.strip().splitlines() if line.strip()]
        return snapshot
    return {"tool": "", "raw": "", "note": "未找到可用的显存采样工具（nvidia-smi / mx-smi / ixsmi / cnmon / brsmi），显存项记「未验证」"}


def users_from_env(env_values: Dict[str, str]) -> Tuple[str, str]:
    """从 PRODUCT_USERS 里取管理员账号（形如 `用户名:口令:显示名:角色`）。

    目标机的 `equipment.d3000.env.template` 要求把口令换成强口令，
    所以回归步骤不能假定 admin123——能从配置里读就读，读不到再回落。

    **口令已哈希时（ADR-D93）返回空口令**：PBKDF2 是单向的，配置里读不到原口令，
    再把它当口令去登录必然失败。此时必须用 `--password` 显式传入（回归用的测试口令）。
    """
    raw = env_values.get("PRODUCT_USERS", "")
    for chunk in raw.split(","):
        parts = chunk.split(":")
        if len(parts) >= 4 and parts[3].strip() == "admin":
            stored = parts[1].strip()
            if stored.startswith("pbkdf2_sha256$"):
                return parts[0].strip(), ""
            return parts[0].strip(), stored
    return "", ""


def compare_with_baseline(current: Dict[str, Any], baseline: Dict[str, Any]) -> Dict[str, Any]:
    """与上一版本的基线比：**空回答/报错不得增加、未命中不得增加、首字 P95 不得恶化 1.5 倍**。

    这三个判据故意只卡"变坏"，不卡"变好"——升级回归的目的是发现退化，不是追平数字。
    """
    items: List[Dict[str, Any]] = []

    def metric(name: str, base: Any, now: Any, limit: str, ok: bool) -> None:
        items.append({"metric": name, "baseline": base, "current": now, "rule": limit, "ok": ok})

    base_err = int((baseline.get("end_to_end_summary") or {}).get("errors") or 0)
    now_err = int((current.get("end_to_end_summary") or {}).get("errors") or 0)
    metric("空回答/链路报错", base_err, now_err, "不得增加", now_err <= base_err)

    base_miss = int((baseline.get("end_to_end_summary") or {}).get("no_hit") or 0)
    now_miss = int((current.get("end_to_end_summary") or {}).get("no_hit") or 0)
    metric("知识库未覆盖", base_miss, now_miss, "不得增加", now_miss <= base_miss)

    base_p95 = ((baseline.get("end_to_end_summary") or {}).get("ttft_ms") or {}).get("p95")
    now_p95 = ((current.get("end_to_end_summary") or {}).get("ttft_ms") or {}).get("p95")
    if isinstance(base_p95, (int, float)) and base_p95 > 0 and isinstance(now_p95, (int, float)):
        metric("首字 P95 (ms)", round(base_p95), round(now_p95), "不得超基线 1.5 倍",
               now_p95 <= base_p95 * 1.5)
    else:
        metric("首字 P95 (ms)", base_p95, now_p95, "基线缺失，无法比", True)

    same_set = (baseline.get("question_set") or {}).get("sha256") == (current.get("question_set") or {}).get("sha256")
    metric("固定题集一致", (baseline.get("question_set") or {}).get("sha256", "")[:12],
           (current.get("question_set") or {}).get("sha256", "")[:12],
           "必须同一套题（否则对比无意义）", bool(same_set))
    return {"ok": all(item["ok"] for item in items), "items": items,
            "baseline_generated_at": baseline.get("generated_at", ""),
            "baseline_label": baseline.get("label", "")}


def render_regression(regression: Dict[str, Any]) -> List[str]:
    lines = ["", "## 7 与基线对比（升级回归判据）", "",
             "| 指标 | 基线 | 本次 | 规则 | 判定 |", "| --- | --- | --- | --- | --- |"]
    for item in regression.get("items", []):
        lines.append("| %s | %s | %s | %s | %s |" % (
            item["metric"], item["baseline"], item["current"], item["rule"],
            "通过" if item["ok"] else "**不通过**"))
    lines += ["", "> 基线来自上一版本成功回归的 `bench.json`（%s，%s）。" % (
        regression.get("baseline_generated_at", "?"), regression.get("baseline_label", "?")), ""]
    return lines


def execution_label() -> str:
    """本机 / 目标机标签：Windows 一律算开发机（本机验证）。"""
    if sys.platform.startswith("win"):
        return "本机验证（开发机）"
    if platform.machine().lower() in ("aarch64", "arm64"):
        return "目标机验证（ARM64）"
    return "目标机验证（非 ARM64）"


def load_question_set(path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        question = str(row.get("question") or "").strip()
        if not question:
            continue
        items.append({"id": str(row.get("id") or "q%d" % (len(items) + 1)),
                      "question": question,
                      "tags": row.get("tags") or []})
    return items


# ----------------------------------------------------------------- HTTP

class Client:
    def __init__(self, base: str, timeout: int = 180):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def post_json(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=body,
                                         headers={"Content-Type": "application/json"})
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))

    def get_json(self, path: str) -> Dict[str, Any]:
        with self.opener.open(self.base + path, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8", errors="replace"))

    def stream_chat(self, question: str) -> Dict[str, Any]:
        """跑一次 /api/chat/stream，量首字与总耗时。"""
        body = json.dumps({"query": question, "conversation_id": ""}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(self.base + "/api/chat/stream", data=body,
                                         headers={"Content-Type": "application/json",
                                                  "Accept": "text/event-stream"})
        result: Dict[str, Any] = {"ttft_ms": None, "total_ms": None, "chars": 0,
                                  "retrieval_ms": None, "mode": "", "no_hit": None, "error": ""}
        event = ""
        started = time.perf_counter()
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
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
                        if delta and result["ttft_ms"] is None:
                            result["ttft_ms"] = int((time.perf_counter() - started) * 1000)
                        result["chars"] += len(delta)
                    elif event == "message_end":
                        meta = data.get("metadata") or {}
                        retrieval = meta.get("retrieval") or {}
                        result["retrieval_ms"] = retrieval.get("elapsed_ms")
                        result["mode"] = str(retrieval.get("mode") or "")
                        result["no_hit"] = bool((meta.get("evaluation") or {}).get("no_hit"))
                    elif event == "error":
                        result["error"] = str(data.get("message") or "模型或链路报错")
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            result["error"] = str(exc)
        result["total_ms"] = int((time.perf_counter() - started) * 1000)
        if not result["error"] and not result["chars"]:
            result["error"] = "空回答（链路走完但没有收到任何答案增量）"
        if result["chars"]:
            result["chars_per_s"] = round(result["chars"] / max(result["total_ms"], 1) * 1000.0, 1)
        return result


def stream_model(base_url: str, model: str, api_key: str, question: str,
                 timeout: int = 180) -> Dict[str, Any]:
    """直接打 OpenAI 兼容端点，量模型级首字与真实 token 吞吐。"""
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({"model": model, "stream": True, "max_tokens": 512,
                       "stream_options": {"include_usage": True},
                       "messages": [{"role": "user", "content": question}]}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + (api_key or "none")}
    request = urllib.request.Request(url, data=body, headers=headers)
    out: Dict[str, Any] = {"ttft_ms": None, "total_ms": None, "completion_tokens": None,
                           "prompt_tokens": None, "chars": 0, "error": ""}
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data: "):
                    continue
                payload = line[len("data: "):]
                if payload == "[DONE]":
                    break
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                choices = data.get("choices") or []
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content") or ""
                    if delta and out["ttft_ms"] is None:
                        out["ttft_ms"] = int((time.perf_counter() - started) * 1000)
                    out["chars"] += len(delta)
                usage = data.get("usage") or {}
                if usage:
                    out["completion_tokens"] = usage.get("completion_tokens")
                    out["prompt_tokens"] = usage.get("prompt_tokens")
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        out["error"] = str(exc)
    out["total_ms"] = int((time.perf_counter() - started) * 1000)
    if out["completion_tokens"]:
        out["tokens_per_s"] = round(out["completion_tokens"] / max(out["total_ms"], 1) * 1000.0, 2)
    return out


# ----------------------------------------------------------------- 汇总与报告

def summarize_end_to_end(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """端到端口径：未命中（知识库未覆盖）单列，不混进首字均值。"""
    hit = [row for row in rows if not row.get("no_hit") and row.get("error", "") == ""]
    ttft = [row["ttft_ms"] for row in hit if isinstance(row.get("ttft_ms"), int)]
    total = [row["total_ms"] for row in hit if isinstance(row.get("total_ms"), int)]
    tps = [row["chars_per_s"] for row in hit if isinstance(row.get("chars_per_s"), (int, float))]
    retrieval = [row["retrieval_ms"] for row in hit if isinstance(row.get("retrieval_ms"), (int, float))]
    ok = [value for value in ttft if value <= 10000]
    return {
        "questions": len(rows),
        "scored": len(hit),
        "no_hit": len([row for row in rows if row.get("no_hit")]),
        "errors": len([row for row in rows if row.get("error")]),
        "ttft_ms": {
            "mean": mean_stats(ttft)["mean"],
            "p50": percentile(ttft, 0.5),
            "p95": percentile(ttft, 0.95),
            "max": max(ttft) if ttft else None,
            "min": min(ttft) if ttft else None,
        },
        "total_ms": {"p50": percentile(total, 0.5), "p95": percentile(total, 0.95),
                     "max": max(total) if total else None},
        "chars_per_s_mean": mean_stats(tps)["mean"],
        "retrieval_ms_mean": mean_stats(retrieval)["mean"],
        "p1_limit_ms": 10000,
        "p1_pass": rate_stats(len(ok), len(ttft)),
    }


def render_report(payload: Dict[str, Any]) -> str:
    env = payload["environment"]
    lines: List[str] = []
    add = lines.append
    add("# 参数标定报告（v2.0 六期 ①）")
    add("")
    add("| 项 | 内容 |")
    add("| --- | --- |")
    add("| 生成时间 | %s |" % payload["generated_at"])
    add("| 结论标签 | **%s** |" % payload["label"])
    add("| 执行机 | %s / %s / %s / python %s |" % (env["hostname"], env["os"], env["machine"], env["python"]))
    add("| 固定题集 | `%s`（n=%d，sha256 %s） |" % (payload["question_set"]["path"],
                                                payload["question_set"]["n"],
                                                payload["question_set"]["sha256"][:16]))
    add("| 被测产品 | %s |" % payload.get("product_base", "—"))
    add("| 产品实际对话模型 | %s |" % (payload.get("product_model") or "（未能读到门户 providers，见边界）"))
    add("| 被测对话模型（直连） | %s |" % payload.get("model_endpoint", "—"))
    add("| 显存采样 | %s |" % ((payload.get("gpu", {}).get("after")
                              or payload.get("gpu", {}).get("before") or {}).get("tool")
                              or "未找到采样工具"))
    add("")
    add("## 1 口径")
    add("")
    add("- **首 token 响应**：端到端 = 从发出 `/api/chat/stream` 请求到**第一条答案增量**送达；"
        "模型端点 = 从发出 `/v1/chat/completions` 到第一个流式增量。")
    add("- **输出吞吐**：端到端记 **字符/秒**（流式没有 token 计数）；模型端点记 **token/秒**（用返回 usage）。")
    add("- **显存占用**：采样前 / 逐题采样中 / 采样后的最大值，另列占用 TOP 进程。")
    add("- **P1 判据**：`docs/01` §5 首字 ≤ 10s；未命中（知识库未覆盖）的回答单列，不混进首字均值。")
    add("")
    add("## 2 显存占用")
    add("")
    gpu = payload.get("gpu") or {}
    primary = gpu.get("after") or gpu.get("before") or {}
    if primary.get("memory_total_mb"):
        add("| 时点 | 已用 / 总量 (MiB) |")
        add("| --- | --- |")
        for key, title in (("before", "采样前"), ("after", "采样后"), ("peak", "峰值")):
            item = gpu.get(key) or {}
            if item.get("memory_used_mb"):
                add("| %s | %s / %s |" % (title, item["memory_used_mb"], item.get("memory_total_mb") or "—"))
        add("")
        processes = (gpu.get("after") or gpu.get("before") or {}).get("processes") or []
        if processes:
            add("占用进程（采样后）：")
            add("")
            for line in processes[:8]:
                add("- `%s`" % line)
            add("")
    else:
        add("> %s" % (gpu.get("note") or "未采到显存数据，本项记「未验证」。"))
        add("")
    add("## 3 端到端逐题结果（产品问答链，含检索）")
    add("")
    add("| # | 首字 ms | 总耗时 ms | 字数 | 字符/秒 | 检索 ms | 检索模式 | 未命中 |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in payload.get("end_to_end", []):
        add("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            row.get("id"), fmt(row.get("ttft_ms"), 0), fmt(row.get("total_ms"), 0),
            row.get("chars"), fmt(row.get("chars_per_s")), fmt(row.get("retrieval_ms"), 0),
            row.get("mode") or "—", "是" if row.get("no_hit") else ("报错" if row.get("error") else "否")))
    add("")
    abnormal = [row for row in payload.get("end_to_end", [])
                if row.get("error") or row.get("no_hit")]
    if abnormal:
        add("### 3.1 异常与未命中清单（**必须逐条处置，不得当成噪声**）")
        add("")
        add("| # | 现象 | 说明 |")
        add("| --- | --- | --- |")
        for row in abnormal:
            phenomenon = "空回答/报错" if row.get("error") else "知识库未覆盖（未命中）"
            add("| %s | %s | %s |" % (row.get("id"), phenomenon,
                                     (row.get("error") or "").replace("|", "/")[:160]))
        add("")
    summary = payload.get("end_to_end_summary") or {}
    if summary:
        ttft = summary.get("ttft_ms") or {}
        p1 = summary.get("p1_pass") or {}
        add("**汇总**：首字 均值 %s / P50 %s / P95 %s / 最大 %s ms；输出吞吐均值 %s 字符/秒；"
            "检索均值 %s ms；P1 达标 %s/%s（%s%%，95%% CI %s~%s%%）%s" % (
                fmt(ttft.get("mean"), 0), fmt(ttft.get("p50"), 0), fmt(ttft.get("p95"), 0),
                fmt(ttft.get("max"), 0), fmt(summary.get("chars_per_s_mean")),
                fmt(summary.get("retrieval_ms_mean"), 0),
                p1.get("k"), p1.get("n"), fmt(p1.get("rate_pct")),
                fmt(p1.get("ci95_low_pct")), fmt(p1.get("ci95_high_pct")),
                "（" + p1["note"] + "）" if p1.get("note") else ""))
        add("")
    model = payload.get("model_level") or {}
    if model.get("rows"):
        add("## 4 模型端点结果（直连 OpenAI 兼容接口，不含检索）")
        add("")
        add("| # | 首字 ms | 总耗时 ms | completion tokens | token/秒 |")
        add("| --- | --- | --- | --- | --- |")
        for row in model["rows"]:
            add("| %s | %s | %s | %s | %s |" % (row.get("id"), fmt(row.get("ttft_ms"), 0),
                                                fmt(row.get("total_ms"), 0), row.get("completion_tokens"),
                                                fmt(row.get("tokens_per_s"), 2)))
        add("")
        ttft = model.get("ttft_ms") or {}
        add("**汇总**：首字 均值 %s / P50 %s / P95 %s ms；吞吐均值 %s token/秒" % (
            fmt(ttft.get("mean"), 0), fmt(ttft.get("p50"), 0), fmt(ttft.get("p95"), 0),
            fmt(model.get("tokens_per_s_mean"), 2)))
        add("")
    add("## 5 判读与边界（不得越读）")
    add("")
    for line in payload.get("caveats", []):
        add("- " + line)
    if payload.get("regression"):
        lines.extend(render_regression(payload["regression"]))
    add("")
    add("## 6 未验证项")
    add("")
    for line in payload.get("unverified", []):
        add("- " + line)
    add("")
    return "\n".join(lines)


def default_caveats(label: str, model_endpoint: str) -> List[str]:
    items = [
        "本报告标签为「%s」；本机是 RTX 4060 Ti **16GB** 开发机，目标机是智盒 d3000（国产 GPGPU **32GB**），两者不可互推。" % label,
        "端到端一节的模型是**产品实际调用的那个**（门户「模型提供商」覆盖配置文件）；"
        "直连一节的模型来自 `equipment.env` 的 `MODEL_CHAT_*`，两者可能不是同一个模型——读数不可混用。",
        "本机对话模型**不是**目标机的 Qwen3-30B-A3B-W4A8 本地权重，故首字与吞吐**不能当作目标机性能**。",
        "P1 判据只对「首字 ≤ 10s」；吞吐无合同上限，仅作趋势与容量参考。",
        "同机并发未做压测（单用户串行），并发 32 的吞吐须在目标机按报告工况另测。",
    ]
    return items


def default_unverified() -> List[str]:
    return [
        "目标机（智盒 d3000 / 银河麒麟 ARM64）上的首字、吞吐、显存三分账（vLLM + 嵌入 + 重排）——须真机实测。",
        "并发 32 的吞吐与失败率（《智盒 d3000 性能测试报告》只测对话模型，未测嵌入与重排）。",
        "嵌入 / 重排在目标机 GPGPU 上的显存占用与耗时（本机重排为 CUDA 构建）。",
    ]


# ----------------------------------------------------------------- 子命令

def cmd_list(args: argparse.Namespace) -> int:
    path = Path(args.set)
    items = load_question_set(path)
    print("固定题集：%s" % path)
    print("  sha256 = %s" % sha256_file(path))
    print("  题目数 = %d" % len(items))
    for item in items:
        print("  %-6s %s  [%s]" % (item["id"], item["question"][:60], "/".join(item["tags"])))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    set_path = Path(args.set)
    items = load_question_set(set_path)[: args.limit or None]
    if not items:
        print("[FATAL] 题集为空：%s" % set_path)
        return 2
    env_values = load_env_file(Path(args.env_file))
    env_user, env_password = users_from_env(env_values)
    user = args.user or env_user or "admin"
    password = args.password or env_password or "admin123"
    if not args.user and not env_user:
        print("[warn] 配置里没读到 PRODUCT_USERS 的管理员账号，回落 admin/admin123")
    elif env_user and not env_password:
        # 配置里的口令已是哈希（ADR-D93）：读不出原口令，回落的 admin123 大概率登不上
        print("[warn] 配置里的管理员口令已哈希（无法反推）：本次按 admin123 尝试，"
              "如登录失败请用 --password 显式传入回归口令")
    label = args.label or execution_label()
    report_dir = Path(args.out) / ("bench-" + stamp())
    report_dir.mkdir(parents=True, exist_ok=True)

    product_base = args.base or DEFAULT_BASE
    model_url = args.model_url or env_values.get("MODEL_CHAT_BASE_URL", "")
    model_name = args.model_name or env_values.get("MODEL_CHAT_NAME", "")
    model_key = args.model_key or env_values.get("MODEL_CHAT_API_KEY", "")
    product_model = ""
    note = ""

    gpu_before = gpu_snapshot()
    gpu_peak = dict(gpu_before)
    end_to_end: List[Dict[str, Any]] = []
    model_rows: List[Dict[str, Any]] = []

    if args.engine in ("product", "both"):
        client = Client(product_base, timeout=args.timeout)
        try:
            client.post_json("/api/auth/login", {"username": user, "password": password})
        except Exception as exc:  # noqa: BLE001
            print("[FATAL] 产品登录失败（%s，用户 %s）：%s" % (product_base, user, exc))
            return 3
        print("登录成功：%s" % product_base)
        # 门户里的「模型提供商」会覆盖配置文件——所以必须记下**产品实际在用哪个模型**，
        # 否则报告会让人以为产品跑的是 equipment.env 里那个（2026-10-09 就踩过：配置写
        # deepseek-chat，门户实际绑 deepseek-flash，max_tokens 2048，长提示词直接空回答）。
        try:
            providers = client.get_json("/api/models/providers")
            rows = providers.get("providers") or providers.get("data") or []
            for row in rows:
                if isinstance(row, dict) and row.get("enabled") in (1, True) and row.get("name"):
                    product_model = "%s（%s，max_tokens=%s）" % (
                        row.get("name"), row.get("base_url") or "", (row.get("extra") or {}).get("max_tokens")
                        if isinstance(row.get("extra"), dict) else row.get("extra") or "")
                    break
            if product_model:
                print("产品实际对话模型（门户 providers）：%s" % product_model)
        except Exception:  # noqa: BLE001
            pass
        for item in items:
            for _ in range(max(1, args.repeat)):
                row = client.stream_chat(item["question"])
                row["id"] = item["id"]
                row["tags"] = item["tags"]
                end_to_end.append(row)
                print("  [e2e] %-6s 首字 %sms 总 %sms 字 %s 模式 %s%s" % (
                    item["id"], row.get("ttft_ms"), row.get("total_ms"), row.get("chars"),
                    row.get("mode") or "-",
                    " 未命中" if row.get("no_hit") else (" 报错:" + row["error"] if row.get("error") else "")))
            snapshot = gpu_snapshot()
            if (snapshot.get("memory_used_mb") or 0) > (gpu_peak.get("memory_used_mb") or 0):
                gpu_peak = snapshot

    if args.engine in ("model", "both") and model_url:
        print("模型端点：%s（%s）" % (model_url, model_name))
        for item in items:
            row = stream_model(model_url, model_name, model_key, item["question"], timeout=args.timeout)
            row["id"] = item["id"]
            model_rows.append(row)
            print("  [model] %-6s 首字 %sms 总 %sms tokens %s" % (
                item["id"], row.get("ttft_ms"), row.get("total_ms"), row.get("completion_tokens")))

    gpu_after = gpu_snapshot()
    if (gpu_after.get("memory_used_mb") or 0) > (gpu_peak.get("memory_used_mb") or 0):
        gpu_peak = gpu_after

    payload: Dict[str, Any] = {
        "generated_at": iso_now(),
        "label": label,
        "environment": {"hostname": socket.gethostname(), "os": platform.platform(),
                        "machine": platform.machine(), "python": platform.python_version()},
        "question_set": {"path": str(set_path), "n": len(items),
                         "sha256": sha256_file(set_path), "ids": [item["id"] for item in items]},
        "product_base": product_base if args.engine in ("product", "both") else "",
        "product_model": product_model,
        "model_endpoint": ("%s (%s)" % (model_url, model_name)) if (model_url and args.engine in ("model", "both")) else "",
        "gpu": {"before": gpu_before, "after": gpu_after, "peak": gpu_peak},
        "end_to_end": end_to_end,
        "end_to_end_summary": summarize_end_to_end(end_to_end) if end_to_end else {},
        "model_level": {"rows": model_rows,
                        "ttft_ms": {"mean": mean_stats([r["ttft_ms"] for r in model_rows if r.get("ttft_ms")])["mean"],
                                    "p50": percentile([r["ttft_ms"] for r in model_rows if r.get("ttft_ms")], 0.5),
                                    "p95": percentile([r["ttft_ms"] for r in model_rows if r.get("ttft_ms")], 0.95)},
                        "tokens_per_s_mean": mean_stats([r["tokens_per_s"] for r in model_rows
                                                         if r.get("tokens_per_s")])["mean"]} if model_rows else {},
        "caveats": default_caveats(label, model_url),
        "unverified": default_unverified(),
        "note": note,
    }

    regression: Optional[Dict[str, Any]] = None
    if args.compare:
        baseline_path = Path(args.compare)
        if not baseline_path.exists():
            print("[warn] 基线不存在，跳过对比：%s" % baseline_path)
        else:
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            regression = compare_with_baseline(payload, baseline)
            payload["regression"] = regression
            print("基线对比：%s" % ("通过" if regression["ok"] else "不通过"))
            for item in regression["items"]:
                print("  %-16s 基线 %-10s 本次 %-10s %s → %s" % (
                    item["metric"], item["baseline"], item["current"], item["rule"],
                    "通过" if item["ok"] else "不通过"))

    json_path = write_json(report_dir / "bench.json", payload)
    md_path = report_dir / "bench.md"
    md_path.write_text(render_report(payload), encoding="utf-8")
    print("")
    print("报告已归档：")
    print("  %s" % json_path)
    print("  %s" % md_path)

    errors = int((payload.get("end_to_end_summary") or {}).get("errors") or 0)
    if args.write_baseline and errors == 0:
        target = Path(args.write_baseline)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已更新回归基线：%s" % target)
    elif args.write_baseline:
        print("[warn] 本次有 %d 条空回答/报错，**不**更新回归基线（基线只记录健康的一版）" % errors)

    if args.fail_on_error and errors:
        print("[FAIL] 固定题集出现 %d 条空回答/链路报错，按回归失败处理。" % errors)
        return 1
    if regression is not None and not regression["ok"] and args.fail_on_regression:
        print("[FAIL] 与基线对比不通过，按回归失败处理。")
        return 1
    return 0


def cmd_from_log(args: argparse.Namespace) -> int:
    """只用首字埋点（`platform/data/metrics/chat_latency.jsonl`）汇总。"""
    path = Path(args.log or LATENCY_LOG)
    if not path.exists():
        print("[FATAL] 没有埋点文件：%s（说明问答还没走过带埋点的产品服务）" % path)
        return 2
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        row["error"] = "链路报错" if row.get("failed") else ""
        rows.append(row)
    if not rows:
        print("[FATAL] 埋点为空：%s" % path)
        return 2
    summary = summarize_end_to_end(rows)
    lines = ["# 首字埋点汇总（v2.0 六期 ②）", "",
             "| 项 | 值 |", "| --- | --- |",
             "| 埋点文件 | `%s` |" % rel(path, ROOT),
             "| 请求总数 | %s |" % summary["questions"],
             "| 计分请求 | %s |" % summary["scored"],
             "| 未命中（知识库未覆盖） | %s |" % summary["no_hit"],
             "| 首字 均值 / P50 / P95 / 最大 | %s / %s / %s / %s ms |" % (
                 fmt(summary["ttft_ms"]["mean"], 0), fmt(summary["ttft_ms"]["p50"], 0),
                 fmt(summary["ttft_ms"]["p95"], 0), fmt(summary["ttft_ms"]["max"], 0)),
             "| 输出吞吐均值 | %s 字符/秒 |" % fmt(summary["chars_per_s_mean"]),
             "| P1 达标（≤10s） | %s/%s = %s%% |" % (summary["p1_pass"]["k"], summary["p1_pass"]["n"],
                                                    fmt(summary["p1_pass"]["rate_pct"])),
             ""]
    text = "\n".join(lines)
    out_dir = Path(args.out) / ("latency-" + stamp())
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "latency-summary.md").write_text(text, encoding="utf-8")
    write_json(out_dir / "latency-summary.json", summary)
    print(text)
    print("归档：%s" % out_dir)
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """用已归档的 bench.json 重新渲染报告（口径或排版改了不必重跑标定）。"""
    path = Path(args.render)
    if not path.exists():
        print("[FATAL] 找不到 bench.json：%s" % path)
        return 2
    payload = json.loads(path.read_text(encoding="utf-8"))
    target = Path(args.render_out) if args.render_out else path.with_suffix(".md")
    target.write_text(render_report(payload), encoding="utf-8")
    print("已重新渲染：%s" % target)
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    """不联网、不起服务的算法自测：题集解析 / 分位数 / 达标率 / 未命中单列 / 报告渲染。"""
    import tempfile

    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    items = load_question_set(DEFAULT_SET)
    expect(len(items) == 12, "固定题集应为 12 条（实测 %d）" % len(items))
    expect(items[0]["id"] == "g01", "固定题集首题应为 g01")
    expect(all(item["question"] for item in items), "每题都应有问题文本")

    rows = [
        {"id": "a", "ttft_ms": 1000, "total_ms": 2000, "chars": 100, "chars_per_s": 50,
         "retrieval_ms": 200, "mode": "hybrid", "no_hit": False, "error": ""},
        {"id": "b", "ttft_ms": 12000, "total_ms": 13000, "chars": 100, "chars_per_s": 7.7,
         "retrieval_ms": 300, "mode": "hybrid", "no_hit": False, "error": ""},
        {"id": "c", "ttft_ms": 500, "total_ms": 900, "chars": 50, "chars_per_s": 55,
         "retrieval_ms": 100, "mode": "hybrid", "no_hit": True, "error": ""},
        {"id": "d", "ttft_ms": None, "total_ms": 10, "chars": 0, "chars_per_s": None,
         "retrieval_ms": None, "mode": "", "no_hit": None, "error": "模型不可用"},
    ]
    summary = summarize_end_to_end(rows)
    expect(summary["questions"] == 4 and summary["scored"] == 2, "计分样本应为 2（未命中与报错不算）")
    expect(summary["no_hit"] == 1 and summary["errors"] == 1, "未命中 / 报错应各计 1")
    expect(summary["ttft_ms"]["p50"] == 6500, "P50 首字应为 6500ms（实测 %s）" % summary["ttft_ms"]["p50"])
    expect(summary["p1_pass"]["k"] == 1 and summary["p1_pass"]["n"] == 2, "P1 达标应为 1/2")
    expect(summary["p1_pass"]["note"] != "", "n<100 应带「样本不足」提示")
    expect(abs(summary["chars_per_s_mean"] - 28.85) < 0.01,
           "输出吞吐均值应为 28.85 字符/秒（实测 %s）" % summary["chars_per_s_mean"])
    expect(abs(summary["retrieval_ms_mean"] - 250.0) < 1e-9, "检索均值应为 250ms")

    with tempfile.TemporaryDirectory() as raw:
        payload = {            "generated_at": iso_now(), "label": "本机验证（开发机）",
            "environment": {"hostname": "h", "os": "o", "machine": "m", "python": "3"},
            "question_set": {"path": str(DEFAULT_SET), "n": 12, "sha256": sha256_file(DEFAULT_SET),
                             "ids": []},
            "product_base": "http://127.0.0.1:8095", "model_endpoint": "https://api.deepseek.com/v1 (deepseek-chat)",
            "gpu": {"tool": "nvidia-smi", "before": {"memory_used_mb": 100, "memory_total_mb": 16000},
                    "after": {"memory_used_mb": 200, "memory_total_mb": 16000, "processes": ["1, python, 10 MiB"]},
                    "peak": {"memory_used_mb": 200, "memory_total_mb": 16000}},
            "end_to_end": rows, "end_to_end_summary": summary,
            "model_level": {"rows": [{"id": "a", "ttft_ms": 300, "total_ms": 2000,
                                      "completion_tokens": 100, "tokens_per_s": 50.0}],
                            "ttft_ms": {"mean": 300, "p50": 300, "p95": 300}, "tokens_per_s_mean": 50.0},
            "caveats": ["c"], "unverified": ["u"], "note": "",
        }
        text = render_report(payload)
        path = Path(raw) / "bench.md"
        path.write_text(text, encoding="utf-8")
        expect("参数标定报告" in text, "报告应有标题")
        expect("本机验证" in text, "报告应写明结论标签")
        expect("未验证" in text and "- u" in text, "报告应含未验证项清单")
        expect("判读与边界" in text and "- c" in text, "报告应含边界判读清单")
        expect(text.count("| a |") >= 1, "逐题表应含题目行")

        # 回归基线对比：只卡"变坏"
        baseline = {"generated_at": "2026-10-09T00:00:00", "label": "上一版本",
                    "question_set": payload["question_set"],
                    "end_to_end_summary": {"errors": 1, "no_hit": 1, "ttft_ms": {"p95": 8000}}}
        current = {**payload, "end_to_end_summary": {"errors": 1, "no_hit": 1, "ttft_ms": {"p95": 9000}}}
        same = compare_with_baseline(current, baseline)
        expect(same["ok"] is True, "报错/未命中不增、P95 未超 1.5 倍 → 回归应通过")
        worse = compare_with_baseline({**current,
                                       "end_to_end_summary": {"errors": 3, "no_hit": 5,
                                                              "ttft_ms": {"p95": 20000}}}, baseline)
        expect(worse["ok"] is False, "报错/未命中增加且 P95 恶化 → 回归应不通过")
        expect(any(item["metric"] == "固定题集一致" for item in worse["items"]), "应校验题集指纹一致")
        expect(compare_with_baseline({**current, "question_set": {"sha256": "deadbeef"}}, baseline)["ok"] is False,
               "题集不是同一套 → 应判不通过")
        expect("与基线对比" in render_report({**payload, "regression": same}), "报告应含基线对比一节")

    for label in failures:
        print("  [FAIL] " + label)
    print("参数标定自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


def info_of(summary: Dict[str, Any]) -> Dict[str, Any]:
    """汇总字段之间的内部一致性（防手滑改坏公式）。"""
    p1 = summary.get("p1_pass") or {}
    return {"two_on_one": p1.get("n") == 2 and p1.get("k") == 1}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="参数标定：固定题集记录首字 / 吞吐 / 显存")
    parser.add_argument("--set", default=str(DEFAULT_SET), help="固定题集（JSONL，默认黄金集）")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="报告输出目录")
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE), help="配置文件（读模型端点）")
    parser.add_argument("--base", default="", help="产品地址（默认 http://127.0.0.1:8095）")
    parser.add_argument("--user", default=os.environ.get("EQUIPMENT_BENCH_USER", ""),
                        help="登录用户（默认从配置的 PRODUCT_USERS 读管理员）")
    parser.add_argument("--password", default=os.environ.get("EQUIPMENT_BENCH_PASSWORD", ""),
                        help="登录口令（默认从配置的 PRODUCT_USERS 读管理员）")
    parser.add_argument("--engine", default="both", choices=["product", "model", "both"])
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（0 = 全跑）")
    parser.add_argument("--repeat", type=int, default=1, help="每题重复次数")
    parser.add_argument("--timeout", type=int, default=180, help="单题超时（秒）")
    parser.add_argument("--label", default="", help="结论标签（默认按平台自动判定）")
    parser.add_argument("--fail-on-error", dest="fail_on_error", action="store_true",
                        help="固定题集出现空回答/链路报错即非零退出（升级回归用）")
    parser.add_argument("--compare", default="", help="与上一版本的基线 bench.json 对比")
    parser.add_argument("--fail-on-regression", dest="fail_on_regression", action="store_true",
                        help="基线对比不通过即非零退出（默认只报告不拦）")
    parser.add_argument("--write-baseline", dest="write_baseline", default="",
                        help="把本次 bench.json 写成回归基线（仅当无报错时）")
    parser.add_argument("--model-url", default="", help="覆盖 MODEL_CHAT_BASE_URL")
    parser.add_argument("--model-name", default="", help="覆盖 MODEL_CHAT_NAME")
    parser.add_argument("--model-key", default="", help="覆盖 MODEL_CHAT_API_KEY")
    parser.add_argument("--log", default="", help="首字埋点文件（--from-log 用）")
    parser.add_argument("--render", default="", help="用已归档的 bench.json 重新渲染报告")
    parser.add_argument("--render-out", dest="render_out", default="", help="重新渲染的输出文件")
    parser.add_argument("--list", action="store_true", help="列出固定题集")
    parser.add_argument("--run", action="store_true", help="跑一轮标定")
    parser.add_argument("--from-log", dest="from_log", action="store_true", help="汇总首字埋点")
    parser.add_argument("--selftest", action="store_true", help="算法自测（不联网）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        return cmd_selftest(args)
    if args.render:
        return cmd_render(args)
    if args.list:
        return cmd_list(args)
    if args.from_log:
        return cmd_from_log(args)
    if args.run:
        return cmd_run(args)
    build_parser().print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
