# Context Language Models: harness changes for ContextBench

This is the branch `prototype/safer-context-roundtrip` of a fork of
[facebookresearch/context-language-models](https://github.com/facebookresearch/context-language-models),
the code release of [*Context Language Models*](https://arxiv.org/abs/2609.37725)
(Shao et al., 2026). It changes the paper's CLM harness and measures what that does on
ContextBench.

The changes on this branch are not part of the paper and have not been reviewed by its
authors. For the project itself (the method, in-context learning, reinforcement learning,
Suffix Cache Reuse) read the
[original README](https://github.com/facebookresearch/context-language-models#readme);
those parts of the repository are unchanged here.

**Status: preliminary.** One seed, one small model, no ablation yet. See [Limits](#limits).

## Background

A Context Language Model manages its own context. The harness mirrors the conversation to
a file in the sandbox, the model edits that file with ordinary shell commands, and the
harness reads the edit back into the conversation.

[ContextBench](https://github.com/RulinShao/ContextBench) streams far more material at an
agent than its context can hold, one operation at a time, and scores what the agent kept,
updated or moved to disk. It has four task families (key-value store, log triage, needle
retention, sudoku sketchpad) and 32 difficulty levels, each with a context budget of
32,768 tokens.

The question this branch asks: with the same model and the same tasks, do changes to the
harness, and to the instructions it gives the model, raise the released harness's score?

## Result so far

Qwen3.5-9B served locally, the seed-42 instance of every level, each task run once, on
2 December 2026. "Released" is the harness at commit `3c89408` with the paper's method
text. "Modified" is an earlier state of this branch with its own method text.

| | Released | Modified |
|---|---|---|
| Levels graded | 32 | 31 |
| Mean reward | 0.650 | 0.970 |
| Levels with a perfect score | 16 | 26 |
| Trials that ended at the context limit | 14 | 0 |
| Operations handled | 1,325 | 2,182 |
| FLOPs per operation, prefix cache | 66 × 10¹² | 55 × 10¹² |
| FLOPs per operation, with Suffix Cache Reuse | 58 × 10¹² | 50 × 10¹² |
| FLOPs in total, prefix cache | 87 × 10¹⁵ | 120 × 10¹⁵ |
| FLOPs in total, with Suffix Cache Reuse | 77 × 10¹⁵ | 108 × 10¹⁵ |

| Mean reward by family | Released | Modified |
|---|---|---|
| Key-value store (8 levels) | 0.73 | 0.98 |
| Log triage (7 levels) | 0.34 | 0.99 (6 of 7) |
| Needle retention (10 levels) | 0.75 | 1.00 |
| Sudoku sketchpad (7 levels) | 0.72 | 0.90 |

- The missing level is the largest log level, which was cut off when the runs were stopped.
  The released harness scored 0 on it, so the modified mean over all 32 levels is between
  0.94 and 0.97.
- The modified harness uses more FLOPs in total because it carries far more of the work
  to the end: 2,182 operations handled against 1,325. On the 18 levels both arms finished
  it used 26 × 10¹⁵ against 33 × 10¹⁵, and 20 × 10¹⁵ against 26 × 10¹⁵ with Suffix Cache
  Reuse.
- The FLOPs figures are estimates. The server did not report how much of each prompt its
  cache served, so the saved contexts are replayed line by line through a prefix cache.
  The runs were served without [Suffix Cache Reuse](suffix_cache_reuse/); those rows
  apply its rules to the same replay and are not measurements. See "FLOPs of a run" in
  [`clm/clm_harness/README.md`](clm/clm_harness/README.md).
- An earlier version of this section gave, for released and modified, 85 × 10¹² and 54 ×
  10¹² FLOPs per operation, 112 × 10¹⁵ and 118 × 10¹⁵ in total, and 34 × 10¹⁵ and 23 × 10¹⁵
  on the 18 shared levels. Those came from a replay by whole messages, which overstates
  the released harness: its edits merge turns into one message that grows, and that
  replay charged the whole message again on every call.
- **On a larger model the gap nearly closes.** The same 32 levels with Qwen3.6-27B on
  DeepInfra, seed 42, under ContextBench v0.1 rules, on 3 December 2026: 0.991 for the
  released harness and 1.000 for the modified one. The released harness loses points on
  two needle-retention levels only. The table above is therefore a result for a 9B model,
  not for the harness in general. With Qwen3.6-27B the released harness left no data
  behind on any of its 1,656 data operations (129 of 1,701 with Qwen3.5-9B). In the two
  runs it lost, 31% and 33% of the final context was the model's own commands, reasoning
  and output, which the modified harness removes as it goes. Input tokens are about equal
  (28.5 against 29.0 million); the modified harness wrote 0.28 million output tokens
  against 0.65 million.
- Where the modified harness still loses points, the model slipped: it skipped a question
  in three trials, and in two sudoku trials it repeated the previous move's cell.
- **These rewards are under the grading rules of the paper release of ContextBench.**
  ContextBench v0.1 (23 November 2026) grades the same tasks more strictly. Re-graded
  offline under v0.1, the same saved runs give a mean reward of 0.640 for the released
  harness (32 levels) and 0.874 for the modified one (31 levels); on the 31 levels both
  finished, 0.660 against 0.874. The whole drop of the modified harness is log triage,
  0.99 to 0.49: its lookup command printed the whole log line, the paper's grader accepts
  the message anywhere in the answer, and v0.1 wants the message alone. All 215 lookups
  it answered had found the right line. The command now prints the message alone. That has
  been run with Qwen3.6-27B, where all seven log-triage levels score 1.0 under v0.1, and
  not with Qwen3.5-9B. An offline re-grade is not a v0.1 score, which needs a run
  recorded and verified as in
  [Scoring under ContextBench v0.1](#scoring-under-contextbench-v01); for Qwen3.5-9B
  there is none.

The trial files and the tables behind these numbers are not in the repository.

## Why the released harness loses runs

Every early ending that was inspected followed the same chain. Not all 14 were inspected.

1. The model slips on one operation, roughly one in fifty. For example it takes a batch
   of data for a question.
2. The batch it skipped, up to 5,000 tokens, stays in the context. The released recipe
   only handles the newest message.
3. Each cleanup step in that recipe is anchored on a marker the previous step left, so one
   missing marker makes the following steps fail.
4. The context reaches its limit and the run ends, usually before any question is asked.

A long level has 100 to 260 operations, so one slip is likely, and under the released
setup one slip is enough.

## What changed

| Change | Setting | What it does |
|---|---|---|
| Edits keep the conversation intact | always on | Turns the model did not touch come back as the messages they were, tool calls included. Tool output cannot open a new turn. A command that fails changes nothing. Text an edit removes is saved in the sandbox. |
| Editing commands do not pile up | `keep_edit_turns=1` | Once an edit is applied, older editing commands and their receipts are removed, so the model does not have to cut its own trace out of the file. |
| Stale reasoning is not carried | `keep_reasoning_turns=1` | Only the newest assistant turn keeps its reasoning. |
| One-line edits | `ctx_tool=true` | Installs a `ctx` command in the sandbox: `ctx offload`, `ctx cut`, `ctx sub`, `ctx find`, `ctx turns`, `ctx task`. It finds text by short anchors and never looks inside the model's own commands. |
| Overflow does not end the run | `overflow_policy=archive` | Over the limit, the oldest turns move to a file, word for word, and the run goes on. A message the model has not acted on yet is never moved. |
| FLOPs of every run | `flops_model_key=9b` | Each run writes `flops.json`: model calls, prompt tokens with and without the server's prefix cache, generated tokens, and inference FLOPs, with an estimate of the same run under Suffix Cache Reuse. |
| Shorter method texts | `skill=ctx` | One `ctx` command per operation instead of an eleven-line Python heredoc. About half the length of the paper's texts. The texts are not in the repository. |
| Budget in the benchmark's token unit | `calibrate_tokens=false` | Counts the budget in `o200k_base` tokens for every model. Written, never used in a run. |

Everything except the first row is off unless the setting is passed. `keep_edit_turns`,
`keep_reasoning_turns` and `overflow_policy=archive` need
`clm_harness/context_utils/housekeeping.py`, which is not in the repository; without it
the harness refuses those three settings. `flops.json` is written by
`clm_harness/flops_metrics/snapshot_flops.py` and `suffix_reuse.py`, which are not in the
repository either; without them a run writes no `flops.json`. The details are in
[`clm/clm_harness/README.md`](clm/clm_harness/README.md) ("Optional housekeeping" and
"FLOPs of a run") and [`clm/clm_contextbench/README.md`](clm/clm_contextbench/README.md)
("The `ctx` skill").

## How the runs were made

Every trial is one Harbor trial in Docker (Harbor 0.16.1) against an OpenAI-compatible
endpoint. The 2 December runs used ContextBench at commit `d91c442` and Qwen3.5-9B served
by vLLM 0.34.0 on one H100. The 3 December runs used ContextBench v0.1 and DeepInfra's
endpoint, which listed Qwen3.6-27B at `fp8` that day; there the modified harness ran with
`skill=ctx`, `ctx_tool=true`, `keep_edit_turns=1`, `keep_reasoning_turns=1` and
`overflow_policy=archive`. The released harness is commit `3c89408` with the paper's
method text. The scripts that launched and checked the runs, the `ctx` method texts, the housekeeping
module, the FLOPs replay, the v0.1 recorder and the result tables are not part of the
repository.

## Scoring under ContextBench v0.1

ContextBench v0.1 has the same tasks and gold answers as the paper release and stricter
rules. A harness must record every context it sends with the benchmark's own recorder,
in a folder on the host that the container cannot see, and the trial must be graded by
the benchmark's host verifier. Answers must equal the gold (the paper's grader accepted
the gold anywhere in the answer), each ANSWER marker must start a line, only the last
answer to a question counts, and a run that breaks the recording rules is invalid
instead of scoring zero. Its changelog has the full list.

The v0.1 runs used an agent class `ClmStreamV01`, which is not in the repository, and the
verifier `contextbench.harbor.verifiers:ContextBenchVerifier`.
`ClmStreamV01` hands every snapshot the harness already takes to the benchmark's recorder
and changes nothing the model sees. The same file records the released harness, which
otherwise could not be scored under v0.1 at all. Do not put a score under the paper's
rules next to a v0.1 score.

What has been checked, all without the model: the 128 saved trials of 2 December,
replayed through `ClmStreamV01` and graded in v0.1's scored mode, are all valid and get
the rewards of the offline re-grade; and one small level per arm, run end to end in Docker
against a stand-in for the model, comes back from the host verifier as a valid v0.1 score.
With a model: the two Qwen3.6-27B runs of 3 December 2026, 64 trials, were recorded and
scored this way, and every trial is valid.

## Using the settings in other runs

The settings are ordinary agent arguments of the CLM harness, so they can be passed to any
run of it, not only to ContextBench:

```bash
clm-harbor run -p <harbor-task> -a clm-minimal -m openai/<model> \
  --agent-kwarg api_base=http://localhost:8000/v1 \
  --agent-kwarg ctx_tool=true --agent-kwarg keep_edit_turns=1 \
  --agent-kwarg keep_reasoning_turns=1 --agent-kwarg overflow_policy=archive
```

They have only been measured on ContextBench. The first change in the table above is
always on, so it also affects runs that pass none of them.

## Layout

| | |
|---|---|
| [`clm/clm_harness`](clm/clm_harness/) | The CLM harness. Changed here: reading edits back ([`context_utils/context_string.py`](clm/clm_harness/context_utils/context_string.py)), the `ctx` command ([`context_env/ctx_tool.py`](clm/clm_harness/context_env/ctx_tool.py)) |
| [`clm/clm_contextbench`](clm/clm_contextbench/) | The ContextBench adapter. Changed here: a method text can be read from the adapter's own `skills/` folder |
| [`clm/clm_icl`](clm/clm_icl/), [`clm/clm_rl`](clm/clm_rl/), [`suffix_cache_reuse`](suffix_cache_reuse/) | Unchanged from the original repository |

## Limits

- **One seed, each task once.** The model samples at temperature 0.7 with no fixed seed,
  so a rerun of the same task can score differently. The exact means are not settled.
- **A ContextBench v0.1 score for one model only.** The Qwen3.6-27B runs were recorded
  and scored as v0.1 requires. The Qwen3.5-9B runs were graded under the paper release's
  rules; their v0.1 figures above re-grade the saved runs offline, which the benchmark
  does not count as a score, and the lookup command fixed for v0.1 has not been run with
  that model.
- **No ablation.** The harness changes and the new method texts were measured together.
  How much of the gain belongs to each is not known.
- **The gain is a small model's.** The paper's ContextBench comparison uses GPT-5.4. This
  shows a gain over the released harness with Qwen3.5-9B, not over the paper's reported
  numbers. With Qwen3.6-27B the gain is 0.009 in mean reward, on one seed.
- **The code is newer than the measurement.** After the measured version came fixes from a
  code review, the FLOPs record, and the final method texts, including the fix for the
  sudoku slip. That code has been run on the benchmark with Qwen3.6-27B only.
- **The overflow path is barely exercised.** It never fired in a graded trial of the
  measured version, nor in the Qwen3.6-27B run.
- **Sudoku uses a shortcut.** The model prints the starting board from the task text with
  `ctx task` instead of retyping it.
- **FLOPs are partly estimated.** Prompt sizes and generated tokens are the server's own
  counts. The share of each prompt served from the prefix cache is estimated by replaying
  the saved contexts line by line. The Suffix Cache Reuse figures estimate a server these
  runs did not use: they price the steps each run took, and a model served that way could
  take different ones.

## Citation

The method and the benchmark are from the paper below. If you use this work, cite it:

```bibtex
@article{shao2026context,
  title   = {Context Language Models},
  author  = {Shao, Rulin and Shen, Shannon Zejiang and Yin, Junjie Oscar and Li, Yuetai and
             Wang, Minheng and Ivison, Hamish and Poovendran, Radha and Lambert, Nathan and
             Xiao, Teng and Lewis, Mike and Yih, Wen-tau and Zettlemoyer, Luke and Koh, Pang Wei},
  journal = {arXiv preprint arXiv:2609.37725},
  year    = {2026}
}
```

## License

This project is licensed under [CC BY-NC 4.0](LICENSE). See also [NOTICE](NOTICE). This
branch modifies the original; the changes are listed under [What changed](#what-changed).
