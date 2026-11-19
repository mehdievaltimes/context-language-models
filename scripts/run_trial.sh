#!/bin/bash
# Run one ContextBench trial with the reference CLM agent, recorded by ctxvc.
#
#   scripts/run_trial.sh <task_dir> <model> [harbor options...]
#
# Local model (start it first with scripts/serve_local.sh):
#   scripts/run_trial.sh runs/pilot/tasks/kv-R180-seed42 openai/qwen3.5-9b \
#       --agent-kwarg api_base=http://127.0.0.1:8008/v1 \
#       --agent-kwarg context_budget_tokens=8192 --agent-kwarg context_budget_reserve_tokens=1024 \
#       --agent-kwarg max_tokens=2048
#
# Hosted model (export the provider's key in your own shell first, e.g. ANTHROPIC_API_KEY):
#   scripts/run_trial.sh third_party/ContextBench/tasks/kv-store-R1000-seed42 anthropic/<model-id>
#
# Add  --agent-kwarg ctxvc_recall=true  to give the model the removed-context copy.
# The history lands in runs/trials/<trial>/ctxvc/history.git.
set -euo pipefail
. "$(dirname "$0")/env.sh"
if [ $# -lt 2 ]; then sed -n 2,16p "$0"; exit 2; fi
task=$1; model=$2; shift 2
docker info >/dev/null 2>&1 || { echo "Docker is not reachable (on a Mac with Colima: colima start; on Linux: is this user in the docker group?)" >&2; exit 1; }
# Harbor's time limits count only time awake, so a sleeping Mac stretches a run. `caffeinate -i`
# stops idle sleep for as long as the trial runs. It cannot stop the sleep caused by closing the lid.
awake=""; command -v caffeinate >/dev/null 2>&1 && awake="caffeinate -i"
exec $awake harbor trials start -p "$task" -e docker -a ctxvc.clm:VersionedClmStream -m "$model" \
    --trials-dir "$ROOT/runs/trials" "$@"
