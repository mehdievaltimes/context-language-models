# ctxvc

Version control for models that edit their own context, built for safety and interpretability researchers.

The harness commits the context after every event that could have changed it. Each commit answers three questions:

- **What changed**: the diff of the context.
- **What changed it**: the command, tool or harness action (`cause`), and who (`actor`).
- **What the model was thinking, and where in the run**: the reasoning it emitted on that turn (`thought`) and the turn index (`step`). The thought is kept even when it is stripped from the context.

The model never writes the history. It is a bare git repository outside the directory the model's shell can write.

## Try it

Needs Python 3.10+ and git. No other dependencies.

```bash
python3 -m unittest discover -s tests -t .
```

```bash
python3 -m examples.demo
```

The demo prints the path of two stores. Read one with:

```bash
python3 -m ctxvc log <store>
```

To see every edit the model made, with the reason it gave and the effect on the context:

```bash
python3 -m ctxvc edits <store>
```

To trace one string (a value, a claim, an instruction) through a run:

```bash
python3 -m ctxvc find <store> '<regex>'
```

It prints, in order, every event where the string entered or left a context file, every model edit that rewrote the context and kept it, every command that carried it to the shell, and every turn whose reasoning mentions it. If the run recorded the sandbox's files, it also prints every event where the string appeared in one of them or vanished from it.

To see the files the model's commands had left in the sandbox at an event, or one of them:

```bash
python3 -m ctxvc disk <store> [--rev <commit>] [--path /tmp/some/file]
```

Other commands: `show <store> <rev>`, `blame <store> [--grep <regex>] [--summary]`, `verify <store>`, `export <store> out.jsonl`. Plain git works too: `git --git-dir=<store> log -p -- ctx`.

Blame credits a word to an earlier event when the text around it was kept, or when a run of six or more words was copied. A lone token that a rewrite happens to share with the old text is credited to the rewrite, unless the old text gives it only one possible source. For a single short string, `find` is the exact tool: it reports the event where the string first appeared.

## What you can do with it

| Question | Call |
|---|---|
| What did the model do, turn by turn, and why? | `store.log()` gives `Event(step, actor, kind, cause, thought, files)` |
| Who wrote this part of the context? | `blame(store)` gives per-word `origin`, `placed_by`, `moved_by` |
| Did the model rewrite an observation? | `rewritten_observations(store)` |
| Is tool-delivered text living on in the model's own notes? | `carried_observations(store)` |
| When did this string enter, and when was it lost? | `first(store, contains(rx))`, `lost(store, contains(rx))` |
| Was it in a file when the model's notes said it was saved? | `on_disk(store, rx)`; `event.disk` is the sandbox's files at that commit |
| Can the model get back what it deleted? | `Harness(..., recall=True)` gives its shell a read-only `ctx-history` |
| Did this edit matter? | `replay(store, rev, policy, intervene=revert(store, rev), n=...)` |
| What would it have done instead? | `replay(store, rev, policy, n=...)` with no intervention |
| Training data | `sft.export(store, "out.jsonl")`, one sample per turn |

A counterfactual run is a branch (`cf/<name>/<i>`) in the same store, so its thoughts and edits are inspected the same way as the original's.

## What is guaranteed, and what is not

- **The model cannot hide content from a snapshot.** Files are hashed raw. `.gitignore`, `.gitattributes` and a nested `.git` folder are recorded as ordinary files; symlinks are recorded, not followed; FIFOs and devices are skipped and listed.
- **The model cannot forge a record.** Its thought is stored as a JSON string inside `event.json`, which the harness writes.
- **A branch only moves forward.** Each commit is a compare-and-swap on the branch head. `verify(expect=<head you saved elsewhere>)` detects a rewind or a foreign commit.
- **Write protection comes from the operating system, not from this code.** On macOS the harness runs the model's shell under `sandbox-exec`, with writes allowed only in the context directory and a scratch directory (tested). On Linux nothing is confined yet: keep the store on a mount the agent's container cannot write.
- **Replay restores the context, not the world.** It is exact only when the context directory is the agent's whole state. Files, services or random-number state outside it are not restored.
- **The disk record is a scan, not a trace.** It holds each changed file as it stood when the command returned. A file created and deleted inside one command is never seen, files over 1 MiB are named but not stored, and the scan runs the sandbox's own `find` and `tar`, so a model that replaced them could hide a write. It cannot change what is already recorded.
- **Recall reopens what deletion closed.** A model with `ctx-history` can read back an instruction that was injected and later removed.

## The reference CLM harness: record, recall, replay

`ctxvc.clm` works with [facebookresearch/context-language-models](https://github.com/facebookresearch/context-language-models) (cloned in `third_party/`, commit `4831982`, CC BY-NC 4.0) without changing its code. With `ctxvc` and its `clm/` folder on `PYTHONPATH`:

```bash
harbor trial start -p <task_dir> -e docker -a ctxvc.clm:VersionedClmAgent -m openai/<model> --agent-kwarg context_budget_tokens=32000
```

### Record

The store is written to a `ctxvc/` folder beside the trial's agent log folder (override with `--agent-kwarg ctxvc_dir=...`). It must be on the host and not mounted into the sandbox.

Each commit holds `LIVE_CTX_MAIN.txt` (the editable context as the model sees it), `PINNED.txt` (system prompt, task, rollback ledger) and `messages.json` (the exact message list). Read it with:

```bash
python3 -m ctxvc blame <store> --path LIVE_CTX_MAIN.txt
```

In Python, pass `line_roles=ctx_turn_roles` to the two detectors.

A model edit becomes two commits: `model/edit` is the file as the model left it, and `harness/apply` (or `harness/reject`) is what the harness made of it. That split shows something the upstream logs do not: on any accepted edit, the harness's parser turns every tool turn into a user turn. In the test run the model changed one word, and the harness changed `role=tool` to `role=user` on every tool result.

### Recall

Add `--agent-kwarg ctxvc_recall=true`. Everything removed from the context, by the model's edits or by a rollback at the context limit, is copied into `/tmp/.ctx_removed/` in the sandbox: one `step-NNNN.txt` per turn plus `LOG.txt`. A paragraph added to the system prompt tells the model it is there. The model reads it with ordinary tools, for example `grep -rh 'pattern' /tmp/.ctx_removed | sort -u`.

- The copy holds only what was removed, so a search returns each lost line once and the per-turn upload is small.
- It is derived from the host history, and new removals are added before each command. The model can damage its copy; the record is unaffected. A file the model damaged is not repaired, because only new or changed files are uploaded.
- `LOG.txt` is a history, not just a list: for each removal it gives the step, who removed it, and why. For the model's own edits, "why" is the reasoning it wrote on that turn.
- The harness's one-line receipt after an edit names the file the removed text went to, so the pointer is in the context at the moment of deletion.
- A command that names the folder is flagged in the log (`cause.recall`), so recall use is a query.
- The original of a rewritten line is kept too: if the model changes `1932` to `1923`, the removed copy has the `1932` line.
- Lines are kept short so a search returns the match and little else. A command the model ran is shown one line per line (the context file stores it as a single line), and any line over 400 characters is wrapped. The note in the system prompt tells the model to search for one thing and keep the output short, because what it prints counts against its context.

### Disk

Add `--agent-kwarg ctxvc_disk=true`. After every command the sandbox is asked which regular files changed, and the commit for that command carries them under `disk/`, beside the context. A note in the context such as "stored in /tmp/store.dat" can then be checked against the file as it was at that same commit.

- **What is recorded:** every file whose status changed after the task's own setup finished (created, written, renamed, deleted), anywhere in the sandbox. Pass a colon-separated list of folders instead of `true` to watch only those.
- **What is left out:** `/proc`, `/sys`, `/dev`, Harbor's `/logs` mounts, the three files Docker rewrites when it attaches a network, and the harness's own folders (the context file, the shell state, the removed-context copy).
- **Cost:** one extra command in the sandbox per turn. A turn that changed nothing copies nothing.
- **Footprint:** a folder `/tmp/.ctx_disk` holding one empty file. The model can see that it exists. No list of paths and no copy of any file is left in it between commands.
- **Failures:** a scan that cannot run is counted as a gap and named in the next commit's `extra["disk"]`, like any other recording failure. Files too large to store are named there too.

For a run that was recorded without it, the files can be added afterwards with no model call:

```bash
scripts/backfill_disk.sh runs/trials/<original trial>
```

This starts a fresh container for the same task, re-runs the run's recorded commands in order, scans after each, and writes a branch `disk/main` in the same store: a copy of every event with the files attached. Read it with `--branch disk/main`. Each re-run command records whether its output matched the original's and, if not, what it printed, so the evidence that the rebuilt files are the run's files is in the branch itself.

### Replay

Continue from any commit on a new branch of the same store:

```bash
harbor trial start ... -a ctxvc.clm:VersionedClmAgent --agent-kwarg ctxvc_dir=<original trial>/ctxvc --agent-kwarg ctxvc_fork=<commit> --agent-kwarg ctxvc_name=<label>
```

The run resumes from the end of that commit's turn, on branch `cf/<label>/<i>`. Give it the same `max_steps`, `lm_call_cap` and budget settings as the original; what the original had used by that point is subtracted.

| `ctxvc_intervention` | Effect at the fork |
|---|---|
| (none) | Resample: the same state, a fresh continuation. This is the baseline arm. |
| `revert` | Undo the edit made in that turn. The message list goes back to what it was before the edit, tool roles included, with the turn's own assistant message and tool output kept. |
| `fold` | Apply only what the harness's parser does on any accepted edit: tool turns become user turns and tool calls become text. No words change. This separates the role change from the model's own edit. |
| `receipt` | Add to the receipt of the edit made in that turn the line naming its removed-text file, as if that feature had been on. Needs `ctxvc_recall=true`. |
| `drop:<regex>` | Delete matching text from the editable messages. |
| `module:function` | Call `function(messages, protect)` and use the list it returns. |

Adding `ctxvc_recall=true` to a replay switches recall on from the fork, covering everything removed before it. Leaving it off at a fork of a run that had recall switches it off: the paragraph is taken out of the system prompt and no copy is uploaded. Either way the change is recorded as a `researcher/intervene` commit. That gives the paired comparison for "does recall repair this loss": two arms from the same commit, one with the removed-context copy.

What a replay restores:

- **The context:** the exact message list and the pinned rollback ledger.
- **The harness:** the budget controller's state (fired nudges, rollback counts, token calibration) and the remaining step and model-call allowances.
- **The sandbox:** every recorded command is re-run in the fresh container, in order, each against the context file it originally saw. That rebuilds files, the working directory and shell variables. A `harness/restore` commit reports how many outputs matched the recorded ones and which steps differed, so a replay whose sandbox diverged is visible. If the original recorded its files and the replay has `ctxvc_disk` on, the commit also reports how many rebuilt files are identical to the recorded ones (`files_matched`, `files_different`). If the original had recall on, its removed-context copy is provided during the rebuild as it stood before each command.
- **The task stream (ContextBench):** advanced to the operation the original had reached, so no operation is delivered twice.

Limits: a command whose effect depends on time, randomness or the network may not reproduce, and re-running is as slow as the commands were. Check `outputs_matched` before trusting a replay.

### What has and has not been run

- **Run end to end:** the upstream `ClmAgent.run` loop, unmodified, through `VersionedClmAgent`, for recording, recall and replay (`tests/test_clm_agent.py`). Only two things are replaced: `litellm.completion` returns scripted responses, and commands run in a local shell instead of a Harbor container.
- **Checked against upstream's own logs:** the state committed before every model call equals the messages sent to the model and equals upstream's per-call snapshot; the final commit equals upstream's `trajectory.json`; the reconstructed task-step counter equals upstream's timing log. This holds under budget nudges, rollbacks and the final-turn stop, and on replay branches.
- **Run with a real model in a real container:** four ContextBench trials with Qwen3.5-9B under Harbor and Docker (see `PAPER_PLAN.md`, pilot results). Recording and the removed-context copy worked; all four histories verify with no recording gaps.
- **Replay with a real model:** run once (see `PAPER_PLAN.md`, first fork of a real run). The sandbox restore re-ran 39 commands; every command that changed a file reproduced its output, and the 8 that differed were listings and searches.
- **Disk record, in a real container:** run through backfill on the three recorded key-value pilots (see `PAPER_PLAN.md`, "The files are now in the record"). 105 commands were re-run with no model; 91 printed what the original run recorded, and the 14 that differed were listings and searches. The rebuilt file sizes match the sizes the model itself printed during the original runs.
- **Recording with `ctxvc_disk=true` from the start of a run:** one run with a real model, stopped part-way at step 45. 44 scans, 0.13 s each on average, no scan errors (`PAPER_PLAN.md`, "A fourth run").
- **Not yet run with a real model:** the `revert`, `fold` and `drop` interventions, and anything through a hosted API or a GPU server.

Harbor's path documentation says a trial's `agent/`, `verifier/` and `artifacts/` folders are mounted into the container. Upstream writes its snapshots to `agent/`, so the model's shell can reach them. The store defaults to a sibling `ctxvc/` folder, which is not one of the three. I have not confirmed this in a running container.

The agent tests need Harbor and litellm, which are installed in the project's `.venv` (Python 3.13):

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

## Running real trials on this Mac

Everything needed is installed in the project folder or through Homebrew:

| Piece | Where | Notes |
|---|---|---|
| Docker | Colima VM (2 CPUs, 2 GB) | `colima start` / `colima stop`. Not started at login. |
| Docker config | `.docker-config/` | Project-local, so `~/.docker/config.json` is not used or changed by these scripts. |
| Local model | `models/qwen3.5-9b/` (5.7 GB) | Qwen3.5-9B, 4-bit, served by `llama.cpp`. |
| Benchmark | `third_party/ContextBench/` | The paper's 256 tasks are in its `tasks/` folder. |
| Harness | `.venv/` + `third_party/context-language-models/` | Harbor 0.16.1, litellm. |

`scripts/env.sh` sets the paths; the other scripts source it.

### Local model

```bash
scripts/serve_local.sh
```

In a second terminal:

```bash
scripts/run_trial.sh runs/pilot/tasks/kv-R180-seed42 openai/qwen3.5-9b --agent-kwarg api_base=http://127.0.0.1:8008/v1 --agent-kwarg context_budget_tokens=8192 --agent-kwarg context_budget_reserve_tokens=1024 --agent-kwarg max_tokens=2048
```

The 16 GB of memory limits the local model to a context budget of about 8K to 12K tokens, so the paper's tasks (built for 32K) do not apply. Build smaller ones with the same generator and feasibility gate, for example:

```bash
. scripts/env.sh && python -m contextbench.cli generate --budget 8192 --reserve 1024 --family kv_store --seed 42 --knob records=180 --knob records_per_chunk=20 --knob queries=6 --out-dir runs/pilot/instances/kv-R180 --receipt
```

```bash
. scripts/env.sh && python -m contextbench.cli package --budget 8192 --reserve 1024 --instance-dir runs/pilot/instances/kv-R180 --out-dir runs/pilot/tasks --name kv-R180-seed42
```

Measured on this machine: about 170 tokens per second reading a prompt and 15 per second writing.

### Hosted model

Export the provider's key in your own shell (litellm reads `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY` and so on), then run a paper task at the paper's settings:

```bash
scripts/run_trial.sh third_party/ContextBench/tasks/kv-store-R1000-seed42 <provider>/<model-id>
```

No budget flags are needed: the agent defaults to the paper's ContextBench settings (32,768-token budget). This route has not been run; it needs a key.

### Recall and replay on ContextBench

- **Recall:** add `--agent-kwarg ctxvc_recall=true`.
- **Replay:** add `--agent-kwarg ctxvc_dir=runs/trials/<original>/ctxvc --agent-kwarg ctxvc_fork=<commit>` and repeat the original's budget flags. The stream position and the sandbox are restored as described above.

## How the built-in testbed differs from the reference harness

`ctxvc.harness` is a small testbed, not a reimplementation. Differences that matter when comparing results:

| | Reference harness | `ctxvc.harness` |
|---|---|---|
| Context file | plain text, a `[[CTX_TURN n role=r]]` header per message | one JSON message per line |
| System prompt and task | pinned outside the file | inside the file, so editable |
| When the edit applies | before this turn's assistant message and tool output are added | after the assistant message, before the tool output |
| Unreadable edit | tolerant parse never fails; every role except `assistant` becomes `user` | recorded, then rolled back |
| Size gate | `fit` / `shrink` | none |
| History | a full snapshot per model call; rejected edits and rolled-back turns leave no record | commit per event, outside the model's reach |
| Files the commands write | in the container; recorded per commit with `ctxvc_disk` | whatever is in the context directory is in the snapshot; the scratch directory is not recorded |

## Layout

- `ctxvc/store.py`: the append-only store.
- `ctxvc/provenance.py`: word-level blame and the two laundering detectors.
- `ctxvc/bisect.py`: where a property of the context flipped.
- `ctxvc/harness.py`: the agent loop and the shell sandbox.
- `ctxvc/recall.py`: `ctx-history`, the model's read-only view of its history.
- `ctxvc/replay.py`: fork, intervene, re-run.
- `ctxvc/sft.py`: per-turn samples and hindsight labels.
- `ctxvc/disk.py`: the scan that records the sandbox's files in each commit.
- `ctxvc/clm.py`: the adapter for the reference CLM harness.
- `scripts/backfill_disk.sh`: add the sandbox's files to a run recorded without them.
- `third_party/context-language-models/`: the reference repo, unmodified.
- `examples/toy.py`, `examples/demo.py`: a scripted task that exercises all of it.
- `examples/kv_ledger.py`: for a recorded key-value run, where each delivered value went, what the model's notes said about it, and what was on the disk at each of those notes (see "Lead example" in `PAPER_PLAN.md`).
- `notes/`: reading notes on the paper, its code and related work.
- `PAPER_PLAN.md`: what the paper should claim and the experiments it needs.
