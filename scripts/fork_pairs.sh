#!/bin/bash
# Fork one recorded run at one commit, n times with recall on and n times with it off.
# The arms alternate (recall, no recall, recall, ...) and run one at a time.
#
#   scripts/fork_pairs.sh <task_dir> <model> <ctxvc_dir of the original> <commit> <label> <n> [harbor options...]
#
# The harbor options are shared by both arms and must repeat the original run's settings
# (budget, max_tokens, skill, reminders, rollbacks, lm_call_cap, api_base).
# Branches are cf/<label>-recall/<i> and cf/<label>-norecall/<i> in the original's history.
# Trials are runs/trials/fork-<label>-<arm>-<i>; logs are runs/pilot/fork-<label>-<arm>-<i>.log.
set -uo pipefail
. "$(dirname "$0")/env.sh"
if [ $# -lt 6 ]; then sed -n 2,11p "$0"; exit 2; fi
task=$1; model=$2; store=$(cd "$3" && pwd); commit=$4; label=$5; n=$6; shift 6
mkdir -p "$ROOT/runs/pilot"
i=0
while [ "$i" -lt "$n" ]; do
    for arm in recall norecall; do
        extra=()
        [ "$arm" = recall ] && extra=(--agent-kwarg ctxvc_recall=true)
        name="fork-$label-$arm-$i"
        "$ROOT/scripts/run_trial.sh" "$task" "$model" --trial-name "$name" "$@" \
            --agent-kwarg ctxvc_dir="$store" --agent-kwarg ctxvc_fork="$commit" \
            --agent-kwarg ctxvc_name="$label-$arm" ${extra[@]+"${extra[@]}"} \
            > "$ROOT/runs/pilot/$name.log" 2>&1
        echo "exit=$?" >> "$ROOT/runs/pilot/$name.log"
    done
    i=$((i + 1))
done
