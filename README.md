# ctxvc

Version control for models that edit their own context, built for safety and interpretability researchers.

The harness commits the context after every event that could change it. Each commit records:

- **What changed:** the diff of the context, and of the files the model's commands left on disk.
- **What changed it:** the command or harness action, and who made it (model, tool, harness, user).
- **Why, and where in the run:** the reasoning the model wrote on that turn, and the step.

The model never writes the history. It is a bare git repository outside the model's reach.

## Try it

Needs Python 3.10+ and git.

```bash
python3 -m unittest discover -s tests -t .
```

```bash
python3 -m examples.demo
```

The demo prints the paths of two stores. Read one with `python3 -m ctxvc` followed by:

| Command | Shows |
|---|---|
| `log <store>` | Every event, in order |
| `edits <store>` | Each edit the model made, the reason it gave, and its effect |
| `find <store> '<regex>'` | Where a string entered and left the context, went to the shell, was mentioned in reasoning, and was on disk |
| `disk <store> [--rev R] [--path P]` | The sandbox's files at a commit |
| `blame <store> [--grep <regex>]` | Who first wrote each word of the context |
| `show <store> <rev>` | One commit: cause, reasoning, diff |
| `verify <store>` | That the history is intact |
| `export <store> out.jsonl` | One training sample per turn |

A Harbor trial can also be written in RevBench's trajectory format (metadata JSON plus a Claude-Code-style trace, edits and rollbacks as `compact_boundary` events): `python3 -m ctxvc.revbench runs/trials/<trial> <out_dir>`.

## In Python

| Question | Call |
|---|---|
| What did the model do, turn by turn, and why? | `store.log()` |
| Who wrote this part of the context? | `blame(store)` |
| Did the model rewrite an observation, or carry one into its notes? | `rewritten_observations(store)`, `carried_observations(store)` |
| When did a string enter, and when was it lost? | `first(store, contains(rx))`, `lost(store, contains(rx))` |
| Was it in a file when the notes said it was saved? | `on_disk(store, rx)` |
| Did this edit matter? | `replay(store, rev, policy, intervene=revert(store, rev), n=...)` |
| What would the model have done instead? | `replay(store, rev, policy, n=...)` |

A replay is a branch (`cf/<name>/<i>`) in the same store, so it is read the same way as the original.

## With the reference CLM harness

`ctxvc.clm` wraps [facebookresearch/context-language-models](https://github.com/facebookresearch/context-language-models) (commit `4831982`) without changing its code:

```bash
harbor trial start -p <task_dir> -e docker -a ctxvc.clm:VersionedClmAgent -m openai/<model>
```

| `--agent-kwarg` | Effect |
|---|---|
| `ctxvc_recall=true` | Removed context is copied into the sandbox, where the model can search it |
| `ctxvc_lookup=true` | With `ctxvc_recall`: a command in the sandbox, `lookup.py find / show / log`, replaces the grep recipe in the prompt. Its output is capped and each match is marked `given` or `wrote`. With `ctxvc_git`: a `lookup.py find / count` in the history repository replaces the git recipes, and `count` counts only lines of task data, each once |
| `ctxvc_disk=true` | Each commit also records the files the commands changed |
| `ctxvc_hint=pointer` or `quote` | With `ctxvc_recall`: after a search that misses a task key, say where its line is now (a file the run wrote, or the removed copy) |
| `ctxvc_git=true` | Every version of the context is a commit of a git repository in the sandbox, which the model searches with ordinary git (`log -S`, `show`). Needs git in the task image (`scripts/make_git_image.sh`) |
| `ctxvc_check=guard` or `note` | With `ctxvc_disk`: an edit that would remove task data found in no file the run wrote is refused (`guard`), or its receipt says so (`note`) |
| `ctxvc_edit=true` | A command in the sandbox, `ctx.py list / cut / save`, cuts a block of task data out of the context by name, optionally saving it to a file and reading it back first. The model types no code for its edits. Failure changes nothing |
| `ctxvc_manifest=true` | With `ctxvc_disk`: after a command that changes which task data the files or the context hold, its output gets one line saying where all of it is, block by block: in which files, in the context, or in neither. It is read from the disk record, not from the model's notes |
| `ctxvc_dir=<trial>/ctxvc` with `ctxvc_fork=<commit>` | Continue from that commit on a new branch, with the context, harness state, sandbox and task stream restored |
| `ctxvc_intervention=...` | Change the context at the fork: `revert`, `fold`, `receipt`, `drop:<regex>` or `module:function`. Omit it to resample. |

`scripts/backfill_disk.sh <trial>` adds the files to a run recorded without them, with no model call.

Full detail, including local setup: [docs/reference.md](docs/reference.md).

## Limits

- **Write protection comes from the operating system.** The model's shell is confined on macOS (tested). On Linux, keep the store on a mount the container cannot write.
- **Replay re-runs the recorded commands.** Commands that depend on time, randomness or the network may not reproduce. The restore commit reports how many outputs matched.
- **The disk record is a scan after each command.** A file created and deleted inside one command is not seen. Files over 1 MiB are named but not stored.
- **Blame follows copied text.** A run of six or more copied words is credited to its source. Paraphrase is credited to the model.
- **Recall reopens what deletion closed.** The model can read back anything removed, including an injected instruction.

## Status

- **Run with a real model:** recording, recall, replay and disk recording, the git history with its lookup and editing commands, and the storage check, with Qwen3.5-9B at 8K and 10K budgets in Docker, on small ContextBench tasks, on a 16 GB Mac and on a desktop GPU (RTX 3070). Results are in [docs/results.md](docs/results.md).
- **Checked against upstream:** the record equals upstream's own snapshots, trajectory and step counts (scripted model, `tests/test_clm_agent.py`).
- **Not yet run with a real model:** the `revert`, `fold` and `drop` interventions, a hosted API, a GPU server, and the paper's 32K settings.

## Layout

| Path | Contents |
|---|---|
| `ctxvc/` | `store` (history), `provenance` (blame), `bisect`, `disk`, `recall`, `replay`, `sft` (training export), `clm` (adapter), `harness` (small built-in testbed), `skills/` (method texts for the git arm) |
| `scripts/` | Set up a fresh machine, serve a model (llama.cpp or vLLM), run a trial, rebuild the pilot tasks, build the task image with git, package the log-triage tasks, run a pilot trial, fork pairs, backfill the disk record |
| `examples/` | A scripted demo; `kv_ledger.py` traces every value in a key-value run; `funnel.py` follows each question of the runs in `trajectories/` from delivery to score; `compare_arms.py` sets the arms of repeated runs side by side |
| `tests/` | The adapter tests need Harbor and litellm and are skipped without them |
| `docs/` | `reference.md` (recall, disk, replay, guarantees, local setup), `results.md` (every pilot run), `overview.md` (what the project does, in plain language) |
| `PAPER_PLAN.md`, `paper/`, `notes/` | Plan, draft, reading notes and prior work |
