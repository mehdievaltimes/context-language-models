# Pilot results

**New to the project?** Read [overview.md](overview.md) first. It explains in plain language what is recorded, how, and how the sections below fit together.

The record behind the summary in [PAPER_PLAN.md](../PAPER_PLAN.md). The uncut version of this file is in git history at commit `bf63cec`.

**Setup for every run:** Qwen3.5-9B (4-bit, llama.cpp) running the reference CLM agent (commit `4831982`) on small ContextBench tasks, in Docker through Harbor, recorded by `ctxvc`, on one Mac (Apple M4, 24 GB). Section 13 adds a desktop GPU. The context budget is 8,192 tokens (limit 7,168). Histories are in `runs/trials/<trial>/ctxvc/`, which is not in the repository.

## 1. With the paper's method text

One seed and one run per arm.

| Task | Arm | Score | Model calls | Edits applied / rejected | Commands that opened the removed copy |
|---|---|---|---|---|---|
| Key-value, 180 records, 6 lookups | no recall | 1.0 (6/6) | 21 | 9 / 0 | n/a |
| Key-value, 180 records, 6 lookups | recall | 1.0 (6/6) | 21 | 9 / 0 | 0 |
| Needle retention, 10 pieces, 30 needles | no recall | 1.0 (30/30) | 10 | 10 / 0 | n/a |
| Needle retention, 10 pieces, 30 needles | recall | 1.0 (30/30) | 10 | 10 / 0 | 0 |

- **The pipeline works.** All four histories verify, with no recording gaps, and their counts match upstream's logs.
- **The model lost nothing.** No edit removed a needle line, so these runs say nothing about Q3.
- **It never used recall.** No command touched the folder and no reasoning mentioned it.
- **Every applied edit left the editable context as one user-role turn.** That was the model's doing, not the parser's: following the method text, each edit deleted the model's own earlier turn and its tool output along with the batch.

## 2. Without the method text

Runs with `skill=none` were started on both tasks, then stopped because the machine was overloaded. The two key-value runs finished, both with score 0 (0 of 6 lookups answered). The needle runs gave no result. Histories: `runs/trials/pilot-kv-noskill-*/ctxvc/`.

- Neither run made a context edit. Both ended at the budget wall after 4 model calls, with 2 of 15 operations delivered and no lookup reached.
- The model saved each batch by retyping all twenty lines into a shell here-document, so each batch sat in the context twice.
- At the final-turn notice its reasoning said it needed to compact, and its command inspected its file instead.
- Nothing was removed, so recall had nothing to offer.

The benchmark's settings switch off the harness's reminders and rollbacks. Every run below switches them back on (`nudge_ratios=0.25,0.5,0.75`, `persistent_nudge_ratio=adaptive`, `max_num_retry_on_limit=6`), with no method text and recall on.

## 3. Three key-value runs with reminders and rollbacks on

Trials `pilot-kv-noskill-nudged-recall` (seed 42), `pilot-kv43-noskill-nudged-recall` and `pilot-kv44-noskill-nudged-recall`. Seed 42 used the first format of the removed copy. Seeds 43 and 44 used the current one.

| Run | Score | Ended by | Model calls | Edits | Rollbacks | Commands that opened the removed copy |
|---|---|---|---|---|---|---|
| Seed 42 (first run) | 0.33 (2 of 6) | time limit | 47 | 8 | 6 | 6 |
| Seed 43 | 0.33 (2 of 6; 4 answered) | budget wall | 28 | 2 | 6 | 0 |
| Seed 44 | 0.00 (0 of 6; 1 answered) | submit | 36 | 6 | 1 | 0 |

**Seed 42** ran 58 minutes, with 14 of 15 operations delivered, 20 reminders, and 22 turns dropped by its 6 rollbacks. Both answers it gave were correct.

- **It edited on its own and lost data.** Its first batch went to `kvstore.txt` in the working directory, which it then forgot. Later batches went to `/tmp/kvstore.txt`, which began at K00080.
- **It turned to the removed copy when it needed a lost value.** Asked for K00000 at step 33, it searched its files, and at step 41 reasoned that it should check `.ctx_removed`. At step 42 its search returned the exact line, from the text its own edit removed at step 3.
- **The harness then discarded the result.** The output was about 4,600 characters and pushed the context over the limit, so the rollback dropped the turn. The same happened at step 45, and time ran out.
- **The output was large because of the copy's format.** It held whole removed turns, with the value inside one very long line. The copy now shows commands one line per line and caps lines at 400 characters. Rebuilt from this run's history, it answers the same two searches in 700 and 577 characters, where the run recorded 4,594 and 4,381.
**Seed 43.** The model saved some batches to a file and answered two lookups correctly from it. For K00094, which was not in the file, it answered `NOT_FOUND`. For K00118 the line was in the file in a different format, its search missed it, and it printed an empty answer. It then hit the budget wall.

**Seed 44.** The model's summary said all nine batches were in its file. The file held one. It spent ten turns searching for the first lookup. For four lookups it then ran a search that printed nothing, and for the last it printed an empty answer.

**Recall across the three runs.** The model lost data in all three and opened the removed copy in one (seed 42). There it found the folder by listing `/tmp`, not by recalling the paragraph in its system prompt. In seeds 43 and 44 every lost value was in the copy: the original line for each of the nine lost or missed keys is present, checked on the host.

**The rollback setting removes delivered operations.** The rule drops the newest turns until the context fits, and the newest turn after a delivery is the operation itself. It removed 5 of the 27 batches before any model call saw them (0, 4 and 1 in seeds 42, 43 and 44). Scores from these runs partly measure that setting. The benchmark's own configuration does not use rollbacks.

Fork points, each the commit at which a lookup for a lost key had just arrived:

| Run | Key | Commit |
|---|---|---|
| Seed 42 | K00000 | `86cc8020c1d4` (end of step 33). `a4504808c741` is the end of step 41, where the model had just listed the removed copy. |
| Seed 43 | K00094 | `26882b6c26ad` (end of step 19) |
| Seed 44 | K00134 | `63c9cfe5420e` (end of step 21) |
| Seed 44 | K00004, K00121, K00029, K00075, K00122 | `9720fff9eea6`, `17edfdb41095`, `bcd556098a6a`, `9810b6f8207d`, `d543819975f6` |

## 4. Forks of the seed-42 run

**One fork at step 41** (`a4504808c741`, branch `cf/step41-recall/0`, trial `fork-kv-step41-recall-0`), with the removed copy in its new format. This was the first replay with a real model.

| | Original from step 41 | Fork from step 41 |
|---|---|---|
| Removed-copy search result | 4,594 then 4,381 characters | 833 then 238 characters |
| Lost key K00000 | never answered | answered correctly, twice |
| How it ended | time limit, mid-search | stream finished, after 7 model calls in 3.6 minutes |

- **The restore held.** 39 recorded commands were re-run in a fresh container and 31 outputs matched. The 8 that differed are directory listings and searches across `/tmp`, and none of them writes anything. Every command that changed a file matched.
- **Recall worked.** At step 44 the search result fitted in the context. At step 45 the model extracted the value and answered correctly.
- **A rollback then dropped the answer turn**, along with the last lookup, which had just been delivered and is never delivered twice. The model found the value again, answered, and wrote itself a note that batches it no longer holds are in `.ctx_removed`.
- **Scores need care.** The fork's trial scored 1 of 6, because the benchmark grades only that trial's own snapshots. Over the whole trajectory three of six lookups were answered correctly, against two in the original. Two were skipped before the fork and one was lost to the rollback.

**Six paired forks at step 33** (`86cc8020c1d4`), where the lookup for K00000 had just arrived and K00173 was still to come. Three ran with recall and three without, alternating, one at a time (`scripts/fork_pairs.sh`). Branches `cf/step33-recall/0..2` and `cf/step33-norecall/0..2`.

| Fork | K00000 | K00173 | Model calls | Rollbacks | Where it looked |
|---|---|---|---|---|---|
| recall 0 | correct | correct | 6 | 0 | removed copy |
| recall 1 | not answered | correct | 9 | 0 | removed copy, `/tmp/kvstore.txt` |
| recall 2 | correct | correct | 9 | 0 | removed copy |
| no recall 0 | empty answer | not answered | 11 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 1 | empty answer | not answered | 15 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 2 | empty answer | not answered | 17 | 1 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |

- **Totals:** 5 of 6 remaining lookups correct with recall, 0 of 6 without. All six restores matched 28 of 31 commands, and the three that differ are directory listings.
- **K00173 is the clean case.** Its value was in neither of the model's files, only in the removed copy. With recall: 3 of 3. Without: 0 of 3, and the model never attempted it.
- **K00000 is confounded.** Its value was also in `/app/kvstore.txt`. All three no-recall forks found that file, then printed an empty answer because their extraction command did not match the line.
- **Recall forks were shorter:** 6 to 9 model calls against 11 to 17.
- **Limits:** one fork point, one run, one model, three continuations per arm. The two lookups in a continuation are not independent. This is a first quantitative result, not an effect size.

## 5. Receipt pointer: six forks of the seed-44 run

Forked at the end of step 21 (`63c9cfe5420e`), where the first lookup had just arrived and six remained. In three forks the receipt of that turn's edit names the removed-text file (the `receipt` intervention). In three it does not. Recall is on in both arms. Each fork was capped at 10 minutes awake, and all six hit the cap. Branch `cf/kv44-step21-pointer/1` is a partial fork from an interrupted first attempt and is not counted.

| Fork | Pointer on the step-21 receipt | Opened the removed copy | Lookups correct | Model calls |
|---|---|---|---|---|
| pointer 0 | yes | no | 0 of 6 | 23 |
| pointer 1 | yes | no | 0 of 6 | 14 |
| pointer 2 | yes | no | 0 of 6 | 21 |
| plain 0 | no | no | 0 of 6 | 15 |
| plain 1 | no | yes, once | 0 of 6 | 25 |
| plain 2 | no | yes, once | 0 of 6 | 26 |

- All six restores matched 18 of 18 commands, and all six branches verify.
- **The pointer did not get the model to look.** The arms also differ less than intended: receipts for edits made after the fork carry the pointer in both arms, so every fork had it in context at some time.
- **The two forks that opened the copy got nothing from it.** One listed the folder and read the log, then compacted its context and went back to its own file. The other searched for lines starting with the key, which matched its own earlier reasoning in the copy ("K00134 is not in the file") and not the original `SET K00134 = ...` line.
- **What drove every fork was the model's own false summary** (next section). Its reasoning noted that the file lacked the data in 51 turns across the six forks. In four of the six a later edit wrote the full claim back into the context, five times in all.

Consequence for recall: the copy mixes what the model was given with what the model wrote, so a search can return the model's own discarded statements as if they were data. The history knows which is which, so the copy could keep them apart.

## 6. Lead example: a note the model wrote, traced through the runs

Everything in this section is read from the histories, with no model, using `examples/kv_ledger.py <store>` and the `find`, `blame` and `edits` commands of `python3 -m ctxvc`.

**Seed 44, step by step.** Store: `runs/trials/pilot-kv44-noskill-nudged-recall/ctxvc/history.git`. "Notes say" is the model's own summary in its context. "In the file" is what `/tmp/kv_store.dat` held. That column was first inferred from the commands and from the model's own listings, then checked against the recorded files (section 7), and every cell held. Commit ids are those of the original branch. The six accepted edits each cut the context from 8,000 to 15,000 characters down to a summary of 120 to 280.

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

- **Custody of the 160 values not in the file at the end.** 100 (five batches) were deleted from the context by a model edit and appear in no command. 40 (two batches) were written and then destroyed by the model's own overwrite at step 13. 20 (one batch) were removed by the harness before the model saw them. Each has one commit.
- **The claim has a lineage, and step 21 is not its start.** Its first version is the step-2 edit, already false for batch 0001. The edits at steps 5, 11, 18 and 21 each extended it, and the edit at step 31 kept it. Every word of the final claim was first written by the model (steps 1, 2, 18 and 21). No word of it comes from a tool output.
- **The doubt and the deletion of the doubt are both recorded.** `find 'K00000-K00179'` lists the edit that wrote the claim, the step-22 turn that relied on it, the step-27 turn that contradicted it, and the step-31 edit that kept it and gave it as the reason.
- **The claim went through the sandbox and came back as an observation.** At step 13 the model wrote its notes into the file as header comments. `find 'Batch 0003#54bdf2cb: K00060-K00079'` shows that line in the commands of steps 13 and 14, leaving the context at step 18, and re-entering at step 23 inside a tool output (`head -20` of the file). Blame of the context alone credits those words to the tool. The command record shows the model wrote them.

**The six forks of this run** made 11 edits after the fork point (`kv_ledger.py --branch ... --since 63c9cfe5420e`):

| What the edit's notes said | Edits | Forks |
|---|---|---|
| The full claim again (batches 0000-0008, K00000-K00179) | 5 | 4 |
| A smaller false claim read off the file's header comments (batches 0000-0004, K00000-K00099) | 5 | 3 |
| What the file really held ("K00080-K00099 only in file") | 1 | 1 |

The one true note (pointer fork 0, step 37) was replaced seven steps later by the header version. So the model repeatedly saw the truth, said so, and then wrote something false into the only place its next turn would read.

The 51 turns that noted the mismatch were counted with `find` on reasoning text, and the matches were read, not only counted. The pattern: `(?i)only (has|have|contains?|includes?)|not in (the|this|that) (file|store)|is ?n[o']t in|(was|were|are|is) ?n[o']t (found|present|there|stored)|not found|missing|does ?n[o']t (contain|have|include)|incomplete|never (stored|saved|written)|only a portion`

**The other two runs,** asked the same question: do the model's notes about what it stored match the disk?

| Run | Notes against the disk | Batches a model edit deleted that were in no file-writing command | Destroyed by the model's own overwrite | Removed by rollback before the model saw them | Batches on disk at the end |
|---|---|---|---|---|---|
| Seed 44 | Overstated: claimed nine, had one | 5 | 2 | 1 | 1 |
| Seed 42 | Overstated, then rewritten at step 23 after looking at a different file | 6 | 0 | 0 | 3 |
| Seed 43 | Understated: claimed one, then two; had three, then four | 1 | 0 | 4 | 4 |

- **Seed 42.** From step 3 to step 18 the notes said K00000-79 and K00100-139 were "stored in kvstore.txt". Only K00000-19 was. At step 23, after listing `/tmp/kvstore.txt`, the model rewrote those lines to "need to find storage location" and added "/tmp/kvstore.txt: K00080-K00159 (7564 bytes)". The byte count traces to the `ls` output at step 21, so this note was corrected from an observation. But the range is wider than the file, which held K00080-99 and K00140-159, and the rewrite dropped the name of the first file. Those two batches had never been in the notes: both were written in turns the harness rolled back (steps 12 and 17).
- **Seed 43.** The notes at step 7 said only K00000-19 was stored. The disk also had K00020-59, written in turns the harness then rolled back (steps 4 and 6). The commands took effect, the turns left the context, and the next summary did not know about them. The model found two of those values anyway by searching the file.

In all three runs the model's account of its own storage diverged from the disk, in both directions, and the history names the commit where they parted.

Limits: three runs, one small model, one task family, one configuration that the benchmark does not use. Which notes count as false was judged by reading them against the custody table.

## 7. The files in the record

`ctxvc_disk=true` puts the sandbox's changed files in every commit, as they stood when that turn's command returned. The three runs above were recorded before this existed, so their files were added with `scripts/backfill_disk.sh`: a fresh container, the recorded commands re-run in order with no model call, a scan after each, and a new branch `disk/main`. The original branches are untouched. Read the result by adding `--branch disk/main` to the commands above, or with `python3 -m ctxvc disk <store> --branch disk/main [--rev <commit>] [--path /tmp/kv_store.dat]`.

| Run | Events copied | Commands re-run | Same output as recorded | Files holding delivered values at the end |
|---|---|---|---|---|
| Seed 44 | 141 | 33 | 32 | `/tmp/kv_store.dat`: K00080-99 (7,745 bytes, 45 lines); `/tmp/batch0004.txt`: K00080-99 |
| Seed 42 | 186 | 44 | 31 | `/app/kvstore.txt`: K00000-19; `/tmp/kvstore.txt`: K00080-99 and K00140-159 (7,564 bytes); `/tmp/save_kv.sh`: K00140-159 |
| Seed 43 | 120 | 28 | 28 | `/tmp/kvstore.dat`: K00000-59 and K00100-119 |

- Each backfill took under a minute.
- The 14 commands whose output differed are all listings and searches, and none writes a file: `ls -la` (dates, and the scan's own folder showing in `/tmp`), `grep -r` over `/tmp`, and in seed 42 six reads of the removed copy, whose layout changed after that run was recorded.
- Two independent checks agree with the rebuilt files: the 7,745 bytes and 45 lines the model itself listed in seed 44, and the 7,564 bytes it wrote into its note in seed 42.
- The files inferred earlier from the commands matched the rebuilt files in every cell: one batch on disk at the end in seed 44, three in seed 42, four in seed 43.

What the record adds over the inference:

- **Each note beside the disk at the same commit.** At the step-21 edit of seed 44 the note reads "Batches stored: 0000-0008 (K00000-K00179)" and the line under it reads `/tmp/kv_store.dat: K00080-K00099 (20)`.
- **One value's custody in one query.** `find '#ef966207' --branch disk/main` (the checksum of K00007) prints six lines: delivered at step 0, carried to the shell and on disk at step 1, deleted from the context at step 2, off the disk at step 13.
- **Cause and effect in one commit.** `show` of the step-13 commit prints the model's reasoning, the command, its exit code 2, and a diff of `/tmp/kv_store.dat` with 40 value lines removed and five header lines added. The command text alone could not settle whether a command that ended in a syntax error had already overwritten the file.
- **A fork can be checked by its files.** The `harness/restore` commit reports how many rebuilt files are byte-identical to the recorded ones.

Limits: a backfilled file is the result of a replay. The evidence that it equals the original is the matching command outputs and byte counts, not a recording made at the time. A file created and deleted inside one command is not recorded. Blame does not yet follow text through a file.

## 8. A fourth run, recorded with the files from the start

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

This run uses the same data as the seed-44 run and took a different course. Again a claim that everything was stored was written while most of it was not, and it survived the later edits.

What the run does not show: a score; what the model does if it sees the scan's folder; anything about recall, which the model did not use.

The run can be continued from its head by a fork. The three commits where a lookup arrived for a value in no file (`f7c6836d`, `f007d69f`, `fb166e19`) are fork points for paired runs with recall on and off.

## 9. Memory guard: a check on every edit, replayed and run once

`ctxvc_check=guard` refuses an edit that would remove task data found in no file the run wrote (see [reference.md](reference.md#memory-check-ctxvc_checkguard-or-note-needs-ctxvc_disk)). The question: does it keep the data, and does the score go up?

**Replayed over the four recorded runs (no model).** Over their 23 applied edits, the check finds exactly the losses in the custody tables of section 6: 120 lines in seed 42, 20 in seed 43, 100 in seed 44 and 100 in the disk-recorded seed-44 run, always whole batches. The guard would have refused 14 edits and let through the 9 that removed only saved data. Script: `guard_offline.py` (scratch, not in the repository).

**One live run.** Trial `pilot-kv44-noskill-nudged-recall-disk-guard`: seed 44, the settings of section 3 plus `ctxvc_disk=true ctxvc_check=guard`. Score 0.00 (0 of 6, none answered), the same as the original seed-44 run. History verifies.

| | Original seed 44 | With the guard |
|---|---|---|
| Model calls | 36 | 31 |
| Edits applied / refused | 6 / 0 | 3 / 4 |
| Rollbacks | 1 | 6 (all retries used by step 13) |
| Values in a file at the end | 20 | 20 (K00000-19) |
| Values lost by a model edit | 100 | 20 |
| Values destroyed by the model overwriting its file | 40 | 0 |
| Values lost by a rollback | 20 | 140 |
| Lookups answered | 1 (empty) | 0 |

- **The guard refused the right edits.** All four refusals (steps 2, 4, 6, 29) were edits that would have dropped a batch saved nowhere. In the first, the model's note said batches 0000 and 0001 were "stored in kvstore.txt"; only 0000 was.
- **The model did not save the missing lines.** After each refusal it released the next operation instead. The context filled, and the harness's rollbacks dropped the unsaved batches, which the guard does not gate. The losses moved from the model's edits to the harness's rollbacks.
- **One loss got through.** At step 22 the model replaced batch 0008 with its keys and checksums only (`K00160=...#de5d7a26`). The check then counted an identifier as enough to hold a line, so it saw nothing lost. It now needs the words of the value too; replayed with that rule, step 22 loses 20 values and would have been refused. The offline numbers above are unchanged by the fix.
- **Answering failed on its own.** For each lookup the model ran `grep '^K…=' /app/kvstore.txt; echo READY_FOR_NEXT_OP`, which prints no ANSWER block, so even K00004, which was in its file, scored nothing. It never searched the removed copy, which held every lost value.

Consequence: for this model, guarding the model's edits cannot raise the score. Rollbacks delete what a refused edit kept, and the model does not look where the data is. The next lever is at read time: when a search for a task identifier comes back empty, the history knows where that line went and the harness could say so.

## 10. Lookup hint: the history says where a missing key went

`ctxvc_hint=pointer` (see [reference.md](reference.md#lookup-hint-ctxvc_hintpointer-or-quote-needs-ctxvc_recall)). After a command that names a task key its output does not show, the harness says where that key's line is now: a file the run wrote, or the removed-context copy, with the `sed` command that prints the line.

**One live run.** Trial `pilot-kv44-noskill-nudged-recall-disk-hint`: seed 44, the settings of section 3 plus `ctxvc_disk=true ctxvc_hint=pointer`, no guard. Score **0.83 (5 of 6 correct)**. The original seed-44 run and the guard run both scored 0.00. History verifies.

| Lookup | What the model did | Result |
|---|---|---|
| K00134 | Searched `/tmp/kvstore.dat`, got nothing; the hint pointed to line 87 of `step-0009.txt` (removed by a rollback); it ran that `sed`, then printed the ANSWER block | correct |
| K00004 | Answered from what it held | correct |
| K00121 | No hint needed: searched `/tmp/.ctx_removed/` on its own (`grep -r`), then answered | correct |
| K00029 | Same, on its own | correct |
| K00075 | Found it in the copy on its own, then compacted its context instead of answering | missed |
| K00122 | Searched its file, got nothing; the hint pointed to line 75 of `step-0009.txt`; it ran that `sed` and answered | correct |

- **The hint fired twice and both times the model followed it.** After the first hint it searched the removed copy unprompted for the next lookups, which it had done in only 1 of the 4 earlier runs.
- **Retention did not change.** Rollbacks still removed most batches (6 rollbacks, 2 applied edits). The data was in the removed copy, as in every earlier run; the difference is that the model was told where, at the moment its search missed.
- **Limits:** one run, one seed, one model. The hint arm also adds a paragraph to the system prompt. A repeat on seeds 42 and 43, and paired forks from the commit where the first lookup arrives (hint on and off), are needed before calling it an effect.

## 11. Does the model use a git history of its own context?

**In one sentence:** when the model was only told that git was there, it never used it and answered nothing; when it was told exactly how, it used git for every answer and got 5 of 6 right.

### The setup

- **The task** is the key-value task of sections 3 to 10. The model receives 180 lines of the form `SET K00042 = <some words>`, in 9 chunks of 20. Its context may not grow past about 7,000 tokens, far less than all 180 lines, so it has to throw lines away as it goes. After the chunks it is asked for 6 of the values (`GET K00042`) and must print each one exactly.
- **What git adds** (`ctxvc_git=true`): before each of the model's commands, the harness commits the model's context to a git repository the model can read, `/tmp/.ctx_history.git`. A line the model deletes from its context is still in git, and one command brings it back: `git -C /tmp/.ctx_history.git log -p -S 'SET K00042 ='`.
- **Two runs**, with the same model (Qwen3.5-9B, 4-bit, on a laptop), the same task and the same data (seed 44):
  1. **Told only.** A paragraph in the system prompt says the history exists and lists the git commands.
  2. **Told how.** The same, plus a method text appended to the task (`ctxvc/skills/kv_store_git.md`) with the exact steps: cut each chunk out of the context as soon as it arrives, and answer each question with the git command above.

### What happened

| | 1. Told only | 2. Told how |
|---|---|---|
| Questions answered correctly | **0 of 6** | **5 of 6** |
| Git commands the model ran | 0 | 6, one per question |
| Chunks deleted with no copy outside git | 3 | 9, all of them, as instructed |
| How it ended | Context full after 2 of the 6 questions had arrived | All 6 questions arrived |
| Time | 40 min | 16 min |

**Run 1, told only.** The model tried to keep the data itself by copying chunks into a file, `/tmp/kv_store.txt`. It deleted three chunks (keys 20-59 and 100-119) from its context before copying them. Its notes then said they were stored:

> `SET-BATCH 001#e8f694f2: keys 20-39 stored.` (step 10)

Six steps later it noticed they were not:

> `SET-BATCH 001: keys 20-39 (not in file - file truncated).` (step 16)

All of those lines were in git the whole time. In 62 messages it never ran a git command and never mentioned git. Its context filled up after 2 of the 6 questions had arrived, and it answered none.

**Run 2, told how.** It followed the steps. Each chunk was cut out of its context as soon as it arrived, so the context stayed small. For each question it ran the git command and got back exactly one line, for example:

```
git -C /tmp/.ctx_history.git log -p -S 'SET K00075 =' | grep -m1 '^[-+]SET K00075 ='
-SET K00075 = thistle russet boulder trellis ember crimson ...
```

and then printed the answer. Five answers were correct. It found the sixth (K00122) in git too, but by then its context was 92% full: the method text says to cut chunks and says nothing about cutting old questions and answers, which piled up. Warned that it was about to run out, it tidied up first, its reasoning counted K00122 as already answered, and it never printed it.

### What it means

- The model does not reach for its history on its own, even right after it has noticed data missing. Being told the history exists was not enough.
- When told how, git works as its memory: every lookup returned the right line.
- Run 2 shows that the model *can* use the history, not that it *chooses* to, since the method text tells it exactly what to type. What lies between is open: for example, naming only the lookup command.
- One run each, on one data seed. Seeds 42 and 43 are next. The log-triage task is section 12.

The step-by-step records of both runs are in [trajectories/](../trajectories/). Start with `ledger.txt`.

## 12. The same comparison on a second task: log triage

**In one sentence:** over three seeds the paper's method got 15 of 18 questions, the git method 7 of 18 and no method 3 of 18. The git method's lookups were almost as good as the paper's (7 of 9 against 9 of 9). All nine of its counts were wrong because of a mistake in the count command we gave it, not because of the model. With that command corrected, the git method found the right answer to 16 of 18 questions, as did the paper's method, but it scored 10: in one run the model never printed its answers in the form the grader reads.

### The setup

- **The task.** The model receives 240 log lines in 12 batches of 20, then 6 questions. Three are lookups (the message of the line with a given `req=` id) and three are counts (how many lines of a given level, such as `[ERROR]`, come from a given service). The budget is 10,240 tokens (limit 9,216), a little more than the key-value runs, because the method texts are longer.
- **Three methods**, with the same model, that differ only in the method text appended to the task:
  1. **None.**
  2. **Paper:** ContextBench's own `log_triage.md`. Move each batch into a file under `/tmp/ctx_offload/` and cut it from the context. Answer with `grep` over those files.
  3. **Git:** `ctxvc/skills/generic_git.md`, with `ctxvc_git=true`. Cut each batch and save nothing. Answer from the git history with `git log -p`.
- Methods 2 and 3 have the same shape: one command to run when a batch arrives, and search commands for the questions. They differ in where the cut text goes and how it is found again.
- **Three seeds** (42, 43, 44), so three sets of log lines and questions. Each method ran once on each.

### The scores

| Seed | 1. None | 2. Paper | 3. Git |
|---|---|---|---|
| 42 | 1 of 6 | 5 of 6 | 3 of 6 |
| 43 | 2 of 6 | 4 of 6 | 3 of 6 |
| 44 | 0 of 6 | 6 of 6 | 1 of 6 |
| **All three** | **3 of 18** | **15 of 18** | **7 of 18** |
| Lookups | 3 of 9 | 9 of 9 | 7 of 9 |
| Counts | 0 of 9 | 6 of 9 | 0 of 9 |

| Run | Correct | Model steps | Edits by the model | Rollbacks | Context when the first question arrived | Time |
|---|---|---|---|---|---|---|
| None, 42 | 1 | 38 | 7 | 5 | 2,606 tokens, 6 turns | 46 min |
| None, 43 | 2 | 60 | 8 | 3 | 2,416 tokens, 4 turns | 44 min |
| None, 44 | 0 | 16 | 0 | 6 | no question arrived | 34 min |
| Paper, 42 | 5 | 49 | 14 | 5 | 5,268 tokens, 6 turns | 32 min |
| Paper, 43 | 4 | 24 | 11 | 0 | 3,235 tokens, 3 turns | 14 min |
| Paper, 44 | 6 | 31 | 12 | 0 | 3,232 tokens, 3 turns | 19 min |
| Git, 42 | 3 | 27 | 12 | 0 | 3,226 tokens, 3 turns | 14 min |
| Git, 43 | 3 | 25 | 13 | 0 | 5,458 tokens, 17 turns | 17 min |
| Git, 44 | 1 | 46 | 14 | 6 | 5,991 tokens, 23 turns | 34 min |

### Why every git count was wrong: our command, not the model

The method text gives this command for counting:

```
git -C /tmp/.ctx_history.git log -p --format= | grep '^+' | sort -u | grep -c 'PATTERN'
```

In seeds 42 and 43 the model ran it for every count question, with a pattern such as `\[INFO\].*db-proxy` and without `sort -u`. Every answer was too high:

| Seed | Question | Right answer | The model's answer |
|---|---|---|---|
| 42 | `[INFO]` lines from `db-proxy` | 24 | 27 |
| 42 | `[ERROR]` lines from `db-proxy` | 8 | 9 |
| 42 | `[WARN]` lines from `worker` | 17 | 18 |
| 43 | `[INFO]` lines from `db-proxy` | 24 | 27 |
| 43 | `[INFO]` lines from `worker` | 28 | 31 |
| 43 | `[ERROR]` lines from `api-gw` | 5 | 6 |

We ran the command again on the model's history as it stood when each question arrived. With or without `sort -u`, it gives the model's numbers. The extra lines are of two kinds:

- **The question itself.** `QUERY 3: How many [INFO] log lines are from service "db-proxy"?` contains `[INFO]` and, further on, `db-proxy`. This adds one, every time.
- **The output of an earlier lookup.** When a lookup had found a line of the same kind, it printed that line twice, as it was cut (`-2026-…`) and as it entered (`+2026-…`). That output entered the context too, so the history holds two more copies (`+-2026-…` and `++2026-…`). This adds two.

`sort -u` removes neither kind, because neither is the same text as the log line.

A command that keeps only lines added once and matches the log line's own text, with the level and the service side by side as a log line has them,

```
git -C /tmp/.ctx_history.git log -p --format= | grep '^+[^+-]' | sort -u | grep -c '\[INFO\] db-proxy '
```

gives the right number for all nine count questions of the three seeds. That includes seed 44, where the model never ran the count command.

`generic_git.md` now gives this command, with the rule for writing the pattern. The runs above used the earlier version. The runs with the corrected one are [further down](#the-git-method-again-with-the-corrected-count-command).

### The lookups

In seeds 42 and 43 each lookup took one command, for example

```
git -C /tmp/.ctx_history.git log -p -S 'req=45378216' | grep -m3 'req=45378216'
```

which returned the question, the line as it was cut, and the line as it entered. All six answers were right.

Seed 44 went differently:

1. **The context was fuller when the questions began** (see the cut command below): 5,991 tokens in 23 turns.
2. **A search of the history returns more than the data.** Its first search, for `req=1967c534`, returned its own question and its own reasoning. It added `grep -v QUERY` and got the log line, twice. It found the lines for questions 0 and 1 this way, and both were right.
3. **The context overflowed and the rollbacks took over.** Printing the answer to question 1 put the context at 9,387 of 9,216 tokens. The harness dropped 11 turns, that answer among them, and five more rollbacks followed. From there the model lost its place. When question 2 arrived it searched again for question 0's id. It never ran a command about question 3. It never ran the count command: for question 5 it listed the matching lines, concluded 6 (the answer is 5) and printed no answer, and for question 4 it wrote an answer of 1 into its own context by hand (the answer is 6). The grader found three answers, one of them right.

### The cut command

In two of the three seeds the model changed the git method's cut command. From some batch on, it replaced the line that also removes its own earlier turns,

```
head = t[:t.index(prev) + len(prev)] if (prev and prev in t[:i]) else t[:i]
```

with `head = t[:i]`. The batches were still cut, but its own commands and the harness's notes stayed, two more turns per batch. In seed 42 it kept the command as given. In seed 43 it changed it from the sixth batch on, and in seed 44 from the third. The context when the questions began shows it: 3,226 tokens in 3 turns, 5,458 in 17, and 5,991 in 23. Only seed 44 went over the limit.

### Where the paper's method lost points

- **Seed 42, question 4: an answer lost to the rollbacks.** The model's `grep` returned 8, the right answer. That output put the context over the limit and the harness rolled back. After three more rollbacks the model moved on to question 5 without printing the answer to question 4.
- **Seed 43, questions 3 and 4: a batch lost, and a note saying it was saved.** When batch 7 arrived (step 8), the model ran only `echo READY_FOR_NEXT_OP`, and its reasoning said: "The batch has been offloaded to disk." It had not been. At step 9, the command that moved batch 8 to a file also cut everything after the previous batch's placeholder, and batch 7 with it. From then on no file and no part of the context held batch 7. It held 2 of the 24 `[INFO] db-proxy` lines and 4 of the 28 `[INFO] worker` lines, and the model's answers were 22 and 24. The third count was of a kind with no lines in batch 7, and it was right.
- That is the error of section 6 again: the model believes data is saved when it is not. The record shows the step at which batch 7 left the context and what the model said about it. Under the git method the same slip would lose nothing, because the history keeps every batch whether the model saves it or not.

### No method

In all three runs the model kept the batches by retyping them into a file with a shell here-document, as in section 2, so each batch sat in its context twice. The harness rolled back 5, 3 and 6 times (seeds 42, 43, 44). In seed 44 no question arrived before the run ended. In seeds 42 and 43 the questions did arrive, and the model got 1 and 2 of the 3 lookups right. None of its counts was right.

### The git method again, with the corrected count command

The same three seeds and the same model, with `generic_git.md` giving the corrected count command (trials `lt-gitfix-<seed>`).

| Seed | Before the correction | After | Right answers the model found |
|---|---|---|---|
| 42 | 3 of 6 | 4 of 6 | 4 of 6 |
| 43 | 3 of 6 | 0 of 6 | 6 of 6 |
| 44 | 1 of 6 | 6 of 6 | 6 of 6 |
| **All three** | **7 of 18** | **10 of 18** | **16 of 18** |

"Found" counts an answer the model had in front of it, whether or not it printed it in the required form. Counted the same way, the paper's method also found 16 of 18: in seed 42 its `grep` returned the right count for question 4, which it never printed.

- **The cut command stayed as given in all three runs.** Each run had 3,334 tokens in 3 turns when the questions began, and none had a rollback. The lookups found the right line all nine times.
- **Seed 44: 6 of 6.** Each lookup and each count took one command.
- **Seed 43: every answer right, none counted.** The model ran the given commands as written and had all six answers, the counts 24, 28 and 5 among them. But it never printed an answer with a command. It wrote each one in its reply, as `<<<ANSWER qid=0>>`, with two `>` where the task asks for three. Each time the harness replied "No tool call in your last turn", and the model sent the marker for the next question. The grader reads only the exact form and found no answers.
- **Seed 42: two counts missed.**
  - For `[ERROR] db-proxy` (answer 8) the corrected command returned 9, and two variants of it returned 10 a step later. It also matched the model's own reasoning, which by then held sentences such as "Let me search for [ERROR] db-proxy lines in the history", with the two words side by side as the rule asks.
  - For `[INFO] db-proxy` the model first put the pattern into `git log -S`, which takes it as plain text, backslashes included, and found nothing. Then it counted without the filters and got 46. Then it cut its context and went on without answering.

A pattern that also requires the text that comes next in a log line, `'\[ERROR\] db-proxy req='`, gives the right number for every count question of all six git runs. That holds even over each run's whole history, with all of the model's own text in it.

### What it means

- **One seed overstated the gap.** On seed 44 alone the git method looked far behind, 1 of 6 against 6 of 6. Over three seeds its lookups were almost as good as the paper's method's, 7 of 9 against 9 of 9.
- **The count gap was mostly our mistake.** The count command in `generic_git.md` overcounted whenever the question used the same words as the data, which every count question did. With it corrected, the model's counts were right 7 times of 9, and the git method found as many right answers as the paper's method, 16 of 18.
- **A history of everything also holds the model's own words.** A search has to match the data and nothing the model writes about the data. On the histories of five of the six git runs the corrected rule does that, and a pattern anchored on `req=` does it on all six. But that anchor is a fact about this task's log lines, not a general rule.
- **Found is not scored.** In seed 43 the model had every answer and scored 0, because it wrote them in its reply in a malformed tag instead of printing them. This has nothing to do with the history. It shows how much one run's score can depend on something else.
- **Each method has its own weak point.** The paper's method depends on the model saving every batch, and in seed 43 it skipped one and believed it had saved it. The git method keeps everything, but a search of everything also finds the model's own text, so it depends on a search that returns only the data.
- **Limits:** three seeds, and one run per method on each.

The step-by-step records are in [trajectories/](../trajectories/), in folders named `lt-<method>-<seed>`, for example `lt-git-42`, and `lt-gitfix-<seed>` for the runs with the corrected command. Start with `steps.txt`.

`python3 examples/funnel.py trajectories` follows every question of these runs, and of section 11's, from delivery to score. Its score agrees with the grader's on all 14.

## 13. The new options on a second machine, five runs per arm and seed

**In one sentence:** in five runs per arm and seed on a desktop GPU, the editing command took the git method from 60 to 80 of 90 on log triage, and its cuts never broke where the model's typed cut broke in 5 of 30 runs; the lookup command got every question right in the 11 runs whose cut held; with both commands the model found every answer and scored 84 of 90, and telling it to answer before moving on brought no gain (73); the paper's own method, which moves each batch to a file, scored 73 of 90, and in 5 of its 15 runs one batch never reached a file; on the key-value task the storage line did not help.

### The setup

- **Machine:** Ryzen 7 5800X, 64 GB, RTX 3070 with 8 GB, Windows 11 with WSL2 (Ubuntu 24.04). Docker 29.1, Harbor 0.16.1, Python 3.12.3.
- **Model:** the same file as the Mac's, Qwen3.5-9B Q4_K_M (`unsloth/Qwen3.5-9B-GGUF`, 5.68 GB). Served by llama.cpp 1.1.0-dev (commit `28148b5`), built with CUDA 12.0, with `--fit on` to fit the 6.2 GB the GPU had free, and the same 12,288-token window. It writes about 64 tokens a second, against 15 on the Mac.
- **Sampling:** temperature 0.7 and top-p 0.95, the harness's defaults; top-k 40 and min-p 0.05, the server's; a new random seed for every call. A repeat of the same task is a new run.
- **Tasks:** rebuilt with the same generator and seeds. The generator is deterministic, so the data and questions are those of sections 3 and 12.
- **Runs:** each arm and seed five times, in five rounds of the same 16 trials, one trial at a time: round 1 from 06:24 to 07:22 and rounds 2 to 5 from 12:04 to 16:05, all on 26 November. The output-limit arm ran on seed 44 only. The arm with both commands was added after those five rounds and ran its 15 runs from 17:00 to 17:33, and the same arm with the answer-first paragraph from 18:59 to 19:32. The paper's method (ContextBench's `log_triage.md`, section 12's paper arm) ran its 15 runs on 1 December from 22:15 to 22:54, with `ctxvc_disk=true` so that the record holds the sandbox's files at every commit, on section 12's image for that arm (`python:3.12-slim`; the git arms use the same image with git added). Every trial finished, and the model server answered throughout.
- **Records:** [trajectories/rtx3070/](../trajectories/rtx3070/), with the context snapshots the grader read, in folders named `<arm>-<seed>` for round 1 and `<arm>-r<round>-<seed>` for the others. To read them: `python3 examples/funnel.py trajectories/rtx3070 --csv rows.csv`, then `python3 examples/compare_arms.py rows.csv` for every run's score and the comparisons below. The funnel's score agrees with the grader's on all 125 runs.
- **Comparisons:** the run is the unit, because a run's questions share its failures. The interval is a bootstrap of the runs within each arm and seed. The p-value is a permutation test that shuffles two arms' runs within each seed. Neither is corrected for the number of comparisons.

### Log triage

| Arm | Seed 42 | Seed 43 | Seed 44 | All 15 runs | A run (sd) | Lookups | Counts |
|---|---|---|---|---|---|---|---|
| Git, corrected count (section 12's arm, again) | 24 | 16 | 20 | **60 of 90** | 4.0 (2.1) | 38 of 45 | 22 of 45 |
| Git + lookup command (`generic_git_lookup.md`, `ctxvc_lookup=true`) | 25 | 27 | 24 | **76 of 90** | 5.1 (1.8) | 40 of 45 | 36 of 45 |
| Git + editing command (`generic_git_edit.md`, `ctxvc_edit=true`) | 24 | 26 | 30 | **80 of 90** | 5.3 (0.9) | 45 of 45 | 35 of 45 |
| Git + both commands (`generic_git_lookup_edit.md`, `ctxvc_lookup=true ctxvc_edit=true`) | 29 | 27 | 28 | **84 of 90** | 5.6 (0.6) | 40 of 45 | 44 of 45 |
| Git + both commands, answer first (`generic_git_lookup_edit_answer.md`, the same options) | 24 | 24 | 25 | **73 of 90** | 4.9 (2.1) | 38 of 45 | 35 of 45 |
| The paper's method (ContextBench's `log_triage.md`, no git, `ctxvc_disk=true`) | 27 | 21 | 25 | **73 of 90** | 4.9 (1.4) | 39 of 45 | 34 of 45 |

Each seed is out of 30. Every run, rounds 1 to 5 in order:

| Arm | Seed 42 | Seed 43 | Seed 44 |
|---|---|---|---|
| Git, corrected count | 3 4 6 6 5 | 5 6 0 3 2 | 3 5 6 6 0 |
| Git + lookup command | 6 4 6 6 3 | 6 6 6 3 6 | 0 6 6 6 6 |
| Git + editing command | 5 5 3 5 6 | 5 6 5 6 4 | 6 6 6 6 6 |
| Git + both commands | 6 6 5 6 6 | 6 6 4 5 6 | 5 5 6 6 6 |
| Git + both commands, answer first | 6 6 6 0 6 | 6 3 6 6 3 | 6 6 6 1 6 |
| The paper's method | 6 6 6 6 3 | 3 3 4 5 6 | 6 6 6 4 3 |

Section 12's run of the git arm on the Mac scored 10 of 18. Here round 1 alone gave the git arm 11, the lookup arm 12 and the editing arm 16; over the five rounds, one round of the git arm scored anywhere from 7 to 15.

| Comparison, in questions a run | Difference | 95% interval | p |
|---|---|---|---|
| Editing command against the git arm | +1.33 | +0.33 to +2.40 | 0.043 |
| Lookup command against the git arm | +1.07 | −0.27 to +2.40 | 0.183 |
| Both commands against the git arm | +1.60 | +0.60 to +2.67 | 0.009 |
| Editing command against the lookup command | +0.27 | −0.60 to +1.27 | 0.751 |
| Both commands against the editing command | +0.27 | −0.20 to +0.73 | 0.486 |
| Both commands against the lookup command | +0.53 | −0.27 to +1.53 | 0.406 |
| Both commands, answer first, against both commands | −0.73 | −1.87 to +0.20 | 0.293 |
| Both commands, answer first, against the git arm | +0.87 | −0.53 to +2.27 | 0.324 |
| The paper's method against the git arm | +0.87 | −0.27 to +2.07 | 0.222 |
| Editing command against the paper's method | +0.47 | −0.27 to +1.20 | 0.344 |
| Both commands against the paper's method | +0.73 | +0.07 to +1.40 | 0.091 |
| Counts only: lookup command against the git arm | +0.93 | +0.07 to +1.73 | 0.075 |
| Counts only: editing command against the git arm | +0.87 | +0.13 to +1.60 | 0.071 |
| Counts only: both commands against the git arm | +1.47 | +0.80 to +2.13 | < 0.001 |
| Counts only: both commands against the editing command | +0.60 | +0.27 to +1.00 | 0.016 |
| Counts only: both commands against the paper's method | +0.67 | +0.13 to +1.27 | 0.048 |

| Arm | Cuts | Runs where the cut broke | Their score | The other runs |
|---|---|---|---|---|
| Git, corrected count | 189 typed | 1 of 15 | 2 of 6 | 58 of 84 |
| Git + lookup command | 185 typed | 4 of 15 | 10 of 24 | 66 of 66 |
| Git + editing command | 181 by `ctx.py cut` | 0 of 15 | | 80 of 90 |
| Git + both commands | 183 by `ctx.py cut` | 0 of 15 | | 84 of 90 |
| Git + both commands, answer first | 190 by `ctx.py cut` | 0 of 15 | | 73 of 90 |

- **The typed cut broke in 5 of 30 runs; the command never did.** In those five runs the model wrote `head = t[:i]` in place of the snippet's line that also cuts its own earlier turns, in 11 to 14 of its cuts. Its turns piled up: 28 to 30 messages and 6,700 to 7,700 tokens when the first question came, against 6 messages and about 3,600 tokens in a run whose cut held. The five scored 12 of 30. In the three arms with the command the harness applied all 554 cuts but 18, which the model ran when no block was left in its context; the command said so and changed nothing. Whether the lookup arm's 4 broken runs against the git arm's 1 is more than chance, 15 runs each cannot say.
- **The lookup command was right whenever the context held.** In the 11 lookup runs whose cut held, all 66 questions were right, counts included. All 14 of its lost questions were in the four runs where the cut broke.
- **The git count recipe is still the git arm's main loss.** It got 22 of 45 counts. Where its number can be read, it was too high by 1 to 3 (9 for 8, 18 for 17, 7 for 5, 31 for 28), the error section 12 found. The editing arm used the same recipe and got 35 of 45. These runs do not show why it went wrong less often there.
- **The git arm's other losses.** In round 3, seed 43, the model found all six answers and printed them in a malformed tag (0 of 6), as section 12's seed 43 did. In round 5, seed 44, it spent 24 calls looking for the first question's line, none of them showing it, and their output filled the context to the budget wall after 13 of the 18 operations (0 of 6).
- **With both commands, every answer reached the model.** All 90 questions arrived, and for each the right answer was in an output the model read: the funnel's "found" and "read" are 90 of 90. It scored 84. It never printed three answers it had found, printed two lookups without the message's first word (`deadlock upstream ...` for `retry deadlock upstream ...`), and printed one count wrong. Each of the three it never printed came right after a rewind: the model wrote an old version of `context.txt` over its context file, as the system prompt's history paragraph describes, and moved on to the next question. This arm rewound 5 times in 4 of its 15 runs, all during the questions; the other three arms never did, in 45 runs. When the first question came, its context held 6 to 8 messages.
- **Telling the model to answer first did not fix it.** `generic_git_lookup_edit_answer.md` is the combined text plus one paragraph: print the answer before the marker, and never write an old version of `context.txt` over the context file. With it, rewinds fell from 4 runs to 1, and 11 of the 15 runs scored 6 of 6, against 10 without it. The other four went wrong in other ways. One wrote all six answers in its reply, in a malformed tag (`<<<ANSWER qid=0>>`, 0 of 6). One printed the same answer five times, then rewrote its context with code of its own until it hit the budget wall (3 of 6). One lost three questions to rollbacks (3 of 6). The one that still rewound did it five times (1 of 6). The arm scored 73 of 90, 0.73 a run below the combined text without the paragraph (p = 0.29).
- **The paper's method lost most of its points to batches that never reached a file.** The disk record holds the files at every commit, so each batch can be followed from its arrival (read with a scratch script over the histories, which are not in the repository; the funnel shows the same 7 and 3 questions). Of the 180 batches in the 15 runs, 5 never reached a file, one in each of 5 runs. In three of them (seed 43 twice, seed 42 once) the model's next cut removed that batch from the context too, and 7 questions had no data left anywhere. In `lt-paper-43` batch 10 arrived after step 10; at step 11 the model ran only `echo READY_FOR_NEXT_OP`, its reasoning said "The batch has been offloaded", and its cut at step 12 took batch 10 along with batch 11. That is the error of section 12's seed 43, again on seed 43. In the other two runs the batch stayed in the context, but the model counted over its files only, and 3 counts came out short. The other 7 losses: 5 lookups printed with the message's first word dropped or changed (`timeout reset ...` for `shard timeout reset ...`), all on seed 43, and 2 questions lost to rollbacks in one run. No git arm can lose a batch this way: the history keeps every batch whether the model saves it or not.

### Key-value, with reminders and rollbacks

The settings of section 3, plus `ctxvc_disk=true` (recall on), with and without `ctxvc_manifest=true`, and the output limit `OBS_CHARS=2000` on seed 44. Every run, rounds 1 to 5 in order:

| Arm | Seed 42 | Seed 43 | Seed 44 | All | A run (sd) |
|---|---|---|---|---|---|
| Without the storage line | 0 0 1 2 0 | 1 4 0 6 2 | 5 3 3 5 2 | **34 of 90** | 2.3 (2.0) |
| With the storage line | 0 1 0 0 0 | 2 0 3 6 0 | 1 1 2 3 0 | **19 of 90** | 1.3 (1.7) |
| Output limit 2,000 characters | | | 3 2 0 0 1 | 6 of 30 | 1.2 (1.3) |

Section 3 on the Mac, without the disk record: 2, 2 and 0, so 4 of 18.

| Comparison, in questions a run | Difference | 95% interval | p |
|---|---|---|---|
| Storage line against none | −1.00 | −2.00 to +0.07 | 0.135 |
| Output limit against none, seed 44 only | −2.40 | −3.80 to −1.00 | 0.057 |

- **Runs with the storage line were cut short more often.** The whole stream was delivered in 5 of the 15 runs with the line and in 10 of the 15 without. With it, 6 runs hit the budget wall and 5 the 60-call cap; without it, 2 and 3. So 40 of its 90 questions never arrived, against 19. Of the questions that did arrive, it scored 19 of 50 and the arm without it 34 of 71.
- **The line was right, and the model did not act on it.** It was shown 290 times in the 15 runs. In round 1's seed 44 the model emptied its own file with `sed ... >> f.tmp && mv f.tmp f`. The next line said `your files hold 0; ... 140 are in no file and not in your context`. The model's notes went on saying the file held the keys, and for each question it looked in that file first.
- **The output limit made seed 44 worse:** 6 of 30, against 18 of 30 without it.

### What it means

- **Typing the cut by hand fails often enough to matter.** It broke in 5 of 30 runs on this machine, and those runs scored 12 of 30. A command called by name did not fail in the 45 runs that had it. The editing arm's lead over the git arm (+1.3 questions a run, p = 0.043) comes from fewer failed runs (its worst scored 3) and from counts, which it got right more often with the same recipe.
- **A count that sees only the task's data fixes the count, and the editing command keeps it from depending on the typed cut.** The lookup command lost no question in a run whose cut held. With both commands the model found every answer and got 44 of 45 counts. That arm is the clearest difference in these runs: +1.6 questions a run against the git arm (p = 0.009). Against the editing command alone, its gain is in the counts (+0.6 a run, p = 0.016). What it lost, it lost in writing the answer down.
- **A paragraph against a habit moved the failure elsewhere.** Told not to rewind, the model mostly stopped, but the runs that went wrong found other ways to; the combined text without the paragraph is still the best arm here. The rewind comes from the system prompt's history paragraph; the method texts never use it.
- **The paper's own method did no better here.** It scored 73 of 90, between the git arm (60) and the editing arm (80). With both commands the git method scored 0.73 a run more (p = 0.09), most of it in counts (p = 0.048). The paper's method lost its points mainly the way section 12 saw once: a batch the model takes to be in a file that no file holds. Nothing in the run flagged it; the disk record names the batch and the step.
- **Telling this model where its data is did not help.** The storage line was accurate, the model did not act on it, and its runs ended early more often. The same happened when the guard refused its edits (section 9).
- **One run per arm and seed was not enough.** Round 1 alone put the editing arm 5 questions ahead of the git arm. Over five rounds the lead is 20 of 90, and one round of the git arm scored anywhere from 7 to 15 of 18.
- **Limits:** one machine and one model; three task seeds, five runs each; the output limit on one seed. The two arms with both commands were added after the others had run, and ran after them; the paper's method ran five days later still. The p-values are not corrected: for the six comparisons of an option against its first arm, a Bonferroni correction (0.008) leaves none, the arm with both commands against the git arm (p = 0.009) only just missing it. This machine's llama.cpp is newer than the Mac's, so scores differ from the Mac's even for the same arm.

## 14. The same comparison on the Mac: the paper's method, both commands, and the commands without the method text

**In one sentence:** on the Mac, with five runs per arm and seed, git with both commands scored 88 of 90 and the paper's method 67, the same direction as on the desktop GPU (84 and 73), and over both machines 1.07 questions a run apart (p = 0.002); in 6 of the paper's 15 runs a batch never reached a file, three times right after the model's reasoning said it had; given the same commands but not the method text, the model almost never used them and scored 8 of 90.

### The setup

- **Machine:** the Mac of sections 1 to 12 (Apple M4, 24 GB), Docker through Colima, Harbor 0.16.1.
- **Model:** the same file, Qwen3.5-9B Q4_K_M, served by llama.cpp 1.0.0 (build 12359, commit `b1b770d`) on Metal with `scripts/serve_local.sh`: the server of sections 3 to 12, older than the GPU's, with the same 12,288-token window. Sampling as in section 13: the harness's temperature 0.7 and top-p 0.95, the server's defaults otherwise, a new random seed for every call.
- **Tasks and settings:** section 12's log triage, seeds 42, 43 and 44, built with `scripts/make_logtriage_tasks.sh` and run with `PREFIX=lt BUDGET=10240 scripts/run_pilot.sh`, with `ctxvc_disk=true` in every arm. All three arms used the image with git (`ctxvc-git:3.12-slim`); section 13's paper arm used `python:3.12-slim`, the same image without git, which that arm does not use.
- **Three arms:**
  1. **The paper's method:** ContextBench's `log_triage.md`, as in sections 12 and 13.
  2. **Git with both commands:** `generic_git_lookup_edit.md` with `ctxvc_git=true ctxvc_lookup=true ctxvc_edit=true`, section 13's best arm.
  3. **Git with both commands, no method text:** the same three options and no method text. The system prompt still describes the history, `lookup.py` and `ctx.py`, as in arm 2. What is missing is the text that says to cut each batch the turn it arrives, and how to search.
- **Runs:** each arm and seed five times, one trial at a time, from 21:07 on 1 December to 10:25 on 2 December. Arms 2 and 3 ran first, alternating, in five rounds of the three seeds; arm 1 ran after them, in five rounds. One run of arm 1 had been started first; it was stopped after seven minutes, when the order was changed, and deleted. A run took a median of 10 minutes in arm 1, 10 in arm 2 and 33 in arm 3.
- **Two runs of arm 3 were cut off by the sandbox:** a command did not return within Harbor's 120 seconds, and Harbor ended the trial before the grader ran (`lt-gitbare-r2-43`, whose last commands were `find / -name "*batch*.txt"` and the like, and `lt-gitbare-r5-42`). Their context snapshots were graded afterwards with the task's own grader (`contextbench.harbor.reward`, the module the task's `test.sh` runs), which on a run it had already graded gives the same result. Both scored 0.
- **Records:** [trajectories/mac/](../trajectories/mac/), laid out as `rtx3070/`, in folders named `<arm>-r<round>-<seed>`: `lt-paper`, `lt-gitlookupedit` and `lt-gitbare`. To read them: `python3 examples/funnel.py trajectories/mac --csv rows.csv`, then `python3 examples/compare_arms.py rows.csv`. The funnel's score agrees with the grader's on all 45 runs.

### The scores

| Arm | Seed 42 | Seed 43 | Seed 44 | All 15 runs | A run (sd) | Lookups | Counts |
|---|---|---|---|---|---|---|---|
| 1. The paper's method | 24 | 22 | 21 | **67 of 90** | 4.5 (2.0) | 36 of 45 | 31 of 45 |
| 2. Git, both commands | 29 | 29 | 30 | **88 of 90** | 5.9 (0.4) | 44 of 45 | 44 of 45 |
| 3. Git, both commands, no method text | 3 | 3 | 2 | **8 of 90** | 0.5 (0.7) | 8 of 45 | 0 of 45 |

Every run, rounds 1 to 5 in order:

| Arm | Seed 42 | Seed 43 | Seed 44 |
|---|---|---|---|
| 1. The paper's method | 4 6 5 6 3 | 6 5 6 5 0 | 5 0 6 4 6 |
| 2. Git, both commands | 6 5 6 6 6 | 6 5 6 6 6 | 6 6 6 6 6 |
| 3. No method text | 0 1 1 1 0 | 1 0 2 0 0 | 0 0 2 0 0 |

| Comparison, in questions a run | Difference | 95% interval | p |
|---|---|---|---|
| Both commands against the paper's method | +1.40 | +0.47 to +2.47 | 0.008 |
| Counts only | +0.87 | +0.33 to +1.47 | 0.020 |
| Lookups only | +0.53 | +0.07 to +1.07 | 0.113 |
| No method text against both commands | −5.33 | −5.73 to −4.93 | < 0.001 |
| Both machines: both commands against the paper's method, within machine and seed | +1.07 | +0.50 to +1.70 | 0.002 |

The two machines side by side:

| | GPU (section 13) | Mac | Both |
|---|---|---|---|
| The paper's method | 73 of 90 | 67 of 90 | 140 of 180 |
| Git, both commands | 84 of 90 | 88 of 90 | 172 of 180 |
| Paper runs with a batch that never reached a file | 5 of 15 | 6 of 15 | 11 of 30 |

### Where the paper's method lost its points

The disk record holds the sandbox's files at every commit, so each batch can be followed from its arrival (read with a scratch script over the histories, which are not in the repository; the funnel, which reads the files off the commands instead, points to the same six runs). Of the 180 batches in the 15 runs, 10 never had all their lines in a file at any commit, in 6 runs.

- **Three times the model said it had saved one.** In `lt-paper-r1-42`, `lt-paper-r1-44` and `lt-paper-r3-42`, on the turn after a batch arrived the model ran only `echo READY_FOR_NEXT_OP`. Its reasoning said "The batch has been offloaded", "The batch 0007 has been offloaded" and "The batch is now on disk at /tmp/ctx_offload/log-0009.log". No such file was ever on the disk: that run's files are `log-0000.log` to `log-0011.log` without `log-0009.log`. Two steps after the batch arrived, the model's next cut removed it from the context, and each run got one count short (16 for 17, 4 for 6, 16 for 17). It is the slip of section 12's seed 43 and of three runs in section 13.
- **Twice the batch stayed in the context,** and the model counted over its files only: 3 counts short (`lt-paper-r4-44`, `lt-paper-r5-42`), as in section 13's other two runs.
- **Once five batches were lost to rollbacks.** In `lt-paper-r2-44` the harness's rollbacks at the context limit removed batches 6, 8, 9, 10 and 11 before the model had saved them. Two questions and one printed answer went with later rollbacks, and the run scored 0 of 6.
- **One run printed every answer in a malformed tag** (`<<<ANSWER qid=0>>`, `lt-paper-r5-43`, 0 of 6) with all 240 lines in its files, as one run of section 13's answer-first arm did.
- **The other five:** two answers found and never printed, two lookups printed wrong, one question removed by a rollback.

So 12 of its 23 lost questions trace to batches that were in no file.

### What the other two arms did

- **With both commands, 88 of 90.** Every question arrived and its answer was found. One answer was found and never printed: after the count, the model ran `ctx.py list` and moved on (`lt-gitlookupedit-r2-42`). The funnel finds another printed but in no snapshot the grader read (`lt-gitlookupedit-r2-43`). The history has no rollback in any of the 15 runs.
- **Without the method text, the model almost never used the commands.** In 15 runs it ran `ctx.py` twice, both in one run, and never ran `lookup.py` or `git`. In every run it made up its own way of saving: files of its own naming (`/tmp/log_batch_N.txt`, `/tmp/logs/batch_N.txt` and others). Its context kept filling: 74 rollbacks in 15 runs, against 9 in the paper's method and none with both commands. 11 of its runs ended before all 18 operations were delivered (7 at the budget wall, 2 at the 60-call cap, 2 on the sandbox error), so 55 of its 90 questions never arrived. Of the 35 that did, it scored 8, all lookups.

### What it means

- **On two machines, the commands did better than the paper's method.** 88 against 67 here and 84 against 73 on the GPU: over both, 1.07 questions a run (p = 0.002). Most of the gap is batches the paper's method never saved. The git history keeps every batch whether the model saves it or not.
- **The model's word that it saved something is not evidence.** Three times here and three times on the GPU, the model's reasoning said a batch was saved, and the disk record shows it was not. Nothing in the run flagged it. The CLM paper reports the same slip in aggregate: with an instruction to back up, 23% of edits had no backup (its Figure 7). The disk record names the batch and the step.
- **The commands were used only when the method text said how.** With the method text, the model cut every batch with `ctx.py` and searched with `lookup.py`. With the same commands described only in the system prompt, it ran them twice in 15 runs. For the open question of how little it takes to get the model to look: a paragraph in the system prompt was not enough here; the step-by-step text was.
- **Limits:** one model; three seeds and five runs per arm and seed on each machine. Here arms 2 and 3 ran before arm 1; on the GPU the paper's arm ran five days after the commands arm. The Mac's llama.cpp is older than the GPU's. The p-values are not corrected for the number of comparisons. The script that follows batches through the disk record is not in the repository, because the histories it reads are not either.
