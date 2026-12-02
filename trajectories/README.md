# Trajectories of the git-history runs

The two runs of [docs/results.md](../docs/results.md#11-does-the-model-use-a-git-history-of-its-own-context), section 11. Qwen3.5-9B (4-bit, llama.cpp), key-value task with 180 records and 6 lookups, seed 44, 8,192-token budget, `ctxvc_git=true`.

| Folder | Arm | Score |
|---|---|---|
| `git-44/` | Told only: a paragraph in the system prompt | 0.00 (0 of 6) |
| `git-method-44/` | Told how: plus the method text `ctxvc/skills/kv_store_git.md` | 0.83 (5 of 6) |

The nine runs of [section 12](../docs/results.md#12-the-same-comparison-on-a-second-task-log-triage): the log-triage task (240 log lines, 6 questions), seeds 42, 43 and 44, 10,240-token budget. Folders are named `lt-<arm>-<seed>`.

| Arm | Seed 42 | Seed 43 | Seed 44 |
|---|---|---|---|
| `lt-none-*`: no method text | 1 of 6 | 2 of 6 | 0 of 6 |
| `lt-paper-*`: the paper's method text `log_triage.md` | 5 of 6 | 4 of 6 | 6 of 6 |
| `lt-git-*`: `ctxvc/skills/generic_git.md` with `ctxvc_git=true` | 3 of 6 | 3 of 6 | 1 of 6 |
| `lt-gitfix-*`: the same, with the corrected count command | 4 of 6 | 0 of 6 (all six found, none printed in the required form) | 6 of 6 |

The 125 runs of [section 13](../docs/results.md#13-the-new-options-on-a-second-machine-five-runs-per-arm-and-seed) are in `rtx3070/`: the same tasks on a desktop GPU, each arm and seed run five times. Folders are named `<arm>-<seed>` for round 1 and `<arm>-r<round>-<seed>` for rounds 2 to 5: `lt-gitfix`, `lt-gitlookup` (`ctxvc_lookup=true`), `lt-gitedit` (`ctxvc_edit=true`), `lt-gitlookupedit` (both) `lt-gitlookupedit2` (both, with the answer-first method text) and `lt-paper` (the paper's `log_triage.md`, with `ctxvc_disk=true`) on log triage, `kv-plain`, `kv-manifest` (`ctxvc_manifest=true`) and `kv-obs2000` (`OBS_CHARS=2000`, seed 44 only) on the key-value task. Each holds `result.json`, `gold.json` (the task's answers), `context_snapshots/` (what the grader read), `trajectory.ctx.json`, `trajectory.json` and `revbench/`; there is no `steps.txt` or `ledger.txt`. `python3 examples/funnel.py trajectories/rtx3070 --csv rows.csv` follows every question, and `python3 examples/compare_arms.py rows.csv` sets the arms side by side.

The 45 runs of [section 14](../docs/results.md#14-the-same-comparison-on-the-mac-the-papers-method-both-commands-and-the-commands-without-the-method-text) are in `mac/`: the same log-triage tasks on the Mac, each arm and seed run five times, all with `ctxvc_disk=true`. Folders are named `<arm>-r<round>-<seed>`: `lt-paper` (the paper's `log_triage.md`), `lt-gitlookupedit` (`generic_git_lookup_edit.md` with `ctxvc_git`, `ctxvc_lookup` and `ctxvc_edit`) and `lt-gitbare` (the same three options, no method text). The files are those of `rtx3070/`. `lt-gitbare-r2-43` and `lt-gitbare-r5-42` ended on a sandbox timeout before the grader ran; their `result.json` was written afterwards by the task's own grader from their snapshots. `python3 examples/funnel.py trajectories/mac --csv rows.csv` follows every question.

**Start with `steps.txt` in a log-triage folder,** which is plain text with one line per step. **In a key-value folder start with `ledger.txt`**: it is plain text and shows, for each chunk of 20 values, when the model saw it, whether it saved it, and when it deleted it, then the notes the model left at each edit. `trajectory.ctx.json` has everything: what the model saw, thought and typed at every step.

Each folder holds:

| File | What it is | Written by |
|---|---|---|
| `trajectory.ctx.json` | Every model call: the context it saw, its reasoning and command, the output (ATIF-CTX) | the CLM harness |
| `trajectory.json` | The final context only, as the harness leaves it | the CLM harness |
| `revbench/*.json`, `revbench/*_reasoning.jsonl` | RevBench's trajectory format: metadata plus a Claude-Code-style trace, with edits and rollbacks as `compact_boundary` events | `python3 -m ctxvc.revbench runs/trials/<trial> <out>` |
| `turns.jsonl` | One sample per turn from the recorded history (context, reasoning, command) | `python3 -m ctxvc export <store> <out>` |
| `steps.txt` (log-triage runs) | One line per step: the question delivered, the command the model ran, and the end of its output. Start here for these runs | a scratch script over the history, not in the repository |
| `ledger.txt` (key-value runs) | Where each batch of values went, and the notes the model left at each edit | `python3 examples/kv_ledger.py <store>` |
| `result.json` | The grader's output | ContextBench |

The histories themselves (`runs/trials/<trial>/ctxvc/history.git`) are not here.
