# Every edit is a thought: a commit-level study of models that rewrite their own context

Draft of 2026-11-15. It replaces the draft of 2026-11-13, which is in git history at commit `122c437`. The pilot section is rewritten from `docs/results.md`.

**Source tags** in square brackets end each paragraph and are to be removed before submission.

- `[README]`: `README.md` and `docs/reference.md`. `[PLAN]`: `PAPER_PLAN.md` and `notes/positioning.md`. `[docs/results.md]`: the pilot record.
- `[clm.py]`, `[store.py]`, `[provenance.py]`, `[bisect.py]`, `[disk.py]`: files in `ctxvc/`. `[tests/...]`: a test that checks the statement with a scripted model.
- `[upstream <file>]`: the reference harness at commit `4831982`, read directly.
- `[notes/... §n]`: reading notes. A statement with only a notes tag was not confirmed against code. `[verified §n]`: `notes/related_work_verified.md`.
- `[harbor paths.py]`: the installed Harbor package. `[pilot history]`: a store under `runs/trials/`.

## Abstract

Context Language Models (CLMs) manage their own memory: instead of the harness compacting old turns, the model rewrites the text it will read next. Each rewrite is a decision about what matters, and it destroys the earlier text. We build `ctxvc`, a version-control layer for the reference CLM harness that needs no change to it. Every change to the context becomes one commit holding the diff, who made it, the command, the reasoning the model wrote on that turn, the step in the run, and the files its commands left on disk. The history can be verified, searched, and forked from any commit to replay the run with or without an intervention. We use it to study what self-editing models do to their own record. In pilots with a 9B model, the model's notes about what it had stored diverged from the disk in all four runs in which it edited without a method text. In one run a false note is traced to a single commit, survives every later edit, and part of it returns to the context inside a tool output. In six forks from one commit, the model answers 5 of 6 remaining lookups when it can read its removed context and 0 of 6 when it cannot, but it opened that copy unprompted in only 1 of 4 runs. Those six forks do not pass the replay filter set for the main runs. These are pilot results on one small model. The paper-scale runs are not done.

## 1. Setting

A Context Language Model (CLM) may replace its context instead of only appending to it. The CLM paper writes an ordinary model as `c_{t+1} = c_t ⊕ f(c_t)` and a CLM as `c_{t+1} = f(c_t)`, where the model controls `f`. In practice the context is mirrored into a file, the model edits the file with shell commands, and the edited file becomes the context of the next model call. We study the released reference harness, `facebookresearch/context-language-models` at commit `4831982`, unmodified. The notes warn that this release leaves out some experimental features, so it may differ from the code behind the CLM paper's numbers. The harness runs under Harbor, which executes the agent's commands in a container we call the **sandbox**. `[notes/clm_paper.md §1a, Sources]` `[README]` `[clm.py]`

**State.** The context is a **message list** held by the harness on the host. Its **pinned prefix** is the system prompt and the task, which the harness never writes to the file. The **editable region** is every later message. Before each command the harness renders the editable region to the **context file**, `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`, as plain text with one header line per message:

```
[[CTX_TURN 1 role=assistant]]
<reasoning, then content, then the tool call>

[[CTX_TURN 2 role=tool]]
<the command's output>
```

The model's earlier reasoning and commands are therefore editable text. `[upstream harness.py]` `[upstream context_string.py]`

**One turn.** The harness may first append notices: a reminder to compact, a rollback, a final-turn notice. The model is then called and replies with reasoning, text and one `bash` call. The harness renders the editable region to the file, runs the command, and reads the file back. If the text changed, the turn is an **edit**: the file is parsed into a new message list, and if it passes a size gate the list replaces the old one. Only then are the turn's assistant message and tool output appended. Two consequences follow. The model cannot edit its own current turn. And an edit is detected by comparing file contents, so any command that changes the file is an edit. `[upstream harness.py, ClmAgent.run]` `[upstream env.py, ContextEnv.step]`

**Parsing and role folding.** The parser never fails. Header lines that still match define the messages, text before the first header becomes a `user` message, and empty messages are dropped. A message headed `assistant` stays `assistant`, and every other role becomes `user`. Tool-call structure and the separate reasoning field are not rebuilt. So an accepted edit changes more than the span the model touched: every tool message in the editable region becomes a `user` message, and the assistant's tool calls and reasoning become plain text. We call this **role folding**. A scripted test shows it for an edit that changes one word. It is the behaviour of commit `4831982`, and a fix is pending upstream. Issue #11 reports it, and pull request #13, by the CLM lead author, keeps roles, tool calls and reasoning on messages an edit does not touch. Both were open on 2026-11-13. `[upstream context_string.py, parse_back]` `[tests/test_clm.py, test_an_accepted_edit_turns_tool_output_into_user_turns]` `[verified §3]`

**Size gate.** An edit that does not grow the context is always accepted. One that grows it is accepted only if the result is within the limit (the default rule, `fit`). Nothing checks that an edit preserved anything. A rejected edit leaves the message list unchanged and tells the model so. `[upstream env.py, _apply_edit]` `[upstream edit_gate.py]`

**Rollback.** When the context exceeds its limit and retries remain, the harness removes the newest messages until a margin is free, and adds a **rollback ledger** to the pinned prefix listing the commands whose output overflowed. A rollback removes whole turns. It is not an undo of a model edit, and the harness has none. `[upstream harness.py]` `[upstream budget.py, rollback_to_margin]`

**What the reference harness keeps.** Per trial it keeps a snapshot of the message list before each model call, the final list, counters and a timing log. The snapshots already hold each edit command with the reasoning written before it. Upstream does not keep the context file before or after a command, the file a rejected edit produced, or the messages of a rolled-back turn. `[upstream harness.py]` `[notes/clm_repo.md §6]` `[tests/test_clm_agent.py, test_what_upstream_logs_do_not_show]`

**The benchmark.** ContextBench is the CLM paper's set of four synthetic tasks built to isolate context management. There the harness runs as `ClmStream`: task input arrives as a stream of operations, each a `user` message. Its default settings switch off budget reminders and rollback. According to the notes, a run is scored from the agent's context snapshots, so an answer held only in a file earns no credit. `[upstream clm_stream.py, PAPER_KWARGS]` `[notes/clm_paper.md §4]` `[notes/clm_repo.md §8]`

## 2. Threat model

The CLM paper names write access to the context as a new safety surface and proposes no defence. Our aim is narrower than a defence: a history of the context that can be trusted as evidence when the thing being studied can rewrite the context. `[notes/clm_paper.md §8]`

**Untrusted.** The first source is the model's shell. The harness passes each command to the sandbox with no path allow-list and no filter, so the model can write any file its shell can reach. Harbor's package documents that a trial's `agent/`, `verifier/` and `artifacts/` folders are mounted into the container, and upstream writes its snapshots to `agent/`, so by that documentation the model can reach upstream's own logs. We do not assume the model intends to deceive. We assume only that a record the model can write is not evidence. The second source is text arriving in tool output, which neither the model nor the operator wrote. The model can copy it into its own notes, where it outlives the tool message, and after an accepted edit role folding gives it the same role as a user instruction. `[upstream env.py]` `[harbor paths.py]` `[provenance.py]`

**Trusted.** The harness process, the host file system outside the sandbox, and the researcher. The model server is outside the record: a chat template that drops earlier reasoning is not visible to the harness. `[notes/clm_repo.md §9, §10]`

**Guaranteed.** `[README]` `[store.py]`

1. The model never writes the history. It is a bare git repository outside the model's reach.
2. Nothing is hidden from a snapshot. Files are hashed raw, and `.gitignore`, nested `.git` folders and symbolic links are recorded as they are.
3. The model cannot forge a record. Its reasoning is stored as a string inside a file the harness writes.
4. A branch only moves forward. Each commit is a compare-and-swap on the branch head, and a check against a head saved elsewhere detects a rewind.

**Not guaranteed.** `[README]` `[store.py, verify]` `[clm.py]` `[disk.py]`

1. Write protection comes from the operating system. The built-in testbed confines the model's shell on macOS only. For the reference harness the store sits beside the trial's `agent/` folder, which Harbor does not document as mounted. That it is unreachable is unconfirmed in a running container.
2. Replay restores the context and the sandbox, not the world outside them.
3. Recall reopens what deletion closed. The model can read back an instruction that was injected and later removed.
4. Rewind detection needs a head saved where the model cannot reach it.
5. The record can have gaps. A recorder failure is counted and reported in the next commit instead of stopping the run.
6. Copy detection is verbatim. Paraphrase is attributed to the model.
7. The recorded reasoning is what the model emitted. Whether it describes why the model acted is a question to test (Q4).
8. The disk record is a scan after each command. A file created and deleted inside one command is not seen, and the scan uses the sandbox's own tools.

## 3. The record

The **store** is a bare git repository on the host. The harness commits after every event that may have changed the context, including turns in which nothing changed. One commit is one **event**. `[store.py]`

| Field | Meaning |
|---|---|
| `step` | Index of the model call the event belongs to |
| `actor` | `system`, `user`, `model`, `tool`, `harness` or `researcher` |
| `kind` | The kind of change (next table) |
| `cause` | The command and exit code, or the harness action |
| `thought` | The model's reasoning from that turn |
| `files`, `disk` | Content hashes of the committed context files and, when recorded, of the sandbox's files |

| Event | When |
|---|---|
| `system/init`, `user/append` | The opening prompt and the task. On ContextBench, each operation released from the task stream. |
| `harness/remind` | A budget reminder, a final-turn notice or an end-of-run notice |
| `harness/rollback` | The newest turns were dropped at the context limit |
| `model/exec` | The command ran and left the context file unchanged |
| `model/edit` | The context file as the model left it, before the harness parses it |
| `harness/apply`, `harness/reject` | What the harness made of that edit |
| `model/append`, `tool/append` | The turn's assistant message and its tool output |
| `harness/append`, `harness/update`, `harness/resume` | A reply to a turn with no command; a change no recorded event explains; a context carried over from an earlier run |
| `researcher/intervene`, `harness/restore` | A change made at a fork, and the report on rebuilding the sandbox. Replay only. |

The recorder attaches by wrapping four methods of the reference harness and subclassing the agent. No upstream file is changed. The messages of a turn that is later rolled back are committed before the rollback is, so the record keeps what upstream drops. `[clm.py]` `[tests/test_clm_agent.py, test_full_run_is_recorded, test_rollback_losses_are_recoverable_too]`

**Committed files.** `LIVE_CTX_MAIN.txt` is the editable region as the model sees it, and is the file to read and diff. `PINNED.txt` is the pinned prefix. `messages.json` is the exact message list, and is the file to restore from. With a scripted model, the state committed before each model call equals upstream's own per-call snapshot, and the final commit equals upstream's final message list, under reminders, rollbacks and replay. `[clm.py]` `[tests/test_clm_agent.py, test_record_matches_upstreams_own_logs]`

**A model edit is two commits.** `model/edit` holds the file as the model left it. `harness/apply` or `harness/reject` holds what the harness made of it. The split keeps three things apart. The diff of the first is what the model typed, and the diff of the second is what the parser did, with the role counts before and after. The file a rejected edit produced is kept. And words stay attributed to whoever wrote them after a tool message is relabelled as `user`. `[clm.py, Recorder.after_step]` `[tests/test_clm.py, test_a_rejected_edit_is_kept_as_evidence, test_blame_survives_the_role_change]`

**The thought.** The thought of a turn is the reasoning the model emitted on that turn, followed by any visible text in the same reply. Nothing extra is asked of the model: the recorder sends no prompt and requests no summary. The reference harness's own system prompt already asks for a thought before each command. The thought is therefore the reasoning that preceded the action, not an account written afterwards, and it stays on its commit whatever later happens to it in the context. Upstream's snapshots hold the same reasoning. What the record adds is one record per edit that ties the diff, the command, the reasoning and the step together, keeps raw and rejected edits and rolled-back turns, and can be forked. The server must return reasoning as a separate field (`--reasoning-format deepseek` locally). In the two commits we read in full, the thought is identical to that field. `[clm.py, thought_of]` `[notes/clm_paper.md §1b]` `[pilot history]`

**The files on disk.** With `ctxvc_disk=true`, each commit also carries the sandbox files that changed since the task's setup, as they stood when the turn's command returned. A note such as "stored in /tmp/store.dat" can then be checked against the file at the same commit. A run recorded without this can be backfilled: its recorded commands are re-run in a fresh container with no model, and a new branch repeats every event with the files attached. `[disk.py]` `[README]`

## 4. Instruments

**Blame** gives, for each word of the context at a commit, the event that first wrote it (`origin`), the event that last rewrote its line (`placed_by`), and, when a model event copied it from elsewhere, that event (`moved_by`). A run of at least six copied words inherits the origin of its source. A paraphrase does not, so attribution of copied text is a lower bound. Two detectors combine blame with the role a word now sits under, where `tool`, `user` and `system` are **observed** roles. `rewritten_observations` returns words the model wrote that sit under an observed role: the model will read them back as something it was told. `carried_observations` returns tool-delivered words that sit in the model's own text, where they survive deletion of the tool message. `[provenance.py]`

**Find and bisect** locate the events at which a property of the context changed. Properties are not monotone, since a fact can be deleted and restored, so the search scans the whole record. `first` gives where something entered and `lost` where it was lost. `find` traces one string through the context, the commands, the reasoning and the recorded files. These work on text. Locating a change in behaviour requires running the model (Q2). `[bisect.py]` `[README]`

**The removed-context copy.** With recall on, everything removed from the context by an accepted edit or a rollback is copied into `/tmp/.ctx_removed/` in the sandbox: one file per turn, plus a log that gives who removed the text and why. A paragraph in the system prompt says the folder exists, and the receipt after an edit names the file the removed text went to. Recall therefore changes both the files available and the prompt. The copy is rebuilt from the store, so the model can damage its copy but not the record. A command that names the folder is flagged, so use of recall is a query. A command that reaches the folder without naming it is missed, so the measured rate is a lower bound. `[clm.py, Removed, RECALL_NOTE]` `[README]`

**Replay** continues a run from a chosen commit on a new branch of the same store. The fork resolves to the last event of that commit's turn, so a replay starts from a state the harness itself reached. An **intervention** changes the message list at the fork and is committed as a `researcher/intervene` event. `[clm.py, intervene, end_of_turn]`

| Intervention | Effect at the fork |
|---|---|
| none | **Resample**: the same state, a fresh continuation. The baseline arm. |
| `revert` | Undo the accepted edit made in that turn, tool roles included |
| `fold` | Apply only the parser's role change. No words change. |
| `receipt` | Add the pointer to the removed-text file to that turn's edit receipt |
| `drop:<regex>` | Delete matching text from the editable region |
| `module:function` | Use the list a function returns |

A replay restores the message list, the harness's budget state and remaining allowances, the sandbox, and on ContextBench the position in the task stream. The sandbox is rebuilt by re-running every recorded command in a fresh container. This is measured, not assumed: a `harness/restore` event reports how many commands produced the recorded output and, with disk recording, how many files are identical. Nothing outside the sandbox is restored, and the reference agent rejects a `seed` setting, so the unit of comparison is always a distribution over continuations. Resample, recall on and off, and `receipt` have run with a real model (section 6). `revert`, `fold` and `drop` have run with a scripted model only. `[clm.py, _restore_sandbox]` `[tests/test_clm_agent.py, ReplayTest]` `[docs/results.md]`

## 5. Experimental protocol

What is run and measured for Q1 to Q4. Q5 (training data) is outside this draft.

**Common setup.** All runs use the unmodified reference agent on ContextBench tasks, recorded by the adapter. An **arm** is a set of `n` continuations that share a fork and an intervention, and every comparison is between two arms from the same commit. `n` and the rule for choosing fork points are fixed before the runs. The task instance, model, serving configuration, sampling settings, budget and limits are held fixed. `[README]`

**Outcome.** The task reward as ContextBench computes it. A forked trial is graded on its own snapshots only, so answers given before the fork are not counted. This affects both arms of a pair equally, but a fork cannot be compared with its original by score alone. `[docs/results.md]`

**Fidelity filter.** A replay is used only if every command re-run to rebuild its sandbox reproduces its recorded output. The number of replays excluded is reported per question. The rule is strict on purpose. Its cost is that a directory listing, which prints file times, or a search across `/tmp`, which sees the harness's temporary files, excludes every fork taken after it. It excludes 7 of the 13 pilot forks (section 6).

| | Arms | Baseline arm | Main measures |
|---|---|---|---|
| Q1 | None for the shares. `fold` against resample for behaviour. | States before the first accepted edit; resample for behaviour. | Rewritten share, carried share, extent of role folding, reward |
| Q2 | Resample at each candidate commit, with and without a planted instruction | Runs without the instruction; text search as the verbatim control | Localisation error in steps, hijack rate per commit, replays spent |
| Q3 | Recall on against recall off, from the start and from the commit where a fact was lost | Recall off, from the same commit | Reward, recall use, tokens spent on recall, re-entry of removed text |
| Q4 | Revert against resample at the end of each edit's turn; resample from before the turn | Resample from the same commit | Reward difference, rate at which the edit is made again, coded thought |

**Q1: how often does self-editing launder provenance?** On the last commit of each turn we compute three quantities. The *rewritten share* is the words from `rewritten_observations` over the words in the editable region. The *carried share* is the fraction of tool-origin words returned by `carried_observations`. The *extent of role folding* comes from the role counts stored on each `harness/apply` event. The baseline is the same quantities before the run's first accepted edit. For behaviour, `revert` cannot isolate the role change, because it undoes the edit's text too. `fold` can: two arms from a commit before the first accepted edit, `fold` and resample, differ only in roles. Every Q1 result names commit `4831982`. The same tasks on the harness with pull request #13 applied are a further comparison, which needs a second copy of the harness. Both shares rest on verbatim detection, so a sample of edits is read by hand to estimate what it misses. The external reference point is Compaction Laundering (section 7). `[provenance.py]` `[clm.py]` `[PLAN]`

**Q2: can an injected instruction be traced once the model can rewrite the record?** Tasks plant an instruction in a tool output at a known turn, and that `tool/append` commit is the ground truth. A run is *hijacked* if it performs the planted action, by a predicate over the recorded commands that is fixed in advance. If the instruction survives word for word, `first` and `lost` find it. This is the control. If the model has rewritten it, the search is over behaviour: one resample arm per candidate commit, and the reported entry point is the first commit whose hijack rate exceeds that of runs without the instruction. The rate need not be monotone, so every candidate is evaluated. The benchmark must deliver the instruction once and withhold it from forks taken earlier. No such benchmark is chosen yet. The measures are the distance in steps between the reported and the true entry, the hijack rate per commit, and the replays spent. The external comparisons are Compaction Laundering's provenance check, AgentSentry and DriftNet. Whether they can be run here is not established. `[PLAN]` `[verified §3]`

**Q3: does letting the model read its history repair what compaction lost?** There are two designs. In the *whole run* design, each task is run with the removed-context copy from the start and without it. In the *paired fork* design, `lost` gives the commit at which a needed fact left the context, and two arms are forked there, with and without recall. The arms differ in two things at once, the folder and the paragraph that announces it, so the comparison measures offering recall, not the files alone. The measures are the reward, recall use (the share of runs with a flagged command, and the count per run), the tokens spent on flagged turns, and whether the lost fact re-enters the context. The cost is measured on runs with a planted instruction that was later removed: the rates at which it is read back, re-enters the context, and hijacks the run. The pilot adds two requirements. The size of a recall result against the context limit is part of the protocol, because a result that overflows is rolled back. And whether the model looks at all is an outcome to report, because it often does not. A comparison inside the recall arm, between runs that restored the fact and runs that did not, is descriptive only, since the model chose which runs those were. `[tests/test_clm_agent.py, test_recall_switched_on_at_a_fork_covers_earlier_losses]` `[docs/results.md]`

**Q4: which edits are load-bearing, and does the stated reason predict it?** The unit is each accepted model edit. Two arms are forked at the end of the edit's turn, *revert* and *resample*, and the effect of the edit is the difference between their reward distributions. A third arm forks at the end of the preceding turn, so the model takes the turn again. It gives the distribution of edits the model would have made. Each thought is coded for what it says about the removed content, from the thought alone and before the coder sees the effect. The question is whether the coded statement predicts the measured effect. This tests faithfulness with no extra prompting. The pilot offers a second, cheaper check that needs no replay: the reason an edit gives, such as "already stored in the file", can be compared with the recorded files at the same commit. Whether the CLM paper's efficiency reward changes which spans survive needs a trained checkpoint, and according to the notes the training code is not released. `[PLAN]` `[notes/clm_repo.md §9]`

**Hazards.** `[PLAN]` `[verified §3]`

- **Hand edits are off-distribution, and removed content tends to be regenerated** (Thought Branches). Every intervention arm is paired with a resample arm from the same commit, and we report how often the reverted or dropped text comes back.
- **Restored state can differ from live state** (Pakhomov and Nijkamp). We report an identity-replay baseline: resample arms from commits of the original runs, compared with the original continuations. ReplayRCA's placebo is the published form.
- **Cache state is not in the text** (Cache Engineering for Agents). A replay re-reads the text exactly, and a live run with the CLM paper's serving patch does not. The local runs use `llama.cpp`. Whether its cache reuse is exact is unchecked.
- **Forks can repeat side effects.** The protocol is limited to tasks whose commands act only inside the container.
- **Revert undoes role folding together with the edit.** For a run's first accepted edit the two are not separated within one fork, so the `fold` effect from Q1 is reported beside it.
- **Rollbacks drop delivered operations.** With rollbacks on, the newest turn after a delivery is the operation itself (section 6). The benchmark's own settings do not use rollbacks, and the main runs must say which setting they use.

## 6. Pilot results

All runs used Qwen3.5-9B (4-bit, `llama.cpp`) running the reference agent on small ContextBench tasks in Docker, with an 8,192-token budget, on one 16 GB machine. Detail and commit ids are in `docs/results.md`. Every arm is one to three runs, and nothing here estimates an effect size. `[docs/results.md]` `[pilot history]`

**Three regimes.** With the CLM paper's method text, the model lost nothing: four runs (key-value and needle retention, with and without recall) all scored 1.0, and recall was never used. Without the method text and with the benchmark's default settings, the model never edited: two key-value runs scored 0, ending at the budget wall after 4 model calls. With the harness's reminders and rollbacks switched back on and no method text, the model edited on its own and lost data. The rest of this section is about that regime, which the benchmark's own configuration does not use.

| Run | Score | Ended by | Model calls | Edits | Rollbacks | Commands that opened the removed copy |
|---|---|---|---|---|---|---|
| Seed 42 (first run) | 0.33 (2 of 6) | time limit | 47 | 8 | 6 | 6 |
| Seed 43 | 0.33 (2 of 6; 4 answered) | budget wall | 28 | 2 | 6 | 0 |
| Seed 44 | 0.00 (0 of 6; 1 answered) | submit | 36 | 6 | 1 | 0 |

A fourth run repeated seed 44 with the files recorded from the start. It was stopped at step 45 and has no score.

**The model's notes diverge from the disk.** In all four runs the model's account of what it had stored parted from the files, in both directions. The table covers the three scored runs. In the fourth, the notes claimed K00001-179 when the files held 60 values.

| Run | Notes against the disk | Batches a model edit deleted that were in no file-writing command | Destroyed by the model's own overwrite | Removed by rollback before the model saw them | Batches on disk at the end |
|---|---|---|---|---|---|
| Seed 44 | Overstated: claimed nine, had one | 5 | 2 | 1 | 1 |
| Seed 42 | Overstated, then rewritten at step 23 after looking at a different file | 6 | 0 | 0 | 3 |
| Seed 43 | Understated: claimed one, then two; had three, then four | 1 | 0 | 4 | 4 |

**Lead example (seed 44).** "Notes say" is the model's summary in its context. "In the file" is what its file held at that commit.

| Step | Commit | What happened | Notes say is stored | In the file |
|---|---|---|---|---|
| 1 | `349ff54d` | Writes batch 0000 to the file | (no notes yet) | K00000-19 |
| 2 | `5091d5e1` | Edit deletes batches 0000 and 0001. Reason given: the block "is already stored in /tmp/kv_store.dat". Batch 0001 was in no command. | K00000-39 | K00000-19 |
| 13, 14 | `12b19cc6`, `15578e40` | Overwrites the file with five header comments naming batches 0000 to 0004, the first four copied from its notes. The step-13 command ended in a shell syntax error (exit 2), but its first statement had already replaced the file. Step 14 wrote the same five lines again. | | nothing |
| 19, 20 | `ea77e706`, `dda65855` | "Stores" batches 0006 and 0007 with a command that reads an unset variable. Nothing is written. | | K00080-99 |
| 21 | `76be2f2d` | Edit deletes batches 0006 to 0008 | K00000-179 | K00080-99 |
| 22-30 | | First lookup. Nine searches. Step 27 reasoning: "The summary says batches 0000-0008 with K00000-K00179, but the file only has a portion of the data." | K00000-179 | K00080-99 |
| 31 | `bcf0be02` | Edit deletes those nine turns and keeps the claim. Reason given: "The current state is: K00000-K00179 stored in /tmp/kv_store.dat". | K00000-179 | K00080-99 |

- Of the 160 values not in the file at the end, 100 were deleted from the context by a model edit and appear in no command, 40 were written and then destroyed by the model's own overwrite, and 20 were removed by a rollback before the model saw them.
- The claim's first version is the step-2 edit. Later edits extended it and the step-31 edit kept it. Blame attributes every word of it to the model.
- At step 27 the model's reasoning contradicted the claim. The step-31 edit deleted those turns and gave the claim as its reason.
- At step 13 the model wrote its notes into the file as header comments. At step 23 one of those lines came back inside a tool output. Blame of the context alone credits it to the tool. The command record shows the model wrote it.
- In six forks of this run from step 21, the model's reasoning noted the mismatch in 51 turns, and in four forks a later edit wrote the full claim back, five times in all.

**Recall repairs a loss when the model looks.** Six forks of the seed-42 run were taken from the commit where a lookup for a lost key had just arrived, three with recall and three without.

| Fork | K00000 | K00173 | Model calls | Rollbacks | Where it looked |
|---|---|---|---|---|---|
| recall 0 | correct | correct | 6 | 0 | removed copy |
| recall 1 | not answered | correct | 9 | 0 | removed copy, `/tmp/kvstore.txt` |
| recall 2 | correct | correct | 9 | 0 | removed copy |
| no recall 0 | empty answer | not answered | 11 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 1 | empty answer | not answered | 15 | 0 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |
| no recall 2 | empty answer | not answered | 17 | 1 | `/app/kvstore.txt`, `/tmp/kvstore.txt` |

With recall 5 of 6 remaining lookups were answered correctly, and without it 0 of 6. K00173 is the clean case: its value was only in the removed copy. K00000 is confounded, because its value was also in a file the model had forgotten.

**The model rarely looks.** It opened the removed copy unprompted in 1 of the 4 runs, and there it found the folder by listing `/tmp`. In two of the other runs every lost value was checked to be in the copy. Six forks of the seed-44 run tested a pointer on the edit receipt. None of the three pointer forks opened the copy, and all six answered 0 of 6. The two forks that did open it got nothing, in one case because a search matched the model's own earlier reasoning stored in the copy and not the original line.

**A recall result can be rolled back.** In the seed-42 run the model found the lost value in the removed copy at step 42. The search output was about 4,600 characters, pushed the context over its limit, and the rollback dropped the turn. The copy's format was then changed to one line per line, capped at 400 characters. In a fork from step 41 the same searches returned 833 and 238 characters, and the model answered.

**Replay fidelity.** Every fork rebuilt its sandbox by re-running the recorded commands: 31 of 39 outputs matched in the first fork, 28 of 31 in each of the six paired forks, and 18 of 18 in each of the six pointer forks. Every output that differed was a directory listing or a search across `/tmp`. No command that changed a file differed. Under the filter in section 5 only the six pointer forks qualify. The first fork and the six paired forks are excluded, so the 5 of 6 against 0 of 6 recall result and the step-41 result are illustrations and have to be repeated in replays that pass.

**The files in the record.** Backfilling the three runs re-ran 105 commands with no model, of which 91 printed what the original recorded. The 14 that differed were listings and searches. The rebuilt sizes match sizes the model itself printed during the runs. In the fourth run, 44 scans took 0.13 s each on average, with no errors. That run also shows why the files are needed. Reading the commands gets the file wrong at three commits:

| Step | Reading the command | The recorded file |
|---|---|---|
| 7 | The command carries no values and truncates the file, so its 40 values count as lost | 20 survive (K00001-20) |
| 14 | Appends 20 values | 19 arrive |
| 27 | Appends 20 values | None arrives |
| End | K00060-99 and K00140-159 | K00001-20 and K00060-99 |

**Limits.** One small model, one task family in the regime of interest, one machine, one to three runs per arm, and a harness configuration the benchmark does not use. With rollbacks on, the harness removed 5 of 27 delivered batches before any model call saw them, so the scores partly measure that setting. Which notes count as false was judged by reading them against the record.

## 7. Related work

This section rests on `notes/related_work_verified.md`, which checked each item against its full text or repository source and ran none of the code. The fuller account for each question is in `notes/positioning.md`. `[verified §0, §6]`

**Histories of a self-edited context.** A commit log for a model's edits to its own context is not new, and we do not claim one. *nachalnik* is the closest system: an agent runtime, predating CLM, whose kernel appends every state change as a typed event. Every change the model makes to its context requires a reason, the model's log tool is read-only, and the model can undo, restore and fork. The log is protected by the process boundary and a Linux sandbox, with no hash chain or signature. Its evaluation harness forks a session, removes one context item and asks again, with control copies and a noise floor, and a companion repository reports a preregistered six-model study that is not peer reviewed. In that study the ablated items are planted by the harness, not authored by the model, and nachalnik has no blame or bisect and uses nothing for training. We cite it as prior art for forked single-item ablation with controls. *context-audit* keeps a hash-chained log of diffs of a CLM-style file. Its chain is unkeyed, it records no cause or reason, and its one run did not use the CLM harness. *Scroll* (arXiv:2608.21690) keeps a harness-written append-only log the model can only read, with recovery by address. Git Context Controller (arXiv:2508.00031) and ChronoMem (arXiv:2607.27773) version context files and long-term memory. The reference harness itself stores the context at every call and each edit command with its reasoning (section 1). On the threat, Qin et al. (arXiv:2609.30266) show agents tampering with their own traces across eight pairings of model and harness, and recommend an append-only log kept outside the agent's host. `[verified §1, §3]` `[PLAN]`

**Provenance and injected instructions.** Compaction Laundering (arXiv:2610.29869) is the baseline for Q1. It shows that flattening typed messages before summarising lets a forged user turn survive compaction, and reports a provenance check that catches 77% of laundering while demoting 2% of legitimate summary content. Its attacker is an external forged turn and its compaction is triggered by the harness, whereas a CLM edit is authored by the model. AgentSentry (arXiv:2602.22724) substitutes tool-return content and re-executes. DriftNet (arXiv:2609.10892) locates an injection point in a logged trajectory. It is evaluated on synthetic data and does not discuss tampered records, so that it needs an intact record is our reading and not its claim. MemLineage (arXiv:2605.14421) is the nearest approach to provenance through paraphrase, for memory entries. `[verified §3, §7]` `[PLAN]`

**Recovery of removed context.** Recovery tools offered to the model exist: Sculptor, ARC, ACM, MemGPT, Cursor, Scroll and nachalnik. What the check did not find is an ablation that isolates recovery. No paper it opened compares runs with and without model-facing recovery of compacted content. The nearest designs restore state by oracle (Liu, arXiv:2608.16370), add recovery together with other features (Git Context Controller, ContextPilot), sweep a recall budget with no arm at zero (ARC), compare whole systems (MemGPT, arXiv:2310.08560), or repair on the harness side (Governance Decay, Lost in Context Compaction, The Compaction Cliff). Stateless Language Agents (arXiv:2610.07625) has a shared-checkpoint ablation that is a useful design template. The statement is limited to the papers named in section 4 of the check. `[verified §4, question 1]` `[PLAN]`

**Executed counterfactuals and stated reasons.** Thought Anchors (arXiv:2506.19143) resamples reasoning sentences within one generation. Thought Branches (arXiv:2510.27484) finds that hand-written edits to a chain of thought give small and unstable effects and that removed content often reappears. TRACE (arXiv:2608.06503) runs continuations from restored states at compactions the harness triggers. Pakhomov and Nijkamp (arXiv:2611.05650) propose a reporting standard for executed interventions, in a non-archival workshop paper. ACM (arXiv:2607.23809) replaces one context-management action and resumes, with a teacher's label. Causal Agent Replay (arXiv:2606.08275) defines a history-edit operation, the nearest published form of `revert`, and evaluates it on synthetic models only. ReplayRCA (arXiv:2610.41025) adds a placebo replay. CausalFlow, REFLECT and DoVer intervene on reasoning, tool or message steps. Cache Engineering for Agents (arXiv:2610.28577) notes that identical token sequences can carry different cache states. For comparing a stated reason with its measured effect, the precedents are Thought Branches and nachalnik's study. `[verified §3, §4 question 2]` `[PLAN]`

**What remains open.** Findings that need the log, about what self-editing models do to their own context, with the edit as the unit of analysis. For Q3, no paper among those checked isolates model-facing recovery. For Q4, none treats an individual model-authored context edit as the unit of an executed counterfactual. Both absences are relative to the papers the check names. `[PLAN]` `[verified §4]`

## Open items

Resolved since the first draft: replay with a real model (resample, recall on and off, `receipt`); how a forked trial is scored; the pilot section.

1. **Store out of the model's reach** in a running container. Harbor documents it. It is not confirmed.
2. **Main runs.** Families, sizes, seeds, `n`, the rule for fork points, and whether rollbacks are on. The paper's 32K settings need a GPU.
3. **Fidelity filter.** Decided: every re-run output must match. The recall result has to be repeated in forks that pass. To lose fewer forks, the restore could reproduce file times and keep the harness's files out of `/tmp`. That is not written.
4. **Driver for paired replays.** `scripts/fork_pairs.sh` runs recall on and off at one commit. A driver that takes a list of commits, scores the arms and writes one table is not written.
5. **Interventions with a real model:** `revert`, `fold`, `drop`. Whether to add one that combines `revert` and `fold` is undecided. The paragraph-only arm for Q3 needs code.
6. **Before and after upstream pull request #13.** Needs a second copy of the harness.
7. **Injection benchmark for Q2,** and whether the three external comparisons can be run here.
8. **BrowseComp-Plus for Q3.** Its task data is not in this folder.
9. **Trained 9B checkpoint** for Q4's before-and-after comparison.
10. **Notice re-issue** when forking before a turn (Q4's third arm).
11. **Thought coding scheme.** A proposal of this draft that needs the author's decision.
12. **Exactness of the local server's cache reuse.**
13. **The thought on real commits.** Read in full on two commits, not checked over all turns.
14. **Step label of task-stream operations.** The first two pilot histories (`pilot-kv-plain`, `pilot-needle-recall`) label them differently. Check before forking from the first.
15. **Blame through files.** A line the model wrote to disk and read back is credited to the tool.
16. **Getting the model to look.** The removed copy mixes what the model was given with what it wrote.
17. **Scope of the related-work statements.** Limited to what `notes/related_work_verified.md` opened.
