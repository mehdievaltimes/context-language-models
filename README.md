# Context Language Models (CLMs)

<p align="center">
  <a href="https://rulinshao.github.io/">Rulin Shao</a><sup>1,2</sup>,
  <a href="https://www.szj.io/">Shannon Zejiang Shen</a><sup>3</sup>,
  <a href="https://oseyincs.io/">Junjie Oscar Yin</a><sup>1,2</sup>,
  <a href="https://yuetl9.github.io/">Yuetai Li</a><sup>1</sup>,
  <a href="https://minhengwang.github.io/">Minheng Wang</a><sup>1</sup>,
  <a href="https://ivison.id.au">Hamish Ivison</a><sup>1</sup>,
  <a href="https://people.ece.uw.edu/radha/">Radha Poovendran</a><sup>1</sup>,
  <a href="https://natolambert.com/">Nathan Lambert</a><sup>4</sup>,
  <a href="https://tengxiao1.github.io/">Teng Xiao</a><sup>1</sup>,
  <a href="https://ai.meta.com/people/209431298931133/mike-lewis/">Mike Lewis</a><sup>2</sup>,
  <a href="https://scottyih.org/">Wen-tau Yih</a><sup>2</sup>,
  <a href="https://homes.cs.washington.edu/~lsz/">Luke Zettlemoyer</a><sup>1,2</sup>,
  <a href="https://koh.pw/">Pang Wei Koh</a><sup>1</sup>
</p>
<p align="center">
  <sup>1</sup>University of Washington &nbsp; <sup>2</sup>Meta Superintelligence Labs &nbsp; <sup>3</sup>MIT &nbsp; <sup>4</sup>Trillium Labs
</p>
<p align="center">
  <a href="https://arxiv.org/abs/2609.37725"><img src="https://img.shields.io/badge/arXiv-2609.37725-b31b1b.svg" alt="arXiv"></a>
  <a href="https://x.com/RulinShao/status/2105282444270448647"><img src="https://img.shields.io/badge/Twitter-thread-1DA1F2.svg?logo=x&logoColor=white" alt="Twitter"></a>
</p>

<p align="center"><img src="assets/teaser.png" width="100%" alt="Context Language Models"></p>

We introduce **Context Language Models (CLMs)**, language models that natively manage their own
context. We implement this by treating the **context as a file** and allowing the model to make
unrestricted updates to this file. This allows the model to learn what is most important to
maintain in context, and naturally extends to multi-agent systems where multiple agent
contexts coexist as files.

- **Zero-shot.** Building CLMs zero-shot with existing models outperforms SOTA
  context-management strategies across a variety of tasks: 11.4% higher accuracy with 21.5%
  fewer FLOPs on BrowseComp-Plus, 5% higher scores with 59% fewer FLOPs on 12-hour EdgeBench,
  and 65% greater improvement with the same compute on a 24-hour multi-repository agent-swarm
  task.
- **In-context learning.** We show that CLMs can be steered with natural-language
  instructions evolved through a standard skill-optimization loop, improving held-out
  accuracy by up to 35.9 points on a context-management task while reducing compute.
- **Reinforcement learning.** We also introduce an online reinforcement learning method for
  CLMs, improving Qwen3.5-9B performance on BrowseComp-Plus by 47.6% while using 12% fewer
  FLOPs.
- **Efficient serving.** A context edit changes the prompt in the middle, where standard
  prefix caching must re-prefill everything after the first mismatch. We release
  [Suffix Cache Reuse](suffix_cache_reuse/) for SGLang and vLLM: it keeps the cached states
  of every surviving token and re-prefills only the inserted text, matching standard serving
  on BrowseComp-Plus with 65.5% of its prefix-reuse FLOPs. See the
  [blog post](https://wai-org.com/blog/clm/) for a deep dive.

<p align="center"><img src="suffix_cache_reuse/assets/scr_teaser.svg" width="100%" alt="Suffix Cache Reuse: after an edit replaces B with B′, A is reused as a prefix, only B′ is prefilled, and the cache of C moves to its new positions"></p>

## Day 1 Support

CLM for [Pi](https://github.com/earendil-works/pi):

```sh
pi install npm:@lolipopshock/pi-clm
```

Community port for [OpenCode](https://opencode.ai) (not maintained by the CLM authors),
[opencode-clm](https://github.com/bcmyguest/opencode-clm):

```sh
opencode plugin opencode-clm
```

## Getting started

Run the minimal CLM agent on any [Harbor](https://github.com/laude-institute/harbor) task:

```bash
pip install -e .
clm-harbor run -p <harbor-task> -a clm-minimal -m openai/<model> \
  --agent-kwarg api_base=http://localhost:8000/v1
```

`clm-harbor` is the Harbor CLI with CLM available as `-a clm-minimal`. See
[`clm/clm_harness`](clm/clm_harness/) for configuration and serving.

## Repository

| | |
|---|---|
| [`clm/clm_harness`](clm/clm_harness/) | CLMs implemented in [Harbor](https://github.com/laude-institute/harbor) |
| [`clm/clm_icl`](clm/clm_icl/) | In-context learning for CLMs |
| [`clm/clm_rl`](clm/clm_rl/) | Reinforcement learning for CLMs |
| [`clm/clm_contextbench`](clm/clm_contextbench/) | CLMs on ContextBench |
| [`suffix_cache_reuse`](suffix_cache_reuse/) | Suffix Cache Reuse for CLM efficient serving: overview and results |
| [`suffix_cache_reuse/sglang`](suffix_cache_reuse/sglang/) | Suffix Cache Reuse for SGLang |
| [`suffix_cache_reuse/vllm`](suffix_cache_reuse/vllm/) | Suffix Cache Reuse for vLLM |

## ContextBench

[ContextBench](https://github.com/RulinShao/ContextBench) measures what an agent keeps, updates,
and offloads when its input does not fit in its context window. The tasks are also on Hugging Face
at [context-language-model/ContextBench](https://huggingface.co/datasets/context-language-model/ContextBench).
Run CLM on all of them with [Harbor](https://github.com/laude-institute/harbor) in one line
(see [`clm/clm_contextbench`](clm/clm_contextbench/)):

```bash
harbor jobs start --repo RulinShao/ContextBench -d contextbench \
  -a clm_contextbench:ClmStream -m openai/<model> --agent-kwarg api_base=http://localhost:8000/v1
```

## Reproducing the harness comparison on ContextBench

This branch changes the CLM harness (see "Optional housekeeping" and "FLOPs of a run" in
[`clm/clm_harness`](clm/clm_harness/)) and adds a second set of method texts
([`clm/clm_contextbench/skills/ctx`](clm/clm_contextbench/skills/ctx/)). This guide runs
the comparison behind those changes: the released harness against the modified one, on the
same model and the same ContextBench tasks.

It was last run on 2 December 2026 on one H100 with the versions named below. The two
shell scripts used here are tidied copies of the ones used then: they have been dry-run,
not run end to end, and nothing has been run on an H200.

### What you need

- Linux with one NVIDIA GPU that has about 45 GB free. One GPU is enough.
- Docker that your user can run without `sudo` (`docker ps` works).
- Python 3.12, `git`, `flock` and about 40 GB of disk (19 GB of it model weights).
- Access to Hugging Face, PyPI, Docker Hub and GitHub.

### 1. Set up (once)

```bash
git clone <URL of this repository> && cd context-language-models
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

`tools/` and `results/` are ignored by git.

### 2. Serve the model

In its own terminal (or `tmux`), on the GPU you choose:

```bash
VLLM=tools/vllm-venv/bin/vllm clm/clm_contextbench/scripts/serve_vllm.sh 0     # GPU 0, port 18000
```

The first start downloads Qwen3.5-9B (19 GB). The server is ready when this prints the
model name:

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

One seed is 32 tasks per arm. On one H100, 12 trials at a time, one arm of one seed took
15 to 25 minutes, so the three seeds below are about two hours. Run it inside `tmux`.

```bash
for SEED in 42 43 44; do
  TASKS=$(ls tools/ContextBench/tasks | grep -- "-seed$SEED\$")
  clm/clm_contextbench/scripts/run_levels.sh baseline baseline-s$SEED $TASKS
  clm/clm_contextbench/scripts/run_levels.sh ours     ours-s$SEED     $TASKS
done
```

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

### What we measured

Qwen3.5-9B, seed 42, each task once, an earlier version of this branch. Treat it as a
reference point for your own numbers, not as a result: it is one seed and no ablation.

| | Released harness | Modified harness |
|---|---|---|
| Levels graded | 32 | 31 |
| Mean reward | 0.650 | 0.970 |
| Trials that ended at the context limit | 14 | 0 |
| FLOPs per operation (cache-aware) | 85 × 10¹² | 54 × 10¹² |
| FLOPs in total | 112 × 10¹⁵ | 118 × 10¹⁵ |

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

## Citation

If you find our work helpful, we would appreciate it if you could cite our paper:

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

This project is licensed under [CC BY-NC 4.0](LICENSE). See also [NOTICE](NOTICE).
