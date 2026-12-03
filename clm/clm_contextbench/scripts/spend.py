# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""What ContextBench runs cost at a hosted model's prices. Standard library only.

    python clm/clm_contextbench/scripts/spend.py [--in 0.10] [--out 0.15] results/<run> [results/<run2> ...]

Reads the token counts each finished trial wrote to ``agent/usage.json`` and prices
them at ``--in`` / ``--out`` dollars per million input / output tokens. A trial that is
still running, or that was killed, has no such file. With ``--live`` such a trial is
estimated from the contexts it has sent so far, which ContextBench v0.1's recorder
lists in ``contextbench_harness/snapshot_manifest.jsonl``: their token counts times
``LIVE_FACTOR`` as input tokens, plus ``LIVE_OUT_PER_CALL`` output tokens for each
call. Without ``--live``, or under the paper release, it is
not counted, so the real bill can be higher than this while a run is going.
``--total`` prints only the sum, for ``run_levels.sh`` (its ``MAX_USD`` setting).
"""
import argparse
import json
from pathlib import Path


def trial_usage(run: Path):
    """``(trial name, input tokens, output tokens, calls)`` per finished trial of ``run``."""
    for usage in sorted(run.glob("*/agent/usage.json")):
        try:
            u = json.loads(usage.read_text())
        except (OSError, ValueError):
            continue
        yield (usage.parent.parent.name, int(u.get("prompt_tokens") or 0),
               int(u.get("completion_tokens") or 0), int(u.get("n_lm_calls") or 0))


#: Billed input tokens per token the recorder counts (it counts with o200k_base and
#: without the chat template and the tool schema). On the runs of 2 December 2026
#: the ratio was 1.07 to 1.35 per trial, median 1.22; the top of that range is used.
LIVE_FACTOR = 1.35
#: Output tokens assumed per call of a running trial. Finished trials averaged 150 to
#: 300 with Qwen3.5-9B and 120 to 490 on four small levels with Qwen3.6-35B-A3B.
LIVE_OUT_PER_CALL = 400


def running_usage(run: Path):
    """``(trial name, estimated input tokens, estimated output tokens, calls)`` per trial
    of ``run`` that has recorded contexts and no ``usage.json`` yet."""
    for manifest in sorted(run.glob("*/contextbench_harness/snapshot_manifest.jsonl")):
        trial = manifest.parent.parent
        if (trial / "agent" / "usage.json").is_file():
            continue
        tokens = calls = 0
        try:
            for raw in manifest.read_text().splitlines():
                try:
                    entry = json.loads(raw)
                except ValueError:
                    continue  # a line being written right now
                if entry.get("kind") == "sent":
                    tokens += int(entry.get("tokens") or 0)
                    calls += 1
        except OSError:
            continue
        yield trial.name, int(tokens * LIVE_FACTOR), calls * LIVE_OUT_PER_CALL, calls


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--in", dest="price_in", type=float, default=0.10)
    ap.add_argument("--out", dest="price_out", type=float, default=0.15)
    ap.add_argument("--total", action="store_true")
    ap.add_argument("--live", action="store_true")
    args = ap.parse_args()

    def usd(tin: int, tout: int) -> float:
        return tin / 1e6 * args.price_in + tout / 1e6 * args.price_out

    grand = 0.0
    for run in args.runs:
        rows = list(trial_usage(run))
        cost = sum(usd(r[1], r[2]) for r in rows)
        grand += cost
        live = list(running_usage(run)) if args.live else []
        live_cost = sum(usd(r[1], r[2]) for r in live)
        grand += live_cost
        if args.total:
            continue
        print(f"{run}: {len(rows)} finished trials, {sum(r[3] for r in rows)} calls, "
              f"{sum(r[1] for r in rows) / 1e6:.1f}M tokens in, "
              f"{sum(r[2] for r in rows) / 1e6:.2f}M out, ${cost:.2f}")
        for name, tin, tout, calls in sorted(rows, key=lambda r: -usd(r[1], r[2]))[:5]:
            print(f"    {name:40} {calls:5} calls  ${usd(tin, tout):.2f}")
        if live:
            print(f"  not finished: {len(live)} trials, {sum(r[3] for r in live)} calls so far, "
                  f"about ${live_cost:.2f} (estimated from the contexts sent)")
            for name, tin, tout, calls in sorted(live, key=lambda r: -usd(r[1], r[2]))[:5]:
                print(f"    {name:40} {calls:5} calls  about ${usd(tin, tout):.2f}")
    if args.total:
        print(f"{grand:.4f}")
    elif len(args.runs) > 1:
        print(f"total ${grand:.2f} at ${args.price_in}/M in, ${args.price_out}/M out")


if __name__ == "__main__":
    main()
