# ContextBench results, 2 and 3 December 2026

Trials of the CLM harness on [ContextBench](https://github.com/RulinShao/ContextBench) with
Qwen3.5-9B, served by vLLM 0.34.0 on one H100, all run on 2 December 2026. A trial is one
task run once. The runs were stopped after about an hour, so several are incomplete.
Six more runs, complete and on three seeds, were made on two RTX A6000 on 2 and 3
December: see [below](#runs-on-two-rtx-a6000-2-and-3-december).

The comparison quoted in the repository README is `baseline-q9b-s42` against `h3-q9b-s42`.

Only this file and `trials.csv` are in the git repository. The trial folders described
below (about 750 MB) are kept outside it, so the commands under "Reading it" need a copy
of them.

## Runs

| Folder | What ran | Code | Tasks given | Graded trials | Mean reward | Ended at context limit | FLOPs (×10¹⁵) | Interrupted |
|---|---|---|---|---|---|---|---|---|
| `baseline-q9b-s42` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seed 42 | 32 | 0.650 | 14 | 112 | 0 |
| `h3-q9b-s42` | Modified harness with the `ctx` method text, version `h3` | `_code/h3` | all 32 levels, seed 42 | 31 | 0.970 | 0 | 118 | 1 |
| `baseline-q9b-s43-44` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seeds 43 and 44 (stopped early) | 22 | 0.562 | 9 | 58 | 3 |
| `h4-q9b-s42` | Modified harness, later version `h4` | `_code/h4` | all 32 levels, seed 42 (stopped early) | 22 | 0.991 | 0 | 106 | 2 |
| `h5-q9b-s42` | Modified harness, later version `h5` | `_code/h5` | all 32 levels, seed 42 (stopped early) | 11 | 0.985 | 0 | 15 | 1 |
| `h2-pilot-q9b-s42` | Modified harness, first version `h2` (had defects fixed in `h3`) | `_code/h2` | 8 tasks, seed 42 | 6 | 0.965 | 0 | 16 | 0 |
| `proto1-q9b-s42` | Released harness plus the safer round trip only, paper's method text | `_code/proto1` | 4 tasks, seed 42 | 4 | 0.773 | 1 | 10 | 0 |

- Mean reward is over the graded trials of that folder. For the runs that were stopped
  early it is not comparable with the complete ones: the trials that did not finish are
  mostly the long, hard levels.
- "Interrupted" trials were still running when everything was stopped. They have no grade,
  are kept in `_interrupted/`, and are excluded from every number here.
- FLOPs are cache-aware inference FLOPs summed over the graded trials. Prompt sizes and
  generated tokens are the server's counts; the share of each prompt served from the
  prefix cache is estimated by replaying the saved contexts.
- The model samples at temperature 0.7 with no fixed seed, so a rerun of the same task can
  score differently.

## Runs on two RTX A6000, 2 and 3 December

Runs A1, A6 and B1 to B4 of the plan in the repository README: the released harness and
the arm `ours` on all 32 levels of seeds 42, 43 and 44, made from commit `b6b52a4` of this
branch (its harness code is the same as at `91323fa`). Each harness had its own vLLM
0.32.0 server (the CUDA 12.9 build) on one RTX A6000 48 GB, with 0.65 of the card, while
another job was also running on both GPUs. All six runs went at once, at most 16 trials at
a time, with `EXTRA="--cpus ignore"`.

| Folder | What ran | Code | Tasks given | Graded trials | Mean reward | Ended at context limit | FLOPs (×10¹⁵) | Interrupted |
|---|---|---|---|---|---|---|---|---|
| `baseline-q9b-a6000-s42` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seed 42 | 32 | 0.669 | 10 | 120 | 0 |
| `baseline-q9b-a6000-s43` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seed 43 | 32 | 0.685 | 12 | 117 | 0 |
| `baseline-q9b-a6000-s44` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seed 44 | 32 | 0.663 | 11 | 107 | 0 |
| `ours-q9b-a6000-s42` | Modified harness, arm `ours` | repository commit `b6b52a4` | all 32 levels, seed 42 | 32 | 0.985 | 0 | 138 | 0 |
| `ours-q9b-a6000-s43` | Modified harness, arm `ours` | repository commit `b6b52a4` | all 32 levels, seed 43 | 32 | 0.964 | 0 | 135 | 0 |
| `ours-q9b-a6000-s44` | Modified harness, arm `ours` | repository commit `b6b52a4` | all 32 levels, seed 44 | 32 | 0.970 | 0 | 139 | 0 |

- Over the three seeds the released harness averages 0.673 and the modified one 0.973, and
  every seed gives the same order. 50 and 71 of the 96 trials scored 1, and 33 and 0
  ended at the context limit. The modified harness used 412 × 10¹⁵ FLOPs against 343, and
  56 × 10¹² per operation against 69.
- Moving turns to disk (`n_overflow_pageouts` in `agent/usage.json`) fired in 8 of the 96
  modified trials, 10 times in all, so run A5 is more than a repeat of A1.
- The six runs took 5 hours 17 minutes. A trial took 32 minutes on average with the
  released harness (the longest 130, `needle-retention-K2-C224-seed43`) and 20 with the
  modified one (the longest 79, `log-triage-L12800-seed42`).
- 18 trials (7 released, 11 modified) first failed to start, because the account ran
  out of kernel keys (see "If something goes wrong" in the repository README), and were
  run again. Only the second attempts are counted here.
- The FLOPs of the released-harness trials were computed afterwards with
  `snapshot_flops --write`, as the repository README says.
- These trial folders (about 1.1 GB) are not in the repository either.

## What is in this folder

- `<run>/<task>/` is one trial. The task name gives the family, the level and the seed, for
  example `kv-store-R2000-seed42`.
  - `verifier/contextbench_result.json`: the grade, and how the run ended.
  - `agent/usage.json`: model calls, tokens, context edits.
  - `agent/flops.json`: token and FLOPs accounting.
  - `agent/context_snapshots/turn-NNNN.json`: the exact context sent on every model call.
  - `agent/trajectory.ctx.json`, `agent/trajectory.json`, `agent/timing.json`: the exported
    trajectory, the final context, and per-step timing.
  - `config.json`, `result.json`: Harbor's record of the trial and its settings.
- `<run>/ARM.txt`: when the run was launched and with which settings.
- `trials.csv`: one row per graded trial (320 rows) with reward, operations, how it
  ended, calls, tokens and FLOPs.
- `_code/<version>/`: the harness code each modified version ran (`clm/`), with
  `diff-vs-BASE.patch` against the commit named in `BASE`. These versions were not git
  commits when they ran. The released harness is commit `3c89408` of the repository.
- `_interrupted/<run>/<task>/`: the seven interrupted trials.

## Reading it

From a checkout of the repository (branch `prototype/safer-context-roundtrip`), standard
library only:

```bash
python clm/clm_contextbench/scripts/compare.py baseline=results/baseline-q9b-s42 ours=results/h3-q9b-s42
PYTHONPATH=clm python -m clm_harness.flops_metrics.snapshot_flops --model-key 9b results/h3-q9b-s42
```

## Notes

- File paths recorded inside the trial files are those of the machine the runs were made on.
- Removed when this folder was cleaned: an exact duplicate of four baseline trials, one
  pipeline test that used a stub in place of the model, and two trials invalidated by an
  infrastructure fault (two runs of the same task shared one container).
- `h2`, `h4` and `h5` are other states of the modified harness. `h3` is the one that was
  measured on every level; the code committed on the branch is newer than all of them.
