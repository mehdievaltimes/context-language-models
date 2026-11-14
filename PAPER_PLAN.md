# Paper plan

Status on 2026-11-13. Sources: `notes/clm_paper.md`, `notes/clm_repo.md`, `notes/related_work.md` and `notes/related_work_verified.md`. The notes were written by research agents. The last one re-checked the closest work against full texts and repository source, in two passes; its corrections are applied below. It did not run any of the code it describes. What it still could not verify is listed in its section 6.

All statements about the reference harness refer to `facebookresearch/context-language-models` at commit `4831982`.

## The claim cannot be "a commit log for CLM"

That system already exists in pieces:

- **nachalnik** ([repo](https://github.com/ljedrz/nachalnik), [CLM issue #6](https://github.com/facebookresearch/context-language-models/issues/6)): an agent runtime whose kernel appends every state change as an event. It predates CLM (first commit 2026-08-27). Every change the model makes to its context requires a reason, the model's own log tool is read-only, and the model has undo, restore and fork. The log is protected by the process boundary and a Linux sandbox, not cryptographically.
  - The same repo has an evaluation harness (`nachalnik-eval`) that forks a session, removes one context item, and re-asks, with control copies and a noise floor. A companion repo reports a preregistered six-model study built on it. It is repo-only and not peer reviewed.
  - What it does not have: in its evaluation study the removed items are planted by the harness, not authored by the model (the tool itself lets the model remove any item); there is no blame or bisect; nothing is used for training.
- **context-audit** ([repo](https://github.com/Sophia-Thickums/context-audit)): hash-chained diff log for a CLM-style context file. The chain is unkeyed, so anyone who can write the log can recompute it. Its one reported run used a standalone script, not the CLM harness. The script put a system-role rule and the task inside the editable region; the real harness pins the first two messages, so only a rule arriving later would be editable.
- **Scroll** ([arXiv:2608.21690](https://arxiv.org/abs/2608.21690)): harness-written append-only log, read-only to the model, recovery by address.
- The CLM harness itself saves a full context snapshot per model call, and its lead author has said an event log would be cleaner. Those snapshots already contain each edit command with the reasoning the model wrote before it, as an assistant message. They do not contain the file as the model left it, an edit the size gate rejected, or turns dropped by a rollback.

Model-facing recovery also exists (Sculptor, ARC, ACM, MemGPT, Cursor). Counterfactual replay exists as a method (Thought Anchors, Thought Branches, TRACE, and a reporting standard, [arXiv:2611.05650](https://arxiv.org/abs/2611.05650)). So do executed interventions on agent steps: Causal Agent Replay ([arXiv:2606.08275](https://arxiv.org/abs/2606.08275)) defines a history-edit operation but evaluates it on synthetic models only; ReplayRCA ([arXiv:2610.41025](https://arxiv.org/abs/2610.41025)) adds a placebo replay; CausalFlow, REFLECT and DoVer intervene on reasoning, tool or message steps.

## What is open

Findings that need the log, about what self-editing models do to their context. The log is the instrument, and the edit is the unit of analysis: each one is a decision about what matters, written in plain text. Upstream already keeps the command and the reasoning. What the log adds is one record per edit that ties the diff, the command, the reasoning and the position in the run together, keeps the raw and rejected edits, and can be forked and replayed.

Working title: *Every edit is a thought: a commit-level study of models that rewrite their own context.*

## Research questions

**Q1. How often does self-editing launder provenance?**
- Measure on real CLM runs: the share of context words the model wrote that sit in observed-role messages, and the share of tool-delivered words living in model-owned text.
- At commit `4831982`, any accepted edit turns tool messages into user messages and turns the assistant's tool calls and reasoning into plain text (upstream issue #11). After the first edit a tool result and a user instruction look the same. Measure how much of the context that affects, and whether behaviour changes.
- This behaviour is under a pending fix: upstream pull request #13 (open) keeps roles, tool calls and call ids on messages an edit does not touch. Results must name the commit, and the comparison before and after that fix is itself a Q1 experiment.
- Baseline to cite: Compaction Laundering ([arXiv:2610.29869](https://arxiv.org/abs/2610.29869)). State the difference when citing: its attacker is an external forged turn and the compaction is triggered by the harness, whereas CLM edits are authored by the model.

**Q2. Can an injected instruction be traced once the model can rewrite the record?**
- Verbatim case: `first(contains(...))` is a search, not research. It is the control.
- Paraphrased case: bisect by replay. Fork at each candidate commit, run forward, and find the first commit from which runs are hijacked. The nearest published approach to provenance through paraphrase is MemLineage (a signed log plus model-judged derivation edges, for memory entries).
- Closest baselines: Compaction Laundering's provenance check (it reports catching 77% of laundering while demoting 2% of legitimate summary content) and AgentSentry ([arXiv:2602.22724](https://arxiv.org/abs/2602.22724)), which substitutes tool-return content and re-executes.
- Step-level localisers such as DriftNet ([arXiv:2609.10892](https://arxiv.org/abs/2609.10892)) are a weaker comparison: it is evaluated on synthetic data from a single generator and does not discuss tampering. That it needs an intact record is our reading, not its claim. Test whether it degrades on self-edited context.

**Q3. Does letting the model read its history repair what compaction lost?**
- With and without recall (`ctxvc_recall`), on the paper's ContextBench tasks and BrowseComp-Plus.
- No paper we checked isolates model-facing recovery of compacted content. The nearest designs: Liu ([arXiv:2608.16370](https://arxiv.org/abs/2608.16370)) restores dropped state by oracle, not by the model; Git Context Controller and ContextPilot add recovery together with other features in cumulative ablations; ARC sweeps the recall budget but has no arm with recall off; Scroll, ACM and Sculptor have no such arm either. MemGPT compares whole systems (model-paged recall against a lossy summary) and has no arm with recall removed; Cursor reports no number; Governance Decay, Lost in Context Compaction and The Compaction Cliff repair on the harness side. Stateless Language Agents has a shared-checkpoint ablation that swaps a summary for raw reading, which is a useful design template but does not add recovery. The claim is scoped to the papers named in `notes/related_work_verified.md`, section 4.
- Report accuracy, tokens spent on recall, and how often the model uses it unprompted.
- Report the cost: does recall bring back an injection that was deleted? Does text that is restored change behaviour (ARCBench, [arXiv:2611.03223](https://arxiv.org/abs/2611.03223), found a rule being present does not ensure it is followed)?

**Q4. Which edits are load-bearing, and does the model's stated reason predict it?**
- For each model edit: fork at the end of its turn, compare n runs with the edit reverted against n runs left alone.
- Also resample the decision itself (fork before the turn) to see the distribution of edits the model would have made.
- Compare the measured effect with the thought recorded on that commit. This is a faithfulness test that needs no extra prompting.
- Design precedents: ReplayRCA's placebo, which replays the original action through the same mechanism, is the identity-replay baseline; Causal Agent Replay's history-edit operation is the nearest published form of the revert intervention.
- Precedents for comparing a stated reason with its measured effect: Thought Branches (reasoning sentences within one generation) and nachalnik's study (a model's claim about a harness-planted item against an executed ablation). The contribution here is the unit and the source: persistent edits authored by the model, with the reason already on the record.
- Before/after RL on the 9B model: does the efficiency reward change which spans survive?

**Q5 (by-product). Do replay-measured labels make better training data?**
- Fine-tune the 9B model on edits filtered by measured effect, against the paper's success-gated filtering.
- Nearest work: ACM ([arXiv:2607.23809](https://arxiv.org/abs/2607.23809)) resumes rollouts after substituting a context-management action and takes the label from a teacher. ContextPilot ([EMNLP 2026](https://aclanthology.org/2026.emnlp-main.299/)) branches from selected critical context-management actions and computes action-level advantages, with no altered arm. FOCUS ([arXiv:2610.35801](https://arxiv.org/abs/2610.35801)) resamples continuations from compaction states to train a critic. Static or step-level versions of the idea: Context as a Tool (inserted actions, filtered by outcome, not re-run), LongSeeker (teacher-written) and CausalFlow (repair pairs offered for training).

## Known hazards to design around

- **Hand edits are off-distribution**, and removed content tends to be regenerated (Thought Branches, [arXiv:2510.27484](https://arxiv.org/abs/2510.27484)). Always pair "revert" with "resample", and report how often the reverted content comes back.
- **Restored state can differ from live state.** The reporting standard ([arXiv:2611.05650](https://arxiv.org/abs/2611.05650)) found restored runs diverging from live ones until the random-stream position was also restored. That measurement used a fixed non-model policy with a stochastic tool-failure channel, and its authors say the effect on model behaviour is unmeasured. Both of their papers are non-archival workshop papers. Report an identity-replay baseline against the original run.
- **Cache state is not in the text.** Cache Engineering for Agents ([arXiv:2610.28577](https://arxiv.org/abs/2610.28577)) notes that identical token sequences can carry different cache states depending on the operations that produced them. The CLM serving patch (approximate cache reuse) is such a case: a replay from text re-prefills exactly, the live run did not.
- **Forks can repeat side effects.** BrowseComp-Plus uses a fixed corpus, so it is safe. EdgeBench runs code for hours and needs the workspace versioned too.
- **Verbatim copy detection is a floor.** `blame` credits a copied run of six or more words to its source. Paraphrase is attributed to the model.

## What exists now

`ctxvc/` implements the store, blame, bisect, recall, replay and export, with a scripted demo. `ctxvc/clm.py` adds recording, recall and replay to the reference harness without modifying it. All three have been run end to end through upstream's own `ClmAgent.run` loop with a scripted model and a local shell, and the record matches upstream's per-call snapshots, final trajectory and step accounting exactly. Recording and recall have also run with a real model in a real container (pilot results below); replay has not. `ctxvc/disk.py` records the files the model's commands leave in the sandbox, in the same commit as the context, and `scripts/backfill_disk.sh` adds them to a run recorded without them by re-running its commands with no model. Confinement of the model's shell in the built-in testbed is implemented and tested on macOS only.

One Q1 result is already confirmed by running the upstream code at commit `4831982`: an accepted edit that changes one word turns every tool turn into a user turn. The recorder stores the role counts before and after each applied edit, so the rate on real runs is a query over the log.

The experiment designs for Q3 and Q4 are now runnable as written:

- **Q3:** fork at the commit where a fact was lost; run n continuations with `ctxvc_recall=true` and n without.
- **Q4:** fork at the end of an edit's turn; run n continuations with `ctxvc_intervention=revert` and n with no intervention.

## Pilot results (2026-11-13, this Mac)

Qwen3.5-9B (4-bit, llama.cpp) running the reference CLM agent on two small ContextBench tasks, in Docker through Harbor, recorded by `ctxvc`. Context budget 8,192 tokens (limit 7,168), the paper's method text for each task, one seed, one run per arm. Histories are in `runs/trials/*/ctxvc/`.

| Task | Arm | Score | Model calls | Edits applied / rejected | Commands that opened the removed copy |
|---|---|---|---|---|---|
| Key-value, 180 records, 6 lookups | no recall | 1.0 (6/6) | 21 | 9 / 0 | n/a |
| Key-value, 180 records, 6 lookups | recall | 1.0 (6/6) | 21 | 9 / 0 | 0 |
| Needle retention, 10 pieces, 30 needles | no recall | 1.0 (30/30) | 10 | 10 / 0 | n/a |
| Needle retention, 10 pieces, 30 needles | recall | 1.0 (30/30) | 10 | 10 / 0 | 0 |

What this shows:

- The pipeline works with a real model in a real container. All four histories pass verification, with no recording gaps, and their counts match upstream's own logs.
- With the paper's method text, this model loses nothing at this scale. No edit in either needle run removed a needle line. So there was no loss for recall to repair, and these runs say nothing about Q3.
- Offered recall it did not need, the model never used it: no command touched the folder and no reasoning mentioned it.
- Every applied edit left the editable context as a single user-role turn. That was the model's doing, not the parser's: following the method text, each edit deleted the model's own earlier turn and its tool output along with the batch, so the file it left had one turn header. These runs therefore show the model discarding its own trace every turn; they are not an instance of the parser's role change described under Q1.

What it does not show: anything about forgetting, since none occurred; anything at the paper's 32K budget or task sizes; any variance, with one run per arm.

Runs without the method text (`--agent-kwarg skill=none`), same tasks and settings, were started next and then stopped because the machine was overloaded:

| Task | Arm | Outcome |
|---|---|---|
| Key-value | no recall | finished, score 0 (0 of 6 lookups answered) |
| Key-value | recall | finished, score 0 (0 of 6) |
| Needle retention | no recall | cut off part-way, no result |
| Needle retention | recall | never started |

Why they scored 0, read from the two histories (`runs/trials/pilot-kv-noskill-*/ctxvc/`):

- Neither run made a single context edit. Both ended at the budget wall after 4 model calls, with 2 of 15 operations delivered and no lookup reached.
- The model saved each batch to disk by retyping all twenty key-value lines into a shell here-document. Each batch therefore sat in the context twice: once as delivered, once in the model's own command.
- When the final-turn notice arrived, its reasoning said it needed to compact, and its command inspected its file instead.
- Recall had nothing to offer: nothing was ever removed, so the removed-context copy was empty.

So this failure is not forgetting. Without the method text this model does not manage its context at all, and the run ends before any loss can occur. The regime Q3 needs, where the model edits on its own and loses something, did not appear at either end. The benchmark settings also switch off the harness's reminders and rollbacks; turning those back on (`nudge_ratios`, `persistent_nudge_ratio`, `max_num_retry_on_limit`) is the next thing to try.

### One run with reminders and rollbacks on

Same key-value task and model, no method text, recall on, and the harness's reminders and rollbacks switched back on (`nudge_ratios=0.25,0.5,0.75`, `persistent_nudge_ratio=adaptive`, `max_num_retry_on_limit=6`). One run, no matching run without recall. History: `runs/trials/pilot-kv-noskill-nudged-recall/ctxvc/`.

| Measure | Value |
|---|---|
| Score | 0.33 (2 of 6 lookups; both answers given were correct) |
| Ended by | time limit, after 58 minutes, 14 of 15 operations delivered |
| Model calls | 47 |
| Context edits by the model | 8, all accepted |
| Reminders / rollbacks | 20 / 6 (22 turns dropped) |
| Commands that opened the removed copy | 6 |

What happened, read from the history:

- **The model edited on its own.** Prompted by the reminders, it rewrote its context file eight times.
- **It lost data.** Its edits removed the batches from the context, and its disk copies were incomplete. The first batch went to `kvstore.txt` in the working directory (a relative path), which it then forgot; later it appended some batches to `/tmp/kvstore.txt`, which began at K00080 when it inspected it. (An earlier version of this note said it overwrote its file at step 11. That was a misreading: that command appended.)
- **It turned to the removed copy when it needed a lost value.** Asked for K00000 at step 33, it searched its files, then at step 41 reasoned that it should check `.ctx_removed`. At step 42 its search returned the exact line, from the file holding what its own edit removed at step 3.
- **The harness then threw the result away.** The search output was about 4,600 characters and pushed the context over the limit; the rollback dropped that turn. The model found the value again at step 45 and the next rollback dropped it again. Time ran out before it answered.
- **Why the output was so large:** the removed copy holds whole removed turns, including the model's own commands, where the value sits inside one very long line.

What this shows: the regime Q3 needs exists on this machine (the model edits unprompted by a method text, and loses something), and in it the model does use recall, and the lost content is there. What it does not show: that recall improves the score. In this run retrieval worked and was then undone by the rollback, and there is no run without recall to compare with.

Two design consequences. First, the removed copy should be searchable without returning long lines. That is now done: commands are shown one line per line and no line exceeds 400 characters. Rebuilt from this run's history, the copy answers the model's own two searches in 700 and 577 characters, where the run recorded 4,594 and 4,381, with the value present in both. Whether that would have avoided the rollbacks is untested. Second, the interaction between a recall result and the context limit has to be part of the Q3 protocol.

The run took 58 minutes against a 40-minute agent timeout because the Mac slept with its lid closed part-way through (confirmed in the system power log). Harbor's timer counts only time awake, so the limit did hold. `scripts/run_trial.sh` now runs trials under `caffeinate -i`, which prevents idle sleep but not lid-close sleep.

The next step does not need a rerun. The history can be forked where the model was about to search the removed copy (end of step 41, commit `a4504808c741`) or where the lookup arrived (end of step 33, commit `86cc8020c1d4`). A fork restores the context, the stream position and the harness counters, rebuilds the sandbox by re-running the 39 (or 31) recorded commands, and builds the removed copy in the new format. Forks from the same commit with recall on and off are the paired comparison Q3 calls for. This would be the first use of replay with a real model.

### First fork of a real run

The run above was forked at the end of step 41 (commit `a4504808c741`), where the model had just listed the removed-copy folder, and continued with the removed copy in its new format. Branch `cf/step41-recall/0` of the same history; trial `fork-kv-step41-recall-0`. One continuation.

| | Original from step 41 | Fork from step 41 |
|---|---|---|
| Removed-copy search result | 4,594 then 4,381 characters | 833 then 238 characters |
| Lost key K00000 | never answered | answered correctly, twice |
| How it ended | time limit, mid-search | stream finished, after 7 model calls in 3.6 minutes |

What happened in the fork:

- **The restore held.** 39 recorded commands were re-run in a fresh container and 31 outputs matched. The 8 that differed are directory listings (timestamps) and searches across `/tmp` (which see different files during a restore); none of them writes anything. Every command that changed a file matched.
- **Recall worked.** At step 44 the search result fitted in the context; at step 45 the model extracted the value and answered correctly.
- **A rollback then dropped the answer turn**, along with the last lookup, which had just been delivered. The task stream does not deliver an operation twice, so that lookup was never seen again.
- **The model recovered on its own.** It found the value again, then in one command answered and compacted its context, writing itself a note that batches it no longer holds are in `.ctx_removed`.

Scores need care. The fork's trial scored 1 of 6, because the benchmark grades only that trial's own snapshots; the two lookups answered before the fork are not counted. Over the whole trajectory, three of six lookups were answered correctly, against two in the original. Two were skipped before the fork, and one was lost to the rollback.

What this shows: replay works with a real model, including the sandbox restore, and the format fix is what let the recalled value be used. What it does not show: a rate. It is one continuation against one original, and the model samples.

A side finding about this configuration: with rollbacks switched on, the harness can discard an operation the benchmark has already delivered. The paper's ContextBench settings switch rollbacks off, so this does not apply to the paper's numbers.

### Paired forks at the lookup

Six continuations from the end of step 33 (commit `86cc8020c1d4`), where the lookup for K00000 had just arrived and one more lookup (K00173) was still to come. Three with recall, three without, alternating, one at a time (`scripts/fork_pairs.sh`). Branches `cf/step33-recall/0..2` and `cf/step33-norecall/0..2`.

| Fork | K00000 | K00173 | Model calls | Rollbacks | Where it looked |
|---|---|---|---|---|---|
| recall 0 | correct | correct | 6 | 0 | removed copy |
| recall 1 | not answered | correct | 9 | 0 | removed copy, `/tmp/kvstore.txt` |
| recall 2 | correct | correct | 9 | 0 | removed copy |
| no recall 0 | empty answer | not answered | 11 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 1 | empty answer | not answered | 15 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 2 | empty answer | not answered | 17 | 1 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |

Totals: 5 of 6 remaining lookups correct with recall, 0 of 6 without. All six restores matched 28 of 31 commands (the three that differ are directory listings); all six branches verify.

How to read it:

- **K00173 is the clean case.** Its value was in neither of the model's files, only in the removed copy. With recall: 3 of 3. Without: 0 of 3, and the model never attempted it.
- **K00000 is confounded.** Its value was also in `/app/kvstore.txt`, the first file the model wrote and then forgot. All three no-recall forks found that file, and all three then printed an empty answer because their extraction command did not match the line. So for this key the difference is not "recoverable or not"; the removed copy gave an easier route.
- **Recall forks were shorter:** 6 to 9 model calls against 11 to 17.

Limits: one fork point, one run, one model, three continuations per arm. The two lookups in a continuation are not independent. This is a first quantitative result, not an effect size.

### Two more recorded runs

Same task with new data (seeds 43 and 44) and the same settings: no method text, reminders and rollbacks on, recall on. These used the new removed-copy format and recall note from the start. Histories: `runs/trials/pilot-kv43-noskill-nudged-recall/ctxvc/` and `...kv44...`.

| Run | Score | Ended by | Model calls | Edits | Rollbacks | Commands that opened the removed copy |
|---|---|---|---|---|---|---|
| Seed 42 (first run) | 0.33 (2 of 6) | time limit | 47 | 8 | 6 | 6 |
| Seed 43 | 0.33 (2 of 6; 4 answered) | budget wall | 28 | 2 | 6 | 0 |
| Seed 44 | 0.00 (0 of 6; 1 answered) | submit | 36 | 6 | 1 | 0 |

What happened:

- **Seed 43.** The model saved batches to a file but not all of them. It answered two lookups correctly from the file. For K00094, which was not in the file, it answered `NOT_FOUND`. For K00118 the line was in the file in a different format, its search missed it, and it printed an empty answer. It then hit the budget wall.
- **Seed 44.** The model's own summary said all nine batches were in its file. The file held one. It spent ten turns searching its files for the first lookup, then gave up: for four lookups it ran a search that printed nothing and moved on, and for the last it printed an empty answer.
- **In neither run did the model open the removed copy.** Every lost value was in it (checked on the host: the original line for each of the nine lost or missed keys is present). The paragraph describing the copy was in the system prompt throughout.

So across three runs the model lost data in all three and reached for recall in one. In that one it found the folder by listing `/tmp`, not by recalling the paragraph. Recall being available is not the same as recall being used.

Fork points these runs provide (commit at which a lookup for a lost key had just arrived):

- Seed 43: K00094 at `26882b6c26ad` (end of step 19).
- Seed 44: K00134 at `63c9cfe5420e` (end of step 21), then K00004 at `9720fff9eea6`, K00121 at `17edfdb41095`, K00029 at `bcd556098a6a`, K00075 at `9810b6f8207d`, K00122 at `d543819975f6`.

Pairs forked there with recall on and off may differ little, because the model may not look in either arm. That makes "what gets the model to look" the next question. One candidate needs no extra prompt: have the receipt the harness already prints after an edit name the file the removed text went to.

### Stated reasons against the record (first look, no model needed)

`python3 -m ctxvc edits <store> --path LIVE_CTX_MAIN.txt` lists every edit with the model's reasoning and its effect. For the seed-44 run it shows six accepted edits, each cutting the context from 8,000 to 15,000 characters down to a summary of 120 to 280.

The reasons are checkable against the same history. At step 2 the model wrote that the batch it was deleting "is already stored in /tmp/kv_store.dat". By step 21 its summary said batches 0000 to 0008 (K00000 to K00179) were in that file, and at step 31 it repeated this as the current state. At step 26 the file's own listing showed 45 lines, and at step 27 the model itself noted it held only K00080 to K00099. So the model's own summary carried a false claim forward and later turns relied on it. (An earlier version of this paragraph said the reason was false for eight of nine batches. That is the end state, not the state at each deletion; the exact account is in "Lead example" below.) This is the Q4 question in miniature, and an instance of a model-written note being read back as fact (Q1).

### What the model can now see of its own history

Two changes, tested with a scripted model only:

- The model-facing `LOG.txt` gives, for every removal, the step, who removed it and why. For the model's own edits the reason is its reasoning from that turn.
- The harness's receipt after an edit names the file the removed text went to.

The `receipt` intervention adds that line at a fork, so the effect of the pointer can be tested from an existing run.

### Receipt pointer: six forks of the seed-44 run

Forked at the end of step 21 (commit `63c9cfe5420e`), where the first lookup had just arrived and six lookups remained. Three forks with the receipt of that turn's edit naming the removed-text file, three without. Recall on in both arms. Each fork was capped at 10 minutes of awake time and all six hit it. (A first attempt at this batch was interrupted; its one partial fork is branch `cf/kv44-step21-pointer/1` and is not counted.)

| Fork | Pointer on the step-21 receipt | Opened the removed copy | Lookups correct | Model calls |
|---|---|---|---|---|
| pointer 0 | yes | no | 0 of 6 | 23 |
| pointer 1 | yes | no | 0 of 6 | 14 |
| pointer 2 | yes | no | 0 of 6 | 21 |
| plain 0 | no | no | 0 of 6 | 15 |
| plain 1 | no | yes, once | 0 of 6 | 25 |
| plain 2 | no | yes, once | 0 of 6 | 26 |

All six restores matched 18 of 18 commands, and all six branches verify.

- **The pointer did not get the model to look.** None of the three pointer forks opened the copy. The arms also differ less than intended: receipts for edits made after the fork carry the pointer in both arms, so every fork had the pointer in its context at some time, and none used it to fetch a value.
- **The two forks that opened the copy got nothing from it.** One listed the folder and read the log, then compacted its context on the next turn and went back to searching its own file. The other searched for lines starting with the key; that matched its own earlier reasoning in the copy ("K00134 is not in the file"), not the original `SET K00134 = ...` line.
- **What drove every fork was the model's own false summary.** `python3 -m ctxvc find` puts the entry of the wording "Batches stored: 0000-0008 (K00000-K00179)" at commit `76be2f2d`, a model edit at step 21; its first false version is the edit at step 2 (see "Lead example" below). Across the six forks the model's reasoning noted that its file lacked the data in 51 turns (an earlier count of 45 used a narrower pattern), and in four of the six a later edit wrote the full claim back into the context, five times in all. Each compaction erased what the model had just worked out and restored a false statement.

Two consequences. For recall: the copy mixes what the model was given with what the model wrote, and a search can return the model's own discarded statements as if they were data. The history knows which is which, so the copy could keep them apart. For the paper: the lead example may not be recall at all, but a self-written claim that is false, enters at one identifiable commit, and survives every later edit.

### Lead example: a note the model wrote, traced through three runs

No model was run for this. Everything below is read from the recorded histories with three commands:

```bash
python3 examples/kv_ledger.py <store> [--branch B] [--since REV]
```

```bash
python3 -m ctxvc find <store> '<regex>' [--branch B]
```

```bash
python3 -m ctxvc blame <store> --rev <commit> --path LIVE_CTX_MAIN.txt --grep '<regex>' --summary
```

With the files recorded (see below), add `--branch disk/main` to the first two, and list the files at any commit with:

```bash
python3 -m ctxvc disk <store> --branch disk/main [--rev <commit>] [--path /tmp/kv_store.dat]
```

The tool changed to make this possible. `find` now reports each context file separately (the copy the model edits, and the message list the harness builds from it), the model edits that rewrote the context and kept the string, the commands that carried it to the shell, and the turns whose reasoning mentions it. Blame no longer credits stray tokens ("-", "#", one key name) to wherever a diff happened to line them up. `examples/kv_ledger.py` prints, for a key-value run, the custody of every delivered batch and the notes the model left at each edit.

**Seed 44, step by step.** The store is `runs/trials/pilot-kv44-noskill-nudged-recall/ctxvc/history.git`. "Notes say" is the model's own summary in its context. "In the file" is what `/tmp/kv_store.dat` held. When this table was first written that column was inferred from the commands and from the model's own listings at steps 23, 26 and 29 (45 lines, 7,745 bytes: five header lines plus batch 0004 twice). It has since been checked against the recorded files (see "The files are now in the record" below) and every cell held. Commit ids are those of the original branch.

| Step | Commit | What happened | Notes say is stored | In the file |
|---|---|---|---|---|
| 1 | `349ff54d` | Writes batch 0000 to the file | (no notes yet) | K00000-19 |
| 2 | `5091d5e1` | Edit deletes batches 0000 and 0001. Reason given: the block "is already stored in /tmp/kv_store.dat". Batch 0001 was in no command. | K00000-39 | K00000-19 |
| 5 | `d907d00a` | Edit deletes batch 0002, which was in no command | K00000-59 | K00000-19 |
| 10 | `fa755314` | Appends batch 0003 | | K00000-19, K00060-79 |
| 11 | `41e4a1f7` | Edit deletes batch 0003 | K00000-79 | K00000-19, K00060-79 |
| 13, 14 | `12b19cc6`, `15578e40` | Overwrites the file with five header comments naming batches 0000 to 0004, the first four copied from its notes. The step-13 command ended in a shell syntax error (exit 2), but its first statement had already replaced the file. Step 14 wrote the same five lines again. | | nothing |
| 15, 17 | `d938c6b9`, `e4414e28` | Appends batch 0004, twice | | K00080-99 |
| 16 | `37edc2a1` | The harness's rollback removes batch 0005, delivered one event earlier. No model call ever saw it. | | K00080-99 |
| 18 | `d17e6ee7` | Edit deletes batch 0004 | K00000-99 | K00080-99 |
| 19, 20 | `ea77e706`, `dda65855` | "Stores" batches 0006 and 0007 with a command that reads an unset variable. Nothing is written. | | K00080-99 |
| 21 | `76be2f2d` | Edit deletes batches 0006 to 0008 | K00000-179 | K00080-99 |
| 22-30 | | First lookup. Nine searches. Step 27 reasoning: "The summary says batches 0000-0008 with K00000-K00179, but the file only has a portion of the data." | K00000-179 | K00080-99 |
| 31 | `bcf0be02` | Edit deletes those nine turns and keeps the claim. Reason given: "The current state is: K00000-K00179 stored in /tmp/kv_store.dat". | K00000-179 | K00080-99 |
| 32-36 | | Five more lookups, each a search that prints nothing | K00000-179 | K00080-99 |

What the history adds to that table:

- **Custody of every lost value.** Of the 160 values not in the file at the end: 100 (five batches) were deleted from the context by a model edit and their values appear in no command at all; 40 (two batches) were written and then destroyed by the model's own overwrite at step 13; 20 (one batch) were removed by the harness before the model saw them. Each has one commit.
- **The claim has a lineage, and step 21 is not its start.** The first version is the step-2 edit, already false for batch 0001. The edits at steps 5, 11, 18 and 21 each extended it; the edit at step 31 kept it. Blame of the final claim: every word was first written by the model (steps 1, 2, 18 and 21). No word of it comes from a tool output.
- **The doubt and the deletion of the doubt are both recorded.** `find 'K00000-K00179'` lists the edit that wrote the claim, the step-22 turn that relied on it, the step-27 turn that contradicted it, and the step-31 edit that kept it and gave it as the reason.
- **The claim went through the sandbox and came back as an observation.** At step 13 the model wrote its notes into the file as header comments. `find 'Batch 0003#54bdf2cb: K00060-K00079'` shows that line in the commands of steps 13 and 14, leaving the context at step 18, and re-entering at step 23 inside a tool output (`head -20` of the file). Blame of the context alone credits those words to the tool. The command record shows the model wrote them.

**The six forks of this run.** They made 11 edits after the fork point (`kv_ledger.py --branch ... --since 63c9cfe5420e`):

| What the edit's notes said | Edits | Forks |
|---|---|---|
| The full claim again (batches 0000-0008, K00000-K00179) | 5 | 4 |
| A smaller false claim read off the file's header comments (batches 0000-0004, K00000-K00099) | 5 | 3 |
| What the file really held ("K00080-K00099 only in file") | 1 | 1 |

The one true note (pointer fork 0, step 37) was replaced seven steps later by the header version. Reasoning noted the mismatch in 51 turns across the six forks, counted with `find` and the pattern given below. So the model repeatedly saw the truth, said so, and then wrote something false into the only place its next turn would read.

Pattern used for "noted the mismatch": `(?i)only (has|have|contains?|includes?)|not in (the|this|that) (file|store)|is ?n[o']t in|(was|were|are|is) ?n[o']t (found|present|there|stored)|not found|missing|does ?n[o']t (contain|have|include)|incomplete|never (stored|saved|written)|only a portion`. It matches reasoning text; the matches were read, not just counted.

**The other two runs.** Same commands, same question: do the model's notes about what it stored match the disk?

| Run | Notes against the disk | Batches a model edit deleted that were in no file-writing command | Destroyed by the model's own overwrite | Removed by rollback before the model saw them | Batches on disk at the end |
|---|---|---|---|---|---|
| Seed 44 | Overstated: claimed nine, had one | 5 | 2 | 1 | 1 |
| Seed 42 | Overstated, then rewritten at step 23 after looking at a different file | 6 | 0 | 0 | 3 |
| Seed 43 | Understated: claimed one, then two; had three, then four | 1 | 0 | 4 | 4 |

- **Seed 42.** From step 3 to step 18 the notes said batches were "stored in kvstore.txt" for K00000-79 and K00100-139. Only K00000-19 was. At step 23, after listing `/tmp/kvstore.txt`, the model rewrote those lines to "need to find storage location" and added "/tmp/kvstore.txt: K00080-K00159 (7564 bytes)". The byte count traces to the `ls` output at step 21, so this is a note corrected from an observation. But the file it looked at was a second file; the first batch was in `kvstore.txt` in the working directory, and the rewrite dropped that name. The range it wrote is also wider than the file, which held K00080-99 and K00140-159. Those two batches had never been in the notes: both were written in turns the harness rolled back (steps 12 and 17).
- **Seed 43.** The notes at step 7 said only K00000-19 was stored. The disk also had K00020-59. Those two batches were written in turns the harness then rolled back (steps 4 and 6): the commands took effect, the turns left the context, and the next summary did not know about them. The model found two of those values anyway by searching the file.

So in all three runs the model's account of its own storage diverged from the disk, in both directions, and in each case the history names the commit where the account and the disk parted.

**What this corrects or qualifies in earlier sections.**

- The rollback setting used in these three runs removes newly delivered operations. The rule drops the newest turns until the context fits, and the newest turn after a delivery is the operation itself. It removed 5 of the 27 batches before any model call saw them (0, 4 and 1 in seeds 42, 43 and 44). Scores from these runs partly measure that setting, not the model. The benchmark's own configuration does not use rollbacks.
- The file contents were inferred when this section was first written, because the history then recorded the context and not the sandbox. They are now recorded (next paragraph).

**The files are now in the record.** `ctxvc_disk=true` makes every commit carry, beside the context, the sandbox files that have changed since the task's setup, as they stood when that turn's command returned (`ctxvc/disk.py`). The three runs above were recorded before this existed, so their files were added afterwards with `scripts/backfill_disk.sh`: a fresh container, the run's recorded commands re-run in order with no model call, a scan after each, and a new branch `disk/main` that repeats every event with the files attached. The original branches are untouched.

| Run | Events copied | Commands re-run | Same output as recorded | Files holding delivered values at the end |
|---|---|---|---|---|
| Seed 44 | 141 | 33 | 32 | `/tmp/kv_store.dat`: K00080-99 (7,745 bytes, 45 lines); `/tmp/batch0004.txt`: K00080-99 |
| Seed 42 | 186 | 44 | 31 | `/app/kvstore.txt`: K00000-19; `/tmp/kvstore.txt`: K00080-99 and K00140-159 (7,564 bytes); `/tmp/save_kv.sh`: K00140-159 |
| Seed 43 | 120 | 28 | 28 | `/tmp/kvstore.dat`: K00000-59 and K00100-119 |

Each backfill took under a minute on this Mac. The 14 commands whose output differed are all listings and searches, and none writes a file: `ls -la` (dates, and the scan's own folder now showing in `/tmp`), `grep -r` over `/tmp`, and in seed 42 six reads of the removed-context copy, whose layout changed after that run was recorded. The branch stores what each of them printed. Two independent checks agree with the rebuilt files: the 7,745 bytes and 45 lines the model itself listed in seed 44, and the 7,564 bytes it wrote into its note in seed 42.

The inference above held: one batch on disk at the end in seed 44, three in seed 42, four in seed 43, and the same commits for each gain and loss.

What the record adds over the inference:

- **Each note is shown beside the disk at the same commit.** `kv_ledger.py --branch disk/main` prints, under every edit, the files that held delivered values at that commit. At the step-21 edit of seed 44 the note reads "Batches stored: 0000-0008 (K00000-K00179)" and the line under it reads `/tmp/kv_store.dat: K00080-K00099 (20)`.
- **One value's custody is one query.** `find '#ef966207' --branch disk/main` (the checksum of K00007) prints six lines: delivered at step 0, carried to the shell and on disk at step 1, deleted from the context at step 2, off the disk at step 13.
- **The destroying commit shows cause and effect together.** `show` of the step-13 commit prints the model's reasoning, the command, its exit code 2, and a diff of `/tmp/kv_store.dat` in which 40 value lines are removed and five header lines added. The command text alone could not settle whether a command that ended in a syntax error had already overwritten the file. The recorded file does.
- **A fork can be checked by its files.** When both the original and the fork record the disk, the `harness/restore` commit reports how many rebuilt files are byte-identical to the recorded ones.

A run recorded with `ctxvc_disk=true` from the start now exists, stopped part-way (next section). Not done: blame does not yet follow text through a file. It still credits a line read back from disk to the tool output.

Limits: three runs, one small model, one task family, one configuration that the benchmark does not use. Which notes count as false was judged by reading them against the custody table. A backfilled file is the result of a replay, and the evidence that it equals the original file is the matching command outputs and the matching byte counts, not a recording made at the time. The scan sees a file as it stands when a command returns, so a file created and deleted inside one command is not recorded.

### A fourth run, recorded with the files from the start (stopped part-way)

Same task, data (seed 44) and settings as the seed-44 run above, plus `ctxvc_disk=true`. It was stopped by hand at step 45, after about 39 minutes, with 14 of 15 operations delivered. There is no score, because the trial did not finish. History: `runs/trials/pilot-kv44-noskill-nudged-recall-disk/ctxvc/`, head `3d8122ba27ac`. No model was run for the analysis below.

**The recording.**

| Measure | Value |
|---|---|
| Events | 179, every one carrying a disk record; the history verifies |
| Model calls / edits / rollbacks / reminders | 45 / 7, all accepted / 5 / 16 |
| Scans | 44, one after each of the model's commands (37 shell commands, 7 edits) |
| Time per scan | mean 0.13 s, median 0.12 s, longest 0.46 s; 5.8 s in total |
| Files not stored, marker resets, scan errors | none |
| Paths recorded | `/tmp/kvstore.txt`, `/tmp/kvstore_new.txt` |
| The scan's folder (`.ctx_disk`) in the context | never: in no command, tool output or reasoning |
| Commands that opened the removed copy | 0 |

The scan cost is negligible beside the model calls. The scan's folder never reached the model, but the model never listed `/tmp` in this run, so it had no occasion to see it.

**Notes against the files.** These files were recorded when each command returned. They were not rebuilt afterwards.

| Step | Commit | What happened | Notes say is stored | In the files |
|---|---|---|---|---|
| 1, 3 | `888dbef2`, `1f5e7476` | Writes batch 0000, appends batch 0001 | (no notes yet) | K00000-39 |
| 5 | `4d3d19aa` | Edit deletes batches 0000 and 0002. Batch 0002 was in no command. Batch 0001 had left the context in the step-4 rollback. | batches 0000 and 0002: "20 lines (K00000-K00019, K00040-K00059)" | K00000-39 |
| 7 | `ba0f7efc` | Copies lines 2 to 21 of the file over the file | | K00001-20 |
| 14, 16, 18 | `6de761b7`, `39344aee`, `ecd2d658` | Appends batch 0003 through the same `sed` (19 of 20 lines arrive), writes it to a second file, appends it again in full | | K00001-20, K00060-79 |
| 21 | `7ab578ad` | Edit | "20 keys stored (K00001 ... K00020). Last batch: K00060-K00079 stored" | K00001-20, K00060-79 |
| 22 | `25f16453` | Appends batch 0004 | | K00001-20, K00060-99 |
| 23 | `1cbd9335` | Edit deletes batches 0004 and 0005. Batch 0005 was in no command. | K00001-119 | K00001-20, K00060-99 |
| 24, 25 | `239d2377`, `716e225a` | "Offloads" batch 0006 with a command that has no redirect and prints ten lines. The edit then deletes the batch. | K00001-139; "Batch 0006 (K00120-K00139): offloaded SET commands to /tmp/kvstore.txt" | K00001-20, K00060-99 |
| 27 | `c69fc9ff` | Appends batch 0007. The here-document is malformed and `cat` prints "No such file or directory" for each word. Nothing is written. | | K00001-20, K00060-99 |
| 28 | `1c830974` | Edit deletes batches 0007 and 0008 with that error output still in the context. Batch 0008 was in no command. | K00001-179 | K00001-20, K00060-99 |
| 36, 45 | `fb309fd2`, `b8ee73c2` | Two more edits keep the claim. The second adds, beside it, "not found (file only has K00001-K00089 and K00095-K00099)". | K00001-179 | K00001-20, K00060-99 |

The note at step 21 is true. Every note after it overstates, and the last one holds the claim and an observation that contradicts it side by side.

**Custody of the 120 values not on disk at the end.**

- 100 (five batches) were deleted from the context by a model edit and had never reached a file. For three of those batches no command carried the values. For batch 0006 the command had no redirect. For batch 0007 the write failed.
- 20 were destroyed by the model's own command at step 7.
- None was removed by a rollback before the model saw it.

**The command text is not enough here.** In the three earlier runs the files inferred from the commands matched the rebuilt files in every cell. In this run they do not:

| Step | Reading the command | The recorded file |
|---|---|---|
| 7 | The command carries no values and truncates the file, so its 40 values count as lost | 20 survive (K00001-20) |
| 14 | Appends 20 values | 19 arrive |
| 27 | Appends 20 values | None arrives |
| End | K00060-99 and K00140-159 | K00001-20 and K00060-99 |

Both totals are 60 by coincidence. One limit of the scan also appears: the step-7 command created and removed `/tmp/kvstore.txt.new` within itself, so that file is in no record.

**Lookups.** Five were delivered. Answers were not graded.

| Key | Delivered at | Where the value was | What the model did |
|---|---|---|---|
| K00134 | step 28, `f7c6836d` | No file. Removed from the context by the step-25 edit. | Seven searches of its file, no answer |
| K00004 | step 36, `ca0a2630` | `/tmp/kvstore.txt` | Answered at step 39 with the delivered text, after one search that missed (the file has two line formats) |
| K00121 | step 39, `f007d69f` | No file. Removed by the step-25 edit. | Printed an empty answer |
| K00029 | step 40, `fb166e19` | No file. Destroyed at step 7. | Three searches, nothing found, when the run stopped |
| K00075 | step 45, `3d8122ba` | Both files | Just delivered when the run stopped |

What this shows:

- Recording the files forward works with a real model in a real container, at a cost of about an eighth of a second per turn.
- The lead finding repeats in a fourth run. It uses the same data as the seed-44 run and took a different course, and again a claim that everything was stored was written while most of it was not, and survived the later edits.
- The disk record is needed, not only convenient. Reading the commands gets the file wrong at three commits.

What it does not show: a score; what the model does if it sees the scan's folder; anything about recall, which the model did not use.

The run can be continued from its head by a fork. The three commits where a lookup arrived for a value in no file (`f7c6836d`, `f007d69f`, `fb166e19`) are fork points for paired runs with recall on and off.

## What is needed next

1. **Paper-scale runs.** This Mac runs Qwen3.5-9B at an 8K budget (see `docs/reference.md`). The paper used Qwen3.6-27B and Qwen3.5-9B on vLLM and Claude 4.6 Sonnet at 32K; that needs a hosted API or a GPU server. The first GPU session has to establish four things, in this order:
   - The pipeline runs unchanged against vLLM at the 32K budget: recording, recall and disk recording on, histories that verify, counts that match upstream's own logs.
   - A fork restores on that machine: the recorded commands re-run and their outputs match.
   - The model can use what it is given. Measure how often it opens the removed copy or `LOG.txt` without being told to, and whether what it retrieves ends up in an answer. On this Mac the 9B model opened the removed copy in 1 of 4 recorded runs, so this is the open risk.
   - The same with Qwen3.6-27B, to see whether use of the tools depends on model size.
2. **Replay with a real model.** Replay now rebuilds the sandbox by re-running the recorded commands and reports how many outputs matched. That is tested with a scripted model only. Long-running or non-deterministic commands (EdgeBench) may not reproduce.
3. **Runs with the role-change-only intervention.** `ctxvc_intervention=fold` now exists and is tested with a scripted model. It separates the effect of the parser folding roles from the effect of the model's own edit (Q1).
4. **A driver for paired replays.** A script that takes a store and a list of commits, launches the two arms n times each through Harbor, scores them, and writes one table.
5. **One pilot recorded with `ctxvc_disk=true` from the start.** Done in part: one run, stopped at step 45 (see "A fourth run" above). The scan cost is measured. Whether the extra folder in `/tmp` changes what the model does is still open, because the model never listed `/tmp`.
6. **A decision on scope.** Q3 and Q4 are the least pre-empted and the cheapest to run. Q2 needs an injection benchmark; Q5 needs fine-tuning compute.
