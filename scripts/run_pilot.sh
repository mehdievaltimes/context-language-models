#!/bin/bash
# Run one key-value pilot trial with the harness settings of the Mac pilots (docs/results.md, section 3).
#
#   scripts/run_pilot.sh <seed 42|43|44> <model> <trial-name> [harbor options...]
#
# <model> is openai/<served name>, for example openai/qwen3.5-9b. The recording is always on; the arm is
# chosen with extra options, for example
#   --agent-kwarg ctxvc_recall=true                                   removed copy and grep recipe
#   --agent-kwarg ctxvc_recall=true --agent-kwarg ctxvc_lookup=true   the lookup command instead
#   --agent-kwarg ctxvc_recall=true --agent-kwarg ctxvc_disk=true --agent-kwarg ctxvc_hint=pointer
# Needs the tasks (scripts/make_pilot_tasks.sh; TASKS=<dir> to use others, e.g. runs/pilot-git/tasks)
# and a model server on PORT (default 8008). The git-history arm: --agent-kwarg ctxvc_git=true.
# PREFIX=lt runs the log-triage tasks (scripts/make_logtriage_tasks.sh) and BUDGET=10240 their window.
# OBS_CHARS=<n> cuts every command output to n characters, head and tail (upstream's observation_max_chars;
# 10000 when unset).
# The history lands in runs/trials/<trial-name>/ctxvc/history.git.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ $# -lt 3 ]; then sed -n 2,15p "$0"; exit 2; fi
seed=$1; model=$2; name=$3; shift 3
task="${TASKS:-$ROOT/runs/pilot/tasks}/${PREFIX:-kv-R180}-seed$seed"
[ -d "$task" ] || { echo "no $task: run scripts/make_pilot_tasks.sh first" >&2; exit 1; }
exec "$ROOT/scripts/run_trial.sh" "$task" "$model" --trial-name "$name" \
    --agent-kwarg "api_base=http://127.0.0.1:${PORT:-8008}/v1" \
    --agent-kwarg "context_budget_tokens=${BUDGET:-8192}" --agent-kwarg context_budget_reserve_tokens=1024 \
    --agent-kwarg max_tokens=2048 --agent-kwarg skill=none \
    --agent-kwarg nudge_ratios=0.25,0.5,0.75 --agent-kwarg persistent_nudge_ratio=adaptive \
    --agent-kwarg max_num_retry_on_limit=6 --agent-kwarg retry_edit_margin_tokens=1024 \
    --agent-kwarg lm_call_cap=60 ${OBS_CHARS:+--agent-kwarg "observation_max_chars=$OBS_CHARS"} "$@"
