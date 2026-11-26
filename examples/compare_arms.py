"""The arms of repeated runs side by side: every run's score by seed, and each pair of arms compared.

    python3 examples/funnel.py trajectories/rtx3070 --csv rows.csv
    python3 examples/compare_arms.py rows.csv

Reads the funnel's rows, one per question. The run is the unit: a run's questions share its failures
(a cut broken at the first batch can lose all six), so they are not counted as independent. Arms are
compared only on the seeds both ran. The p-value is a permutation test that shuffles the two arms' runs
within each seed; the interval is a bootstrap of the runs within each arm and seed. No correction is made
for the number of pairs compared.
"""

from __future__ import annotations

import csv
import random
import statistics
import sys
from collections import defaultdict
from itertools import combinations


def mean(xs: list[int]) -> float:
    return sum(xs) / len(xs)


def pooled(by_seed: dict[str, list[int]], seeds: list[str]) -> list[int]:
    return [x for s in seeds for x in by_seed[s]]


def permutation_p(a, b, seeds, iters=20000, seed=0) -> tuple[float, float]:
    rng = random.Random(seed)
    observed = mean(pooled(a, seeds)) - mean(pooled(b, seeds))
    hits = 0
    for _ in range(iters):
        xa, xb = [], []
        for s in seeds:
            pool = a[s] + b[s]
            rng.shuffle(pool)
            xa += pool[:len(a[s])]
            xb += pool[len(a[s]):]
        hits += abs(mean(xa) - mean(xb)) >= abs(observed) - 1e-9
    return observed, (hits + 1) / (iters + 1)


def bootstrap_interval(a, b, seeds, iters=20000, seed=1) -> tuple[float, float]:
    rng = random.Random(seed)
    diffs = sorted(
        mean([x for s in seeds for x in rng.choices(a[s], k=len(a[s]))])
        - mean([x for s in seeds for x in rng.choices(b[s], k=len(b[s]))])
        for _ in range(iters))
    return diffs[int(0.025 * iters)], diffs[int(0.975 * iters) - 1]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    rows = list(csv.DictReader(open(sys.argv[1], encoding="utf-8")))
    meta: dict[str, tuple[str, str, str]] = {}
    score: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        meta[r["run"]] = (r["task"], r["arm"], r["seed"])
        s = int(r["scored"] == "True")
        score[r["run"]]["all"] += s
        score[r["run"]]["n all"] += 1
        if r["task"] == "log triage":
            score[r["run"]][r["kind"]] += s
            score[r["run"]]["n " + r["kind"]] += 1

    # (task, arm) -> kind of question -> seed -> run scores, in name order (round 1, then r2, r3, ...)
    arms: dict = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for run in sorted(score):
        task, arm, seed = meta[run]
        for kind in ("all", "lookup", "count"):
            arms[(task, arm)][kind][seed].append(score[run][kind])

    print("Each run's score by seed, rounds in order.")
    for (task, arm), d in arms.items():
        seeds = sorted(d["all"])
        xs = pooled(d["all"], seeds)
        mine = [run for run in score if meta[run][:2] == (task, arm)]
        n = sum(score[run]["n all"] for run in mine)
        sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
        print(f"  {task} / {arm}: {sum(xs)} of {n} in {len(xs)} runs, {mean(xs):.2f} a run (sd {sd:.2f})")
        if task == "log triage":
            for kind in ("lookup", "count"):
                got = sum(pooled(d[kind], seeds))
                print(f"      {kind}s: {got} of {sum(score[run]['n ' + kind] for run in mine)}")
        for s in seeds:
            print(f"      seed {s}: {' '.join(map(str, d['all'][s]))}  (mean {mean(d['all'][s]):.2f})")

    print("\nEach pair of arms of a task, on the seeds both ran: first minus second, in questions a run.")
    for (ta, a), (tb, b) in combinations(list(arms), 2):
        if ta != tb:
            continue
        seeds = sorted(set(arms[(ta, a)]["all"]) & set(arms[(tb, b)]["all"]))
        if not seeds:
            continue
        for kind in ("all", "count", "lookup") if ta == "log triage" else ("all",):
            x, y = arms[(ta, a)][kind], arms[(tb, b)][kind]
            diff, p = permutation_p(x, y, seeds)
            lo, hi = bootstrap_interval(x, y, seeds)
            print(f"  {ta}: {a} vs {b}, {kind} questions, seeds {', '.join(seeds)}: "
                  f"{mean(pooled(x, seeds)):.2f} vs {mean(pooled(y, seeds)):.2f}, "
                  f"difference {diff:+.2f} (95% interval {lo:+.2f} to {hi:+.2f}), p = {p:.3f}")


if __name__ == "__main__":
    main()
