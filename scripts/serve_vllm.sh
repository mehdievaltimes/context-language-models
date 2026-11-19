#!/bin/bash
# Serve a Qwen model on http://127.0.0.1:8008/v1 with vLLM, for the reference CLM agent.
#
#   scripts/serve_vllm.sh [hf_model] [max_model_len] [served_name]
#
# Defaults follow the reference harness README (third_party/context-language-models/clm/clm_harness):
# Qwen/Qwen3.6-27B, a 65,536-token window and the name qwen36-27b. The window must hold the
# context budget plus max_tokens (32,768 + 16,384 by default). Tensor parallelism: TP=2 scripts/serve_vllm.sh.
# For the 9B model pass its Hugging Face name as the first argument, and the same name as the model
# in scripts/run_trial.sh (openai/<served_name>), with --agent-kwarg api_base=http://127.0.0.1:8008/v1.
#
# vLLM is not in requirements.txt: install it in its own environment (it pins CUDA-specific packages).
# This script has not been run by the author; it is the README's command with the port and TP made settable.
set -euo pipefail
command -v vllm >/dev/null 2>&1 || { echo "vllm is not on PATH: install it in its own environment first" >&2; exit 1; }
exec vllm serve "${1:-Qwen/Qwen3.6-27B}" --served-model-name "${3:-qwen36-27b}" \
    --max-model-len "${2:-65536}" --tensor-parallel-size "${TP:-1}" \
    --host 127.0.0.1 --port "${PORT:-8008}" \
    --enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3
