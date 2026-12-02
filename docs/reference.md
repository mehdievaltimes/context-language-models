# Reference

Detail behind the [README](../README.md). Statements about the reference harness refer to commit `4831982`.

## Guarantees

- **Nothing is hidden from a snapshot.** Files are hashed raw. `.gitignore`, `.gitattributes` and a nested `.git` are recorded as ordinary files. Symlinks are recorded, not followed. FIFOs and devices are skipped and listed.
- **The model cannot forge a record.** Its reasoning is stored as a string inside `event.json`, which the harness writes.
- **A branch only moves forward.** Each commit is a compare-and-swap on the branch head. `verify(expect=<saved head>)` detects a rewind or a foreign commit.

## Record

The store is written to a `ctxvc/` folder beside the trial's agent log folder (`ctxvc_dir=...` overrides). It must be on the host and not mounted into the sandbox.

Each commit holds three files:

| File | Contents |
|---|---|
| `LIVE_CTX_MAIN.txt` | The editable context as the model sees it |
| `PINNED.txt` | System prompt, task, rollback ledger |
| `messages.json` | The exact message list |

A model edit is two commits. `model/edit` is the file as the model left it. `harness/apply` or `harness/reject` is what the harness made of it. The split shows that on any accepted edit, upstream's parser turns every tool turn into a user turn.

In Python, pass `line_roles=ctx_turn_roles` to `rewritten_observations` and `carried_observations`.

## Recall (`ctxvc_recall=true`)

Everything removed from the context, by the model's edits or by a rollback, is copied to `/tmp/.ctx_removed/` in the sandbox: one `step-NNNN.txt` per turn plus `LOG.txt`. A paragraph in the system prompt says it is there.

- It holds only what was removed, including the original of a rewritten line.
- `LOG.txt` gives the step, who removed the text, and why. For the model's own edits the reason is its reasoning from that turn.
- The receipt the harness prints after an edit names the file the removed text went to.
- Lines are capped at 400 characters, so a search returns little besides the match.
- The copy is rebuilt from the host history. The model can damage its copy but not the record.
- A command that names the folder is flagged (`cause.recall`), so recall use is a query.

### Lookup command (`ctxvc_lookup=true`, needs `ctxvc_recall`)

`lookup.py` is put beside the copy, and the system prompt describes it in place of the `grep` recipe. It uses only the standard library and reads the copy, so it works in any container with `python3`. It writes nothing.

```
python3 /tmp/.ctx_removed/lookup.py find PATTERN [-i] [-n N] [--given] [-c CHARS]
python3 /tmp/.ctx_removed/lookup.py show STEP [FROM:TO] [-c CHARS]
python3 /tmp/.ctx_removed/lookup.py log [-c CHARS]
```

- **`find`** matches a regular expression (a pattern that is not one is searched literally) against every removed line. Each match prints as `step-0021.txt:38  given  <line>`. `given` means the line sat in a task or tool-output turn, `wrote` that it sat in a turn the model wrote. Given lines come first, repeats are shown once, and `--given` leaves the model's own statements out. A search that finds nothing says how many lines it searched and that the text may still be in the context or in a file.
- **`show`** prints a removed turn, or lines `FROM:TO` of it, as raw text so it can be redirected into a file. Notices go to stderr.
- **`log`** is `LOG.txt` with each reason cut to 100 characters.
- **Output is capped** at 1,600 characters (`-c` changes it) and each line at 240, with a note saying what was left out. The cap exists because what a command prints counts against the context: in one recorded run a search printed 4,600 characters and a rollback dropped the turn.
- **Restoring is printing.** The text arrives at the end of the context as a new observation, so the context before it, and its cache, are untouched.
- **Record:** a command that runs it is flagged `cause.lookup` as well as `cause.recall`.

Over the recorded runs (no model), `find '^SET K… ='` returned the exact delivered line, checksum included, for all ten lost keys of seeds 42, 43 and 44, in 216 to 222 characters each (438 for K00118, whose line the model had also typed into a command, marked `wrote`). Whether Qwen calls it unprompted is not yet measured.

## Disk (`ctxvc_disk=true`)

After every command the sandbox is scanned for files that changed, and the commit carries them under `disk/`.

- **Recorded:** every file created, written, renamed or deleted since the task's setup. Pass a colon-separated list of folders instead of `true` to watch only those.
- **Left out:** `/proc`, `/sys`, `/dev`, Harbor's `/logs`, the three files Docker rewrites when it attaches a network, and the harness's own folders.
- **Cost:** one extra command per turn, 0.13 s on average in the one real run.
- **Footprint:** a folder `/tmp/.ctx_disk` holding one empty file. The model can see it.
- **Failures:** a scan that cannot run is counted as a gap and named in the next commit's `extra["disk"]`. Files too large to store are named there too.
- **Trust:** the scan uses the sandbox's own `find` and `tar`, so a model that replaced them could hide a write. It cannot change what is already recorded.

To add the files to a run recorded without them:

```bash
scripts/backfill_disk.sh runs/trials/<trial>
```

It starts a fresh container, re-runs the recorded commands with no model, scans after each, and writes branch `disk/main` in the same store. Each re-run command records whether its output matched the original's.

## Memory check (`ctxvc_check=guard` or `note`, needs `ctxvc_disk`)

When an edit removes data the task stream delivered, each removed line is looked up in the files the run has written ([custody.py](../ctxvc/custody.py)).

- **Task data:** a line of a task message holding an identifier (four or more letters or digits, at least one a digit) that occurs in no other line of task input so far, such as a key or a value's checksum. Batch markers, instructions and prose are not task data.
- **Lost:** some line of the context held it before the edit and none does after. A copy the model made counts as in the context.
- **Held:** a line of text holds a task line if it has all of its identifiers and all but at most one in ten (at least one) of its other words, in any order and format. `K00001=ember fathom` holds `SET K00001 = ember fathom`; `K00001=...#06024fe6` does not.
- **Saved:** a line of a file the run wrote holds it. A file written by the same command counts. Binary files are skipped.
- **`guard`:** an edit that would lose a line saved nowhere is handed to the harness as no change. The model is told how many lines are missing and shown one. **`note`:** the edit is applied and its receipt says how many lost lines are in files and how many are in no file.
- **Record:** the `harness/apply` or `harness/reject` commit carries `cause.check` with the counts and whether the edit was refused.
- A short paragraph in the system prompt describes the rule.

Replayed over the applied edits of the four recorded key-value runs (no model), the check finds exactly the losses in the hand-built custody tables: whole batches, 100 lines in seed 44, 120 in seed 42, 20 in seed 43 and 100 in the disk-recorded seed-44 run. The guard would have refused 14 of the 23 applied edits and let through the 9 that removed only saved data. It does not gate rollbacks: in the one live run the model ignored the refusals, and rollbacks dropped the unsaved batches instead ([results.md](results.md#9-memory-guard-a-check-on-every-edit-replayed-and-run-once)).

## Storage check (`ctxvc_manifest=true`, needs `ctxvc_disk`)

The model keeps its own account of what it has saved, in its notes, and that account is often wrong (results, sections 6, 8 and 11, and section 12's seed 43). The memory check speaks only when an edit removes data. The storage check gives the account itself, from the disk record and the context, whenever it changes ([custody.py](../ctxvc/custody.py), `Custody.manifest`).

- **What it counts:** the task data of the memory check, and when the task delivers it in blocks (`<<<NAME id BEGIN ...>>>` to `<<<NAME id END>>>`), only the lines inside a block, so an example in the instructions is not counted. A line is in a file, or in the context, if some line there holds it, by the same rule.
- **When:** after a command that changes those counts (a write, a deletion, an applied edit), a line is added to that command's output. Nothing is added when nothing changed.
- **What it says:** how many lines of task data have arrived, how many the files hold and which files, how many the context holds, and how many are in neither, by block. For the command in section 12's seed 43 that saved batch 8 and cut batch 7 with it, rebuilt from the record (the files inferred from the commands):

  ```
  [storage check: of the 180 lines of task data so far, your files hold 160 (/tmp/ctx_offload/log-0000.log: block 0000; /tmp/ctx_offload/log-0001.log: block 0001; /tmp/ctx_offload/log-0002.log: block 0002; and 5 more files); your context holds 0; 20 are in no file and not in your context (block 0007).]
  ```

  The model's reasoning at that point said the batch had been offloaded to disk.
- **Record:** the command's `model/exec` or `model/edit` commit carries `cause.manifest`, the counts and whether the line was shown.
- **Cost:** about 80 tokens each time it is shown. A short paragraph in the system prompt describes it.
- **Run with Qwen** on the key-value task, five runs per seed (results section 13): with the line 19 of 90, without it 34 of 90. The line was accurate and the model did not act on it, and runs with it were cut short more often.

## Lookup hint (`ctxvc_hint=pointer` or `quote`, needs `ctxvc_recall`)

The same record, used at read time. After a command that names a task identifier (a key, say) whose output does not show it, the harness says where the task line naming it is now, if the context no longer holds it.

- **In a file the run wrote** (needs `ctxvc_disk`): the file and line number.
- **Only in the removed copy:** the step it left the context, what removed it, and the `sed -n 'Np' <file>` command that prints exactly that line (`pointer`), or the line itself (`quote`).
- **Skipped:** commands that wrote a file (storing, not looking up), commands that edited or named the context file, and identifiers the output shows. At most three hints per command.
- **Record:** the command's commit carries `cause.hint` with each identifier and where it pointed.

Replayed over the five recorded seed-42, 43 and 44 runs, it fires on 27 commands (34 identifiers before the cap of three per command). Each lookup that came back empty in seed 44 gets a hint (K00134 three times, K00004, K00121, K00029, K00075), each pointing to the exact line in the removed copy. In seed 43 it points to the file line the model's search missed because of a format change (K00118).

## Git history (`ctxvc_git=true`)

Every version of the editable context is also a commit of a second git repository, copied into the sandbox as a bare repository at `/tmp/.ctx_history.git`. A paragraph in the system prompt says how to search it with ordinary git. It does not need recall, and the two can be combined.

- **One commit per change** to the editable context. Each holds one file, `context.txt`: the context as the model saw it, with every line shown as in the removed copy (a command one line per line, lines capped at 400 characters). A state that repeats the previous one is not committed, nor is the raw file of an edit; the harness's verdict on it is.
- **Commit messages** give the step and what made the change: `step 21: your edit (20 lines removed)` with the model's reason in the body, `step 16: rollback at the context limit (the harness dropped the newest turns) (22 lines removed)`, `step 9: new task input`, `step 9: your turn: <command>`, `step 9: output of: <command>`, `step 9: harness notice: ...`.
- **The prompt's recipes:** `git -C <dir> log -p -S 'TEXT' | grep -m3 'TEXT'` prints the lines holding TEXT as they entered (`+`) or left (`-`) the context, newest first; `git log --oneline -S 'TEXT'` lists those commits and `git show COMMIT~1:context.txt | grep -m3 'TEXT'` prints the text as it was before one of them; `git log --oneline -10` lists the latest changes. It tells the model never to print a whole version.
- **Rewind.** The last paragraph tells the model to go back by writing a version over its context file: `git -C <dir> show COMMIT:context.txt > <context file>`. The harness applies that like any other edit, so it is recorded as one (with `cause.history`), and what arrived after that version is gone from the context but stays in the history. The version comes back as the history shows it: a tool call one line per line, lines over 400 characters wrapped. The edit must be allowed to grow the context, so the budget settings decide whether a rewind is accepted.
- **Derived, not the record.** It is rebuilt from the host history before each command, so it covers everything up to that turn and, at a fork, the turns before the fork. The model can damage its copy but not the record. Each turn's new git objects go into the sandbox as one tar file, unpacked in place.
- **Needs git in the task image.** `python:3.12-slim` has none. `scripts/make_git_image.sh` builds `ctxvc-git:3.12-slim` (that image plus git), and `IMAGE=ctxvc-git:3.12-slim scripts/make_pilot_tasks.sh` packages tasks that use it; nothing else in the task changes. The agent checks for git at setup and stops before any model call if it is missing. Run every arm being compared on the same image.
- **Record:** a command that names the repository is flagged `cause.history`. At a fork, switching it on or off is recorded as `cause.history` on the `researcher/intervene` commit, and a rebuild gives the re-run commands the repository as it stood when they first ran.
- **A search can find the model's own searches.** A command that searched for TEXT, and its output, are in the context and so in later commits, so `log -S 'TEXT'` lists them too.
- **The lookup command** (`ctxvc_lookup=true` with `ctxvc_git=true`). `lookup.py` sits in the repository, and the system prompt describes `python3 <dir>/lookup.py` in place of the git recipes. `find PATTERN` prints the lines the task gave, each once: `data` for a line inside a block of task data (between a `<<<NAME id BEGIN ...>>>` line and its `END` line), `task` for other task input such as a question, with the step it arrived at and whether it is still in the context. `--all` adds command outputs (`output`), the model's own turns (`you`) and harness notices (`harness`). `count PATTERN` prints how many lines of task data match, each once, so the questions, the output of the model's searches and its notes are never counted. It reads the repository with `git log -p` and changes nothing. The record flags each use as `cause.lookup`.

**Method text.** Two files in `ctxvc/skills/` are appended to a task's instruction the way the paper's method skills are (`scripts/make_pilot_tasks.sh` and `scripts/make_logtriage_tasks.sh` take `METHOD=<file>`). `kv_store_git.md` is the paper's key-value skill with the offload copy removed: the model cuts each batch out of its context and gets a line back with `git log -p -S`. `generic_git.md` names no task: a generic cut command anchored on a block's first and last lines, and two recipes over the history (the lines that contained some text, and a count of lines across everything the model was given). Each has a scripted-model test that runs its commands as written. `generic_git_lookup.md` is `generic_git.md` with those two recipes replaced by `lookup.py find` and `lookup.py count`, for runs with `ctxvc_lookup=true`; `generic_git_edit.md` is `generic_git.md` with its cut snippet replaced by `ctx.py cut` (see Editing commands), for runs with `ctxvc_edit=true`; `generic_git_lookup_edit.md` makes both changes, for runs with both options, and `generic_git_lookup_edit_answer.md` adds one paragraph to it: answer before moving on, and never write an old version of `context.txt` over the context file. None of these has a scripted-model test of its own yet; `tests/test_clm_agent.py` runs the two commands, alone and together.

**Log-triage experiment.** `scripts/make_logtriage_tasks.sh` packages 12 batches of 20 log lines and 6 questions (3 lookups, 3 counts), at a 10,240-token window because the model server's context is 12,288. Three arms differ only in method text: none, the paper's `log_triage.md` (offload to disk), and `generic_git.md` with `ctxvc_git=true`. Four more were run on a second machine (results section 13): `generic_git_lookup.md` with `ctxvc_git=true ctxvc_lookup=true` (search by command), `generic_git_edit.md` with `ctxvc_git=true ctxvc_edit=true` (cut by command), `generic_git_lookup_edit.md` with all three options (both), and `generic_git_lookup_edit_answer.md` with the same three (both, told to answer before moving on). The paper arm and the no-method arm ran there too, five times per seed, with `ctxvc_disk=true` so their files can be checked at every commit. Run each with `PREFIX=lt BUDGET=10240 TASKS=runs/lt-<arm>/tasks scripts/run_pilot.sh <seed> <model> <name> [options]`.

With a scripted model (no real model), on the seed-44 pilot stream with every batch dropped unsaved, the first recipe printed the exact delivered line for all six lookups, in 428 to 440 characters each, and the run's history repository came to 114 KiB. Whether Qwen uses it is not measured.

## Editing commands (`ctxvc_edit=true`)

The method texts have the model cut each block with a python snippet it types itself, and the record shows it getting that wrong: in results section 12 it rewrote the git method's cut in two of three seeds, so its own turns piled up and seed 44 went over the limit; the paper's method failed twice in seed 42 on a wrong `prev`; in section 8 a malformed here-document wrote nothing. `ctx.py` ([ctx_tool.py](../ctxvc/ctx_tool.py)) makes the same edit by name.

- **Where:** `.ctx_tools/ctx.py` beside the harness's context folder (`/tmp/.ctx_tools/ctx.py` with the reference harness), uploaded before the first command and described in the system prompt.
- **`cut [BLOCK] [--only]`:** cuts the block (the oldest one in the context if none is named; a block runs from `<<<NAME id BEGIN ...>>>` to its `END` line) and leaves the line `[block ID cut]`. It also cuts everything since the last such line, as the git method's snippet does: the model's previous command, the harness's note and the marker turn. `--only` cuts just the block.
- **`save [BLOCK] [--to FILE] [--only]`:** writes the block to a file (`/tmp/ctx_saved/block-ID.txt` by default), reads it back, and only then cuts it, leaving `[block ID saved to FILE]`. A file that holds something else is not written over.
- **`list`:** the blocks in the context, and how many were cut or saved before.
- **A failure changes nothing:** no such block, or a file that does not read back as written, exits 1 with a message, so `... && echo READY_FOR_NEXT_OP` does not move on.
- **An ordinary edit:** the command rewrites the mirror, and the harness applies it as it applies any edit. The memory check and the storage check see it as usual. The record flags the command `cause.edit_tool`.
- **Method text:** `generic_git_edit.md` is `generic_git.md` with its cut snippet replaced by `python3 /tmp/.ctx_tools/ctx.py cut && echo READY_FOR_NEXT_OP`.
- Tested by running the command on mirror files laid out as the harness renders them (`tests/test_ctx_tool.py`). Run with Qwen on log triage, five runs per seed (results section 13): none of its 181 cuts broke, where the cut the model typed broke in 5 of 30 runs, and the arm scored 80 of 90 against the git method's 60. With the lookup command as well, 84 of 90, every answer found.

## Replay

```bash
harbor trial start ... -a ctxvc.clm:VersionedClmAgent --agent-kwarg ctxvc_dir=<original trial>/ctxvc --agent-kwarg ctxvc_fork=<commit> --agent-kwarg ctxvc_name=<label>
```

The run resumes from the end of that commit's turn on branch `cf/<label>/<i>`. Give it the original's `max_steps`, `lm_call_cap` and budget settings. What the original had used is subtracted.

| `ctxvc_intervention` | Effect at the fork |
|---|---|
| (none) | Resample: the same state, a fresh continuation. The baseline arm. |
| `revert` | Undo the edit made in that turn |
| `fold` | Apply only the parser's role change. No words change. |
| `receipt` | Add the pointer to the removed-text file to that turn's edit receipt. Needs recall. |
| `drop:<regex>` | Delete matching text from the editable messages |
| `module:function` | Use the list returned by `function(messages, protect)` |

Recall can be switched on or off at a fork. The change is recorded as a `researcher/intervene` commit. Two forks from one commit, with and without recall, are the paired test of whether recall repairs a loss. `scripts/fork_pairs.sh` runs them.

What a replay restores:

| Part | How |
|---|---|
| Context | The exact message list and the rollback ledger |
| Harness | Budget-controller state and the remaining step and model-call allowances |
| Sandbox | Every recorded command is re-run in order in a fresh container. A `harness/restore` commit reports `outputs_matched` and, with disk recording, `files_matched`. |
| Task stream (ContextBench) | Advanced to the operation the original had reached |

Anything outside the context and the sandbox, such as a service or random-number state, is not restored. Check `outputs_matched` before trusting a replay.

## What has been run

- **Scripted model, upstream loop unmodified:** recording, recall, replay, disk and the git history (`tests/test_clm_agent.py`). The state committed before every model call equals upstream's per-call snapshot. The final commit equals its `trajectory.json`. Step counts equal its timing log.
- **Real model in Docker (Qwen3.5-9B, 8K budget):** recording, recall, forks, disk backfill of three runs, and one run with disk recording from the start. All histories verify. Numbers are in [results.md](results.md).
- **Not run with a real model:** `revert`, `fold`, `drop`, the git history, a hosted API, a GPU server.
- **Not confirmed:** that Harbor mounts only a trial's `agent/`, `verifier/` and `artifacts/` folders into the container. The store sits in a sibling `ctxvc/` folder.

## Local setup (Apple silicon Mac, 16 GB)

These folders are not in the repository:

| Folder | Contents |
|---|---|
| `third_party/context-language-models/` | [The reference harness](https://github.com/facebookresearch/context-language-models) at `4831982` |
| `third_party/ContextBench/` | [The benchmark](https://github.com/RulinShao/ContextBench) at `fb533c1` |
| `.venv/` | Python 3.13 with Harbor 0.16.1 and litellm |
| `models/qwen3.5-9b/` | `Qwen3.5-9B-Q4_K_M.gguf`, served by llama.cpp |
| `runs/` | Trial folders and history stores |

Docker runs in a Colima VM (2 CPUs, 2 GB): `colima start`, `colima stop`. `scripts/env.sh` sets the paths and a project-local Docker config.

Serve the model:

```bash
scripts/serve_local.sh
```

Run a trial in a second terminal:

```bash
scripts/run_trial.sh runs/pilot/tasks/kv-R180-seed42 openai/qwen3.5-9b --agent-kwarg api_base=http://127.0.0.1:8008/v1 --agent-kwarg context_budget_tokens=8192 --agent-kwarg context_budget_reserve_tokens=1024 --agent-kwarg max_tokens=2048
```

16 GB limits the local model to a budget of about 8K to 12K tokens, so the paper's 32K tasks do not fit. Build smaller ones with the benchmark's own generator:

```bash
. scripts/env.sh && python -m contextbench.cli generate --budget 8192 --reserve 1024 --family kv_store --seed 42 --knob records=180 --knob records_per_chunk=20 --knob queries=6 --out-dir runs/pilot/instances/kv-R180 --receipt
```

```bash
. scripts/env.sh && python -m contextbench.cli package --budget 8192 --reserve 1024 --instance-dir runs/pilot/instances/kv-R180 --out-dir runs/pilot/tasks --name kv-R180-seed42
```

Measured speed: about 170 tokens per second reading and 15 per second writing.

For a hosted model, export the provider's key in your own shell and pass `<provider>/<model-id>` as the model. No budget flags are needed, because the agent defaults to the paper's 32,768-token settings. This route has not been run.

## Server setup (Linux, NVIDIA GPU)

Follow these in order. Step 1 was checked on a fresh clone on the Mac (Python 3.14.7, where the pilots used 3.13.7), and the commands in step 5 were run on the Mac pilots' histories. Steps 2, 3, 4 and 6 were not run: vLLM, the server flags and a trial on the server are untested, and `run_pilot.sh` was only checked for syntax and its missing-task guard. Treat the first server trial as the check that the pipeline works there.

**Needs:** Linux, Docker with Compose that your user can run without `sudo`, an NVIDIA driver with CUDA, Python 3.13 if you can get it, and about 20 GB of GPU memory for Qwen3.5-9B or about 60 GB (one 80 GB card, or `TP=2`) for Qwen3.6-27B. The GPU sizes are arithmetic on the weights, not measured.

1. **Clone and set up.**
   ```bash
   git clone <this repository> ctxvc && cd ctxvc
   scripts/setup_server.sh                      # .venv from requirements.txt; upstream clones at the pinned commits
   . scripts/env.sh && python -m unittest discover -s tests -t .      # 121 tests, 1 to 3 minutes
   scripts/make_pilot_tasks.sh                  # kv-R180 seeds 42-44, identical to the pilots' tasks
   ```
2. **Install vLLM in its own environment** (it pins CUDA packages that would clash with Harbor's): `python3 -m venv ~/vllm-env && ~/vllm-env/bin/pip install vllm`.
3. **Serve the model**, in a second terminal. The window must hold the context budget plus `max_tokens`. For the 8K pilot tasks that is 8,192 + 2,048, so 12,288:
   ```bash
   PATH=~/vllm-env/bin:$PATH scripts/serve_vllm.sh Qwen/Qwen3.5-9B 12288 qwen3.5-9b
   curl -s http://127.0.0.1:8008/v1/models      # lists qwen3.5-9b when it is ready
   ```
   `serve_vllm.sh` is the reference harness README's `vllm serve` command (tool calling on, `qwen3_coder` parser, `qwen3` reasoning parser) with the port and `TP` settable. The README gives it for Qwen3.6-27B; both model names exist on Hugging Face, but the flags have not been run against Qwen3.5-9B.
4. **Smoke test: repeat a Mac pilot.** Seed 44 with the hint is the run that scored 5 of 6 on the Mac ([results.md](results.md#10-lookup-hint-the-history-says-where-a-missing-key-went)):
   ```bash
   scripts/run_pilot.sh 44 openai/qwen3.5-9b smoke-hint \
       --agent-kwarg ctxvc_recall=true --agent-kwarg ctxvc_disk=true --agent-kwarg ctxvc_hint=pointer
   ```
   `run_pilot.sh` fixes the Mac pilots' harness settings (8,192-token budget, 1,024 reserve, `max_tokens=2048`, reminders on, 6 rollbacks, 60 model calls) and takes the ctxvc arm as extra options. Docker builds the task image on the first run. `OBS_CHARS=<n>` sets upstream's own output limit, `observation_max_chars` (10,000 when unset): a command output longer than n characters is cut to its first and last n/2 characters.
5. **Read what happened.**
   ```bash
   python -m ctxvc verify runs/trials/smoke-hint/ctxvc/history.git      # the record is intact
   python -m ctxvc log    runs/trials/smoke-hint/ctxvc/history.git      # every event
   cat runs/trials/smoke-hint/result.json                               # the score
   ```
   A model that is faster and bigger than the Mac's 4-bit 9B will not give the same numbers; what has to match is that the history verifies and its counts agree with the harness's own logs.
6. **The runs that were deferred to the server.** Each is `run_pilot.sh <seed> openai/<served name> <trial-name> <arm options>`:
   - the hint repeats on seeds 42 and 43 (`ctxvc_recall=true ctxvc_disk=true ctxvc_hint=pointer`), and without the hint for comparison;
   - a smaller output limit, against the same arm without it: `OBS_CHARS=2000 scripts/run_pilot.sh ...`. Upstream already trims the newest output to the room left under the limit, so a smaller limit works by keeping the context smaller between rollbacks. `python3 examples/funnel.py` counts each run's rollbacks by what arrived just before them; in the recorded runs, 12 of 33 came right after an output of more than 2,000 characters. Run on a desktop GPU on seed 44 (results section 13), it scored 6 of 30, against 18 of 30 without it;
   - the lookup command, to see whether the model calls it unprompted (`ctxvc_recall=true ctxvc_lookup=true`; the record flags each use as `cause.lookup`);
   - the git history (`ctxvc_git=true`), against the hint and lookup arms and no arm, all on the same git-image tasks: `scripts/make_git_image.sh`, then `OUT=runs/pilot-git IMAGE=ctxvc-git:3.12-slim scripts/make_pilot_tasks.sh`, then `TASKS=runs/pilot-git/tasks scripts/run_pilot.sh <seed> openai/qwen3.5-9b <trial-name> --agent-kwarg ctxvc_git=true` (the record flags each use as `cause.history`);
   - Qwen3.6-27B: serve it with `scripts/serve_vllm.sh` and no arguments, and pass `openai/qwen36-27b`. At the paper's 32K budget use the benchmark's own tasks (`third_party/ContextBench/tasks/kv-store-R1000-seed42` and the others there) with `scripts/run_trial.sh`, not the 8K pilot tasks, and size the window at 65,536.

**Forks from the pilot runs** need the original history, which is not in the repository. Copy `runs/trials/<trial>/ctxvc/` (20 MB for seed 44) to the same path on the server, for example with `rsync -a`, and use the fork options in the README's table of agent kwargs. A fresh repeat needs nothing from `runs/`.

**Pins.** `requirements.txt` is the Mac environment frozen (Python 3.13.7, Harbor 0.16.1, litellm 1.109.1). The upstream commits are in `scripts/setup_server.sh`. `scripts/env.sh` uses the Colima socket only if it exists, so a native Docker is left as it is.

## The built-in testbed

`ctxvc.harness` is a small testbed, not a reimplementation of the reference harness.

| | Reference harness | `ctxvc.harness` |
|---|---|---|
| Context file | Plain text, a `[[CTX_TURN n role=r]]` header per message | One JSON message per line |
| System prompt and task | Pinned outside the file | Inside the file, so editable |
| When the edit applies | Before this turn's assistant message and tool output are added | After the assistant message, before the tool output |
| Unreadable edit | Tolerant parse never fails | Recorded, then rolled back |
| Size gate | `fit` / `shrink` | None |
| History | A snapshot per model call | A commit per event, outside the model's reach |
