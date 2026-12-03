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
If you have GPU time to give, [step 4](#4-run-most-needed-first) lists the runs that are
missing, most needed first, with a schedule for a two-hour session.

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
  against 0.65 million. Details are in [`results/README.md`](results/README.md), and the
  trace tables in `results/analysis/q36-27b/`.
- Where the modified harness still loses points, the model slipped: it skipped a question
  in three trials, and in two sudoku trials it repeated the previous move's cell.
- **These rewards are under the grading rules of the paper release of ContextBench.**
  ContextBench v0.1 (23 November 2026) grades the same tasks more strictly. Re-graded
  offline under v0.1, the same saved runs give a mean reward of 0.640 for the released
  harness (32 levels) and 0.874 for the modified one (31 levels); on the 31 levels both
  finished, 0.660 against 0.874. The whole drop of the modified harness is log triage,
  0.99 to 0.49: its lookup command printed the whole log line, the paper's grader accepts
  the message anywhere in the answer, and v0.1 wants the message alone. All 215 lookups
  it answered had found the right line. The command now prints the message alone
  ([`skills/ctx/log_triage.md`](clm/clm_contextbench/skills/ctx/log_triage.md)). That has
  been run with Qwen3.6-27B, where all seven log-triage levels score 1.0 under v0.1, and
  not with Qwen3.5-9B. An offline re-grade is not a v0.1 score, which needs a run
  recorded and verified as in [step 6](#6-score-a-run-under-contextbench-v01); for
  Qwen3.5-9B there is none.

Every graded trial behind these tables is one row of
[`results/trials.csv`](results/trials.csv), and [`results/README.md`](results/README.md)
describes each run. The raw trial files are not in the repository.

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
| Shorter method texts | `skill=ctx` | One `ctx` command per operation instead of an eleven-line Python heredoc. About half the length of the paper's texts. |
| Budget in the benchmark's token unit | `calibrate_tokens=false` | Counts the budget in `o200k_base` tokens for every model. Written, never used in a run. |

Everything except the first row is off unless the setting is passed. The details are in
[`clm/clm_harness/README.md`](clm/clm_harness/README.md) ("Optional housekeeping" and
"FLOPs of a run") and [`clm/clm_contextbench/README.md`](clm/clm_contextbench/README.md)
("The `ctx` skill").

## Run the comparison

This runs the released harness against the modified one on the same model and tasks. It
was last run on 2 December 2026 on one H100 with the versions named below. The two shell
scripts are tidied copies of the ones used then. `run_levels.sh` has since been run end to
end only with a stand-in for the model and no GPU: thirteen small trials over all six arms,
with runs going side by side. `serve_vllm.sh` has not been run, and nothing has
been run on an H200.

### What you need

- Linux with one NVIDIA GPU that has about 45 GB free. One GPU is enough; a second one
  doubles what a session gets through.
- Docker that your user can run without `sudo` (`docker ps` works). The trials run in
  Docker containers, so a cluster that only offers Singularity will not do as it is.
- Python 3.12, `git`, `flock`, `tmux` and about 40 GB of disk (19 GB of it model weights).
- Access to Hugging Face, PyPI, Docker Hub and GitHub.

Step 1 needs no GPU. If your GPU time is limited, do it before the session starts, on the
same machine or on a disk it shares, and fetch the model and the trials' container image
then too, so the session does not open with a 19 GB download (these two commands have not
been run here; the model was fetched by the server's first start):

```bash
tools/vllm-venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3.5-9B')"
docker pull python:3.12-slim
```

### 1. Set up (once)

```bash
git clone https://github.com/mehdievaltimes/context-language-models.git && cd context-language-models
git checkout prototype/safer-context-roundtrip

# the harness and Harbor 0.16.1
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e .

# ContextBench, at the version these runs used; its tasks/ folder holds all 256 tasks
git clone https://github.com/RulinShao/ContextBench.git tools/ContextBench
git -C tools/ContextBench checkout d91c442
pip install -e "tools/ContextBench[tokenizer]"

# ContextBench v0.1, the benchmark's stricter current rules, beside it (same tasks; step 6)
git -C tools/ContextBench worktree add ../ContextBench-v0.1 origin/v0.1

# the released harness, for the baseline arm
git worktree add --detach tools/baseline-main 3c89408

# the model server, in an environment of its own
python3.12 -m venv tools/vllm-venv && tools/vllm-venv/bin/pip install vllm==0.34.0
```

`tools/` and `results/` are ignored by git, except the index of the 2 December runs
(`results/README.md` and `results/trials.csv`).

### 2. Serve the model

In its own terminal (or `tmux`), on the GPU you choose:

```bash
VLLM=tools/vllm-venv/bin/vllm clm/clm_contextbench/scripts/serve_vllm.sh 0     # GPU 0, port 18000
```

The first start downloads Qwen3.5-9B (19 GB), and the server takes about three minutes to
come up. It is ready when this prints the model name:

```bash
curl -s http://127.0.0.1:18000/v1/models
```

With a second GPU, start a second server on its own port once the first one answers, so
the model is downloaded only once:

```bash
VLLM=tools/vllm-venv/bin/vllm clm/clm_contextbench/scripts/serve_vllm.sh 1 18001  # GPU 1, port 18001
```

The script reserves 30% of the card, which is 42 GB of an H200. vLLM's own default is 90%
of the card whatever the model needs; do not use that on a machine other people share. If
the card is yours alone for the session, put `GPU_MEMORY_FRACTION=0.55` in front of the
command: that is 78 GB of an H200, close to the 73 GB the timings in step 4 were measured
with, and the 30% setting has not been run. See the top of
[`serve_vllm.sh`](clm/clm_contextbench/scripts/serve_vllm.sh) for the settings.

### 3. Check the pipeline on one small task

With the environment from step 1 active (`. .venv/bin/activate`):

```bash
T=kv-store-R130-seed42
clm/clm_contextbench/scripts/run_levels.sh baseline smoke-baseline $T
clm/clm_contextbench/scripts/run_levels.sh ours smoke-ours $T
python clm/clm_contextbench/scripts/compare.py baseline=results/smoke-baseline ours=results/smoke-ours
```

Each trial takes a minute or two and should score close to 1.0. If one says `FAILED`, its
console output is in `results/<run>/_logs/<task>.log`.

### 4. Run, most needed first

One run is one arm on the 32 tasks of one seed. Seeds 42 to 49 exist. The arms:

| Arm | Harness | Method text | `ctx` command | Housekeeping | Overflow to disk |
|---|---|---|---|---|---|
| `baseline` | released | paper's | | | |
| `ours-roundtrip-only` | this branch | paper's | | | |
| `ours-paper-skill` | this branch | paper's | on | on | on |
| `ours-no-housekeeping` | this branch | `ctx` | on | | |
| `ours-no-overflow` | this branch | `ctx` | on | on | |
| `ours` | this branch | `ctx` | on | on | on |

Housekeeping is `keep_edit_turns=1` with `keep_reasoning_turns=1`, and overflow to disk is
`overflow_policy=archive`; see [What changed](#what-changed). Only `baseline` and an
earlier state of `ours` have been run with the model.

What the result above is missing, in the order to run it:

| Run | Arm | Seed | What it settles |
|---|---|---|---|
| A1 | `ours` | 42 | The code on this branch has never been run on the benchmark: the 0.970 above comes from an earlier state of it. It is compared with the baseline run of 2 December. |
| A2 | `ours-paper-skill` | 42 | The first ablation: how much of the gain is left with the paper's method text. |
| B1 | `ours` | 43 | A second seed. |
| B2 | `baseline` | 43 | A second seed. Only 12 of its 32 levels were graded before the runs were stopped. |
| A3 | `ours-roundtrip-only` | 42 | What the always-on change does by itself. With A1 and A2 it splits the gain into three steps. |
| A4 | `ours-no-housekeeping` | 42 | Whether the `ctx` text and command are enough without the harness's housekeeping. |
| B3, B4 | `ours`, `baseline` | 44 | A third seed. |
| A5 | `ours-no-overflow` | 42 | Whether moving turns to disk matters. If it never fires in A1 (`n_overflow_pageouts` in each trial's `agent/usage.json`), this is only a repeat of A1. |
| A6 | `baseline` | 42 | A repeat of the 2 December baseline on this machine: how much the score moves between two runs of the same tasks. |

The A runs are all on seed 42 and the B runs on other seeds, because two runs can only go
side by side on different seeds: the launcher never runs two trials of the same task at
once, so the second run would wait for the first.

**How long a run takes.** Measured on 2 December on one H100, with 12 to 18 trials at
once: the 32 trials of a run add up to about 125 minutes, the longest ordinary one takes
12 to 14 minutes, and a run is done in about 18. The largest log level
(`log-triage-L12800`) is the exception. Under the modified harness it was still going
after 27 minutes when the runs were stopped. The commands below keep it out of the queues
and give it a window of its own, so it cannot hold a queue up. Nothing has been timed on
an H200, and the four ablation arms have not been timed at all. `ours-paper-skill` may
take longer than 18 minutes, because trials that used to end at the context limit now go
on.

**The commands.** Open one `tmux` window per block. Every window starts with these lines:

```bash
. .venv/bin/activate
export JOBS=12 CAP=26
run=clm/clm_contextbench/scripts/run_levels.sh
seed() { ls tools/ContextBench/tasks | grep -- "-seed$1\$" | grep -v L12800; }
```

`JOBS` is how many trials one run starts at once, and `CAP` is the limit for the machine
across all windows. Every trial takes one Docker network, and a Docker daemon has about 30
by default; lower `CAP` if `docker network ls` already lists more than a handful.

With two GPUs, window 1 runs the ablation on the first server:

```bash
$run ours                 ours-s42            $(seed 42) &&
$run ours-paper-skill     paper-skill-s42     $(seed 42) &&
$run ours-roundtrip-only  roundtrip-only-s42  $(seed 42) &&
$run ours-no-housekeeping no-housekeeping-s42 $(seed 42) &&
$run ours-no-overflow     no-overflow-s42     $(seed 42) &&
$run baseline             baseline-s42        $(seed 42)
```

Window 2 runs the new seeds on the second server:

```bash
export API_BASE=http://127.0.0.1:18001/v1
$run ours     ours-s43     $(seed 43) &&
$run baseline baseline-s43 $(seed 43) &&
$run ours     ours-s44     $(seed 44) &&
$run baseline baseline-s44 $(seed 44) &&
$run ours     ours-s45     $(seed 45) &&
$run baseline baseline-s45 $(seed 45)
```

Window 3 runs the largest log level of the same runs, one trial at a time:

```bash
export JOBS=1
big=log-triage-L12800-seed
$run ours             ours-s42        ${big}42 &&
$run ours             ours-s43        ${big}43 &&
$run baseline         baseline-s43    ${big}43 &&
$run ours-paper-skill paper-skill-s42 ${big}42 &&
$run ours             ours-s44        ${big}44 &&
$run baseline         baseline-s44    ${big}44
```

With one GPU, window 1 runs everything in the order of the table, and window 3 is the
same as above:

```bash
$run ours                 ours-s42            $(seed 42) &&
$run ours-paper-skill     paper-skill-s42     $(seed 42) &&
$run ours                 ours-s43            $(seed 43) &&
$run baseline             baseline-s43        $(seed 43) &&
$run ours-roundtrip-only  roundtrip-only-s42  $(seed 42) &&
$run ours-no-housekeeping no-housekeeping-s42 $(seed 42) &&
$run ours                 ours-s44            $(seed 44) &&
$run baseline             baseline-s44        $(seed 44)
```

With more than two GPUs, each further server can take two more seeds the same way
(seeds 46 and 47 on port 18002, and so on), but 12 more trials at once need more Docker
networks than a default daemon has. With root, add
`"default-address-pools": [{"base": "10.200.0.0/16", "size": 24}]` to
`/etc/docker/daemon.json`, keeping what is already in the file, restart Docker, and raise
`CAP` by 12 per server. This has not been tried here.

A queue stops at the first run that is interrupted. Any of these commands can be given
again afterwards: tasks that already have a result are skipped. Do not give the same run
twice at the same time. The settings are described at the top of
[`run_levels.sh`](clm/clm_contextbench/scripts/run_levels.sh).

**A two-hour session.**

| When | What |
|---|---|
| Before | Step 1, the model and the container image, if the machine can be reached early. |
| 0:00 | Step 2 for each GPU, then step 3. About 15 minutes with the model already on disk, about 30 without. |
| 0:15 to 0:30 | Start the windows. |
| 1:45 | Press Ctrl-C in every window, then do step 5 and copy the archive off the machine. |

That leaves 75 to 90 minutes of running, which is about four runs per queue: A1 to A4 and
B1 to B4 with two GPUs, A1, A2, B1 and B2 with one. Trials that are cut off at the end
have no grade and are left out of every table; the runs they belong to still count for
the levels that finished.

### 5. Read the results and send them back

```bash
# FLOPs for the released-harness runs (the modified harness writes them itself)
PYTHONPATH=clm python -m clm_harness.flops_metrics.snapshot_flops --model-key 9b --write results/baseline-s* > /dev/null

# one column per run
python clm/clm_contextbench/scripts/compare.py $(for r in results/*-s4[2-9]; do echo "$(basename $r)=$r"; done)
```

The table gives the reward per level and per task family, how many trials ended at the
context limit (`wN`), model calls, prompt tokens and FLOPs. Of the three FLOPs rows, quote
the two starred ones: the prefix cache replayed line by line, and the same replay with
Suffix Cache Reuse. A column can pool several runs
of one arm, for example `ours=results/ours-s43,results/ours-s44`. Each trial's own files
are in `results/<run>/<task>/`: the grade in `verifier/contextbench_result.json`, the
token and FLOPs record in `agent/flops.json`, and every context that was sent in
`agent/context_snapshots/`.

To send the runs back, pack the folder. It comes to about 1 MB per trial, and each run's
`ARM.txt` already records the commit and the settings it ran with:

```bash
tar czf clm-results.tar.gz results
```

### 6. Score a run under ContextBench v0.1

ContextBench v0.1 has the same tasks and gold answers as the paper release and stricter
rules. A harness must record every context it sends with the benchmark's own recorder,
in a folder on the host that the container cannot see, and the trial must be graded by
the benchmark's host verifier. Answers must equal the gold (the paper's grader accepted
the gold anywhere in the answer), each ANSWER marker must start a line, only the last
answer to a question counts, and a run that breaks the recording rules is invalid
instead of scoring zero. Its changelog has the full list.

Point `CONTEXTBENCH` at the v0.1 checkout and everything else follows:

```bash
export CONTEXTBENCH=$PWD/tools/ContextBench-v0.1
T=kv-store-R130-seed42
clm/clm_contextbench/scripts/run_levels.sh baseline v01-smoke-baseline $T
clm/clm_contextbench/scripts/run_levels.sh ours v01-smoke-ours $T
python clm/clm_contextbench/scripts/compare.py baseline=results/v01-smoke-baseline ours=results/v01-smoke-ours
```

`run_levels.sh` prints which rules it runs under. With a v0.1 checkout it uses the agent
class [`ClmStreamV01`](clm/clm_contextbench/v01/clm_stream_v01.py), passes
`--verifier contextbench.harbor.verifiers:ContextBenchVerifier`, and takes the
`contextbench` package from the checkout. `ClmStreamV01` hands every snapshot the harness
already takes to the benchmark's recorder and changes nothing the model sees. The same
file records the released harness, which otherwise could not be scored under v0.1 at
all. `compare.py` shows the rules each column was graded under and counts invalid trials;
do not put a paper-rules column next to a v0.1 column.

What has been checked, all without the model: the 128 saved trials of 2 December,
replayed through `ClmStreamV01` and graded in v0.1's scored mode, are all valid and get
the rewards of the offline re-grade; and one small level per arm, run end to end in Docker
against a stand-in for the model, comes back from the host verifier as a valid v0.1 score.
With a model: the two Qwen3.6-27B runs of 3 December 2026, 64 trials, were recorded and
scored this way, and every trial is valid.

### 7. Use a hosted model instead of a GPU

The harness talks to any OpenAI-compatible endpoint, so steps 2 to 6 work without a GPU
against a hosted model. The Qwen3.6-27B runs of 3 December 2026 were made this way, on
DeepInfra's endpoint. The endpoint has to accept function calling and
`chat_template_kwargs` (to switch thinking on) and return the thinking as
`reasoning_content`; `check_endpoint.py` tests that with two calls. Note the precision
the host serves the weights at, because it is part of the result: that day DeepInfra
listed Qwen3.6-27B at `fp8` ($0.32 per million input tokens, $3.20 per million output)
and Qwen3.5-9B at `bfloat16` ($0.10 and $0.15). It turned requests for Qwen3.5-9B away
("Model busy"), so that model has not been run this way.

```bash
export OPENAI_API_KEY=...        # in this shell only; never in a file, a commit or a chat
export MODEL=openai/Qwen/Qwen3.5-9B API_BASE=https://api.deepinfra.com/v1/openai
export CONTEXTBENCH=$PWD/tools/ContextBench-v0.1

# for Qwen3.6-27B instead: MODEL=openai/Qwen/Qwen3.6-27B FLOPS_KEY=27b PRICE_IN=0.32 PRICE_OUT=3.2
# for a model the FLOPs code has no size for: FLOPS_KEY=none

# 1. does the endpoint answer the way the harness needs? (about a thousand tokens)
PYTHONPATH=clm python clm/clm_contextbench/scripts/check_endpoint.py $API_BASE $MODEL

# 2. the smallest level of each task, both arms (a few cents)
SMALL="kv-store-R130-seed42 log-triage-L160-seed42 needle-retention-K4-C4-seed42 sudoku-sketchpad-t4-seed42"
clm/clm_contextbench/scripts/run_levels.sh baseline api-pilot-baseline $SMALL
clm/clm_contextbench/scripts/run_levels.sh ours api-pilot-ours $SMALL
python clm/clm_contextbench/scripts/compare.py baseline=results/api-pilot-baseline ours=results/api-pilot-ours

# 3. a whole seed per arm, one run after the other, each stopping new trials at $5
S42=$(ls $CONTEXTBENCH/tasks | grep -- '-seed42$')
MAX_USD=5 clm/clm_contextbench/scripts/run_levels.sh ours api-ours-s42 $S42
MAX_USD=5 clm/clm_contextbench/scripts/run_levels.sh baseline api-baseline-s42 $S42
MAX_USD=5 clm/clm_contextbench/scripts/run_levels.sh ours-paper-skill api-ours-paper-skill-s42 $S42

# what it cost so far, from the token counts of the finished trials
python clm/clm_contextbench/scripts/spend.py results/api-*
```

- **Cost.** At those prices the measured runs of 2 December would have cost $2.43
  (released, 32 levels) and $2.49 (modified, 31 levels), and the dearest trial of any
  saved run $0.76. The largest log level was stopped at 224 of its 262 operations after
  6.9 million tokens, so expect about a dollar for it. With Qwen3.6-27B a whole seed cost
  $10.16 for the modified harness and $11.18 for the released one, and took 20 and 33
  minutes with 12 trials at once.
- **`MAX_USD` is a brake, not a cap.** It stops new trials from starting once the run
  has cost that much, counting the trials still running by estimate; it does not stop a
  trial that is running. `spend.py --live` shows the same count. The hard limit is the
  balance or spending limit of the account: put no more on it than you mean to spend.
- **A trial that never ends** is cut off by the task's own time limit, four hours. To cut
  it off sooner, add `EXTRA="--agent-kwarg lm_call_cap=800"` to every arm: twice the most
  calls any saved trial made. It is a setting the paper's runs did not use, and it only
  acts on a trial that reaches it.
- **Compare like with like.** A hosted endpoint is a different server from the vLLM of
  2 December, so run every arm of a comparison against the same endpoint, and do not
  mix its numbers with the GPU runs.
- FLOPs are computed from token counts for the model size `FLOPS_KEY` names (`9b` or
  `27b`); the endpoint's cache is not visible, so the cache-aware figure is the usual
  estimate.

### If something goes wrong

- **`all predefined address pools have been fully subnetted`** in a trial's log: the
  Docker daemon ran out of networks, because every trial needs one. Lower `CAP`.
- **A trial that failed to start is skipped on the next run**, because it left a
  `result.json`. Delete its folder under `results/<run>/` and run the command again.
- **Do not edit this checkout while a run is going.** Trials started later would use the
  edited code.
- **Every trial fails at once:** check that the server answers (`curl` above) and that
  `MODEL` and `API_BASE` match it (`openai/qwen35-9b` and port 18000 by default).
- **A v0.1 trial is invalid** (`compare.py` counts it, and the trial's
  `verifier/contextbench_result.json` gives the reason): most often the trial crashed
  before the harness closed its record of contexts, which v0.1 then refuses to grade.
  Delete the trial's folder and run the command again.
- **The server rejects a request as too long:** `MAX_MODEL_LEN` must be at least 65536.
- **To stop:** press Ctrl-C in the terminal running `run_levels.sh`. Trials that were
  running may leave containers behind; list them with
  `docker ps --format '{{.Names}}' | grep -- '-seed[0-9]*__env'` and remove them with
  `docker rm -f`.
- **One trial holds a queue up:** `docker ps` shows which trials are still running. Stop
  the window as above, then give it the rest of its queue, starting with the run after
  the one that hung. The trial that hung has no result, so giving its run again later
  starts it over.
- **Exact FLOPs:** by default the share of each prompt served from the server's cache is
  estimated. Starting the server with `VLLM_EXTRA=--enable-prompt-tokens-details` makes
  it exact; that flag has not been tried with this vLLM version.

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

## Tests

The unit tests need no model, no Docker and no installed dependencies:

```bash
PYTHONPATH=clm python3 -m unittest discover -s clm/tests
```

There are 83. Seven need Harbor and are skipped without it; five of those test the v0.1
recorder and also need ContextBench v0.1, which `PYTHONPATH=clm:tools/ContextBench-v0.1`
provides. One file runs the agent loop itself with stand-ins for Harbor and litellm, and
is skipped where those are installed.

## Layout

| | |
|---|---|
| [`clm/clm_harness`](clm/clm_harness/) | The CLM harness. Changed here: reading edits back ([`context_utils/context_string.py`](clm/clm_harness/context_utils/context_string.py)), housekeeping ([`context_utils/housekeeping.py`](clm/clm_harness/context_utils/housekeeping.py)), the `ctx` command ([`context_env/ctx_tool.py`](clm/clm_harness/context_env/ctx_tool.py)), FLOPs of a run ([`flops_metrics/snapshot_flops.py`](clm/clm_harness/flops_metrics/snapshot_flops.py)) |
| [`clm/clm_contextbench`](clm/clm_contextbench/) | The ContextBench adapter. Added here: the method texts in [`skills/ctx`](clm/clm_contextbench/skills/ctx/), the run scripts in [`scripts`](clm/clm_contextbench/scripts/), and the recorder for ContextBench v0.1 in [`v01`](clm/clm_contextbench/v01/) |
| [`clm/tests`](clm/tests/) | Unit tests |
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
  sudoku slip. That code has unit tests, and it has been run on the benchmark with
  Qwen3.6-27B only.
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
