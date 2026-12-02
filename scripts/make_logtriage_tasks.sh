#!/bin/bash
# Package the incident-log-triage tasks (240 log lines in 12 batches, then 6 questions: 3 lookups, 3 counts;
# seeds 42, 43, 44) with the benchmark's generator.
#
#   scripts/make_logtriage_tasks.sh [budget] [reserve]      default 10240 1024
#
# Writes <OUT>/instances/lt-s<seed> and <OUT>/tasks/lt-seed<seed> (OUT defaults to runs/logtriage). The same
# variables as make_pilot_tasks.sh: OUT, IMAGE, METHOD (a method skill appended to the instruction), TIMEOUT.
# The three arms of the experiment differ only in METHOD and in ctxvc_git:
#   none   no METHOD
#   paper  METHOD=third_party/ContextBench/clm_exp/skills/clm/log_triage.md
#   git    METHOD=ctxvc/skills/generic_git.md, run with --agent-kwarg ctxvc_git=true
# Three more arms give the git arm the history's own lookup command, the editing command, or both
# (docs/results.md section 13):
#   git-lookup       METHOD=ctxvc/skills/generic_git_lookup.md, run with --agent-kwarg ctxvc_git=true --agent-kwarg ctxvc_lookup=true
#   git-edit         METHOD=ctxvc/skills/generic_git_edit.md, run with --agent-kwarg ctxvc_git=true --agent-kwarg ctxvc_edit=true
#   git-lookup-edit  METHOD=ctxvc/skills/generic_git_lookup_edit.md, run with all three: ctxvc_git, ctxvc_lookup and ctxvc_edit
#   git-lookup-edit-2  the same with METHOD=ctxvc/skills/generic_git_lookup_edit_answer.md (answer before moving on)
#   git-bare         no METHOD, run with all three options (section 14: the commands without the method text)
# Run them with PREFIX=lt scripts/run_pilot.sh <seed> <model> <trial-name> [options].
# The window is 10,240 tokens, not the kv pilots' 8,192: the fixed prompt plus a method skill is about 4K, and the
# model server's context is 12,288 tokens.
set -euo pipefail
. "$(dirname "$0")/env.sh"
budget=${1:-10240}; reserve=${2:-1024}; out=${OUT:-$ROOT/runs/logtriage}
for seed in 42 43 44; do
    inst="$out/instances/lt-s$seed"
    python -m contextbench.cli generate --budget "$budget" --reserve "$reserve" --family log_triage --seed "$seed" \
        --knob lines=240 --knob lines_per_batch=20 --knob queries=6 --out-dir "$inst" --receipt >/dev/null
    python -m contextbench.cli package --budget "$budget" --reserve "$reserve" --instance-dir "$inst" \
        --out-dir "$out/tasks" --name "lt-seed$seed" --agent-timeout-sec "${TIMEOUT:-7200}" \
        ${IMAGE:+--image "$IMAGE"} ${METHOD:+--method-file "$METHOD"} --overwrite >/dev/null
    echo "$out/tasks/lt-seed$seed"
done
