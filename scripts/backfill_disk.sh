#!/bin/bash
# Add the sandbox's files to a run that was recorded without them. No model is called.
#
#   scripts/backfill_disk.sh <trial_dir of the original run> [branch] [harbor options...]
#
# Starts a fresh container for the run's task, re-runs the run's recorded commands in it,
# scans the sandbox after each one, and writes branch disk/<branch> into the same history:
# a copy of every event with the files attached. The task and the agent settings are read
# from the original trial's config.json. Read the result with --branch disk/<branch>.
set -euo pipefail
. "$(dirname "$0")/env.sh"
if [ $# -lt 1 ]; then sed -n 2,9p "$0"; exit 2; fi
trial=$(cd "$1" && pwd); shift
branch=main
if [ $# -gt 0 ] && [ "${1#-}" = "$1" ]; then branch=$1; shift; fi
store="$trial/ctxvc"
head=$(git --git-dir "$store/history.git" rev-parse --verify -q "refs/heads/$branch") \
    || { echo "no branch $branch in $store/history.git" >&2; exit 1; }
# The original's task, model name and agent settings, minus its ctxvc_* ones.
cfg=()
while IFS= read -r line; do cfg+=("$line"); done < <(python3 - "$trial/config.json" "$ROOT" <<'PY'
import json, os, sys
c = json.load(open(sys.argv[1]))
task = c["task"]["path"]
print(task if os.path.isabs(task) else os.path.join(sys.argv[2], task))
print(c["agent"]["model_name"])
for k, v in (c["agent"].get("kwargs") or {}).items():
    if not k.startswith("ctxvc_"):
        print(f"{k}={json.dumps(v) if isinstance(v, bool) else v}")
PY
)
task=${cfg[0]}; model=${cfg[1]}
kwargs=()
for kv in "${cfg[@]:2}"; do kwargs+=(--agent-kwarg "$kv"); done
name="backfill-$(basename "$trial")-$(echo "$branch" | tr '/' '_')-$(date +%H%M%S)"
exec "$ROOT/scripts/run_trial.sh" "$task" "$model" --trial-name "$name" ${kwargs[@]+"${kwargs[@]}"} \
    --agent-kwarg ctxvc_dir="$store" --agent-kwarg ctxvc_fork="$head" --agent-kwarg ctxvc_fork_branch="$branch" \
    --agent-kwarg ctxvc_backfill=true "$@"
