#!/usr/bin/env bash
# Serve the model for ContextBench runs on ONE GPU (OpenAI-compatible, tool calling on).
#
#   clm/clm_contextbench/scripts/serve_vllm.sh <gpu index> [port]
#
# Settings (environment variables):
#   MODEL                 Hugging Face id or local path         (default Qwen/Qwen3.5-9B)
#   SERVED_NAME           name the harness asks for             (default qwen35-9b)
#   GPU_MEMORY_FRACTION   share of the card vLLM reserves       (default 0.30)
#   MAX_MODEL_LEN         server context window in tokens       (default 65536)
#   VLLM                  the vllm executable                   (default: vllm on PATH)
#   VLLM_EXTRA            extra `vllm serve` arguments
#
# GPU_MEMORY_FRACTION: vLLM reserves this share of the WHOLE card up front, whatever the
# model needs. Qwen3.5-9B takes about 20 GB for weights; the rest of the reservation is
# cache for the requests in flight, and a dozen 32K-token contexts need only a few GB.
# 0.30 of a 141 GB H200 is 42 GB, which is plenty. On an 80 GB card use about 0.45. Do
# not leave it at vLLM's default of 0.90 on a machine other people use. If the server log
# shows "GPU KV cache usage" near 100%, raise it a little.
#
# The window must hold context_budget_tokens + max_tokens (32768 + 8192), and the harness's
# budget is counted in a different tokenizer than the model's, so 65536 leaves room.
set -euo pipefail
GPU=${1:?usage: serve_vllm.sh <gpu index> [port]}
PORT=${2:-18000}
export CUDA_VISIBLE_DEVICES=$GPU
# shellcheck disable=SC2086
exec "${VLLM:-vllm}" serve "${MODEL:-Qwen/Qwen3.5-9B}" \
  --served-model-name "${SERVED_NAME:-qwen35-9b}" --host 127.0.0.1 --port "$PORT" \
  --max-model-len "${MAX_MODEL_LEN:-65536}" \
  --gpu-memory-utilization "${GPU_MEMORY_FRACTION:-0.30}" \
  --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3 \
  ${VLLM_EXTRA:-}
