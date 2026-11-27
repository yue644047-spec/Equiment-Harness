"""问答首字延迟埋点（P1「首字 ≤ 10s」口径）。

口径出处：`docs/01` §5（P1 首字延迟）与 `docs/16` ADR-D68。
埋的是什么：每一次 `/api/chat/stream` 的 **首字延迟**（从请求进入流式生成到第一条答案增量
送达的时间）与**总耗时**，另外记下输出字数、检索耗时、命中模式、是否「知识库未覆盖」。

为什么要单独一个模块：
  * 埋点绝不能把回答搞挂，所以所有落盘动作都被 try/except 包住，失败只吞不抛；
  * 口径只在这里定义一次（首字 = 第一条答案增量），避免各处各算一套。

落盘形态：`<数据目录>/metrics/chat_latency.jsonl`，一行一条 JSON。
用 `tools/bench_calibration.py --from-log` 汇总成报表（P50 / P95 / 达标率）。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Iterable, Iterator, List, Optional

METRICS_DIRNAME = "metrics"
METRICS_FILENAME = "chat_latency.jsonl"
_LOCK = threading.Lock()

# 与 `docs/01` §5 P1 上限一致（秒）
P1_FIRST_TOKEN_LIMIT_S = 10.0


def metrics_dir(data_dir: Optional[Path] = None) -> Path:
    return Path(data_dir or ".") / METRICS_DIRNAME


def metrics_file(data_dir: Optional[Path] = None) -> Path:
    return metrics_dir(data_dir) / METRICS_FILENAME


def mark() -> float:
    """取一个单调时钟读数，用于算耗时。"""
    return time.perf_counter()


def record(payload: Dict[str, Any], data_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """追加一条埋点。返回写入的记录；任何失败都静默返回 None。"""
    try:
        item = dict(payload)
        item.setdefault("ts", time.strftime("%Y-%m-%dT%H:%M:%S"))
        item.setdefault("ts_unix", int(time.time()))
        path = metrics_file(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(item, ensure_ascii=False)
        with _LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return item
    except Exception:  # noqa: BLE001 —— 埋点失败绝不影响回答
        return None


def iter_records(path: Optional[Path] = None, data_dir: Optional[Path] = None) -> Iterator[Dict[str, Any]]:
    """读回埋点（坏行跳过）。"""
    target = Path(path) if path else metrics_file(data_dir)
    if not target.exists():
        return
    with target.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _percentile(values: List[float], ratio: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    position = (len(ordered) - 1) * ratio
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    weight = position - low
    return float(ordered[low] * (1 - weight) + ordered[high] * weight)


def _round(value: Optional[float], digits: int = 1) -> Optional[float]:
    return None if value is None else round(float(value), digits)


def summarize(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """把埋点汇成报表口径的数字。`no_hit`（知识库未覆盖）单独统计，不混进首字均值。"""
    all_items = [item for item in records if isinstance(item, dict)]
    hit_items = [item for item in all_items if not item.get("no_hit")]
    miss_items = [item for item in all_items if item.get("no_hit")]
    ttft = [float(item["ttft_ms"]) for item in hit_items if isinstance(item.get("ttft_ms"), (int, float))]
    total = [float(item["total_ms"]) for item in hit_items if isinstance(item.get("total_ms"), (int, float))]
    chars = [int(item.get("chars") or 0) for item in hit_items]
    ok = [value for value in ttft if value <= P1_FIRST_TOKEN_LIMIT_S * 1000]
    online = [float(item["chars_per_s"]) for item in all_items
              if isinstance(item.get("chars_per_s"), (int, float))]
    return {
        "total_requests": len(all_items),
        "scored_requests": len(hit_items),
        "no_hit_requests": len(miss_items),
        "limit_ms": P1_FIRST_TOKEN_LIMIT_S * 1000,
        "ttft_ms": {
            "mean": _round(sum(ttft) / len(ttft)) if ttft else None,
            "p50": _round(_percentile(ttft, 0.5)),
            "p95": _round(_percentile(ttft, 0.95)),
            "max": _round(max(ttft)) if ttft else None,
            "min": _round(min(ttft)) if ttft else None,
        },
        "total_ms": {
            "mean": _round(sum(total) / len(total)) if total else None,
            "p50": _round(_percentile(total, 0.5)),
            "p95": _round(_percentile(total, 0.95)),
        },
        "chars": {"mean": _round(sum(chars) / len(chars), 0) if chars else None},
        "chars_per_s_mean": _round(sum(online) / len(online)) if online else None,
        "p1_pass": len(ok),
        "p1_fail": len(ttft) - len(ok),
        "p1_pass_rate": _round(100.0 * len(ok) / len(ttft), 1) if ttft else None,
    }


def _parse_sse(chunk: str) -> Optional[Dict[str, Any]]:
    """只认 `event: message` / `event: message_end` 两种帧，其余原样放过。"""
    if not chunk.startswith("event: "):
        return None
    head, _, body = chunk.partition("\n")
    event = head[len("event: "):].strip()
    if event not in ("message", "message_end", "error"):
        return None
    data = {}
    for line in body.splitlines():
        if line.startswith("data: "):
            try:
                data = json.loads(line[len("data: "):])
            except json.JSONDecodeError:
                data = {}
            break
    return {"event": event, "data": data}


async def trace_chat(stream: AsyncIterator[str], question: str = "",
                     data_dir: Optional[Path] = None, conversation_id: str = "") -> AsyncIterator[str]:
    """包住 `/api/chat/stream` 的 SSE 流：原样透传，顺手把首字延迟写进埋点。

    首字的定义：**第一条带内容的 `message` 帧到达的时刻**。
    未命中（知识库未覆盖）的回答也算首字，但记 `no_hit=true`，汇总时单独统计。
    """
    started = mark()
    first_at: Optional[float] = None
    chars = 0
    mode = ""
    no_hit = False
    retrieval_ms: Optional[float] = None
    message_id = ""
    failed = False
    try:
        async for chunk in stream:
            info = _parse_sse(chunk) if isinstance(chunk, str) else None
            if info:
                event, data = info["event"], info["data"]
                if event == "message":
                    delta = data.get("answer") or ""
                    if delta and first_at is None:
                        first_at = mark()
                    chars += len(delta)
                elif event == "message_end":
                    message_id = str(data.get("message_id") or "")
                    conversation_id = str(data.get("conversation_id") or conversation_id)
                    meta = data.get("metadata") or {}
                    retrieval = meta.get("retrieval") or {}
                    mode = str(retrieval.get("mode") or "")
                    if isinstance(retrieval.get("elapsed_ms"), (int, float)):
                        retrieval_ms = float(retrieval["elapsed_ms"])
                    no_hit = bool((meta.get("evaluation") or {}).get("no_hit"))
                elif event == "error":
                    failed = True
            yield chunk
    finally:
        ended = mark()
        total_ms = int((ended - started) * 1000)
        ttft_ms = int((first_at - started) * 1000) if first_at is not None else None
        record({
            "conversation_id": conversation_id,
            "message_id": message_id,
            "question": question[:120],
            "question_chars": len(question),
            "ttft_ms": ttft_ms,
            "total_ms": total_ms,
            "chars": chars,
            "chars_per_s": round(chars / (total_ms / 1000.0), 1) if total_ms > 0 and chars else None,
            "retrieval_ms": retrieval_ms,
            "mode": mode,
            "no_hit": no_hit,
            "failed": failed,
        }, data_dir=data_dir)


def fake_hit_frames() -> List[str]:
    """自测用的人造 SSE 帧（与产品同格式）：命中路径。"""
    first = "每 500 工作小时"
    second = "或 12 个月"
    end = {"message_id": "m-1", "conversation_id": "c-1",
           "metadata": {"retriever_resources": [{"document_name": "维修规程"}],
                        "retrieval": {"mode": "hybrid+rerank", "elapsed_ms": 512.0},
                        "evaluation": {"no_hit": False}}}
    return [
        "event: message\ndata: " + json.dumps({"answer": first}, ensure_ascii=False) + "\n\n",
        "event: message\ndata: " + json.dumps({"answer": second}, ensure_ascii=False) + "\n\n",
        "event: message_end\ndata: " + json.dumps(end, ensure_ascii=False) + "\n\n",
    ]


def fake_miss_frames() -> List[str]:
    """未命中（知识库未覆盖）路径。"""
    end = {"message_id": "m-2", "conversation_id": "c-1",
           "metadata": {"retriever_resources": [],
                        "retrieval": {"mode": "hybrid", "elapsed_ms": 120.0},
                        "evaluation": {"no_hit": True}}}
    return [
        "event: message\ndata: " + json.dumps({"answer": "知识库未覆盖该问题。"}, ensure_ascii=False) + "\n\n",
        "event: message_end\ndata: " + json.dumps(end, ensure_ascii=False) + "\n\n",
    ]


def selftest() -> int:
    """不依赖产品与模型的单元自测：喂人造 SSE，断言首字 / 总耗时 / 未命中口径。"""
    import asyncio
    import tempfile

    failures: List[str] = []
    checks = 0

    def expect(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            failures.append(label)

    async def fake_stream(frames: List[str], delay: float = 0.05):
        for chunk in frames:
            await asyncio.sleep(delay)
            yield chunk

    def drive(tmp: Path, frames: List[str], delay: float = 0.05) -> List[str]:
        async def run() -> List[str]:
            out: List[str] = []
            async for item in trace_chat(fake_stream(frames, delay), question="滤芯多久更换一次？", data_dir=tmp):
                out.append(item)
            return out
        return asyncio.run(run())

    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        frames = fake_hit_frames()
        passed = drive(tmp, frames)
        expect(passed == frames, "SSE 帧应原样透传（%d 帧）" % len(frames))
        rows = list(iter_records(data_dir=tmp))
        expect(len(rows) == 1, "一次问答应落一条埋点")
        row = rows[0] if rows else {}
        expect(isinstance(row.get("ttft_ms"), int) and 30 <= row["ttft_ms"] <= 300,
               "首字延迟应落在 30~300ms（实测 %s）" % row.get("ttft_ms"))
        expect(row.get("ttft_ms") is not None and row["ttft_ms"] < row["total_ms"],
               "首字应早于总耗时")
        expected_chars = len("每 500 工作小时") + len("或 12 个月")
        expect(row.get("chars") == expected_chars,
               "应累计答案字数（期望 %d，实测 %s）" % (expected_chars, row.get("chars")))
        expect(row.get("mode") == "hybrid+rerank", "应记下检索模式（实测 %s）" % row.get("mode"))
        expect(row.get("no_hit") is False, "命中路径 no_hit 应为 false")
        expect(row.get("retrieval_ms") == 512.0, "应记下检索耗时")
        expect(row.get("message_id") == "m-1" and row.get("conversation_id") == "c-1",
               "应记下消息与会话 id")
        expect(row.get("chars_per_s") is not None, "应算出字符吞吐")

        # 未命中：仍算首字，但 no_hit=true，且汇总时不混入首字均值
        drive(tmp, fake_miss_frames(), delay=0.02)
        rows = list(iter_records(data_dir=tmp))
        expect(len(rows) == 2, "未命中路径也应落一条")
        expect(rows[-1].get("no_hit") is True, "未命中 no_hit 应为 true")
        summary = summarize(rows)
        expect(summary["total_requests"] == 2 and summary["scored_requests"] == 1,
               "汇总应把未命中单列（总数 2 / 计分 1）")
        expect(summary["no_hit_requests"] == 1, "未命中计数应为 1")
        expect(summary["limit_ms"] == 10000.0, "P1 上限口径应为 10000ms")

        # 空流（模型没吐任何内容）：也要落一条 ttft=None，且不抛
        drive(tmp, [])
        rows = list(iter_records(data_dir=tmp))
        expect(len(rows) == 3 and rows[-1].get("ttft_ms") is None,
               "空流应落一条 ttft=None 的埋点")

        # 坏行跳过
        (tmp / METRICS_DIRNAME / METRICS_FILENAME).open("a", encoding="utf-8").write("{坏行}\n")
        expect(len(list(iter_records(data_dir=tmp))) == 3, "坏行应被跳过")

        # 汇总：达标率 / P50 / P95
        summary = summarize([
            {"ttft_ms": 1000, "total_ms": 2000, "chars": 100, "chars_per_s": 50, "no_hit": False},
            {"ttft_ms": 12000, "total_ms": 13000, "chars": 100, "chars_per_s": 7.7, "no_hit": False},
            {"ttft_ms": 500, "total_ms": 900, "chars": 50, "chars_per_s": 55, "no_hit": False},
        ])
        expect(summary["p1_pass"] == 2 and summary["p1_fail"] == 1, "P1 达标计数应为 2/1")
        expect(summary["p1_pass_rate"] == 66.7, "达标率应为 66.7%%（实测 %s）" % summary["p1_pass_rate"])
        expect(summary["ttft_ms"]["p50"] == 1000, "P50 应为 1000ms（实测 %s）" % summary["ttft_ms"]["p50"])
        expect(summary["ttft_ms"]["p95"] == 10900.0, "P95 应为 10900ms（实测 %s）" % summary["ttft_ms"]["p95"])

    for label in failures:
        print("  [FAIL] " + label)
    print("埋点自测：%d 项，失败 %d 项" % (checks, len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(selftest())
