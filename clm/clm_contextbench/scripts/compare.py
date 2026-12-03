# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Compare ContextBench runs level by level. Standard library only.

    python clm/clm_contextbench/scripts/compare.py NAME=results/<run>[,results/<run2>] NAME2=results/<run> ...

Each NAME is a column. A column may pool several run folders (for example two seeds
of the same arm): a level's value is then the mean over the trials of that level.
Only finished, graded trials count; the number of trials behind a cell is shown when
it is not 1. Family rows are means over that family's levels, and the last rows are
the mean over all levels, the mean of the four family means, and the cost.

A column also says which ContextBench rules graded it: "paper" for the paper release,
or the benchmark version (0.1 and later). Under 0.1 the score of a trial is the host
verifier's return value in the trial's result.json, and a trial the verifier found
invalid has no score; those are counted in their own row and left out of every mean.

The FLOPs rows read each trial's agent/flops.json. Runs of the released harness do not
write that file; create it first with
    PYTHONPATH=clm python -m clm_harness.flops_metrics.snapshot_flops --model-key 9b results/<run> --write
The two starred rows are that file's line-level estimates (clm_harness/flops_metrics/
suffix_reuse.py): the prefix cache replayed line by line, and the same with Suffix Cache
Reuse. A file written before they existed shows '-'; write it again with the command above.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ORDER = {
    "kv-store": ["R130", "R260", "R520", "R1000", "R2000", "R4000", "R8000", "R16000"],
    "log-triage": ["L160", "L320", "L640", "L1600", "L3200", "L6400", "L12800"],
    "needle-retention": ["K4-C4", "K4-C6", "K4-C8", "K4-C24", "K8-C48", "K8-C60", "K8-C62",
                         "K4-C96", "K2-C192", "K2-C224"],
    "sudoku-sketchpad": ["t4", "t8", "t15", "t30", "t60", "t100", "t150"],
}


def load(run: Path, info: dict) -> dict:
    """``{(family, level): [(reward, calls, prompt tokens, end)]}`` for one run folder.
    ``info`` collects the grading rules seen and the trials graded as invalid."""
    out = defaultdict(list)
    for trial in sorted(p for p in run.iterdir() if p.is_dir()):
        m = re.match(r"^(kv-store|log-triage|needle-retention|sudoku-sketchpad)-(.+)-seed(\d+)$",
                     trial.name)
        detail = trial / "verifier" / "contextbench_result.json"
        if not m or not detail.is_file():
            continue
        data = json.loads(detail.read_text())
        version = str(data.get("benchmark_version") or "paper")
        info["rules"].add(version)
        if data.get("valid") is False:
            info["invalid"].append(trial.name)
            continue
        reward = (data.get("rewards") or {}).get("reward")
        if version != "paper":
            # The score of record is what the host verifier returned to Harbor.
            try:
                result = json.loads((trial / "result.json").read_text())
                reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
            except (OSError, ValueError):
                reward = None
        if reward is None:
            continue
        calls = tokens = None
        usage = trial / "agent" / "usage.json"
        if usage.is_file():
            u = json.loads(usage.read_text())
            calls, tokens = u.get("n_lm_calls"), u.get("prompt_tokens")
        flops = by_line = reuse = None
        record = trial / "agent" / "flops.json"
        if record.is_file():
            saved = json.loads(record.read_text())
            flops = saved.get("cache_aware_flops")
            estimate = saved.get("suffix_cache_reuse") or {}
            by_line, reuse = estimate.get("prefix_cache_flops"), estimate.get("scr_flops")
        ops = (data.get("stream") or {}).get("n_ops_delivered")
        out[(m.group(1), m.group(2))].append((float(reward), calls, tokens,
                                              data.get("terminated_by"), flops, ops,
                                              by_line, reuse))
    return out


columns = []
notes = {}
for arg in sys.argv[1:]:
    name, _, paths = arg.partition("=")
    pooled = defaultdict(list)
    info = {"rules": set(), "invalid": []}
    for path in paths.split(","):
        for key, rows in load(Path(path), info).items():
            pooled[key].extend(rows)
    columns.append((name, pooled))
    notes[name] = info

width = max(12, *(len(n) + 2 for n, _ in columns))
print(f"{'level':28}" + "".join(f"{n:>{width}}" for n, _ in columns))
family_means = defaultdict(dict)
all_levels = defaultdict(list)
for family, levels in ORDER.items():
    per_col = defaultdict(list)
    for level in levels:
        cells = []
        for name, data in columns:
            rows = data.get((family, level)) or []
            if not rows:
                cells.append(f"{'-':>{width}}")
                continue
            mean = sum(r[0] for r in rows) / len(rows)
            per_col[name].append(mean)
            all_levels[name].append(mean)
            walls = sum(1 for r in rows if r[3] == "budget_wall")
            tag = f"{mean:.3f}" + (f" n{len(rows)}" if len(rows) != 1 else "") + \
                (f" w{walls}" if walls else "")
            cells.append(f"{tag:>{width}}")
        print(f"{family + ' ' + level:28}" + "".join(cells))
    row = []
    for name, _ in columns:
        vals = per_col.get(name) or []
        if vals:
            family_means[name][family] = sum(vals) / len(vals)
        row.append(f"{(f'{sum(vals) / len(vals):.3f} ({len(vals)})' if vals else '-'):>{width}}")
    print(f"{'  ' + family + ' mean':28}" + "".join(row))
    print()

print(f"{'mean over levels':28}" + "".join(
    f"{(f'{sum(v) / len(v):.3f} ({len(v)})' if (v := all_levels.get(n)) else '-'):>{width}}"
    for n, _ in columns))
print(f"{'mean of family means':28}" + "".join(
    f"{(f'{sum(f.values()) / len(f):.3f}' if (f := family_means.get(n)) else '-'):>{width}}"
    for n, _ in columns))
print(f"{'graded under':28}" + "".join(
    f"{'+'.join(sorted(notes[n]['rules'])) or '-':>{width}}" for n, _ in columns))
print(f"{'invalid trials (no score)':28}" + "".join(
    f"{len(notes[n]['invalid']):>{width}}" for n, _ in columns))
print(f"{'LM calls (sum)':28}" + "".join(
    f"{sum(r[1] or 0 for rows in d.values() for r in rows):>{width}}" for _, d in columns))
print(f"{'prompt tokens (M, sum)':28}" + "".join(
    f"{sum(r[2] or 0 for rows in d.values() for r in rows) / 1e6:>{width}.1f}" for _, d in columns))
def _flops(d, field=4):
    vals = [r[field] for rows in d.values() for r in rows]
    return None if not vals or any(v is None for v in vals) else sum(vals)


def _ops(d):
    return sum(r[5] or 0 for rows in d.values() for r in rows)


# Field 4 is the record's own cache-aware figure; 6 and 7 are its two line-level estimates.
FLOPS_ROWS = (("", 4), ("  replayed by line*", 6), ("  with Suffix Cache Reuse*", 7))
for label, field in FLOPS_ROWS:
    print(f"{label or 'FLOPs (1e15, sum)':28}" + "".join(
        f"{('-' if (f := _flops(d, field)) is None else f'{f / 1e15:.1f}'):>{width}}"
        for _, d in columns))
for label, field in FLOPS_ROWS:
    print(f"{label or 'FLOPs per operation (1e12)':28}" + "".join(
        f"{('-' if (f := _flops(d, field)) is None or not _ops(d) else f'{f / 1e12 / _ops(d):.1f}'):>{width}}"
        for _, d in columns))
print("wN = N trials of that level ended at the budget wall; nN = N trials pooled.")
for name, _ in columns:
    if notes[name]["invalid"]:
        print(f"{name}: graded as invalid, see verifier/contextbench_result.json in each: "
              + ", ".join(notes[name]["invalid"]))
if len({"+".join(sorted(notes[n]["rules"])) for n, _ in columns if notes[n]["rules"]}) > 1:
    print("The columns were graded under different rules; their rewards are not comparable.")
print("FLOPs: cache-aware, from each trial's agent/flops.json; '-' means a trial has none yet "
      "(see the top of this file).")
print("* Estimates in the same file: the prefix cache replayed line by line instead of message "
      "by message, and that replay with Suffix Cache Reuse. Not measured on a server.")
