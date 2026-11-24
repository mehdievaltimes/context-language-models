# Paper plan

Status on 2026-11-14. Working title: *Every edit is a thought: a commit-level study of models that rewrite their own context.*

- Full pilot results, with commit ids: [docs/results.md](docs/results.md).
- Prior work for each question, with citations: [notes/positioning.md](notes/positioning.md).
- Statements about the reference harness refer to `facebookresearch/context-language-models` at commit `4831982`.

## The claim

The claim cannot be "a commit log for CLM". That exists in pieces:

- **[nachalnik](https://github.com/ljedrz/nachalnik):** an event log, a reason required for each context change, and undo and fork for the model. It has no blame or bisect and no training use, and its ablation study removes items the harness planted.
- **[context-audit](https://github.com/Sophia-Thickums/context-audit):** a hash-chained diff log for a CLM-style file. The chain is unkeyed, and its one run did not use the CLM harness.
- **[Scroll](https://arxiv.org/abs/2608.21690):** a harness-written append-only log, read-only to the model, with recovery by address.
- **The CLM harness itself:** a snapshot per model call, including each edit command and its reasoning. It does not keep the file as the model left it, rejected edits, or turns dropped by a rollback.

Model-facing recovery, counterfactual replay and executed interventions on agent steps also exist as methods.

**What is open:** findings that need the log, about what self-editing models do to their own context. The log is the instrument and the edit is the unit of analysis. One record per edit ties together the diff, the command, the reasoning and the position in the run, keeps raw and rejected edits, and can be forked and replayed.

## Research questions

| | Question | Experiment | Status |
|---|---|---|---|
| Q1 | How often does self-editing launder provenance? | Share of model-written words in observed-role messages, and of tool-delivered words in model-owned text. Compare before and after upstream's role fix (pull request #13). | Mechanism confirmed in upstream code. The recorder stores role counts for each applied edit, so the rate on real runs is a query; not yet measured. |
| Q2 | Can an injected instruction be traced once the model can rewrite the record? | Verbatim: text search (the control). Paraphrased: bisect by replay. | Not started. Needs an injection benchmark. |
| Q3 | Does letting the model read its history repair what compaction lost? | Fork where a fact was lost. Run n continuations with recall and n without. | First paired forks done. The model rarely looks unprompted. |
| Q4 | Which edits are load-bearing, and does the stated reason predict it? | Fork at the end of an edit's turn. Run n with the edit reverted and n left alone. Compare the effect with the reason on that commit. | Stated reasons checked against the record in four runs. No replay yet. |
| Q5 | Do replay-measured labels make better training data? (by-product) | Fine-tune the 9B model on edits filtered by measured effect, against success-gated filtering. | Not started. Needs a GPU. |

Q3 and Q4 are the least pre-empted and the cheapest to run.

## Hazards to design around

- **Hand edits are off-distribution**, and removed content tends to be regenerated. Pair every revert with a resample, and report how often the reverted content comes back.
- **Restored state can differ from live state.** Report an identity-replay baseline against the original run.
- **Cache state is not in the text.** A replay re-prefills exactly. The live run did not.
- **Forks can repeat side effects.** Fixed-corpus tasks are safe. Tasks that run code for hours need the workspace versioned too.
- **Verbatim copy detection is a floor.** Blame credits a copied run of six or more words to its source. Paraphrase is attributed to the model.

## What exists

- **Code:** `ctxvc/` has the store, blame, bisect, recall, replay, export, disk recording, and an adapter for the reference harness that does not change upstream code.
- **Checked with a scripted model through upstream's own loop:** the record matches upstream's per-call snapshots, final trajectory and step accounting exactly.
- **Run with a real model in a real container:** recording, recall, forks with sandbox restore, disk backfill, and disk recording from the start of a run.
- **Not run with a real model:** the `revert`, `fold` and `drop` interventions.
- **Confinement** of the model's shell in the built-in testbed is tested on macOS only.

## Results so far

All on one Mac: Qwen3.5-9B (4-bit, llama.cpp) running the reference CLM agent on small ContextBench tasks in Docker, with an 8,192-token budget.

| Result | Evidence | Limit |
|---|---|---|
| The pipeline works with a real model | Every history verifies, with no recording gaps, and counts match upstream's logs | |
| With the paper's method text, the model loses nothing at this scale | Four runs, all scored 1.0. Recall was never used. | These runs say nothing about Q3 |
| Without the method text or reminders, the model does not edit at all | Two runs scored 0 and ended at the budget wall after 4 model calls | |
| With reminders and rollbacks on, the model edits on its own and loses data | Four key-value runs | The benchmark does not use this configuration, and its rollbacks also drop delivered operations |
| The model's notes about what it stored diverge from the disk | All four runs, in both directions. In one, the notes claimed nine batches when the file held one; the claim enters at one commit and survives every later edit. | Which notes count as false was judged by reading |
| Recall repairs a loss when the model looks | Six forks from one commit: 5 of 6 lookups correct with recall, 0 of 6 without | One fork point, three continuations per arm. The forks matched 28 of 31 re-run outputs, so they fail the strict replay filter and must be repeated. |
| The model rarely looks | It opened the removed copy unprompted in 1 of 4 runs. A pointer on the edit receipt did not change that: none of three pointer forks opened it. | |
| Replay works with a real model | The first fork re-ran 39 recorded commands. Every command that changed a file reproduced its output. | The 8 that differed were listings and searches |
| A memory guard refuses the right edits but does not raise the score | Replayed over four runs it flags exactly the lost batches. One live run: 4 lossy edits refused, score still 0; rollbacks dropped the unsaved batches and the model never printed an answer. | One run, one seed |
| A lookup hint raised the score from 0 to 5 of 6 on seed 44 | When a search for a key missed, the harness named the line in the removed copy; the model followed both hints and then searched the copy on its own | One run, one seed; needs seeds 42 and 43 and paired forks |
| The git history is used only when the method text says how | Seed 44, `ctxvc_git=true`: with the system-prompt paragraph alone, 0 of 6 and no git command, three batches cut unsaved; with `kv_store_git.md`, 5 of 6, every batch cut and every lookup by `git log -S`, the last answer lost to a compaction | One run per arm, one seed. The method text gives the exact commands |
| On log triage the git method's lookups almost matched the paper's file method, and its counts failed on our command | Seeds 42, 43 and 44, three arms: no method 3 of 18, the paper's `log_triage.md` 15 of 18, `generic_git.md` with `ctxvc_git=true` 7 of 18 (lookups 7 of 9, counts 0 of 9). Every git count was 1 or 3 too high, because the count command also matched the question and an earlier lookup's output; a corrected command gives all nine on the recorded histories. The paper arm lost a batch that the model's reasoning said was saved (seed 43). Rerun with the corrected command: 10 of 18 scored, 16 of 18 found (as the paper arm); seed 43 had all six answers but never printed them in the required form, and in seed 42 the corrected pattern also matched the model's own reasoning | One run per arm per seed |
| The files can be recorded in each commit | Backfill of three runs: 105 commands re-run, 91 with the same output. One run recorded from the start: 44 scans at 0.13 s each. | That run was stopped at step 45 and has no score |
| Reading the commands is not enough | In the run recorded from the start, the file differs from what the command text implies at three commits | One run |

The lead example for the paper may not be recall. It may be a self-written claim that is false, enters at one identifiable commit, and survives every later edit.

## What is needed next

1. **Paper-scale runs on a GPU.** The paper used Qwen3.6-27B and Qwen3.5-9B on vLLM and Claude 4.6 Sonnet at 32K. The first GPU session has to establish four things, in this order:
   - The pipeline runs unchanged against vLLM at the 32K budget: recording, recall and disk recording on, histories that verify, counts that match upstream's own logs.
   - A fork restores on that machine: the recorded commands re-run and every output matches.
   - The model can use what it is given. Measure how often it opens the removed copy or `LOG.txt` without being told to, and whether what it retrieves ends up in an answer. This is the open risk.
   - The same with Qwen3.6-27B, to see whether use of the tools depends on model size.
   - The simpler arm to run first: `ctxvc_git=true` alone (no recall, no lookup, no hint), on the git-image tasks. Does the model run `git log -S` or `git diff` on its own when it loses something, and does it rewind by writing an older version back? Compare against `ctxvc_recall=true` and `ctxvc_lookup=true` on the same seeds, and count tokens and FLOPs, since a rewind recomputes the context from the splice point.
   - Measure whether the model calls `lookup.py` (`ctxvc_lookup=true`) unprompted, against the folder and grep recipe, on the same forks. The command is built and tested with a scripted model; no real model has used it.
   - Repeat the lookup-hint pilot (`ctxvc_hint=pointer`, one run on seed 44 scored 5 of 6) on seeds 42 and 43, and run paired forks from the commit where the first lookup arrives, hint on and off. These run on a remote server, not the 16 GB laptop.
2. **Interventions with a real model.** `revert` and `fold` are tested with a scripted model only. `fold` separates the parser's role change from the model's own edit (Q1).
3. **A driver for paired replays.** It takes a store and a list of commits, launches the two arms n times each, scores them, and writes one table. `scripts/fork_pairs.sh` covers one commit with recall on and off.
4. **Getting the model to look.** The removed copy mixes what the model was given with what the model wrote, so a search can return the model's own discarded statements. The history knows which is which, and the copy could keep them apart.
5. **Blame through files.** A line the model wrote to disk and read back is still credited to the tool.
6. **The scan's folder.** The model never listed `/tmp` in the run recorded from the start, so whether seeing the folder changes its behaviour is untested. That run can be continued from its head by a fork.
7. **A decision on scope.** Q2 needs an injection benchmark. Q5 needs fine-tuning compute.
