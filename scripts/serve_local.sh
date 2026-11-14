#!/bin/bash
# Serve Qwen3.5-9B (4-bit) on http://127.0.0.1:8008/v1 with llama.cpp.
#
#   scripts/serve_local.sh [context_window]      default 12288 tokens
#
# The window must hold the context budget plus max_tokens. On a 16 GB Mac keep it at or
# below about 16000: the model takes 5.7 GB and each 1000 tokens of window about 0.13 GB more.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
exec llama-server -m "$ROOT/models/qwen3.5-9b/Qwen3.5-9B-Q4_K_M.gguf" -c "${1:-12288}" -np 1 -ngl 99 \
    --host 127.0.0.1 --port 8008 --alias qwen3.5-9b --reasoning-format deepseek
