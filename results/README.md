# ContextBench results, 2 December 2026

Trials of the CLM harness on [ContextBench](https://github.com/RulinShao/ContextBench) with
Qwen3.5-9B, served by vLLM 0.34.0 on one H100, all run on 2 December 2026. A trial is one
task run once. The runs were stopped after about an hour, so several are incomplete.

The comparison quoted in the repository README is `baseline-q9b-s42` against `h3-q9b-s42`.

Two runs on a larger model, made on 3 December 2026, are in their own section below:
[Qwen3.6-27B on DeepInfra](#runs-of-3-december-2026-qwen36-27b-on-deepinfra). Their
numbers do not join the ones in this table.

Only this file, `trials.csv` and `trials-2026-12-03-q36-27b.csv` are in the git repository. The trial folders described
below (about 750 MB) are kept outside it, so the commands under "Reading it" need a copy
of them.

## Runs

| Folder | What ran | Code | Tasks given | Graded trials | Mean reward | Ended at context limit | FLOPs (×10¹⁵) | FLOPs with Suffix Cache Reuse (×10¹⁵) | Interrupted |
|---|---|---|---|---|---|---|---|---|---|
| `baseline-q9b-s42` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seed 42 | 32 | 0.650 | 14 | 87 | 77 | 0 |
| `h3-q9b-s42` | Modified harness with the `ctx` method text, version `h3` | `_code/h3` | all 32 levels, seed 42 | 31 | 0.970 | 0 | 120 | 108 | 1 |
| `baseline-q9b-s43-44` | Released harness with the paper's method text | repository commit `3c89408` | all 32 levels, seeds 43 and 44 (stopped early) | 22 | 0.562 | 9 | 57 | 54 | 3 |
| `h4-q9b-s42` | Modified harness, later version `h4` | `_code/h4` | all 32 levels, seed 42 (stopped early) | 22 | 0.991 | 0 | 106 | 101 | 2 |
| `h5-q9b-s42` | Modified harness, later version `h5` | `_code/h5` | all 32 levels, seed 42 (stopped early) | 11 | 0.985 | 0 | 14 | 13 | 1 |
| `h2-pilot-q9b-s42` | Modified harness, first version `h2` (had defects fixed in `h3`) | `_code/h2` | 8 tasks, seed 42 | 6 | 0.965 | 0 | 17 | 13 | 0 |
| `proto1-q9b-s42` | Released harness plus the safer round trip only, paper's method text | `_code/proto1` | 4 tasks, seed 42 | 4 | 0.773 | 1 | 10 | 9 | 0 |

- Mean reward is over the graded trials of that folder. For the runs that were stopped
  early it is not comparable with the complete ones: the trials that did not finish are
  mostly the long, hard levels.
- "Interrupted" trials were still running when everything was stopped. They have no grade,
  are kept in `_interrupted/`, and are excluded from every number here.
- FLOPs are inference FLOPs summed over the graded trials, with a prefix cache. Prompt
  sizes and generated tokens are the server's counts; the share of each prompt served
  from the cache is estimated by replaying the saved contexts line by line.
- "FLOPs with Suffix Cache Reuse" applies that method's rules to the same replay. The runs
  were served without it, so this is an estimate and not a measurement: it prices the
  steps each run took, and a model served that way could take different ones.
- Until 3 December 2026 the FLOPs column read 112, 118, 58, 106, 15, 16 and 10. Those came
  from a replay by whole messages (`flops_cache_aware` in `trials.csv`, `cache_aware_flops`
  in each `flops.json`), which overstates the released harness: its edits merge turns into
  one message that grows, and that replay charged the whole message again on every call.
- The model samples at temperature 0.7 with no fixed seed, so a rerun of the same task can
  score differently.

## Runs of 3 December 2026: Qwen3.6-27B on DeepInfra

The same 32 seed-42 levels with a larger model, `Qwen/Qwen3.6-27B` served by DeepInfra
(`https://api.deepinfra.com/v1/openai`, fp8 weights), each task run once, between 19:14
and 20:11 on 3 December 2026. These runs were recorded and graded as ContextBench v0.1
requires: its own recorder on the host and its host verifier. The model, the server and
the grading rules all differ from the runs above, so compare these two rows with each
other only.

| Folder | What ran | Code | Graded trials | Mean reward | Levels at 1.0 | Ended at context limit | Operations handled | FLOPs (×10¹⁵) | FLOPs with Suffix Cache Reuse (×10¹⁵) | Cost |
|---|---|---|---|---|---|---|---|---|---|---|
| `api-q36-27b-baseline-s42` | Released harness with the paper's method text | repository commit `3c89408` | 32 | 0.991 | 30 | 2 | 2,383 | 485 | 449 | $11.18 |
| `api-q36-27b-ours-s42` | Modified harness with the `ctx` method text | `_code/api-q36-27b` | 32 | 1.000 | 32 | 0 | 2,444 | 500 | 406 | $10.16 |

- On this model the released harness loses points on two levels only, both needle
  retention and both ended at the context limit: K2-C192 (0.922) and K2-C224 (0.795). The
  difference between the arms is 0.009 in mean reward, on one seed.
- Every trial is valid under v0.1. No trial was interrupted.
- FLOPs are computed as above, for the 27B model's size. Per operation, with a prefix
  cache: 203 × 10¹² released and 205 × 10¹² modified; with Suffix Cache Reuse: 188 × 10¹²
  and 166 × 10¹².
- Cost is from the token counts at DeepInfra's listed prices on that day, $0.32 per
  million input tokens and $3.20 per million output tokens
  (`clm/clm_contextbench/scripts/spend.py --in 0.32 --out 3.20`). It is not read from the
  account.
- `trials-2026-12-03-q36-27b.csv` has one row per trial (64 rows) with the columns of
  `trials.csv`. `reward` there is the host verifier's, under v0.1 rules.
- `api-q36a3b-pilot-baseline` is a pilot of the released harness on `Qwen/Qwen3.6-35B-A3B`
  that was stopped after four tasks when the model was changed. It is not in any table.
- `analysis/q36-27b/` has the per-operation trace analysis of these two runs.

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
- `trials.csv`: one row per graded trial (128 rows) with reward, operations, how it
  ended, calls, tokens and FLOPs. `flops_prefix_cache_by_line` and
  `flops_suffix_cache_reuse_estimate` are the two columns of the table above;
  `flops_cache_aware` is the earlier replay by whole messages.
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
