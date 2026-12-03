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
| FLOPs per operation, cache-aware | 85 × 10¹² | 54 × 10¹² |
| FLOPs in total | 112 × 10¹⁵ | 118 × 10¹⁵ |

| Mean reward by family | Released | Modified |
|---|---|---|
| Key-value store (8 levels) | 0.73 | 0.98 |
| Log triage (7 levels) | 0.34 | 0.99 (6 of 7) |
| Needle retention (10 levels) | 0.75 | 1.00 |
| Sudoku sketchpad (7 levels) | 0.72 | 0.90 |

- The missing level is the largest log level, which was cut off when the runs were stopped.
  The released harness scored 0 on it, so the modified mean over all 32 levels is between
  0.94 and 0.97.
- The modified harness uses slightly more FLOPs in total because it carries far more of
  the work to the end: 2,182 operations handled against 1,325. On the 18 levels both arms
  finished it used 23 × 10¹⁵ against 34 × 10¹⁵.
- Where the modified harness still loses points, the model slipped: it skipped a question
  in three trials, and in two sudoku trials it repeated the previous move's cell.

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
| FLOPs of every run | `flops_model_key=9b` | Each run writes `flops.json`: model calls, prompt tokens with and without the server's prefix cache, generated tokens, and inference FLOPs. |
| Shorter method texts | `skill=ctx` | One `ctx` command per operation instead of an eleven-line Python heredoc. About half the length of the paper's texts. |
| Budget in the benchmark's token unit | `calibrate_tokens=false` | Counts the budget in `o200k_base` tokens for every model. Written, never used in a run. |

Everything except the first row is off unless the setting is passed. The details are in
[`clm/clm_harness/README.md`](clm/clm_harness/README.md) ("Optional housekeeping" and
"FLOPs of a run") and [`clm/clm_contextbench/README.md`](clm/clm_contextbench/README.md)
("The `ctx` skill").

## Run the comparison

This runs the released harness against the modified one on the same model and tasks. It
was last run on 2 December 2026 on one H100 with the versions named below. The two shell
scripts are tidied copies of the ones used then: they have been dry-run, not run end to
end, and nothing has been run on an H200.

### What you need

- Linux with one NVIDIA GPU that has about 45 GB free. One GPU is enough.
- Docker that your user can run without `sudo` (`docker ps` works).
- Python 3.12, `git`, `flock` and about 40 GB of disk (19 GB of it model weights).
- Access to Hugging Face, PyPI, Docker Hub and GitHub.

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

The script reserves 30% of the card, which is 42 GB of an H200. vLLM's own default is 90%
of the card whatever the model needs; do not use that on a machine other people share. See
the top of [`serve_vllm.sh`](clm/clm_contextbench/scripts/serve_vllm.sh) for the settings.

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

### 4. Run the comparison

One seed is 32 tasks per arm. Run it inside `tmux`.

```bash
for SEED in 42 43 44; do
  TASKS=$(ls tools/ContextBench/tasks | grep -- "-seed$SEED\$")
  clm/clm_contextbench/scripts/run_levels.sh baseline baseline-s$SEED $TASKS
  clm/clm_contextbench/scripts/run_levels.sh ours     ours-s$SEED     $TASKS
done
```

How long it takes, from the seed-42 runs on one H100:

- One arm of one seed took about 18 minutes at 12 to 18 trials at a time. The longest
  single trial sets the floor, 12 to 15 minutes however many run at once.
- The largest log level can go off track and run past 30 minutes.
- So one seed with both arms is about 40 minutes, and the three seeds above about two hours.

The command can be run again after an interruption: tasks that already have a result are
skipped. Seeds 42 to 49 exist. See the top of
[`run_levels.sh`](clm/clm_contextbench/scripts/run_levels.sh) for its settings; the one
that matters is `JOBS` (trials at once, default 12).

To learn where the difference comes from, two more arms on one seed:

```bash
TASKS=$(ls tools/ContextBench/tasks | grep -- '-seed42$')
clm/clm_contextbench/scripts/run_levels.sh ours-paper-skill paper-skill-s42 $TASKS   # new harness, paper's method text
clm/clm_contextbench/scripts/run_levels.sh ours-no-overflow no-overflow-s42 $TASKS   # no move-to-disk on overflow
```

### 5. Read the results

```bash
# FLOPs for the baseline runs (the modified harness writes them itself)
PYTHONPATH=clm python -m clm_harness.flops_metrics.snapshot_flops --model-key 9b --write \
  results/baseline-s42 results/baseline-s43 results/baseline-s44 > /dev/null

python clm/clm_contextbench/scripts/compare.py \
  baseline=results/baseline-s42,results/baseline-s43,results/baseline-s44 \
  ours=results/ours-s42,results/ours-s43,results/ours-s44
```

The table gives the reward per level and per task family, how many trials ended at the
context limit (`wN`), model calls, prompt tokens and FLOPs. Each trial's own files are in
`results/<run>/<task>/`: the grade in `verifier/contextbench_result.json`, the token and
FLOPs record in `agent/flops.json`, and every context that was sent in
`agent/context_snapshots/`.

To share a run, send the `results/` folder and the output of `git rev-parse HEAD`.

### If something goes wrong

- **`all predefined address pools have been fully subnetted`** in a trial's log: the
  Docker daemon ran out of networks, because every trial needs one. Lower `JOBS`.
- **A trial that failed to start is skipped on the next run**, because it left a
  `result.json`. Delete its folder under `results/<run>/` and run the command again.
- **Do not edit this checkout while a run is going.** Trials started later would use the
  edited code.
- **Every trial fails at once:** check that the server answers (`curl` above) and that
  `MODEL` and `API_BASE` match it (`openai/qwen35-9b` and port 18000 by default).
- **The server rejects a request as too long:** `MAX_MODEL_LEN` must be at least 65536.
- **To stop:** press Ctrl-C in the terminal running `run_levels.sh`. Trials that were
  running may leave containers behind; list them with
  `docker ps --format '{{.Names}}' | grep -- '-seed[0-9]*__env'` and remove them with
  `docker rm -f`.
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

There are 78. Two need Harbor and are skipped without it. One file runs the agent loop
itself with stand-ins for Harbor and litellm, and is skipped where those are installed.

## Layout

| | |
|---|---|
| [`clm/clm_harness`](clm/clm_harness/) | The CLM harness. Changed here: reading edits back ([`context_utils/context_string.py`](clm/clm_harness/context_utils/context_string.py)), housekeeping ([`context_utils/housekeeping.py`](clm/clm_harness/context_utils/housekeeping.py)), the `ctx` command ([`context_env/ctx_tool.py`](clm/clm_harness/context_env/ctx_tool.py)), FLOPs of a run ([`flops_metrics/snapshot_flops.py`](clm/clm_harness/flops_metrics/snapshot_flops.py)) |
| [`clm/clm_contextbench`](clm/clm_contextbench/) | The ContextBench adapter. Added here: the method texts in [`skills/ctx`](clm/clm_contextbench/skills/ctx/) and the run scripts in [`scripts`](clm/clm_contextbench/scripts/) |
| [`clm/tests`](clm/tests/) | Unit tests |
| [`clm/clm_icl`](clm/clm_icl/), [`clm/clm_rl`](clm/clm_rl/), [`suffix_cache_reuse`](suffix_cache_reuse/) | Unchanged from the original repository |

## Limits

- **One seed, each task once.** The model samples at temperature 0.7 with no fixed seed,
  so a rerun of the same task can score differently. The exact means are not settled.
- **No ablation.** The harness changes and the new method texts were measured together.
  How much of the gain belongs to each is not known.
- **A small open model.** The paper's ContextBench comparison uses GPT-5.4. This shows a
  gain over the released harness with Qwen3.5-9B, not over the paper's reported numbers.
- **The code is newer than the measurement.** After the measured version came fixes from a
  code review, the FLOPs record, and the final method texts, including the fix for the
  sudoku slip. That code has unit tests and has not been run on the benchmark.
- **The overflow path is barely exercised.** It never fired in a graded trial of the
  measured version.
- **Sudoku uses a shortcut.** The model prints the starting board from the task text with
  `ctx task` instead of retyping it.
- **FLOPs are partly estimated.** Prompt sizes and generated tokens are the server's own
  counts. The share of each prompt served from the prefix cache is estimated by replaying
  the saved contexts.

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
