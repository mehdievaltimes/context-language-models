#!/usr/bin/env bash
# Run ContextBench tasks for one arm, each task as one Harbor trial in Docker.
#
#   clm/clm_contextbench/scripts/run_levels.sh <arm> <run name> <task> [<task> ...]
#
# Arms:
#   baseline              the released harness (a checkout of main) with the paper's method text
#   ours                  this checkout's harness with its housekeeping and the `ctx` method text
#   ours-paper-skill      this checkout's harness and housekeeping, but the paper's method text
#   ours-no-overflow      as `ours`, without moving turns to disk when the context overflows
#   ours-no-housekeeping  as `ours`, without any housekeeping by the harness: only the `ctx`
#                         command and the `ctx` method text
#   ours-roundtrip-only   this checkout's harness with every optional setting off and the
#                         paper's method text: the always-on change alone
#
# A task is a folder name under $CONTEXTBENCH/tasks, for example kv-store-R130-seed42.
# Results go to $RESULTS/<run name>/<task>/ and each trial's console output to
# $RESULTS/<run name>/_logs/<task>.log. A task that already has a result.json is skipped,
# so the same command can be run again after an interruption.
#
# Settings (environment variables):
#   JOBS          trials this run starts at once                       (default 12)
#   CAP           trials at once on this machine, across every run     (default: JOBS)
#   CONTEXTBENCH  the ContextBench checkout                            (default <repo>/tools/ContextBench)
#   BASELINE_CLM  the `clm` folder of a checkout of main               (default <repo>/tools/baseline-main/clm)
#   RESULTS       where runs are written                               (default <repo>/results)
#   MODEL         litellm model name                                   (default openai/qwen35-9b)
#   API_BASE      the model server                                     (default http://127.0.0.1:18000/v1)
#   FLOPS_KEY     model size for FLOPs accounting, 9b or 27b           (default 9b)
#   HARBOR        the harbor executable                                (default: harbor on PATH)
#   EXTRA         extra `harbor trials start` arguments
#   DRY_RUN=1     print each command instead of running it
#
# CAP: every trial gets its own Docker network, and a Docker daemon has only about 30 of
# them by default. Past that, trials fail to start with "all predefined address pools have
# been fully subnetted" and other users of the daemon cannot start containers either. The
# limit is counted from the trial networks that exist, so it holds across several of these
# scripts running at once; give them all the same CAP. To run two of them side by side,
# each against its own model server, use for example JOBS=12 CAP=24 for both.
#
# Two trials of the same task never run at the same time, in whichever run they are:
# Harbor names the container after the trial, so they would share one and corrupt each
# other. Runs started side by side should therefore use different seeds, or the second
# only waits for the first.
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)

# ---------------------------------------------------------------- one trial
if [ "${1:-}" = "--one" ]; then
  t=$2
  out=$CB_RESULTS/$CB_RUN/$t
  if [ -f "$out/result.json" ]; then echo "skip $t (already has a result)"; exit 0; fi
  if [ ! -d "$CB_CONTEXTBENCH/tasks/$t" ]; then echo "FAILED $t (no such task)"; exit 0; fi
  # shellcheck disable=SC2206
  cmd=("$CB_HARBOR" trials start -p "$CB_CONTEXTBENCH/tasks/$t" -e docker
       -a clm_contextbench:ClmStream -m "$CB_MODEL"
       --agent-kwarg "api_base=$CB_API_BASE" --agent-kwarg "flops_model_key=$CB_FLOPS_KEY"
       $CB_ARM_ARGS $CB_EXTRA
       --trials-dir "$CB_RESULTS/$CB_RUN" --trial-name "$t")
  if [ "${DRY_RUN:-0}" = "1" ]; then
    echo "PYTHONPATH=$PYTHONPATH OPENAI_API_KEY=$OPENAI_API_KEY ${cmd[*]}"
    exit 0
  fi
  net=$(echo "${t}__env_default" | tr '[:upper:]' '[:lower:]')
  exec 9> "$CB_RESULTS/.launch.lock"
  # Take the launch lock only when there is room and no other run has this task.
  while :; do
    flock 9
    nets=$(docker network ls --format '{{.Name}}')
    if [ "$(echo "$nets" | grep -c -- '-seed[0-9]*__env_default$')" -lt "$CB_CAP" ] \
       && ! echo "$nets" | grep -qx -- "$net"; then
      break
    fi
    flock -u 9
    sleep $((5 + RANDOM % 5))
  done
  "${cmd[@]}" > "$CB_RESULTS/$CB_RUN/_logs/$t.log" 2>&1 9>&- &
  pid=$!
  # Hold the lock until this trial's network exists (or it has ended), so the next
  # launcher counts it.
  for _ in $(seq 1 60); do
    docker network ls --format '{{.Name}}' | grep -qx -- "$net" && break
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  flock -u 9
  exec 9>&-
  if ! wait "$pid"; then
    echo "FAILED $t (see $CB_RESULTS/$CB_RUN/_logs/$t.log)"
  # Harbor exits 0 when the trial's container fails to start: the error is only in result.json.
  elif ! python3 -c 'import json, sys; sys.exit(json.load(open(sys.argv[1])).get("exception_info") is not None)' \
         "$out/result.json" 2>/dev/null; then
    echo "FAILED $t (Harbor recorded an error in $out/result.json; delete that folder to run it again)"
  else
    echo "done $t"
  fi
  exit 0
fi

# ---------------------------------------------------------------- the launcher
ARM=${1:?usage: run_levels.sh <arm> <run name> <task> ... (the arms are listed at the top of this file)}
RUN=${2:?run name}
shift 2
[ $# -gt 0 ] || { echo "no tasks given" >&2; exit 2; }

HOUSEKEEPING="--agent-kwarg ctx_tool=true --agent-kwarg keep_edit_turns=1 --agent-kwarg keep_reasoning_turns=1"
case "$ARM" in
  baseline)
    CODE=${BASELINE_CLM:-$ROOT/tools/baseline-main/clm}
    ARM_ARGS="" ;;
  ours)
    CODE=$ROOT/clm
    ARM_ARGS="--agent-kwarg skill=ctx $HOUSEKEEPING --agent-kwarg overflow_policy=archive" ;;
  ours-paper-skill)
    CODE=$ROOT/clm
    ARM_ARGS="$HOUSEKEEPING --agent-kwarg overflow_policy=archive" ;;
  ours-no-overflow)
    CODE=$ROOT/clm
    ARM_ARGS="--agent-kwarg skill=ctx $HOUSEKEEPING" ;;
  ours-no-housekeeping)
    CODE=$ROOT/clm
    ARM_ARGS="--agent-kwarg skill=ctx --agent-kwarg ctx_tool=true" ;;
  ours-roundtrip-only)
    CODE=$ROOT/clm
    ARM_ARGS="" ;;
  *) echo "unknown arm: $ARM" >&2; exit 2 ;;
esac
[ -d "$CODE/clm_contextbench" ] || { echo "no harness code at $CODE" >&2; exit 2; }

export CB_RUN=$RUN CB_ARM_ARGS=$ARM_ARGS
export CB_CONTEXTBENCH=${CONTEXTBENCH:-$ROOT/tools/ContextBench}
export CB_RESULTS=${RESULTS:-$ROOT/results}
export CB_MODEL=${MODEL:-openai/qwen35-9b} CB_API_BASE=${API_BASE:-http://127.0.0.1:18000/v1}
export CB_FLOPS_KEY=${FLOPS_KEY:-9b} CB_JOBS=${JOBS:-12} CB_HARBOR=${HARBOR:-harbor}
export CB_CAP=${CAP:-$CB_JOBS} CB_EXTRA=${EXTRA:-}
# The arm's code comes first on the path, ahead of an installed copy of this package.
export PYTHONPATH=$CODE OPENAI_API_KEY=${OPENAI_API_KEY:-EMPTY}
[ -d "$CB_CONTEXTBENCH/tasks" ] || { echo "no ContextBench tasks at $CB_CONTEXTBENCH/tasks" >&2; exit 2; }

if [ "${DRY_RUN:-0}" != "1" ]; then
  mkdir -p "$CB_RESULTS/$RUN/_logs"
  commit=$(git -C "$CODE" rev-parse --short HEAD 2>/dev/null || echo unknown)
  dirty=$(git -C "$CODE" status --porcelain -- . 2>/dev/null | head -1)
  echo "$(date '+%F %T') arm=$ARM code=$CODE commit=$commit${dirty:+ (uncommitted changes)}" \
       "model=$CB_MODEL args=[$ARM_ARGS $CB_EXTRA]" >> "$CB_RESULTS/$RUN/ARM.txt"
fi
printf '%s\n' "$@" | xargs -P "$CB_JOBS" -I{} "${BASH_SOURCE[0]}" --one {}
