# -*- coding: utf-8 -*-
"""离线自检用的 mock 模型网关（ADR-D89）。

只实现产品侧真正会用到的三个 OpenAI 兼容端点：

  * ``POST /v1/embeddings``        字符 n-gram 哈希向量（词面相近 → 向量相近）
  * ``POST /v1/chat/completions``  普通 / 流式；判官提示词返回固定 JSON
  * ``POST /v1/rerank``            按问句与正文的 n-gram 重合度打分

三点约束（漂移第 17 节会检查）：
  1. **只绑 127.0.0.1**，端口由调用方给（0 = 随机），绝不监听 0.0.0.0；
  2. 不引第三方依赖（标准库 ``http.server``），离线机器能跑；
  3. 判官分固定为 5 —— mock 只证明链路通，不证明模型判得准（D89 ④）。

单独跑：``python tools/mock_model_gateway.py --port 18080``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Iterable, List, Tuple

#: 判官提示词的特征串（scoring.JUDGE_PROMPT 的第一句），命中就回 JSON
JUDGE_MARK = "严格判官"
#: 判官返回：三项 + 诊断项都给 5。分数高低不是 mock 的职责，链路通才是。
JUDGE_JSON = {"fa": 5, "kc": 5, "re": 5, "cl": 5, "reason": "离线自检 mock 判分"}

#: 嵌入维度（与 equipment.env 的 MODEL_EMBEDDING_DIM 对齐）
EMBED_DIM = 1024

_CJK = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[a-zA-Z0-9_]+")


def grams(text: str) -> List[str]:
    """把文本拆成「中文单字 + 相邻二字 + 英文数字词」的袋，作为词面向量的维度来源。

    只取到二字：再长就会让「同一句话换个说法」也匹配不上，检索断言会失真。
    """
    text = (text or "").lower()
    out: List[str] = []
    chars = [ch for ch in text if _CJK.match(ch)]
    out.extend(chars)
    out.extend(chars[i] + chars[i + 1] for i in range(len(chars) - 1))
    out.extend(_WORD.findall(text))
    return out


def embed(text: str, dim: int = EMBED_DIM) -> List[float]:
    """非负哈希袋向量：同一段文本恒定，重合越多余弦越高。"""
    vector = [0.0] * dim
    for gram in grams(text):
        digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=8).digest()
        vector[int.from_bytes(digest, "big") % dim] += 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        vector[0] = 1.0
        return vector
    return [value / norm for value in vector]


def overlap(query: str, document: str) -> float:
    """问句 n-gram 在正文里的覆盖率（0~1），重排与检索的近似打分都用它。"""
    want = set(grams(query))
    if not want:
        return 0.0
    have = set(grams(document))
    hit = len(want & have)
    score = hit / len(want)
    # 问句原文整段出现时给一点加成：条款号、编号这类精确串本来就该排前面
    if query.strip() and query.strip() in document:
        score = min(1.0, score + 0.2)
    return round(score, 6)


def _message_text(messages: Iterable[Dict[str, Any]]) -> str:
    return "\n".join(str(item.get("content") or "") for item in messages or [])


def answer_text(messages: List[Dict[str, Any]]) -> str:
    """对话答复：判官走 JSON，其余给一段带上下文的可引用文本。

    答案里刻意保留「依据片段」四个字与片段开头，便于断言「答复不是空串」；
    但**不模仿真实模型的行文**——离线门禁不评质量（D89 ④）。
    """
    system = "\n".join(str(item.get("content") or "") for item in messages
                       if item.get("role") == "system")
    if JUDGE_MARK in system:
        return json.dumps(JUDGE_JSON, ensure_ascii=False)

    user = _message_text([item for item in messages if item.get("role") != "system"])
    snippet = ""
    marker = user.find("【检索片段】")
    if marker >= 0:
        block = user[marker + len("【检索片段】"):].split("【用户问题】")[0]
        first = block.strip().splitlines()[0] if block.strip() else ""
        snippet = first.strip("[]0123456789 ") [:80]
    if snippet:
        return f"依据片段，答复如下：{snippet}。以上内容均来自检索到的资料，出处见引用列表。"
    return "离线自检 mock 答复：已收到问题，按检索到的资料作答。"


def chunks(text: str, parts: int = 3) -> List[str]:
    """把答复切成几段，模拟流式增量（至少 1 段）。"""
    if not text:
        return [""]
    size = max(1, math.ceil(len(text) / max(1, parts)))
    return [text[i:i + size] for i in range(0, len(text), size)]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MockModelGateway/1.0"

    # ------------------------------------------------------------ 基础
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return  # 门禁输出要干净，不打印访问日志

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8", "ignore") or "{}")
        except ValueError:
            return {}

    def _send_json(self, payload: Dict[str, Any], code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _chunk_head(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def _chunk_body(self, data: bytes) -> None:
        self.wfile.write(("%x\r\n" % len(data)).encode("ascii") + data + b"\r\n")
        self.wfile.flush()

    def _end_chunks(self) -> None:
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    # ------------------------------------------------------------ 路由
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/health", "/healthz"):
            self._send_json({"ok": True, "service": "mock-model-gateway"})
            return
        if path == "/v1/models":
            self._send_json({"object": "list", "data": [
                {"id": "mock-chat", "object": "model"},
                {"id": "mock-embed", "object": "model"},
                {"id": "mock-rerank", "object": "model"},
            ]})
            return
        self._send_json({"error": {"message": "not found: " + path}}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0].rstrip("/")
        if path.endswith("/embeddings"):
            self._embeddings()
            return
        if path.endswith("/chat/completions"):
            self._chat()
            return
        if path.endswith("/rerank"):
            self._rerank()
            return
        self._send_json({"error": {"message": "not found: " + path}}, 404)

    # ------------------------------------------------------------ 三个端点
    def _embeddings(self) -> None:
        payload = self._read_json()
        texts = payload.get("input")
        if isinstance(texts, str):
            texts = [texts]
        texts = [str(item) for item in (texts or [])]
        self._send_json({
            "object": "list",
            "model": payload.get("model") or "mock-embed",
            "data": [{"object": "embedding", "index": index, "embedding": embed(text)}
                     for index, text in enumerate(texts)],
            "usage": {"prompt_tokens": sum(len(grams(item)) for item in texts),
                      "total_tokens": sum(len(grams(item)) for item in texts)},
        })

    def _chat(self) -> None:
        payload = self._read_json()
        messages = payload.get("messages") or []
        text = answer_text(messages)
        model = payload.get("model") or "mock-chat"
        if payload.get("stream"):
            self._chunk_head()
            for piece in chunks(text):
                data = {"id": "mock-1", "object": "chat.completion.chunk", "model": model,
                        "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
                self._chunk_body(b"data: " + json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n\n")
            done = {"id": "mock-1", "object": "chat.completion.chunk", "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": len(text), "total_tokens": len(text) + 1}}
            self._chunk_body(b"data: " + json.dumps(done, ensure_ascii=False).encode("utf-8") + b"\n\n")
            self._chunk_body(b"data: [DONE]\n\n")
            self._end_chunks()
            return
        self._send_json({
            "id": "mock-1", "object": "chat.completion", "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": len(text), "total_tokens": len(text) + 1},
        })

    def _rerank(self) -> None:
        payload = self._read_json()
        query = str(payload.get("query") or "")
        documents = payload.get("documents") or payload.get("docs") or []
        texts = [str(item.get("text") if isinstance(item, dict) else item) for item in documents]
        results = [{"index": index, "relevance_score": overlap(query, text), "document": text}
                   for index, text in enumerate(texts)]
        results.sort(key=lambda item: item["relevance_score"], reverse=True)
        top_n = payload.get("top_n") or payload.get("top_k")
        if isinstance(top_n, int) and top_n > 0:
            results = results[:top_n]
        self._send_json({"model": payload.get("model") or "mock-rerank", "results": results,
                         "usage": {"total_tokens": len(grams(query))}})


def serve(port: int = 0) -> Tuple[ThreadingHTTPServer, threading.Thread, int]:
    """起一个只绑回环的 mock 网关，返回 (server, thread, 实际端口)。"""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, name="mock-model-gateway", daemon=True)
    thread.start()
    return server, thread, int(server.server_address[1])


def main() -> int:
    parser = argparse.ArgumentParser(description="离线自检用 mock 模型网关（只绑 127.0.0.1）")
    parser.add_argument("--port", type=int, default=0, help="0 = 随机端口")
    parser.add_argument("--seconds", type=float, default=0, help="运行多少秒后退出（0 = 一直跑）")
    args = parser.parse_args()
    server, thread, port = serve(args.port)
    print(f"mock 模型网关已就绪：http://127.0.0.1:{port}/v1（只绑回环）")
    try:
        if args.seconds > 0:
            thread.join(args.seconds)
        else:
            thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
