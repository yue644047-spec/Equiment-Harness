#!/usr/bin/env bash
# 重排服务启动脚本 —— 目标机 v2.0（依据 docs/16 ADR-D53、docs/19 §4 六期 ⑤）
#
# 重排服务是交付树自带的自研服务（platform/rerank_server.py），
# 提供 OpenAI 兼容的 POST /v1/rerank。它和 vLLM、嵌入同机共享 32GB 显存。
#
# ★ torch 版本陷阱：deploy/requirements/rerank.txt 里的 torch==2.14.0+cu130 是
#   **NVIDIA CUDA 13.0 构建**，智盒 d3000 是国产 GPGPU，不能用；
#   必须换厂商适配版（或退 CPU 版，会明显变慢）。装完先跑本脚本看日志。
#
# 用法：
#   bash rerank-start.sh
#   RERANK_PYTHON=/opt/equipment/venvs/rerank/bin/python bash rerank-start.sh
set -euo pipefail

ROOT_DIR="${ROOT_DIR:-/opt/equipment/current}"
RERANK_PYTHON="${RERANK_PYTHON:-/opt/equipment/venvs/rerank/bin/python}"
MODEL_PATH="${RERANK_MODEL_PATH:-/opt/models/bge-reranker-v2-m3}"
CONFIG="${EQUIPMENT_ENV:-/opt/equipment/shared/config/equipment.env}"

if [ ! -x "$RERANK_PYTHON" ]; then
  echo "[FAIL] 重排解释器不存在：$RERANK_PYTHON（先按 02-VM部署手册 建 venv）" >&2
  exit 2
fi
if [ ! -d "$MODEL_PATH" ]; then
  echo "[FAIL] 重排权重不存在：$MODEL_PATH（按 models/mount-models.sh 摆渡）" >&2
  exit 2
fi

export EQUIPMENT_ENV="$CONFIG"
export RERANK_MODEL_PATH="$MODEL_PATH"
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

echo "[rerank] python=$RERANK_PYTHON weights=$MODEL_PATH config=$CONFIG"
exec "$RERANK_PYTHON" "$ROOT_DIR/platform/rerank_server.py"
