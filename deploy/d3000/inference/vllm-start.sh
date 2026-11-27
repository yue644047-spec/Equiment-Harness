#!/usr/bin/env bash
# 对话模型（vLLM）启动脚本 —— 目标机 v2.0（依据 docs/08 §12.2、docs/19 §4 六期 ⑤）
#
# 报告原文命令是 --gpu-memory-utilization 0.99（单独跑对话模型时可用）。
# 本机（目标机）要与**嵌入 + 重排同机共享同一块 32GB 显存**，必须下调到 0.6~0.7，
# 否则 vLLM 会独占显存，嵌入与重排拿不到显存（报告未覆盖、必须现场确认的一条）。
#
# 用法：
#   bash vllm-start.sh                 # 用默认值
#   GPU_MEM_UTIL=0.65 MODEL_DIR=/data/demo/llm/Qwen3-30B-A3B-W4A8 bash vllm-start.sh
set -euo pipefail

MODEL_DIR="${MODEL_DIR:-/data/demo/llm/Qwen3-30B-A3B-W4A8}"
MODEL_NAME="${MODEL_NAME:-Qwen3-30B-A3B-W4A8}"
PORT="${PORT:-8000}"
GPU_MEM_UTIL="${GPU_MEM_UTIL:-0.65}"        # ★ 同机三家用一块显存：0.6~0.7
MAX_MODEL_LEN="${MAX_MODEL_LEN:-32768}"
SERVED_HOST="${SERVED_HOST:-0.0.0.0}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if [ ! -d "$MODEL_DIR" ]; then
  echo "[FAIL] 模型权重目录不存在：$MODEL_DIR" >&2
  echo "       先按 models/mount-models.sh 摆渡权重（本脚本不下载任何东西，离线环境）" >&2
  exit 2
fi

echo "[vllm] 模型 $MODEL_DIR"
echo "[vllm] served-model-name=$MODEL_NAME port=$PORT gpu-memory-utilization=$GPU_MEM_UTIL"
echo "[vllm] ★ 该比例必须让「vLLM + 嵌入 + 重排」三家总和 < 32GB；上机后按实测回调"

exec "$PYTHON_BIN" -m vllm.entrypoints.openai.api_server \
  --served-model-name "$MODEL_NAME" \
  --model "$MODEL_DIR" \
  --host "$SERVED_HOST" \
  --port "$PORT" \
  --gpu-memory-utilization "$GPU_MEM_UTIL" \
  --max-model-len "$MAX_MODEL_LEN" \
  --disable-log-requests
