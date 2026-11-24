# Trajectories of the git-history runs on seed 44

The two runs of [docs/results.md](../docs/results.md#11-git-history-ctxvc_gittrue-with-and-without-the-method-text), section 11. Qwen3.5-9B (4-bit, llama.cpp), key-value task with 180 records and 6 lookups, seed 44, 8,192-token budget, `ctxvc_git=true`.

| Folder | Arm | Score |
|---|---|---|
| `git-44/` | System-prompt paragraph only | 0.00 (0 of 6) |
| `git-method-44/` | Plus `METHOD=ctxvc/skills/kv_store_git.md` | 0.83 (5 of 6) |

Each folder holds:

| File | What it is | Written by |
|---|---|---|
| `trajectory.ctx.json` | Every model call: the context it saw, its reasoning and command, the output (ATIF-CTX) | the CLM harness |
| `trajectory.json` | The final context only, as the harness leaves it | the CLM harness |
| `revbench/*.json`, `revbench/*_reasoning.jsonl` | RevBench's trajectory format: metadata plus a Claude-Code-style trace, with edits and rollbacks as `compact_boundary` events | `python3 -m ctxvc.revbench runs/trials/<trial> <out>` |
| `turns.jsonl` | One sample per turn from the recorded history (context, reasoning, command) | `python3 -m ctxvc export <store> <out>` |
| `ledger.txt` | Where each batch of values went, and the notes the model left at each edit | `python3 examples/kv_ledger.py <store>` |
| `result.json` | The grader's output | ContextBench |

The histories themselves (`runs/trials/<trial>/ctxvc/history.git`) are not here.
