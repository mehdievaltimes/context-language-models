#!/bin/bash
# Rebuild the key-value pilot tasks (180 records, 6 lookups, seeds 42, 43, 44) with the benchmark's generator.
#
#   scripts/make_pilot_tasks.sh [budget] [reserve]      default 8192 1024
#
# Writes runs/pilot/instances/ and runs/pilot/tasks/kv-R180-seed{42,43,44}. Set OUT=<dir> to write elsewhere,
# TIMEOUT=<seconds> for the agent's time limit (the pilots used 7200), IMAGE=<docker image> for the task image
# (default python:3.12-slim; the git-history arm needs git: scripts/make_git_image.sh), METHOD=<markdown file> for a
# method skill appended to the instruction (the paper's: third_party/ContextBench/clm_exp/skills/clm/kv_store.md;
# the git version of it: ctxvc/skills/kv_store_git.md).
# The generator is deterministic: at 8192 / 1024 the three tasks came out identical to the ones the pilots used.
set -euo pipefail
. "$(dirname "$0")/env.sh"
budget=${1:-8192}; reserve=${2:-1024}; out=${OUT:-$ROOT/runs/pilot}
for seed in 42 43 44; do
    inst="$out/instances/kv-R180-s$seed"
    python -m contextbench.cli generate --budget "$budget" --reserve "$reserve" --family kv_store --seed "$seed" \
        --knob records=180 --knob records_per_chunk=20 --knob queries=6 --out-dir "$inst" --receipt >/dev/null
    python -m contextbench.cli package --budget "$budget" --reserve "$reserve" --instance-dir "$inst" \
        --out-dir "$out/tasks" --name "kv-R180-seed$seed" --agent-timeout-sec "${TIMEOUT:-7200}" \
        ${IMAGE:+--image "$IMAGE"} ${METHOD:+--method-file "$METHOD"} --overwrite >/dev/null
    echo "$out/tasks/kv-R180-seed$seed"
done
