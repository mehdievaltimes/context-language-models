# Context Language Models repo: code-level notes for a per-turn version-control hook

Source: https://github.com/facebookresearch/context-language-models
Read on 2026-11-13, default branch `main`, HEAD `483198229ab7b90c0eed4651306ab3b3505aaf50` (2026-10-14).
Method: read-only over the GitHub API (`git/trees?recursive=1`, `contents` with the raw media type). Nothing was cloned, installed or executed. All line numbers below are from that commit and were counted from the raw files.

Two external public repos were also read (read-only) because this repo delegates to them:
- `laude-institute/harbor` at tag `v0.16.1` (the pinned dependency) to answer the sandbox question.
- `RulinShao/ContextBench` (the benchmark and its method skills) to answer the scoring and skills questions.

Not verified by running anything. Statements about runtime behaviour are from reading code.

Files not read in full (only headers or greps): `suffix_cache_reuse/sglang/suffix_cache_reuse/overlay.py` (1935 lines), `suffix_cache_reuse/vllm/vllm_scr/{scheduler,planner,connector}.py`, `suffix_cache_reuse/vllm/DESIGN.md`, `clm/clm_harness/flops_metrics/kv_cache_flops.py` (header only), `clm/clm_harness/agent_trajectory_format/validator.py` (header only), `clm/clm_icl/evolve.py`, `clm/clm_harness/utils/pricing.py`, SCR tests.

## 0. Headline findings

1. The harness is small: one agent class (`ClmAgent`, 825 lines) plus a `ContextEnv` (316 lines) and a render/parse module (168 lines). One turn is fully traceable.
2. **Subagents are not in this release.** The harness rejects the kwargs `subagents`, `n_subagent_slots`, `subagent_max_steps`, `subagent_lifetime_cap`, `subagent_self_compact`, `ctx_archive`, `ctx_metadata`, `context_tool` (and ~35 more) as "experimental features that are not part of this release" (`harness.py` L108-124, L249-254). Only vestiges remain (section 5).
3. **There is no "notes" role, no reasoning-strip step and no compaction-backup folder** in the released harness. A header `role=notes` is folded to `user` on read-back. Reasoning is not stripped by the harness; it is flattened into plain text by any applied edit, and separately dropped server-side by the chat template.
4. An applied edit rebuilds the **entire** editable history from the file, not just the edited span: tool messages become user messages, `tool_calls`/`tool_call_id`/`reasoning_content` are lost, same-role neighbours are merged. This is tracked upstream as issue #11, with open PR #13 ("Preserve structured history outside context edits") that changes this code path.
5. The model's shell is unrestricted inside the sandbox, and under Harbor's Docker environment the trial's `agent/` log directory (where the harness writes its snapshots) is bind-mounted into the sandbox at `/logs/agent`. A harness-owned store must live on the host outside the trial's three mounted directories.
6. License is CC BY-NC 4.0 (non-commercial). GitHub's API reports `NOASSERTION`; the LICENSE file and README say CC BY-NC 4.0.

## 1. Layout

Top-level tree (blobs summarised):

```
README.md  LICENSE  NOTICE  CONTRIBUTING.md  CODE_OF_CONDUCT.md  pyproject.toml  .gitignore
assets/teaser.png
clm/
  clm_harness/                 the Harbor agent (the part that matters here)
    cli.py                     `clm-harbor` entry point (wraps the Harbor CLI)
    clm_agent/harness.py       ClmAgent: the loop                      (825 lines)
    clm_agent/prompts.yaml     system prompt + observation truncation hint
    context_env/env.py         ContextEnv: mirror write, exec, read-back, edit gate (316)
    context_env/edit_gate.py   fit/shrink rule + rejection wording
    context_env/paths.py       sandbox paths (late-bound to harness module globals)
    context_env/types.py       StepResult
    context_utils/context_string.py   render_editable / parse_back     (168)
    utils/budget.py            BudgetController: nudges, rollback, final turn (412)
    utils/resume.py            Checkpointer + ResumeState               (464)
    utils/tokens.py            tiktoken counting + per-call snapshots   (179)
    utils/skills.py            SkillMount (skill dirs -> sandbox + system prompt)
    utils/finish_policy.py     submit marker / open_ended
    utils/{tool_schemas,lm_compat,pricing,provenance}.py
    agent_trajectory_format/   ATIF-CTX v1.1 models, builder, exporter, validator
    flops_metrics/             prefix-cache-aware FLOPs accounting
    configs/{bcp,edgebench}.yaml
    task_templates/{terminal_agent_tasks,open_problems,edgebench}.yaml
  clm_contextbench/            adapter: ClmStream = ContextBench mixin + ClmAgent
  clm_icl/                     skill evolution loop (evolve, note, propose, tasks, proposer_prompt.md)
  clm_rl/                      README + 2 patches (no training code)
  examples/run_harbor.sh
  tests/test_context_string.py
suffix_cache_reuse/
  README.md, assets/
  sglang/                      SCR as a start-up monkeypatch for SGLang 0.5.16
  vllm/                        SCR for vLLM 0.19.1 (scheduler subclass + KV connector)
```

- Language: Python (about 569 KB) plus a little shell. Python `>=3.12,<3.14`.
- Dependencies (`pyproject.toml`): `harbor==0.16.1`, `litellm>=1.70,<2`, `tiktoken>=0.7`, `pyyaml>=6.0`; optional `transformers>=4.40` for exact-tokenizer FLOPs. pydantic is used by the trajectory models (comes with Harbor). Installed packages: `clm_harness`, `clm_icl`, `clm_contextbench`.
- NOTICE: the terminal task template adapts mini-swe-agent's default instructions; Harbor is a dependency, not vendored.
- 12 commits, initial release 2026-09-30. 865 stars, 97 forks, 8 open issues/PRs at read time.

Launch:

```
pip install -e .
clm-harbor run -p <harbor-task> -a clm-minimal -m openai/<model> --agent-kwarg api_base=http://localhost:8000/v1
# or
API_BASE=http://localhost:8000/v1 MODEL=openai/qwen36-27b clm/examples/run_harbor.sh <task_dir> [bcp|edgebench|cfg.yaml]
# or plain Harbor
harbor trial start -p <task_dir> -e docker -a clm_harness.clm_agent.harness:ClmAgent -m openai/<model> --agent-kwarg ...
```

`clm-harbor` (`cli.py`) rewrites `-a clm-minimal` to the import path, expands `--clm-config` into `--agent-kwarg` flags, and adds `context_budget_tokens=32000` and `cost_metric=usd` when absent. `context_budget_tokens` is mandatory in the class itself (`_parse_budget`, L395-407).

Model endpoint: everything goes through `litellm.completion` (`_query_with_retry`, L749-804) with `tools=[BASH_TOOL]`.
- OpenAI-compatible server (vLLM or SGLang): `-m openai/<served-name>` plus `api_base` (falls back to `OPENAI_BASE_URL` / `OPENAI_API_BASE`). Tool calling must be enabled. The README's vLLM line uses `--enable-auto-tool-choice --tool-call-parser qwen3_coder --reasoning-parser qwen3`.
- Hosted API: pass the litellm name (for example `anthropic/...`) and leave `api_base` unset. If no model is given the code falls back to `anthropic/claude-haiku-4-5` (L455).
- Sends `extra_body.chat_template_kwargs.enable_thinking` unless `send_chat_template_kwargs=false`.
- Claude-specific request rewrite: if the last message is an assistant turn (possible after an edit), it is delivered as a user block for that request only (L754-763). This is not persisted in the context.
- Defaults: temperature 0.7, top_p 0.95, max_tokens 16384, 5 attempts with jittered backoff, 600 s timeout.

## 2. The agent loop: one turn

All in `clm/clm_harness/clm_agent/harness.py`, `ClmAgent.run` (L452-722). The loop body is L510-647. `messages` is a plain Python list of OpenAI-style dicts, created once at L470 and mutated in place for the whole run.

Per iteration:

| # | Lines | What happens |
|---|---|---|
| 1 | L514-516 | `_finalize_nudge(step)` (L725-746). In the last N turns it appends a user message starting `[SYSTEM NOTICE]`. |
| 2 | L518 | `tk.record(logs_dir, total_iters, messages)`: untagged snapshot (later overwritten, see section 6). |
| 3 | L519 | `self._ckpt.maybe(environment, messages)`: periodic checkpoint if enabled. |
| 4 | L523-524 | `dec = self._budget.evaluate(messages)`; `messages.extend(dec.messages)`. This is where budget nudges and the final-turn notice are injected (user role). |
| 5 | L527-542 | If `dec.action == "rollback"`: `rollback_to_margin` pops the newest messages (`budget.py` L287-308), then `_note_rollback` (L419-449) inserts or updates a pinned "ledger" user message right after the protected prefix. |
| 6 | L543-554 | Stop conditions (`stop`, LM-call cap). |
| 7 | L557-559 | `tk.annotate(...)`, then `self._snap(messages, "agent")`: the tagged per-LM-call snapshot of exactly what is about to be sent. |
| 8 | L562-572 | `response = await self._query_with_retry(model, messages)`. |
| 9 | L577-584 | Tokenizer calibration, usage, cost. `msg = response.choices[0].message.model_dump()`; `_extract_tool_call(msg)` (L139-168) keeps only the first tool call and classifies it. |
| 10a | L586-596 | No tool call: append `msg` (L588), append a user reminder (L590-593), `step += 1`, `continue`. No mirror write this turn. |
| 10b | L598-607 | Unadvertised `context_status` call: append `msg` (L599), append a tool-role status line (L601-603), `continue`. |
| 11 | L612 | `obs = await self._ctx.step(command, messages, environment=environment, pending=msg)`. See below. |
| 12 | L618 | `messages.append(msg)`: the assistant message, appended **after** the edit was reconciled. |
| 13 | L620-622 | `tool_content = obs.render()`; `messages.append({"role": "tool", "tool_call_id": ..., "content": tool_content})`. |
| 14 | L630 | `_is_successful_submit(command, result, tool_content)`: ends the run on the submit marker. (ClmStream overrides this as its "after tool result" hook.) |
| 15 | L635-647 | A turn is free (does not consume a task step) only if the mirror changed, stdout and stderr are empty, and exit code is 0 (`ctx_turn_is_free`, L127-130). |

`ContextEnv.step` (`clm/clm_harness/context_env/env.py` L182-258) is the environment half of the turn:

| Lines | What happens |
|---|---|
| L191 | `rendered = await self.write_mirror(environment, messages)` (L113-118): `render_editable(messages, protect)` is written to a host temp file and uploaded to `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`. `messages` here does **not** contain the pending assistant message. |
| L195 | `result = await self.execute(command, environment)` (L109-110): `environment.exec(command=self.wrap(command), timeout_sec=...)`. `wrap` (L94-107) restores cwd and env from `/tmp/.bash_ctx_state/{cwd,env}`, runs the command, saves them again. |
| L201 | `read_back = await self.read_mirror(environment)` (L120-125): downloads the file to the host temp file; returns `None` on any failure. |
| L211-214 | If `read_back.strip() != rendered.strip()`: `_apply_edit(...)` (L260-315). |
| L215-229 | Else, if the command mentioned the mirror: a "NO change" note (non-zero exit, or the edit matched nothing). |
| L231-248 | Format stdout+stderr (`format_tool_result`, head/tail truncation at `observation_max_chars`), cap the newest output to the remaining budget (`budget.cap_newest_output`), build the readout `[context: ~N/M tokens]`. |
| L250-258 | Return `StepResult`; `render()` = stdout block + readout + edit note. |

`_apply_edit` (L260-315): `candidate = parse_back(read_back, messages[:protect])` (L269); token counts before and after; the gate (L273-280) rejects growth under `shrink`, or growth past the limit under `fit`; on accept `messages[:] = candidate` (L282), counters updated, and a receipt note is returned.

### Exact ordering

In-memory context (the authoritative state), within turn N:

1. harness notices for this iteration (finalize notice, budget nudge, rollback ledger) are appended **before** the model call;
2. model call N returns the assistant message (held as `pending`, not yet in the list);
3. the mirror is written from the list **without** assistant N;
4. the command runs; the model's edit, if any, modifies the file;
5. read-back; if accepted the whole list is replaced by the parsed file (`messages[:] = candidate`);
6. assistant message N is appended;
7. tool output N is appended (stdout/stderr, exit code, `[context: ...]` readout, edit receipt).

So the order is: **edit lands, then assistant message, then tool output**.

On-disk mirror file:

- It is written exactly once per bash turn, at step 3, immediately before the command.
- After the command the sandbox file is left as the model wrote it. It is not rewritten on reject, and not rewritten after steps 6-7.
- Assistant N and tool output N therefore first appear in the file at turn N+1's `write_mirror`, i.e. after LM call N+1 has already been made and just before command N+1 runs. They appear as two consecutive blocks (assistant, then tool), after whatever the edit left, followed by any notices injected at the top of iteration N+1.
- Consequence: the model can never edit its own current turn (its edit command, its thought, or that command's output). The earliest it can touch them is turn N+1. The ContextBench skills exploit this with a "cut everything since last turn's placeholder" idiom.
- Between turns the sandbox file is stale relative to the in-memory list.
- No-tool-call and `context_status` turns never touch the file.

Counters: `step` = task steps (free compaction turns do not advance it); `total_iters` = loop iterations (local variable); `self.n_lm_calls`; `self._snap_step` = 0-based index of the tagged snapshot files.

## 3. The context file

Path: `/tmp/.live_ctx/LIVE_CTX_MAIN.txt` inside the sandbox (`_CTX_DIR`, `_CTX_FILE` in `harness.py` L104-105; `context_env/paths.py`). Persistent-shell state lives in `/tmp/.bash_ctx_state/` (`cwd`, `env`). `Paths` reads the harness module globals lazily so the directory can be rebound per shard before the agent is constructed. A host-side staging copy is a `tempfile.mkstemp(prefix="live_ctx_mirror_", suffix=".txt")` file, deleted at the end of the run.

Format (`context_utils/context_string.py`):

- Only the editable region is rendered: messages from index `protect` onward. `protect` is 2 (system prompt, task) and becomes 3 after the first budget rollback, when the rollback ledger is pinned at index 2.
- One block per message: a header line `[[CTX_TURN <n> role=<role>]]`, then the turn text. Blocks are joined with one blank line (`render_editable`, L90-101). `<n>` is 1-based over the editable region and is display-only.
- Turn text (`rendered_text`, L63-87) = `reasoning_content` (if any), then `content`, then for each tool call `"<name> <arguments-json>"`, joined by newlines. So an assistant bash turn ends with a line like `bash {"command": "..."}`.
- Roles written are the raw message roles: `assistant`, `tool`, `user` (and `system` in principle).

Schematic example (my own illustration of the format):

```
[[CTX_TURN 1 role=assistant]]
<reasoning text, if the server returned reasoning_content>
THOUGHT: list the repo first.
bash {"command": "ls -la"}

[[CTX_TURN 2 role=tool]]
total 12
drwxr-xr-x 3 root root 4096 ...

(exit_code=0)
[context: ~812/29952 tokens]

[[CTX_TURN 3 role=user]]
CONTEXT BUDGET NUDGE: context is at ~25% of your 32000-token budget (8011 tokens). ...

[[CTX_TURN 4 role=assistant]]
THOUGHT: turn 2 is stale, collapse it.
bash {"command": "python3 - <<'PY'\n...\nPY"}

[[CTX_TURN 5 role=tool]]
(no output)

(exit_code=0)
[context: ~640/29952 tokens]
[LIVE_CTX_MAIN.txt: edit applied — context ~812->640 tokens, 4 turns]
```

The model never sees the headers or numbers in its prompt; they exist only in the file. The API messages are ordinary chat messages.

Role encoding and harness-injected text. There is no separate role for harness notices; they are user-role messages recognisable by prefix:

| Prefix | Origin |
|---|---|
| `CONTEXT BUDGET NUDGE: ` | tiered nudge at 25/50/75% (`budget.py` L363-398) |
| `CONTEXT BUDGET NUDGE (URGENT): ` | persistent nudge near the limit (L342-353) |
| `[SYSTEM NOTICE] You have reached your context budget` | final turn on overflow (L333-340) |
| `[SYSTEM NOTICE — CONTEXT LIMIT HIT (retry i/N)]` | rollback ledger, pinned in the protected prefix (L310-331) |
| `[SYSTEM NOTICE] FINAL TURN:` / `[SYSTEM NOTICE] Only k turns remain` | step/LM-call countdown (`harness.py` L725-746) |
| `(No tool call in your last turn.` | reminder after an empty turn (`harness.py` L591-592) |
| `SESSION RESUMED.` | resume notes (`utils/resume.py` L58-98) |

Inside tool messages the harness appends `(exit_code=N)`, `[context: ~N/M tokens]` and one of the `[LIVE_CTX_MAIN.txt: ...]` receipts (applied, applied-but-grew, still over, REJECTED, NO change).

"notes" role: none. `_VALID_ROLES = {system, user, assistant, tool}` (L42). On read-back every role except `assistant` becomes `user` (L138). The unit test asserts that a header with `role=notes` parses to a user message (`clm/tests/test_context_string.py` L53-66). The docstring calls stray text "a user note".

Parse-back (`parse_back`, L104-139) and validation:

- Header regex (L41): `^\[\[CTX_TURN\s+(\d+)\s+role=([A-Za-z]+)\]\]\s*$`, multiline. The number is ignored.
- No headers at all: the whole text becomes one user message.
- Text before the first header: becomes a user message.
- Unknown role: `user`. A damaged header is just body text of the previous block.
- Empty body: the turn is dropped. An empty file drops the whole editable history (and is accepted, because it shrinks).
- The protected prefix is re-pinned from the in-memory originals; nothing in the file can alter it.
- `_normalize` (L142-168) drops empty turns and merges consecutive same-role turns.
- Tool-call structure is not reconstructed. After any applied edit every editable message is `{"role": "assistant"|"user", "content": <text>}`.
- A line in any turn body that happens to match the header regex (for example tool output from `cat`-ing the mirror) will be parsed as a turn boundary on the next applied edit.

Malformed files: `parse_back` is total; it never raises and there is no retry or rollback for a malformed edit. The only checks are:

- The edit gate (`context_env/edit_gate.py`): default `fit` accepts an edit whose result fits the limit; `shrink` (used for BrowseComp-Plus) accepts only edits that reduce tokens. A rejected edit leaves `messages` untouched, increments `n_ctx_rejected`, and the model gets a `REJECTED` note. The file in the sandbox is not restored; it is simply overwritten at the next turn.
- If the file cannot be downloaded (deleted, unreadable), `read_mirror` returns `None`, which is treated as "no change".
- Change detection is `read_back.strip() != rendered.strip()`.

The separate "rollback" in this codebase is a budget mechanism, not an edit-validation mechanism: when the context exceeds `budget - reserve`, the newest turns are popped until `retry_edit_margin_tokens` are free, a ledger message listing the last five offending commands is pinned, and the model is told to compact (`budget.py` L171-200, L287-331; up to `max_num_retry_on_limit` times, default 50). Rolled-back turns are gone from the final trajectory.

Upstream change in flight: PR #13 replaces `parse_back` in this path with `reconcile_editable(read_back, messages, protect=...)`, keeps untouched messages structurally intact, rejects duplicate or ambiguous headers with a `ValueError` (context unchanged), and drops the `rendered` argument from `_apply_edit`. `messages[:] = candidate` stays. Open and unmerged at read time. PR #8 (open) would suppress verbatim echoes of the mirror in tool output.

## 4. Bash sandboxing

What the CLM harness itself does: nothing restrictive. Commands run through Harbor's `environment.exec(command=..., timeout_sec=...)` in the task's sandbox (Docker by default, Singularity mentioned), as whatever default user the environment uses. There is no path allow-list, no read-only mount, no filtering of the command. The module docstring's position is that because edits run in the sandbox VM rather than in-process, no further sandboxing is needed.

Readable and writable by the model's shell:

- `/tmp/.live_ctx/` including the mirror (intended).
- `/tmp/.bash_ctx_state/{cwd,env}`. `env` is sourced before every command, so the model can change its own future environment.
- `/tmp/harbor_skills/<skill>/` (uploaded skill directories, `chmod -R +x`), including API keys exported into the state `env` file by `SkillMount.install`.
- The task workdir and the rest of the container filesystem.
- Under Harbor's Docker environment, `/logs/agent`, `/logs/verifier`, `/logs/artifacts`. Harbor v0.16.1 `src/harbor/models/trial/paths.py` documents these as mounts of `trial_dir/agent`, `trial_dir/verifier`, `trial_dir/artifacts`, and `DockerEnvironment.capabilities` sets `mounted=True`. `ClmAgent.logs_dir` is the trial's `agent/` directory, so `context_snapshots/`, `messages.json` and `checkpoints.jsonl` are visible and writable to the model during the run. I confirmed the mount layout from Harbor's docstrings and capability flag; I did not trace the mount-list construction line by line, and other environment types may differ.

What is protected, and how:

- The system prompt and task (and, after a rollback, the ledger): not by filesystem permissions but because they are never rendered into the file and are re-pinned from host memory on every read-back.
- Anything that exists only in the harness process or on the host outside the mounted directories: the in-memory `messages`, the host temp mirror, and files written only in the `finally` block after the loop.

Keeping a harness-owned directory out of reach: yes, if it is host-side and not under a mounted path.

- Good: a host path outside `trial_dir/{agent,verifier,artifacts}`, for example `self.logs_dir.parent / "ctx_vcs"` (the trial root itself is not mounted, only those three subdirectories) or an entirely separate root keyed by trial name. All model commands go through `environment.exec`, so an unmounted host path is unreachable.
- Not good: `self.logs_dir` itself under Docker; any path inside the sandbox (the exec user is often root, so in-sandbox permissions are not a boundary).
- ContextBench uses the same principle for its op stream: it is read once, checked, and deleted from the container, then held host-side.

## 5. Subagents

Not implemented in the released harness. Evidence:

- `_REMOVED_KWARGS` (`harness.py` L111-124) lists the subagent and context-archive settings; passing one raises `ValueError`.
- No code creates, lists or deletes additional context files. `_CTX_FILE` is the only mirror path.

Vestiges that show the intended design:

- `context_env/env.py` L40: `_NOT_AN_EDIT = ("SUBCTX", "finished_subagents", "subagents")`. A command that mentions the context directory only through these path parts is not treated as a mirror-edit attempt.
- ATIF-CTX v1.1 (`agent_trajectory_format/models.py` L215-249, `builder.py` L142-189): `SubTrajectory` with `sub_id` such as `subctx_2_1` (slot 2, launch 1), and `SpawnLink` records whose `path` is described as the `SUBCTX_<slot>` brief on spawn and the `finished_subagents/...` directory on fold. `Trajectory.graph_edges()` emits `spawn` and `fold` edges. The exporter used by `ClmAgent` never opens a sub-trajectory.
- `utils/resume.py` resume note and the EdgeBench task template mention sub-agents and delegating in prose.

So the on-disk convention (per-slot `SUBCTX_<slot>` files in the context directory, results folded back from a `finished_subagents/` directory) can be inferred from names, but creation, deletion and result return are not in this repository. I did not guess further. The README points to two ports that may contain more (`@lolipopshock/pi-clm` for Pi, community `opencode-clm`); neither was read.

## 6. Logging, snapshots, checkpoints, history

All under the trial's agent log directory (`logs_dir` = `<trial_dir>/agent/`):

| File | Written by | Content |
|---|---|---|
| `context_snapshots/turn-NNNN.json` | `tk.record` (`utils/tokens.py` L153-179) via `_snap` (`harness.py` L389-392) | One per LM call, in call order, 0-based: `{step, tokens, token_method, n_messages, kind: "agent", messages: [...]}` = the exact request context. A last one has `kind: "final"`. |
| `trajectory.json` | `finally`, L654-656 | The final retained `messages` list only. Not a history. |
| `timing.json` | L657 | Per-step log: LLM and bash seconds, return code, `ctx_touched`, `ctx_synced`, first 200 chars of the command, nudge/rollback/final-turn events, free-turn markers. |
| `usage.json` | L658-694 | Totals: tokens, cost, `n_bash`, `n_ctx_syncs`, `n_ctx_syncs_real`, `n_ctx_grew`, `n_ctx_rejected`, `free_ctx_turns`, `n_nudges`, `n_retry_on_limit`, `n_turns_rolled_back`, `code_fingerprint`, and more. |
| `trajectory.ctx.json` | `export_ctx_trajectory` (`agent_trajectory_format/harness_export.py` L406-468) | ATIF-CTX v1.1: `segments`, each with a verbatim `input_context` and the steps appended on top; a new segment whenever a snapshot does not extend the previous one. Branch kind is `context_sync` for bash edits. Built after the run by diffing the snapshots. FLOPs/cost attached in `final_metrics.extra`. |
| `messages.json`, `checkpoints.jsonl`, `../artifacts/workspace/` | `Checkpointer` (`utils/resume.py` L207-328) | Only when `checkpoint_interval_s > 0` (EdgeBench uses 3600). Latest context plus a download of the sandbox workdir, swapped atomically; one JSONL line per attempt. Overwritten each time, so it is a latest-state checkpoint, not a history. |
| `resumed_from.json` | `ResumeState.write_manifest` (L446-464) | Only when `resume_from` is set. |
| `interactive_stream.json`, `clm_stream.json` | ContextBench adapter | Ops delivered, termination reason, skill hash. |

Details that matter for version control:

- Snapshot numbering quirk: an untagged `tk.record` at L518 uses the 1-based loop counter and the tagged `_snap` uses its own 0-based counter in the same directory, so tagged files overwrite untagged ones. Readers keep only `kind in (agent, final)`.
- A snapshot is a request. The reply to call k is visible only in snapshot k+1, unless a rollback removed it (the exporter then inserts a "discarded reply" stand-in).
- There is no per-edit record. `ContextEnv.step` builds an `edit_rec` dict (before/after/prefix tokens) but never returns or stores it.
- The raw file text before and after the model's edit is never persisted. Only the parsed message list survives, one LM call later.
- No `compaction_backup` folder, no git usage, no diff log, no undo. Text removed by an edit is recoverable only from an earlier snapshot.
- The maintainers acknowledge this gap in issue #6: CLM records a per-turn snapshot, and an explicit event log would answer what changed, when and why more cleanly.

## 7. Prompts, steering sentences, skills

Where they live:

- System prompt: `clm/clm_harness/clm_agent/prompts.yaml`, `system_template` (L5-58), with `{{context_budget}}` and `{{finish_instructions}}` (the latter from `utils/finish_policy.py` L31-35).
- Task presentation: `clm/clm_harness/task_templates/*.yaml`.
- Steering sentences: `utils/budget.py` (nudges L342-398, note contract L356-361, final turn L333-340, rollback L310-331); compaction hint in `harness.py` L284-289; finalize notice `harness.py` L725-746; edit receipts in `context_env/env.py` L217-229 and L296-314; rejection wording in `context_env/edit_gate.py` L67-73 (documented as frozen); truncation hint `prompts.yaml` L67-70.
- Skills mechanism: `utils/skills.py` (`SkillMount`). `skill_dirs` kwarg; each directory is uploaded to `/tmp/harbor_skills/<name>`, put on PATH, and its `SKILL.md` is appended to the system prompt. No `SKILL.md` ships in this repo.
- ContextBench method skills: in the external ContextBench repo, `clm_exp/skills/clm/{kv_store,log_triage,needle_retention,sudoku_sketchpad}.md`. `ClmStream` inserts them into the task instruction and refuses to start if the SHA does not match the paper's.
- ICL: `clm/clm_icl/proposer_prompt.md` is the system prompt for a proposer model that rewrites skills.

What the system prompt tells the model (paraphrase):

- Reply with a THOUGHT, then exactly one `bash` call.
- Goal is task success; extra turns are not penalised; the budget is stated and each result shows the current size.
- The conversation is mirrored to the file and refreshed before every command. Free context by editing it: replace stale regions (large outputs, dead ends, superseded notes) with a concise, specific summary, and compact as the transcript grows.
- An editing turn is free only if it applies a real edit and prints nothing.
- Locate text with code rather than retyping it: match a turn by its header, or a block by short unique first/last lines. A Python regex example collapses one turn in place.
- Rules: do not `cat` the file; keep the header of any turn you keep; emptying a turn drops it; the system/task prefix is protected.
- Cost model: an edit forces everything after it to be re-read. So batch (one large compaction rather than many small); do not compact a small early region above a long useful tail unless the limit is near; be generous in the summary because the tail is re-read anyway.

When to edit, per the nudges:

- 25%: informational, explicitly no action; make sure notes record what was tried.
- 50%: finish the unit of work in flight, then tidy once.
- 75%: compact settled spans now, but do not wipe (the text warns that edits keeping under a quarter of a region tend to be followed by redoing the work).
- Persistent (fixed 90%, or adaptive from recent output sizes): compact this turn and do nothing else.
- After a rollback: condense this turn and nothing else; the ledger lists the commands whose output overflowed.

What to write, per the "note contract" on the 50% and 75% tiers: copy facts forward from the replaced text, namely ruled-out candidates with reasons, the exact queries and commands already tried, values marked verified or unverified, and a next-step line.

ContextBench skills (paraphrase): handle each streamed block on the same turn it arrives with one Python heredoc chained to the ready marker with `&&`; anchor on sentinel text seen in the conversation, not on turn headers; offload the block to `/tmp/ctx_offload/` (kv, log) or delete filler (needle) or edit the board in place (sudoku); in the same edit cut the model's own previous command and receipt using last turn's placeholder; never `cat` or `grep` the mirror; treat the harness receipt as the only confirmation.

Agent-directed instructions found in the repo: only the product prompts above (addressed to the agent under test, or to the ICL proposer model). I found no AGENTS.md/CLAUDE.md-style file and no text addressed to a reading or coding assistant; a keyword scan of the files I did not read in full found none either. Nothing in them was followed.

## 8. Benchmarks

ContextBench: not in this repo. It lives at `RulinShao/ContextBench` (Apache-2.0) and on Hugging Face (`context-language-model/ContextBench`); 256 paper tasks under `tasks/`. This repo has only the adapter `clm/clm_contextbench/clm_stream.py` (`ClmStream(CBStreamMixin, ClmAgent)`), which hooks `run`, `_resume.replay` and `_is_successful_submit` rather than copying the loop.

Scoring (from the ContextBench README and grader file names `contextbench/graders/{kv,log,needle,sudoku}.py`):

| Family | Reward |
|---|---|
| `kv_store` | fraction of GETs answered with the right value |
| `log_triage` | fraction of count/lookup questions answered correctly |
| `needle_retention` | fraction of needle lines still present verbatim |
| `sudoku_sketchpad` | fraction of gold board versions the agent displayed |

- Rewards are read from the agent's own context, in order of preference: `context_snapshots/turn-*.json`, an ATIF `trajectory.json`, the final report. An answer counts once it appears in any snapshot.
- Budget wall: a run ends when the context about to be sent exceeds `budget - reserve` in o200k tokens (32768 - 2048 in the paper's settings). Termination reasons: `submit`, `stream_exhausted`, `budget_wall`, `timeout`, `max_steps`.
- Paper settings for CLM (`PAPER_KWARGS`): no nudges, no finalize notices, no rollback-retry, `fit` gate, 8192 max tokens.
- Implication for a VCS hook: the graders read `context_snapshots/`. Do not change what `tk.record` writes there.

BrowseComp-Plus and EdgeBench: only settings are included (`configs/bcp.yaml`, `configs/edgebench.yaml`, `task_templates/edgebench.yaml`, `open_problems.yaml`). No task data, corpus, search tools, judge or grader. Scoring is whatever the Harbor task's verifier writes (`result.json` or `verifier/reward.{json,txt}`); cost is USD from `usage.json` or prefix-cache-aware FLOPs from `trajectory.ctx.json`.

- BCP config: 28672-token budget, `shrink` gate, 500 steps, 60k-char observations, persistent nudge at 0.9, 6 rollback retries, FLOPs for Qwen3.6-27B. The repo does not describe the answer grader.
- EdgeBench config: 32000 budget, effectively unbounded steps, `finish_policy: open_ended`, hourly checkpoints. The template says the result is the best submission to an external judge (`edgebench-submit`), which is not in this repo.

## 9. Serving patch and RL code

Suffix Cache Reuse: present, in `suffix_cache_reuse/`.

- `sglang/`: for SGLang 0.5.16, applied as a start-up monkeypatch (`suffix_cache_reuse/overlay.py`, loaded in every SGLang process through `_site/sitecustomize.py`; launcher `serve.py`; settings `config.py`; `analysis/scr_report.py`; tests; `examples/serve_qwen36.sh`). No SGLang source is modified.
- `vllm/`: for vLLM 0.19.1 (v1 engine), as a scheduler subclass (`--scheduler-cls`) and a KV connector (`vllm_scr/{scheduler,planner,connector,compat,config,serve}.py`, `vllm-scr-serve`, `DESIGN.md`, CPU simulation tests).
- Mechanism: diff the new prompt against the session's previous prompt, relocate the K longest surviving spans (default 6) with RoPE re-rotation, prefill only new tokens; fork the recurrent state for linear-attention layers. Sessions are matched by content, no header needed.
- Relevant to "stripping reasoning": the README says chat templates for reasoning models drop earlier reasoning blocks, and SCR treats that as another edit. That stripping happens at the serving layer; the harness does not do it and does not see it. The vLLM version labels an edit cause in its log using the `<think>` token ids.
- Optional client fields: `extra_body={"rid": ...}` to join server and client logs (SGLang), `cache_salt` to isolate or disable.

RL/GRPO: training code is not present. `clm/clm_rl/` contains a README and two patches:

- `patches/0001-slime_bridge-dual-channel-advantage.patch`: adds a custom advantage function to NVIDIA-NeMo/ProRL-Agent-Server (task reward on all tokens plus an efficiency term only on tokens of turns whose sole action edits the mirror).
- `patches/0002-slime-forward-a_eff-and-role_masks.patch`: makes THUDM/slime forward `a_eff` and per-token role masks to the trainer.
- The README states that the two inputs the hook needs (`a_eff`, `role_mask`) are not produced by the patches, and gives the training configuration as a table (Qwen3.5-9B, GRPO with DAPO dynamic sampling, `w_eff = 0.25`).
- Useful overlap: a "context-management turn" for RL is exactly a turn whose only action edits the mirror, the same classification a VCS hook needs.

## 10. Recommendation: where to attach `on_context_event(step, actor, kind, cause, thought)`

Invariant the design rests on (verified by reading, not by running): `messages` is one list object for the whole run. It is created at `harness.py` L470 from `self._resume.replay(...)` and only ever mutated in place:

- `append` at L516, L588, L590, L599, L601, L618, L622;
- `extend` at L524;
- slice assignment `messages[:] = candidate` at `env.py` L282;
- `pop` in `budget.py` L300 and L306;
- `insert` at `harness.py` L441;
- one in-place dict mutation at `harness.py` L448 (ledger text on later rollbacks).

`ClmStream` already depends on this invariant (it keeps a reference from a wrapped `_resume.replay` and appends to it).

### Option A: no upstream edits (subclass, as ClmStream does). Four attachment points.

1. **Wrap `self._resume.replay` for the run and return an observed list** (a `list` subclass overriding `append`, `extend`, `insert`, `pop`, `__setitem__`, `__delitem__`). This single point sees:
   - (a) assistant message appended: `append` with role `assistant` (all three branches);
   - (c) tool output appended: `append` with role `tool`;
   - (d) injected reminders: `append`/`extend` with role `user` (finalize notice, nudges, final-turn notice, no-tool-call reminder, ContextBench ops), `pop` (rollback), `insert` (ledger), and the resume note at creation;
   - (b) the edit landing: slice assignment.
2. **Wrap `self._ctx.step`** (stable signature: `command, messages, environment=, pending=`). Before the call, stash `command` and `pending`, which supply `cause` and `thought` for the (b) event and for the (a)/(c) appends that follow. After the call, read `obs.ctx_changed`, `obs.notes` (applied, grew, rejected, no change), `obs.touched_ctx`, and the exit code. Emit rejected or no-op edit attempts here, since they do not mutate the list.
3. **Wrap `self._ctx.write_mirror` and `self._ctx.read_mirror`** to capture the raw file text before and after the command (`write_mirror` returns the rendered text; `read_mirror` returns the read-back text or `None`). This is the only way to version the actual file bytes; the harness discards them. Prefer these over wrapping `_apply_edit`, whose signature changes in PR #13.
4. **Wrap `self._budget.evaluate` and override `_note_rollback`**. `evaluate` returns `dec.action` and `dec.log` (`context_budget_nudge` tier or `persistent`, `budget_final_turn`, `budget_rollback_retry`, `budget_stop`), which is the `cause` for the next user-role append or the pops. `_note_rollback` is the only place the ledger dict is mutated in place, so fire a (d) event after calling the parent.

Field mapping:

- `step`: use `self.n_lm_calls` (instance attribute, incremented at L562), or `self._snap_step - 1`, which equals the index of `context_snapshots/turn-NNNN.json` for the current call. Either lets commits be joined to snapshots. The loop's own `step` and `total_iters` are locals and not reachable from a subclass; note that `step` does not advance on free compaction turns.
- `actor`: `model` for (a) and (b); `env` for (c); `harness` for (d).
- `kind`: for example `assistant_append`, `edit_applied`, `edit_rejected`, `edit_noop`, `tool_append`, `nudge`, `finalize_notice`, `final_turn`, `rollback`, `ledger`, `no_tool_reminder`, `resume`.
- `cause`: the bash command for (b) and (c) (plus exit code); `dec.log` or the notice type for (d).
- `thought`: `pending["content"]` (the prompt requires a THOUGHT section there) and `pending.get("reasoning_content")` when the server has a reasoning parser.

### Option B: patch upstream directly. Seven one-line call sites.

| Event | File and line |
|---|---|
| (a) assistant appended | `harness.py` after L618 (bash turn), after L588 (no tool call), after L599 (`context_status`) |
| (b) edit lands | `context_env/env.py` after L282 inside `_apply_edit` (accepted; raw `rendered`/`read_back` are in scope), and at L276-280 for a rejection; or `harness.py` right after L612 using `obs.ctx_changed` |
| (c) tool output appended | `harness.py` after L622 (and after L603 for `context_status`) |
| (d) reminders | `harness.py` after L516 (finalize), after L524 (nudge or final-turn; use `dec.log`), after L534 (rollback and ledger), after L593 (no-tool-call reminder) |

"Strips reasoning" has no dedicated site in this release. The places where the harness alters or drops model-produced content are:

- `env.py` L282: any applied edit flattens every editable message, folding `reasoning_content` and `tool_calls` into plain text and turning tool messages into user messages. The (b) event should record this as part of the edit's effect, for example by diffing structured before and after.
- `harness.py` L146: a multi-tool-call reply is truncated to its first call before it is appended.
- `harness.py` L754-763: Claude-only, request-time conversion of a trailing assistant turn to a user block. Not persisted.
- `env.py` L156-170 and `budget.py` L400-412: tool output is head/tail truncated before it is appended.
- Server-side chat-template reasoning stripping is outside the harness and cannot be hooked here.

### Cautions

- Line numbers are for commit 4831982 and will move. PR #13 touches `harness.py`, `env.py`, `context_string.py` and `prompts.yaml`. Option A binds to behaviour rather than lines and survives that PR as written (the slice assignment stays; `_apply_edit` loses its `rendered` parameter).
- Store the VCS data on the host outside `trial_dir/{agent,verifier,artifacts}` (section 4).
- Do not alter `context_snapshots/`; ContextBench grades from it and the trajectory exporter and FLOPs accounting diff it.
- A commit per event should capture both the structured message list and the rendered text. `render_editable(messages, protect)` is a pure function and can be called at any event to produce a file-shaped view without touching the sandbox.
- The sandbox file is stale between turns; if the VCS mirrors "the file", take the text from `write_mirror`/`read_mirror`, not by reading the sandbox at arbitrary times.
- If the list wrapper is used, slices and concatenations return plain lists; that is fine because the harness only mutates the original object.
- None of this was executed. Treat it as a design derived from reading.

## Appendix: related upstream discussion

- Issue #11 (open): edits rewrite the full editable history and break tool-call and reasoning semantics. Maintainer reply points to PR #13.
- PR #13 (open): structure-preserving reconciliation, 19 new tests.
- PR #8 (open): suppress verbatim mirror echoes in tool output.
- Issue #6 (open): an external runtime with an append-only event log of context transitions; maintainer says inspectable, reproducible edits are a direction they care about and that CLM today has only per-turn snapshots.
- Issue #12 (open): the system prompt's cost guidance assumes prefix caching, not suffix cache reuse.
- PR #7 (open): SCR planning fix for middle-only insertions and deletions. PR #9 (open): dependency bump for the vLLM SCR package.
