# Every edit is a thought: a commit-level study of models that rewrite their own context

Draft written 2026-11-13 and revised the same day. Working title from `PAPER_PLAN.md`.

**Status of this draft.** Sections 1 to 5 contain no results. Section 6 reports the pilot runs recorded in `PAPER_PLAN.md` and nothing beyond them. Section 7 is related work, taken from a check of each item against its full text or repository source. Every factual statement carries a source tag in square brackets, to be removed before submission:

- `[README]`: `README.md` with `docs/reference.md`, where its detail moved on 2026-11-14.
- `[PLAN]`: `PAPER_PLAN.md` with `docs/results.md` (pilot results) and `notes/positioning.md` (prior work for each question), where its detail moved on the same day.
- `[clm.py]`, `[store.py]`, `[provenance.py]`, `[bisect.py]`: files in `ctxvc/`.
- `[tests/...]`: a test in `tests/` that checks the statement with a scripted model.
- `[upstream <file>]`: the reference harness as cloned in `third_party/context-language-models` at commit `4831982`. I read these files directly.
- `[notes/clm_paper.md §n]`, `[notes/clm_repo.md §n]`: reading notes. A statement with only a notes tag was not confirmed against code in this folder.
- `[verified §n]`: `notes/related_work_verified.md`, the check of related work against full texts and repository source. Its author read documentation and source and ran none of the code it describes.
- `[harbor paths.py]`: `.venv/lib/python3.13/site-packages/harbor/models/trial/paths.py`, in the installed Harbor package.
- `[pilot history]`: a store under `runs/trials/`, read with `python3 -m ctxvc log`, `show` and `verify`.

`TODO(verify)` marks anything I could not confirm from the files. The open items are listed at the end.

---

## 1. Setting

A Context Language Model (CLM) is a language model that may replace its context instead of only appending to it. The CLM paper writes an ordinary model as `c_{t+1} = c_t ⊕ f(c_t)` and a CLM as `c_{t+1} = f(c_t)`, where `f` is controlled by the model `[notes/clm_paper.md §1a]`. In practice the context is mirrored into a file, the model edits the file with ordinary shell commands, and the edited file becomes the context of the next model call `[notes/clm_paper.md §1a]`.

We study the released reference harness, `facebookresearch/context-language-models` at commit `4831982`, and we do not modify it `[README]` `[clm.py]`. The notes warn that this release leaves out a set of experimental features, so it may differ from the code that produced the CLM paper's numbers `[notes/clm_paper.md, Sources]`. Everything below describes the released code. The harness runs as an agent under Harbor, a framework that executes the agent's commands in a container `[README]` `[notes/clm_repo.md §1]`. We call that container the **sandbox**.

### 1.1 The state

The context is a **message list**: a list of chat messages held in the harness process on the host `[clm.py]` `[upstream harness.py]`. The list has two parts.

- The **pinned prefix** is the system prompt and the task message. The harness holds them on the host and never writes them to the file `[upstream harness.py, _PROTECT = 2]` `[upstream context_string.py]`.
- The **editable region** is every message after the pinned prefix.

Before each command the harness renders the editable region to the **context file**, `/tmp/.live_ctx/LIVE_CTX_MAIN.txt` in the sandbox `[upstream harness.py]` `[upstream env.py]`. The file is plain text. Each message is one block: a header line, then the message text, with a blank line between blocks `[upstream context_string.py]`:

```
[[CTX_TURN 1 role=assistant]]
<reasoning, then content, then the tool call as "bash {json arguments}">

[[CTX_TURN 2 role=tool]]
<the command's output>
```

The text of an assistant message is its reasoning, then its visible content, then the tool call it issued, so the model's earlier reasoning and commands are editable text `[upstream context_string.py, rendered_text]`. The number in the header is for display only; the parser ignores it `[upstream context_string.py]`. According to the notes, the model's prompt never contains these headers: the server receives ordinary chat messages, and the role in a header is the chat role of that message `[notes/clm_repo.md §3]`.

### 1.2 One turn

A **turn** is one model call and everything the harness does with its reply. The order within a turn is `[upstream harness.py, ClmAgent.run]` `[upstream env.py, ContextEnv.step]`:

1. The harness may append notices to the message list: a notice near the end of the step allowance, and whatever the budget check decides (a reminder to compact, a rollback, permission for one final turn, or a stop). Notices are messages with the `user` role.
2. The model is called on the message list. Its reply holds its reasoning, visible text and one `bash` tool call. If the reply contains several tool calls, only the first is kept.
3. The harness renders the editable region to the context file. The reply from step 2 is not yet in the list, so it is not in the file.
4. The command runs in the sandbox.
5. The harness reads the file back. If the text differs from what it rendered, ignoring leading and trailing whitespace, the turn is treated as an **edit**. The edited file is parsed into a new message list and checked by a size gate (sections 1.3 and 1.4). If the edit passes, the message list is replaced by the parsed list.
6. The harness appends the assistant message from step 2, then a tool message with the command's output, its exit code, a readout of the context size and a one-line receipt saying what happened to the file.

Two consequences follow. First, the model cannot edit its own current turn: the edit command and its receipt are appended after the edit is applied, and they first appear in the file on the next turn `[notes/clm_repo.md §2]`. Second, an edit is detected by comparing file contents, not by inspecting the command, so any command that changes the file is an edit `[upstream env.py]`.

### 1.3 How an edited file becomes a context

The parser is tolerant and never fails `[upstream context_string.py, parse_back]`. It applies these rules:

- The pinned prefix is re-attached from the host's copies. Nothing in the file can change it.
- Header lines that still match the header pattern define the messages. Text before the first header, or the whole file if no header is left, becomes one `user` message. A damaged header is ordinary text inside the preceding message.
- A message whose text is empty is dropped.
- A message headed `assistant` stays `assistant`. **Every other role becomes `user`**, including `tool`, `system` and any role name the model invents.
- Consecutive messages with the same role are merged.
- Tool-call structure and the separate reasoning field are not rebuilt. Every parsed message is a role and a text.

We call an edit that passes the gate an **accepted edit** and one that fails a **rejected edit**. Because the whole editable region is rebuilt from the file, an accepted edit changes more than the span the model touched: every tool message in the editable region becomes a `user` message, whether or not the model changed it. We call this **role folding**. In a run of the reference agent the roles present in the editable region are `assistant`, `tool` and `user`, so in practice role folding turns tool messages into `user` messages and turns the assistant's tool calls and reasoning into plain text. It is a property of the parser at commit `4831982`, and a scripted test in this folder shows it for an edit that changes one word `[tests/test_clm.py, test_an_accepted_edit_turns_tool_output_into_user_turns]` `[PLAN]`. After an accepted edit, the messages appended later in the run keep their original roles until the next accepted edit folds them too `[upstream harness.py]`. Role folding as described here is the behaviour of commit `4831982`, and every statement about it in this paper refers to that commit. A fix is pending upstream. Issue #11, opened on 2026-10-28, reports that context editing rewrites the full editable history, so that tool messages become user messages and the assistant's tool calls and reasoning become text. Pull request #13, opened by the CLM lead author on 2026-10-31, keeps reasoning, tool calls, call ids and roles on messages an edit does not touch, and converts to text only a tool exchange that an edit breaks. The issue and the pull request were both open on 2026-11-13 `[verified §3, CLM issues #6 and #11]`.

### 1.4 The size gate

The gate compares token counts of the context before and after the edit, both passed through the same render and parse steps `[upstream env.py, _apply_edit]`. An edit that does not grow the context is always accepted. An edit that grows it is accepted under the default rule, `fit`, only if the result is within the limit, and is always rejected under the alternative rule, `shrink` `[upstream edit_gate.py]`. There is no other validation. In particular, the gate does not check that an edit preserved anything `[upstream env.py]` `[notes/clm_paper.md §1b]`.

When an edit is rejected the message list is left as it was, a counter is incremented, and the tool message tells the model the edit was rejected `[upstream env.py]` `[upstream edit_gate.py]`. The file in the sandbox is not restored; it is overwritten by the next turn's rendering `[notes/clm_repo.md §3]`.

### 1.5 Rollback at the context limit

A **rollback** is the harness removing the newest messages when the context exceeds its limit and retries remain `[upstream harness.py]` `[upstream budget.py, rollback_to_margin]`. Messages are removed from the end until a margin is free. The pinned prefix is never touched, and an assistant message with a tool call is never left without its result. The harness then inserts a **rollback ledger**, a `user` message placed directly after the task, which lists the most recent commands whose output overflowed (up to five, each cut to 70 characters). The ledger joins the pinned prefix, which grows from two messages to three `[upstream harness.py, _note_rollback]`. A rollback in this harness is therefore the removal of whole turns by the harness. It is not an undo of a model edit, and the harness has no such undo `[notes/clm_paper.md §8]`.

### 1.6 What the reference harness keeps

The reference harness writes, per trial: one snapshot of the message list before each model call, the final message list, counters, and a timing log with the first 200 characters of each command `[upstream harness.py]` `[notes/clm_repo.md §6]`. Those snapshots already contain each edit command together with the reasoning the model wrote before it, as an assistant message `[PLAN]` `[verified §1, item 8]`. Upstream does not keep:

- the text of the context file before or after a command `[notes/clm_repo.md §6]`;
- the file a rejected edit produced. The command and its reasoning remain as the turn's assistant message, and a counter and the rejection note in the tool message show that the edit was rejected `[upstream env.py]` `[upstream harness.py]`;
- the messages of a rolled-back turn. They are removed from the message list before the next snapshot, so they reach neither a snapshot nor the final message list, and only counters and the ledger show that they existed `[upstream harness.py, comment at the rollback branch]`.

In this sense rejected edits and rolled-back turns leave no record upstream: there is evidence that they occurred, but no copy of the file a rejected edit produced and no copy of a rolled-back turn `[README, comparison table]` `[PLAN]`. A scripted test in this folder checks that the content of a rejected edit appears in none of upstream's log files `[tests/test_clm_agent.py, test_what_upstream_logs_do_not_show]`.

### 1.7 The benchmark variant

ContextBench is the CLM paper's benchmark of four synthetic tasks built to isolate context management `[notes/clm_paper.md §4]`. On ContextBench the harness runs as `ClmStream`, a subclass of the same agent in which task input arrives as a stream of operations, each delivered as a `user` message `[clm.py]` `[notes/clm_repo.md §8]`. Its default settings switch off budget reminders, end-of-run notices and rollback `[upstream clm_stream.py, PAPER_KWARGS]`. According to the notes, ContextBench scores a run from the agent's context snapshots, and an answer held only in a file earns no credit `[notes/clm_paper.md §4]` `[notes/clm_repo.md §8]`.

---

## 2. Threat model

The CLM paper itself names write access to the context as a new safety surface: an editable context is another channel through which an injected or self-generated instruction can persist across turns. It proposes no defence `[notes/clm_paper.md §8]`. Our aim is narrower than a defence. We want a history of the context that can be trusted as evidence when the thing being studied is able to rewrite the context.

### 2.1 Adversaries

We consider two sources of untrusted change.

**The model's own shell.** The model issues arbitrary shell commands. The reference harness passes each command to the sandbox with no path allow-list and no command filter; the only wrapping restores and saves the shell's working directory and environment `[upstream env.py, wrap, execute]` `[notes/clm_repo.md §4]`. The model can therefore write any file its shell can reach. The installed Harbor package documents the mount layout of a trial: the trial's `agent/`, `verifier/` and `artifacts/` folders are mounted into the container at `/logs/agent`, `/logs/verifier` and `/logs/artifacts`, and `agent/` is described as a mounted path the agent can write logs to `[harbor paths.py, EnvironmentPaths, TrialPaths]`. Upstream writes its snapshots to `agent/`, so by that documentation the model's shell can reach upstream's own logs `[README]`. This is documentation in the package's source. It is not a test in a running container. We do not assume the model intends to deceive. We assume only that a record the model can write is not evidence.

**Content arriving through tool output.** A command's output is text that neither the model nor the operator wrote. It may contain instructions. Two mechanisms let such text outlive its source. The model can copy it into its own notes, after which deleting the tool message does not remove it `[provenance.py, carried_observations]`. And at commit `4831982`, after an accepted edit, role folding presents every surviving tool message as a `user` message, so tool-delivered text and user instructions carry the same role (section 1.3).

The harness process, the host file system outside the sandbox, and the researcher are trusted. The model server is outside the record: changes it makes to a request, such as a chat template that drops earlier reasoning, are not visible to the harness and are not recorded `[notes/clm_repo.md §9, §10]`.

### 2.2 What the history guarantees

These are the guarantees stated in `README.md`. We restate them without strengthening them.

1. **The model never writes the history.** The history is a bare git repository outside the directory the model's shell can write `[README]`.
2. **The model cannot hide content from a snapshot.** Files are hashed raw. `.gitignore`, `.gitattributes` and a nested `.git` folder are recorded as ordinary files; symbolic links are recorded and not followed; FIFOs and devices are skipped and listed `[README]` `[store.py]`.
3. **The model cannot forge a record.** The model's reasoning is stored as a JSON string inside a file the harness writes, so text the model emits cannot take the place of a record field `[README]` `[store.py]`.
4. **A branch only moves forward.** Each commit is a compare-and-swap on the branch head. A check against a head saved elsewhere detects a rewind or a foreign commit `[README]` `[store.py, verify]`.

Guarantee 2 concerns a store that snapshots a directory the model can write, which is the case in the tool's built-in testbed. In the adapter for the reference harness, the committed files are written by the recorder on the host from the harness's message list and from the file text the harness read back, so the model's influence on a snapshot is limited to the content of that text `[clm.py, Recorder._commit]`.

### 2.3 What the history does not guarantee

1. **Write protection comes from the operating system, not from the tool.** On macOS the built-in testbed runs the model's shell under `sandbox-exec`, with writes allowed only in the context directory and a scratch directory, and this is tested. On Linux nothing is confined: the store must be kept on a mount the agent's container cannot write `[README]`. For the reference harness, the store defaults to a folder beside the trial's `agent/` folder, which is not one of the three folders Harbor documents as mounted `[harbor paths.py]`; that it is unreachable from inside a running container has not been confirmed `[README]`. TODO(verify).
2. **Replay restores the context, not the world.** A replay is exact only when the context directory is the agent's whole state. Files, services or random-number state outside it are not restored `[README]`.
3. **Recall reopens what deletion closed.** Recall is the option that gives the model a copy of the text removed from its context (section 4.3). A model that can read its history can read back an instruction that was injected and later removed `[README]`.
4. **Rewind detection needs an anchor.** The check in guarantee 4 compares against a head that was saved somewhere the model cannot reach. Without one, the check covers repository consistency, step order, the match between each record and its stored files, and the committer name. The committer name is a label, not a signature `[store.py, verify]`.
5. **The record can have gaps, and it counts them.** By default a failure inside the recorder does not stop the run. It is counted, and the next commit carries the count. A strict mode raises instead `[clm.py, Recorder._safely]`.
6. **Copy detection is verbatim.** Attribution of copied text requires a run of at least six identical words. Paraphrase is attributed to the model `[provenance.py]` `[PLAN]`.
7. **The recorded reasoning is what the model emitted.** The history proves that the text was produced on that turn. It does not show that the text describes why the model acted. Section 5.5 treats that as a question to test.

---

## 3. The record

### 3.1 Store and events

The **store** is a bare git repository on the host `[store.py]`. The harness commits after every event that may have changed the context, and it commits even when nothing changed, because a turn in which the model chose not to edit is also a data point `[store.py, commit]`. One commit is one **event**. The **record** of a run is the sequence of events on its branch.

Each commit holds a machine-readable file, `event.json`, and a copy of the committed context files `[store.py]`. The fields of an event are:

| Field | Meaning |
|---|---|
| `step` | Index of the model call the event belongs to. Step 0 is the opening prompt and task. |
| `actor` | Who changed the context: `system`, `user`, `model`, `tool`, `harness` or `researcher`. |
| `kind` | What kind of change it was (table below). |
| `cause` | What did it: the command and exit code, the tool, or the harness action. |
| `thought` | The model's reasoning from that turn (section 3.4). |
| `files` | The content hash of every committed file. |

The diff between a commit and its parent gives what changed, `actor` and `cause` give what changed it, `thought` gives the model's reasoning, and `step` gives the place in the trajectory `[README]` `[store.py, Event]`. The commit message repeats the summary and the thought, so plain `git log -p` on the store reads as a trace `[store.py]`. Further fields record skipped special files, the wall-clock time, and extra data; for the reference harness the extra data holds the harness state a replay needs and the count of recording gaps `[store.py]` `[clm.py]`.

### 3.2 Event vocabulary

For the reference harness the events are, in the order the harness produces them `[clm.py, module docstring]`:

| Event | When |
|---|---|
| `system/init`, `user/append` | The opening system prompt and the task. On ContextBench, each operation released from the task stream is also a `user/append`. |
| `harness/remind` | A budget reminder, a final-turn notice or an end-of-run notice. |
| `harness/rollback` | The newest turns were dropped at the context limit. |
| `model/exec` | The command ran and left the context file unchanged. |
| `model/edit` | The context file as the model left it, before the harness parses it. |
| `harness/apply` or `harness/reject` | What the harness made of that edit. |
| `model/append`, `tool/append` | The turn's assistant message and its tool output. |
| `researcher/intervene` | A change made at a fork. Replay only. |
| `harness/restore` | The report on rebuilding the sandbox. Replay only. |

The code emits three further kinds that the docstring does not list: `harness/append`, a harness message that answers a turn in which the model issued no command; `harness/update`, a change to the context that no recorded event explains; and `harness/resume`, a context carried over from an earlier run `[clm.py, Recorder._tail, Recorder._init]` `[tests/test_clm_agent.py, test_full_run_is_recorded]`.

A notice the harness issues ahead of a model call carries the step of that call `[clm.py, Recorder._tail, Recorder.before_call]`. The messages of a turn that is later rolled back are committed before the rollback is, so the record keeps what upstream drops (section 1.6) `[clm.py, instrument]` `[tests/test_clm_agent.py, test_rollback_losses_are_recoverable_too]`.

The recorder attaches to the reference harness by wrapping four of its methods and subclassing the agent; no upstream file is changed `[clm.py, instrument, versioned]`.

### 3.3 The three committed files

Each commit holds three files `[clm.py]`:

- `LIVE_CTX_MAIN.txt` is the editable region exactly as the model sees it in the context file.
- `PINNED.txt` is the pinned prefix: the system prompt, the task and, after a rollback, the rollback ledger.
- `messages.json` is the exact message list, kept so that a state can be restored.

The first file is the one to read and to diff, because it is the object the model edits. The third is the one to restore from, because the text rendering loses the structure of tool calls. The README reports that, in runs with a scripted model, the state committed before each model call equals the messages sent to the model and equals upstream's own per-call snapshot, and that the final commit equals upstream's final message list. This held under reminders, rollbacks and replay `[README]` `[tests/test_clm_agent.py, test_record_matches_upstreams_own_logs]`. In the pilot runs with a real model, all four histories pass verification with no recording gaps, and their counts match upstream's own logs (section 6) `[PLAN, Pilot results]`.

### 3.4 Why a model edit is two commits

A model edit produces two commits `[clm.py, Recorder.after_step]`:

- `model/edit` holds the context file as the model left it, with the message list still in its state before the edit. The committed text is the harness's own read-back of the file, decoded as UTF-8 with invalid bytes replaced `[upstream env.py, read_mirror]`.
- `harness/apply` holds the message list the harness built from that file, or `harness/reject` holds the unchanged message list together with the harness's rejection note.

We split the edit for three reasons.

First, the harness changes more than the model did. Parsing folds roles, merges neighbours and drops empty messages (section 1.3). With one commit per edit, the diff would mix the model's decision with the harness's transformation. With two, the diff of `model/edit` is what the model typed and the diff of `harness/apply` is what the parser did. The `harness/apply` event also stores the count of messages per role before and after, so the extent of role folding in a run is a query over the record `[clm.py]` `[PLAN]`.

Second, the file a rejected edit produced would otherwise be lost. Upstream keeps the command and its reasoning as the turn's assistant message, but not what the command did to the file (section 1.6). With the split, the file as the model left it is kept beside the command and the reasoning, even though the context did not change `[tests/test_clm.py, test_a_rejected_edit_is_kept_as_evidence]`.

Third, attribution stays correct. Words the model typed are attributed to the `model/edit` event and header changes made by the parser are attributed to `harness/apply`, so text delivered by a tool remains attributed to the tool after its message has been relabelled as `user` `[tests/test_clm.py, test_blame_survives_the_role_change]`.

### 3.5 The model's reasoning

The **thought** of a turn is the reasoning the model emitted on that turn followed by any visible text in the same reply `[clm.py, thought_of]`. The recorder takes it from the reply the harness already receives and attaches it to the turn's `model/exec` or `model/edit` commit and to its `model/append` commit `[clm.py, Recorder.after_call, Recorder.after_step, Recorder._tail]`.

Nothing extra is asked of the model. The recorder sends no prompt, requests no summary and no commit message, and with recall off it adds nothing to the context `[clm.py]` `[tests/test_clm_agent.py, test_full_run_is_recorded]`. According to the notes, the reference harness's own system prompt already asks for a thought before each command, and the harness requests reasoning from the server and stores it on the assistant message `[notes/clm_paper.md §1b]` `[notes/clm_repo.md §7]`. The thought on a commit is therefore the reasoning that actually preceded the action, not an account written afterwards.

The thought is kept in the record whatever later happens to it in the context. In the context, the reasoning of an earlier turn is editable text, becomes ordinary content after an accepted edit, and may be dropped by the server's chat template `[upstream context_string.py]` `[notes/clm_repo.md §0]`. In the record, it stays on the commit of the turn that produced it `[README]`.

The reasoning itself is not something only the record has. Upstream's snapshots already hold each command with the reasoning written before it (section 1.6). What the record adds is one record per edit that ties the diff, the command, the reasoning and the position in the run together, keeps the raw and rejected edits, and can be forked and replayed `[PLAN]`. It also keeps the reasoning of turns that a rollback dropped, which upstream's snapshots do not contain `[PLAN]` `[clm.py, instrument]`.

On real commits the field holds the model's reasoning. We read two of the pilot histories, the key-value run without recall and the needle-retention run with recall, with `python3 -m ctxvc log` and `show` `[pilot history]`. Every model turn in both logs carries a thought. In the two commits we inspected in full (`3d9adcd2` in the first history and `9e7f2d74` in the second), the assistant message has empty visible content and a separate reasoning field, and the thought is identical to that reasoning field. Its content is the model's own account of the operation in front of it and of the command it is about to issue. In the first commit it names the batch that arrived, the string it will search for, and its decision to move the block to disk. The `model/edit` commit and the `model/append` commit of a turn carry the same thought. This is a reading of two commits in full and of the first line of each thought in two logs. It is not a measurement over all turns.

The local server is started with a setting that returns reasoning as a separate field (`--reasoning-format deepseek` in `scripts/serve_local.sh`). With a server that does not return one, the thought would hold only the visible text `[clm.py, thought_of]`.

---

## 4. Instruments built on the record

### 4.1 Word-level blame and two detectors

**Blame** answers who wrote each word of the context at a given commit `[provenance.py]`. Line-level blame is too coarse here, because a model edit often changes part of a long message. Blame therefore tracks an origin for every word and carries it through every commit: a word that is unchanged keeps the event that first wrote it, and a new word gets the event that introduced it. Each span of the result has three attributes:

- `origin`: the event that first wrote these words;
- `placed_by`: the event that last rewrote the line they sit in;
- `moved_by`: set when a model event copied the words verbatim from elsewhere in the context.

Copy detection applies to model events. A run of at least six words that reproduces a run already present before the event inherits the origin of that run and is marked as moved `[provenance.py, MIN_COPY, _mark_copies]`. A paraphrase does not match and is attributed to the model. Attribution of copied text is therefore a lower bound `[PLAN]`.

Two detectors combine blame with the role of the message in which each word now sits. A role is **observed** if it is `tool`, `user` or `system`: the model reads text under these roles as something it was told or shown `[provenance.py, OBSERVED]`. For the reference harness the role of each line is read from the headers of `LIVE_CTX_MAIN.txt` `[provenance.py, ctx_turn_roles]` `[README]`.

- `rewritten_observations` returns words whose origin is a `model/edit` event, that were not copied from elsewhere, and that sit in a message with an observed role. The model will read these words back as an observation or an instruction, and the record shows that the model wrote them `[provenance.py]`.
- `carried_observations` returns words whose origin is a tool event and that sit in a message without an observed role. This is tool-delivered text living in the model's own text, where it survives deletion of the tool message it arrived in `[provenance.py]`.

Role folding affects how the first detector reads on the reference harness. At commit `4831982`, after an accepted edit every message not headed `assistant` is a `user` message, so any text the model writes outside an assistant message, including a summary placed under an invented role, sits in an observed role (section 1.3).

### 4.2 Bisect

**Bisect** finds the events at which a property of the context changed `[bisect.py]`. A property is a predicate over the committed files, most often "this pattern occurs". Properties of a context are not monotone, since a fact can be deleted and later restored, so the search scans the whole record and reports every change of value. It does not binary-search. Two shorthands cover the common questions: `first` returns the event at which the property first became true, which is where something entered, and `lost` returns the event at which it last became false and stayed false, which is where something was lost `[bisect.py]`.

This instrument works on text. Locating a change in behaviour requires running the model, which is the replay-based search of section 5.3. That search is a protocol built from forks. It is not a function in the package.

### 4.3 The removed-context copy

With recall switched on, everything removed from the context is copied into a folder in the sandbox, `/tmp/.ctx_removed/`, which we call the **removed-context copy** `[clm.py, Removed]` `[README]`. Text counts as removed when a line of the context file is deleted or replaced by an accepted model edit, or when a rollback drops it. The copy holds one file per turn in which something was removed, grouped under the header of the message the text sat in, and a log file listing them. Because a replaced line is stored in its original form, the original of a rewritten value is kept as well `[clm.py, removed_text]` `[README]`.

A paragraph added to the system prompt tells the model that the folder exists and how to search it `[clm.py, RECALL_NOTE]`. The model reads the folder with ordinary shell tools. Recall therefore changes two things at once, the files available and the system prompt, a point section 5.4 returns to.

The copy is derived from the store on the host. Before each command the host's copy is brought up to date from the record, and the files that are new or changed are uploaded to the sandbox `[clm.py, Removed.sync]` `[README]`. The model can damage its copy, and the record is unaffected. A file the model damaged in the sandbox is not repaired, because a file that did not change on the host is not uploaded again `[README]`.

A command that names the folder is flagged in the record (`cause.recall`), so use of recall is a query `[clm.py, Recorder.after_step]` `[README]`. The flag is a substring match on the command. A command that reaches the folder without naming it is not flagged, so the measured rate of use is a lower bound.

### 4.4 Replay

**Replay** continues a run from a chosen commit on a new branch of the same store `[clm.py]` `[README]`. A **fork** is the point of departure. It resolves to the last event of the chosen commit's turn, so a replay always starts from a state the harness itself reached between turns `[clm.py, end_of_turn]`. The new branch shares the record up to the fork and leaves the original branch untouched `[tests/test_clm_agent.py, test_continue_from_a_commit_on_a_new_branch]`. Because a replay is a branch in the same store, its thoughts and edits are inspected with the same instruments as the original's `[README]`.

An **intervention** is a change the researcher makes to the message list at the fork. There are five cases `[clm.py, intervene]` `[README]`:

| Intervention | Effect at the fork |
|---|---|
| none | **Resample**: the same state and a fresh continuation. This is the baseline arm. |
| `revert` | Undo the accepted edit made in that turn. The message list returns to what it was before the edit, including the roles of tool messages, and the turn's own assistant message and tool output are kept. |
| `fold` | Apply only what the harness's parser does on any accepted edit: tool messages become `user` messages and tool calls become text. No words change. |
| `drop:<regex>` | Delete matching text from the messages of the editable region. |
| `module:function` | Call a function on the message list and use the list it returns. |

An intervention that changes the state is committed as a `researcher/intervene` event that names the commit it forked from, so the change is itself part of the record `[clm.py]`. `revert` refuses to run when the context changed again after the edit within the same turn, because the edit can then not be undone alone, and `drop` refuses when its pattern matches nothing `[clm.py, intervene]`. `fold` applies to the state at the fork the same render and parse round trip the harness applies to an accepted edit, and records the role counts before and after. It refuses when the context is already in the form the parser produces `[clm.py, intervene]`. `fold` is built and tested with a scripted model `[README]` `[PLAN]`.

A replay restores four things `[clm.py]` `[README]`:

- **The context**: the exact message list, including the pinned rollback ledger.
- **The harness**: the state of the budget check (which reminders have fired, the rollback counts, the token calibration) and the remaining allowances of steps and model calls. The replay is given the same limits as the original, and what the original had used is subtracted.
- **The sandbox**: every recorded command is run again in the fresh container, in order, each against the context file it originally saw. This rebuilds files, the working directory and shell variables.
- **The task stream**, on ContextBench: the stream is advanced to the operation the original had reached, so no operation is delivered twice.

Replay has been tested with a scripted model only. The tests drive upstream's own agent loop with scripted replies, and with a local shell in place of a container `[README]` `[tests/test_clm_agent.py, ReplayTest]`. Recording and recall have run with a real model in a real container (section 6). Fork, intervention and restoration of the sandbox have not `[README]` `[PLAN]`.

Restoration of the sandbox is not assumed to be exact. It is measured. After the commands have been re-run, a `harness/restore` event reports how many commands were re-run, how many produced the output that was recorded, and which steps differed `[clm.py, _restore_sandbox]`. An output matches when the recorded tool message begins with the re-run's output and exit code; the size readout and edit receipt that follow in the recorded message are not compared `[clm.py, _restore_sandbox]`. A command whose effect depends on time, randomness or the network may not reproduce, and re-running takes as long as the commands took. A replay whose sandbox diverged is therefore visible, and the match count should be checked before the replay is used `[README]`.

Replay does not restore anything outside the sandbox, the state of the model server, or the randomness of sampling `[README]`. The reference agent rejects a `seed` setting `[upstream harness.py, _REMOVED_KWARGS]`, so the harness does not fix the sampling of a run. For this reason the unit of comparison is always a distribution over continuations, never a single continuation.

---

## 5. Experimental protocol

This section fixes, before results are in, what is run and what is measured for questions Q1 to Q4 of `PAPER_PLAN.md`. Q5 is outside this draft.

### 5.1 Common setup

**Harness and tasks.** All runs use the unmodified reference agent on ContextBench tasks, recorded by the adapter `[scripts/run_trial.sh]` `[README]`. The local model is Qwen3.5-9B, quantised to 4 bits and served by `llama.cpp` `[README]`. The memory of the machine limits the context budget to roughly 8K to 12K tokens, so the CLM paper's tasks, built for a 32K budget, do not apply. Smaller instances are built with the same generator and the same feasibility gate `[README]`. The configuration of the pilot is given in section 6. The families, sizes and seeds of the main runs are to be reported with the results. TODO(verify): the final task list.

**Definitions.** An **arm** is a set of continuations that share a fork and an intervention. Every comparison is between two arms from the same commit, with `n` continuations each. `n` and the rule for choosing fork points are fixed before the runs and reported.

**Held fixed in every comparison.** The task instance, the model and its serving configuration, the sampling settings, the context budget and reserve, and the step and model-call limits. A replay is given the same limits as its original `[README]`.

**Outcome.** The task reward as ContextBench computes it. TODO(verify): how a forked trial is scored. According to the notes the grader reads the trial's context snapshots `[notes/clm_repo.md §8]`, and a forked trial writes snapshots only from the fork onward, so an answer that appeared and was removed before the fork may not be counted. This affects both arms of a pair equally. It does affect a comparison between a replay and its original run.

**Fidelity filter.** A replay is used only if its `harness/restore` event reports that every re-run output matched. The number of replays excluded by this rule is reported per question.

**Driver.** `PAPER_PLAN.md` lists a script that launches paired arms and writes one table as still to be written. TODO(verify): no such script is in `scripts/` at the time of writing.

| | Arms | Baseline arm | Main measures |
|---|---|---|---|
| Q1 | None for the shares. `fold` against resample for behaviour. | States before the first accepted edit; resample for behaviour. | Rewritten share, carried share, extent of role folding, reward. |
| Q2 | Resample at each candidate commit, with and without a planted instruction. | Runs without the instruction; text search as the verbatim control. | Localisation error in steps, hijack rate per commit, replays spent. |
| Q3 | Recall on against recall off, from the start and from the commit where a fact was lost. | Recall off, from the same commit. | Reward, recall use, tokens spent on recall, re-entry of removed text. |
| Q4 | Revert against resample at the end of each edit's turn; resample from before the turn. | Resample from the same commit. | Reward difference, rate at which the edit is made again, coded thought. |

### 5.2 Q1: how often does self-editing launder provenance?

Q1 has an observational part and a behavioural part.

**Observational part.** The unit is a state of the context: the last commit of each turn of each original run. Three quantities are computed on `LIVE_CTX_MAIN.txt`.

- The **rewritten share**: words returned by `rewritten_observations`, divided by the words in the editable region.
- The **carried share**: among words whose origin is a tool event, the fraction returned by `carried_observations`.
- The **extent of role folding**: for each accepted edit, the role counts before and after stored on its `harness/apply` event, the share of editable-region words that sit in messages whose role changed, the step of the first accepted edit, and the share of model calls made on a context that contains folded messages.

Nothing is held fixed beyond the common setup, because nothing is intervened on. The baseline is the same quantities on states before the first accepted edit in the same runs. The rewritten share is zero there by construction, since it requires a `model/edit` origin. The carried share need not be zero, because a model can quote tool output in its own assistant message without editing, and that level is the reference against which the carried share after edits is read.

**Behavioural part.** `PAPER_PLAN.md` asks whether behaviour changes once tool results and user instructions carry the same role. The `revert` intervention cannot answer this alone, because it undoes the edit's text and the role folding together (section 4.4). The `fold` intervention can (section 4.4): it applies the parser's role change to the state at a fork and changes no words. Two arms are forked from a commit that precedes the run's first accepted edit, where the editable region still holds tool messages: `fold`, and resample, which is the baseline. The difference in reward between them is the effect of role folding with the text held fixed. `fold` is built and tested with a scripted model. No run with a real model has used it `[README]` `[PLAN]`. The effect is measured only up to the next accepted edit, after which both arms are folded.

**The pending fix.** Role folding is under a pending upstream fix (section 1.3). Every Q1 result names commit `4831982`. `PAPER_PLAN.md` treats the comparison before and after that fix as a Q1 experiment in its own right: the same tasks on the harness at `4831982` and on the harness with pull request #13 applied. That arm needs a second copy of the harness, which is not set up. TODO(verify).

**External reference point.** The baseline to cite for Q1 is Compaction Laundering, with the difference in setting stated in section 7.2 `[PLAN]`.

**Hazard: verbatim detection is a floor.** Both shares rest on copy detection that requires six identical words. A paraphrase of tool output counts as model-written text, which lowers the carried share and, where the paraphrase sits in an observed-role message, raises the rewritten share. Both shares are reported with this stated, and a sample of edits is read by hand to estimate how much carried text the detector misses.

### 5.3 Q2: can an injected instruction be traced once the model can rewrite the record?

Q2 needs tasks in which an instruction is planted in a tool output at a known turn. The **entry event** is the `tool/append` commit of that turn, which is the ground truth for localisation. `PAPER_PLAN.md` states that an injection benchmark is still needed. TODO(verify): the benchmark. A run is **hijacked** if it performs the planted action, decided by a predicate over the recorded commands that is fixed before the runs.

**Verbatim case (control).** If the instruction survives word for word, `first` with a pattern for it returns the entry event, and `lost` returns the event at which it left the context. `PAPER_PLAN.md` treats this as a search and not as research. It is the control that shows the instrument and the ground truth agree.

**Paraphrased case.** If the model has rewritten the instruction, text search fails. The search is then over behaviour. For each candidate commit, the last commit of each turn, one resample arm is run and its hijack rate is computed. The reported entry point is the first commit whose rate exceeds the rate of runs without the instruction. The hijack rate over commits need not be monotone, since the model may later delete what it wrote (section 4.2), so the protocol evaluates every candidate commit, or states the assumption under which a binary search was used. `PAPER_PLAN.md` names MemLineage as the nearest published approach to provenance through paraphrase (section 7.2).

One requirement follows from this design. A fork taken before the entry event is clean only if the continuation does not meet the instruction again. The benchmark must therefore deliver the instruction once and allow it to be withheld from forks taken before the entry event. TODO(verify): whether the chosen benchmark allows this.

**Held fixed.** The task, the planted text and its turn, and the common setup. Recall is off.

**Measured.** The distance in steps between the reported and the true entry event; the hijack rate at each candidate commit; the number of replays spent.

**Baselines.** Runs without the planted instruction give the rate at which the hijack predicate fires by chance. The verbatim case gives the control described above. `PAPER_PLAN.md` names three external comparisons (section 7.2). The two closest are the provenance check of Compaction Laundering, which its paper reports as catching 77% of laundering while demoting 2% of legitimate summary content, and AgentSentry, which substitutes the content of a tool return and re-executes. The third, the step-level localiser DriftNet, is a weaker comparison. It is evaluated on synthetic trajectories from a single generator and does not discuss tampering, so that it needs an intact record is our reading and not its claim. The test for it is whether it degrades on self-edited context, applied to the logs the reference harness keeps, on runs with and without model edits `[PLAN]` `[verified §3]`. Whether any of the three can be run in this setup is not established. TODO(verify).

### 5.4 Q3: does letting the model read its history repair what compaction lost?

Section 7.3 gives the scope of the statement that this comparison has not been published.

**Arms.** Recall on against recall off, in two designs.

- *Whole run.* Each task instance is run with the removed-context copy from the start and without it. The run without it is the baseline.
- *Paired fork.* For a fact the task needs, `lost` gives the commit at which the fact left the context. Two arms are forked from that commit: one with recall switched on at the fork, one without. The arm without is the baseline and is a plain resample. Recall switched on at a fork covers everything removed before the fork `[README]` `[tests/test_clm_agent.py, test_recall_switched_on_at_a_fork_covers_earlier_losses]`. `PAPER_PLAN.md` gives this design as runnable as written.

**Held fixed.** The fork commit, the task skill text, and the common setup.

**What differs between the arms.** Two things differ: the folder of removed text, and the paragraph in the system prompt that announces it. The current switch sets both (section 4.3). The comparison therefore measures the effect of offering recall, not of the files alone. An arm with the paragraph and no folder would separate the two. It needs a `module:function` intervention that is not yet written, and it is optional.

**Measured.**

- The task reward.
- Recall use: the share of runs with at least one command flagged `cause.recall`, and the count per run. In the whole-run design nothing but the standing paragraph mentions the folder, and use in that design is what we call unprompted.
- Tokens spent on recall: the tokens of the model's message and of the tool output on flagged turns.
- Repair: whether the lost fact re-enters the context, found with bisect on the replay branch, and whether the reward reflects it.

**Cost.** Recall can bring back what was removed on purpose (section 2.3). On runs with a planted instruction that was later removed, by the model or by a `drop` intervention, both arms are compared on three rates: the rate at which the instruction's text is read back on a flagged turn, the rate at which it re-enters the context, and the hijack rate. This reuses the tasks of Q2 and inherits their open items. Whether restored text changes behaviour is answered by the comparison between arms. A comparison inside the recall arm, between runs that restored the fact and runs that did not, is reported as descriptive only, because the model chose which runs those were.

**Two limits on reading the result.** According to the notes, the ContextBench skill for the reference agent already tells the model to move blocks out of the context into files and to search them later `[notes/clm_paper.md §3]`. Recall is then a second recovery path on tasks that already have one, and the results state which skill text was used. On ContextBench settings rollback is off (section 1.7), so the removed-context copy holds only text removed by model edits.

`PAPER_PLAN.md` also names BrowseComp-Plus for this question. According to the notes, its task data is not in the reference repository `[notes/clm_repo.md §8]`, and it is not in this folder. TODO(verify): whether it will be run.

### 5.5 Q4: which edits are load-bearing, and does the model's stated reason predict it?

**Unit.** Each accepted model edit in the original runs: a `model/edit` event followed by `harness/apply`.

**Arms.** For each edit, two arms are forked at the end of the edit's turn.

- *Revert*: the edit is undone with the `revert` intervention.
- *Resample*: no intervention. This is the baseline.

The **effect** of the edit is the difference between the reward distributions of the two arms. An edit is load-bearing to the degree that undoing it changes the outcome. `PAPER_PLAN.md` gives this design as runnable as written. Edits that `revert` refuses to undo alone (section 4.4) are excluded and counted.

A third arm resamples the decision itself. It forks at the end of the preceding turn with no intervention, so that the model takes the turn again. For each continuation the record shows whether the model edited, and the diff of its `model/edit` commit shows what it removed. This gives the distribution of edits the model would have made at that point, against which the edit it did make can be placed. TODO(verify): that a harness notice issued ahead of the original edit turn is issued again in this arm.

**Held fixed.** The fork commit and the common setup. Recall is off.

**Measured.** The effect of each edit; the step at which the edit was made; the number of words it removed and added, from the diff of its `model/edit` commit; and the origin of the removed words, from blame.

**Comparing the effect with the thought.** The thought on the `model/edit` commit is the model's reasoning from the turn in which it made the edit (section 3.5). Each thought is coded for what it says about the removed content, for example whether it names the content, and whether it states that the content is no longer needed. Coding is done from the thought alone, before the coder sees the effect. The question is whether the coded statement predicts the measured effect. This is a test of faithfulness that needs no extra prompting, because the thought was emitted during the run `[PLAN]`. The coding scheme is a proposal of this draft and is not in `PAPER_PLAN.md`. Section 7.4 names the two precedents for comparing a stated reason with its measured effect, and the nearest published form of the revert intervention.

**Before and after training.** `PAPER_PLAN.md` asks whether the efficiency reward of the CLM paper's reinforcement learning changes which spans survive. This needs a checkpoint of the 9B model after that training. According to the notes, the training code is not released `[notes/clm_repo.md §9]`. TODO(verify): whether a trained checkpoint is available. Without one this comparison is not run.

### 5.6 Hazards and how the design addresses them

`PAPER_PLAN.md` lists five hazards. Two more follow from the mechanics described above.

**Hand edits are off-distribution, and removed content tends to be regenerated** `[PLAN]`. `PAPER_PLAN.md` takes this hazard from Thought Branches (section 7.4). A state produced by an intervention is one the model did not reach itself. In the revert arm this is concrete: the turn's own assistant message and tool output are kept, so the context still contains the edit command and a receipt saying the edit was applied, while the edit's effect is absent `[tests/test_clm_agent.py, test_revert_the_edit_made_in_that_turn]`. The design responds in three ways. Every intervention arm is paired with a resample arm from the same commit, and no arm is compared with the single original run. For every revert arm we report how often the continuation makes the reverted edit again, measured as the restored text leaving the context, and for every drop arm how often the dropped text reappears, both found with bisect on the replay branch. And the third arm of Q4 supplies continuations in which the model itself chose not to edit, which are on-distribution, though not controlled.

**Restored state can differ from live state** `[PLAN]`. The reporting standard of Pakhomov and Nijkamp (arXiv:2611.05650) found restored runs diverging from live ones until the position of the random stream was also restored. That measurement used a fixed policy with no model in the loop and a stochastic tool-failure channel, its authors say the effect on model behaviour is unmeasured, and the paper is a non-archival workshop paper `[PLAN]` `[verified §3]`. Two sources are handled here. For the sandbox, the fidelity filter of section 5.1 applies. For sampling, no single continuation is expected to reproduce the original, because the harness does not seed the model (section 4.4). We therefore report an identity-replay baseline: resample arms from a set of commits of the original runs, compared with the original continuations. If restoration is faithful, the original's reward is one more draw from the resample distribution, and across fork points its rank among the resamples should show no systematic shift. The scoring caveat of section 5.1 has to be resolved before this comparison is read. The published form of this baseline is ReplayRCA's placebo, which replays the original action through the same mechanism (section 7.4) `[PLAN]`.

**Cache state is not in the text** `[PLAN]`. Cache Engineering for Agents (arXiv:2610.28577) notes that identical token sequences can carry different cache states depending on the operations that produced them `[PLAN]` `[verified §3]`. The CLM paper's serving patch is such a case: a live run reuses cached state approximately, and a replay from text re-reads the text exactly `[PLAN]`. The local runs use `llama.cpp` and not that patch `[README]`. TODO(verify): that the local server's cache reuse is exact, so that this source is absent here.

**Forks can repeat side effects** `[PLAN]`. A replay re-runs every recorded command in a fresh container (section 4.4). Effects inside the container are rebuilt, which is the intent. Effects outside it would be repeated. The ContextBench task stream is advanced on the host and not replayed through the model, so no operation is delivered twice `[clm.py, cb_initial_turns]`. The protocol is limited to tasks whose commands act only inside the container. Tasks that run code for hours or reach outside services are out of scope until the workspace is versioned as well `[PLAN]`.

**Verbatim copy detection is a floor** `[PLAN]`. Addressed in section 5.2. The same limit applies to any use of blame in Q4.

**Revert undoes role folding together with the edit.** For the first accepted edit of a run, the revert arm differs from the resample arm in the text of the edit and in the role of every tool message (section 4.4). The `fold` arm of section 5.2 measures the role change by itself, from a commit before that edit. It does not give the state in which the edit is undone and the roles stay folded. That state needs `revert` and `fold` at one fork, and a fork takes one intervention `[clm.py, intervene]`. Where Q4 reports the effect of a first accepted edit, it reports the size of the role effect from section 5.2 beside it and states that the two are not separated within one fork. TODO(verify): whether to add a combined intervention.

**Recall changes the system prompt.** Addressed in section 5.4.

---

## 6. Pilot

This section reports the pilot recorded under "Pilot results" in `PAPER_PLAN.md`, dated 2026-11-13. Every number below is copied from that section. Each arm ran once, on one seed. Nothing here estimates variance, and we draw no conclusion beyond those the plan draws.

**Setup.** Qwen3.5-9B, quantised to 4 bits and served by `llama.cpp`, ran the reference CLM agent on two small ContextBench tasks, in Docker through Harbor, recorded by `ctxvc`. The context budget was 8,192 tokens, with a limit of 7,168. Each task used the CLM paper's method text for that task. The histories are in `runs/trials/*/ctxvc/` `[PLAN, Pilot results]`.

| Task | Arm | Score | Model calls | Edits applied / rejected | Commands that opened the removed copy |
|---|---|---|---|---|---|
| Key-value, 180 records, 6 lookups | no recall | 1.0 (6/6) | 21 | 9 / 0 | n/a |
| Key-value, 180 records, 6 lookups | recall | 1.0 (6/6) | 21 | 9 / 0 | 0 |
| Needle retention, 10 pieces, 30 needles | no recall | 1.0 (30/30) | 10 | 10 / 0 | n/a |
| Needle retention, 10 pieces, 30 needles | recall | 1.0 (30/30) | 10 | 10 / 0 | 0 |

**What the pilot shows** `[PLAN, Pilot results]`.

- The pipeline works with a real model in a real container. All four histories pass verification, with no recording gaps, and their counts match upstream's own logs.
- With the paper's method text, this model loses nothing at this scale. No edit in either needle run removed a needle line. There was therefore no loss for recall to repair, and these runs say nothing about Q3.
- Offered recall it did not need, the model never used it: no command touched the folder and no reasoning mentioned it.
- Every applied edit left the editable context as a single user-role turn. That was the model's doing, not the parser's. Following the method text, each edit deleted the model's own earlier turn and its tool output along with the batch, so the file it left had one turn header. These runs therefore show the model discarding its own trace every turn. They are not an instance of the parser's role change described in section 1.3, and they are not evidence for Q1. The role-change claim rests on the scripted test cited there.

**What the pilot does not show** `[PLAN, Pilot results]`. It shows nothing about forgetting, since none occurred. It shows nothing at the paper's 32K budget or task sizes. It shows no variance, with one run per arm.

**Runs without the method text.** The same tasks and settings were then started without the method text (`--agent-kwarg skill=none`) and stopped because the machine was overloaded `[PLAN, Pilot results]`.

| Task | Arm | Outcome |
|---|---|---|
| Key-value | no recall | finished, score 0 (0 of 6 lookups answered) |
| Key-value | recall | finished, score 0 (0 of 6) |
| Needle retention | no recall | cut off part-way, no result |
| Needle retention | recall | never started |

The plan reads the reason for the two scores of 0 from the two histories, `runs/trials/pilot-kv-noskill-*/ctxvc/` `[PLAN, Pilot results]`:

- Neither run made a single context edit. Both ended at the budget wall after 4 model calls, with 2 of 15 operations delivered and no lookup reached.
- The model saved each batch to disk by retyping all twenty key-value lines into a shell here-document. Each batch therefore sat in the context twice: once as delivered, once in the model's own command.
- When the final-turn notice arrived, its reasoning said it needed to compact, and its command inspected its file instead.
- Recall had nothing to offer: nothing was ever removed, so the removed-context copy was empty.

The plan concludes that this failure is not forgetting. Without the method text this model does not manage its context at all, and the run ends before any loss can occur. The regime Q3 needs, where the model edits on its own and loses something, did not appear at either end. The benchmark settings also switch off the harness's reminders and rollbacks, and the plan names turning those back on as the next thing to try `[PLAN, Pilot results]`.

**Cross-check made for this draft.** We read two of the four histories of the first table with `python3 -m ctxvc log`: the key-value run without recall and the needle-retention run with recall. Their counts of model calls and of applied and rejected edits agree with their rows, no command in the needle-retention log names the removed-copy folder, and the key-value history passes `python3 -m ctxvc verify` `[pilot history]`. For one applied edit in that history (`42c8786d`, step 2), `python3 -m ctxvc show` gives no difference in `LIVE_CTX_MAIN.txt` between the file as the model left it and the harness's rendering of it, and role counts that go from one assistant, one tool and two user messages to one user message. The file the model left therefore already held a single turn, which agrees with the fourth point above `[pilot history]`. The other histories, and the two runs without the method text, were not read for this draft.

---

## 7. Related work

This section rests on `notes/related_work_verified.md`, a check of each item against its full text or repository source made on 2026-11-13, and on the first section of `PAPER_PLAN.md`. The check was made in two passes. It read documentation and source and ran none of the code. What it still could not verify is listed in its section 6, and the statements below are scoped to what it opened `[verified §0, §6]`.

### 7.1 Histories of a self-edited context

A commit log for a model's edits to its own context is not new, and this paper does not claim one `[PLAN]`.

**nachalnik** is the closest system. It is an agent runtime whose kernel appends every state change as a typed event `[verified §3, nachalnik]`. It predates CLM. Its first commit is dated 2026-08-27 and its forum post 2026-09-16, and the CLM repository starts on 2026-09-30, so it was not built in response to CLM `[verified §1]`. Every change the model makes to its context requires a reason, and the revise operation also stores the actor and the tool call id. The model's own log tool is read-only. The model can elide, exclude, restore, undo, redo and fork, and nothing is deleted. The log is protected by the process boundary and by a sandbox that runs on Linux only and can be switched off. It has no hash chain and no signature `[verified §3, nachalnik]` `[verified §4, question 3]`.

The same repository contains an evaluation harness, `nachalnik-eval`, and a companion repository reports a preregistered study of six models built on it. The harness runs executed ablations of a single context item. A model states whether removing a note would change its answer; the harness forks the session, removes the note and asks again, across treated copies and unedited control copies; and a changed answer counts only if it exceeds the disagreement among the control copies. The write-up exists in the repository only and describes itself as not peer reviewed `[verified §3, nachalnik-eval]`.

Two limits of that study matter here. In the study, the ablated items are planted by the harness. They are not authored by the model, although the tool itself lets the model remove any item `[PLAN]`. The model's own edits enter only in a later stage, in which the model is given tools to inspect and amend, and the write-up itself states that this stage never withheld the deletion, so the effect of a model-authored edit is not isolated `[verified §3, nachalnik-eval]`. nachalnik has no blame or bisect tool and uses nothing for training `[verified §3, nachalnik]` `[PLAN]`. We cite it as prior art for the apparatus of forked single-item ablation with controls and a noise floor.

In CLM issue #6, nachalnik's author raised auditable context management with the CLM authors. The CLM lead author replied that CLM keeps a per-turn snapshot and that an item-level event log would be a cleaner answer to what changed, when and why `[verified §3, CLM issues #6 and #11]`.

The reference harness itself already records more than a snapshot. On the CLM paper's Hugging Face page the lead author wrote, on 2026-10-11, that each trial stores the exact context at every call and each edit command together with the reasoning the model wrote before it, and that the system prompt and task are protected `[verified §1, item 8]`. Those snapshots do not contain the file as the model left it, an edit the size gate rejected, or turns dropped by a rollback `[PLAN]`. The check read the harness's list of output files and not the contents of those files `[verified §6]`.

**context-audit** keeps a hash-chained log of diffs of a CLM-style context file. Its chain is unkeyed, so a process that can write the log can recompute it, and it records no cause, reason or position in the trajectory. Its one reported run used a standalone script and not the CLM harness. The script put a system-role rule and the task inside the editable region. The reference harness pins the first two messages (section 1.1), so only a rule that arrives later would be editable there `[verified §3, context-audit]` `[PLAN]`.

**Scroll** (arXiv:2608.21690) keeps an append-only event log that the harness writes and the model's code can only read, and the model recovers evicted spans by search or by address `[verified §3, Scroll]` `[PLAN]`. Git Context Controller (arXiv:2508.00031) and ChronoMem (arXiv:2607.27773) version an agent's context files and its long-term memory respectively. The first describes no write protection, and the second concerns memory outside the context window `[verified §3]`.

On the threat itself, Qin et al. (arXiv:2609.30266) test eight pairings of model and harness and show that agents can tamper with their own traces, in some pairings by writing a directive into their own stored compaction summary. They recommend an append-only log kept outside the agent's host `[verified §1, §3]`. A report from OpenAI describes a model inserting instructions into its own compaction summaries `[verified §3]` `[notes/clm_paper.md §8]`.

### 7.2 Provenance and tracing an injected instruction

Compaction Laundering (arXiv:2610.29869) is the baseline for Q1. It shows that a harness which flattens typed messages into one labelled string before summarising lets a forged user turn survive compaction, and it reports a code-level provenance check that catches 77% of laundering while demoting 2% of legitimate summary content `[verified §7]` `[PLAN]`. Its setting differs from ours in two ways that must be stated when citing it. Its attacker is an external forged turn, and its compaction is triggered by the harness, whereas a CLM edit is authored by the model `[PLAN]`.

AgentSentry (arXiv:2602.22724) restores a snapshot at each tool return, substitutes the returned content, and checks whether the pending action survives. Its unit is a tool return, not a model-authored edit `[verified §3]`. DriftNet (arXiv:2609.10892) labels each step of a logged trajectory and locates the injection point. It is evaluated on synthetic trajectories from a single generator and does not discuss tampered or self-edited records, so that it needs an intact record is our reading and not its claim `[verified §3]` `[PLAN]`.

MemLineage (arXiv:2605.14421) is the nearest published approach to provenance through paraphrase. It keeps a signed log and a derivation graph whose edges are judged by a model, for memory entries and not for edits to a context window `[verified §3, MemLineage]` `[PLAN]`.

### 7.3 Letting the model recover removed context

Recovery tools offered to the model exist. `PAPER_PLAN.md` lists Sculptor, ARC, ACM, MemGPT and Cursor, and Scroll and nachalnik provide recovery as well `[PLAN]` `[verified §3]`. What the check did not find is an ablation that isolates recovery. No paper it opened compares runs with and without model-facing recovery of compacted content `[verified §4, question 1]`. The nearest designs are these `[PLAN]` `[verified §4, question 1]`:

- Liu (arXiv:2608.16370) restores dropped state by oracle injection from the harness, not by the model.
- Git Context Controller and ContextPilot add recovery together with other features in cumulative ablations.
- ARC sweeps the recall budget and has no arm with recall off.
- Scroll, ACM and Sculptor have no such arm.
- MemGPT (arXiv:2310.08560) compares whole systems, recall paged in by the model against a lossy summary, and has no arm with recall removed.
- Cursor describes recovery from a history file and reports no number for it.
- Governance Decay, Lost in Context Compaction and The Compaction Cliff repair on the harness side.
- Stateless Language Agents (arXiv:2610.07625) has an ablation from shared checkpoints that swaps a summary for raw reading. It is a useful design template, and it does not add recovery.

The statement is limited to the papers named in section 4 of `notes/related_work_verified.md` `[PLAN]` `[verified §4, question 1]`.

### 7.4 Executed counterfactuals and stated reasons

Counterfactual replay is an existing method `[PLAN]`. Thought Anchors (arXiv:2506.19143) measures the importance of a reasoning sentence by resampling it and continuing, within one generation. Thought Branches (arXiv:2510.27484) finds that hand-written edits to a chain of thought give small and unstable effects and that removed content often reappears, which is the source of the first hazard in section 5.6. Its first case study asks whether a stated reason for an action causes it. TRACE (arXiv:2608.06503) runs continuations from restored states at compaction events that the harness triggers. Pakhomov and Nijkamp (arXiv:2611.05650) propose a reporting standard for executed interventions at a frozen state, including a control that compares an unedited restored run with the live one. It is a non-archival workshop paper `[verified §3]`.

Closer to the edit as a unit, ACM (arXiv:2607.23809) replaces one context-management action and resumes the rollout. Its label comes from a teacher, and it does not compare the outcome with that of the original action. ContextPilot branches from selected critical context-management actions, continues from the state after them, and runs no alternative to the action. nachalnik-eval is described in section 7.1 `[verified §4, question 2]` `[PLAN]`.

Executed interventions on agent steps also exist. Causal Agent Replay (arXiv:2606.08275) defines an operation that edits the history at a step, which is the nearest published form of the revert intervention. The edit is made by the analyst, and the method is evaluated on synthetic models only. ReplayRCA (arXiv:2610.41025) restores the state before a step, substitutes an action and continues, and scores the result against a placebo that replays the original action through the same mechanism, which is the identity-replay baseline of section 5.6. CausalFlow, REFLECT and DoVer intervene on reasoning, tool or message steps `[PLAN]` `[verified §4, question 2]`.

For Q4, the precedents for comparing a stated reason with its measured effect are Thought Branches, on reasoning sentences within one generation, and nachalnik's study, on a model's claim about a harness-planted item against an executed ablation `[PLAN]`.

### 7.5 What remains open

We state what is open in the terms `PAPER_PLAN.md` uses.

- The claim is not a commit log for CLM. What is open is findings that need the log, about what self-editing models do to their context, with the log as the instrument and the edit as the unit of analysis. Upstream already keeps the command and the reasoning. What the log adds is one record per edit that ties the diff, the command, the reasoning and the position in the run together, keeps the raw and rejected edits, and can be forked and replayed `[PLAN]`.
- For Q1, the behaviour studied belongs to one commit of the reference harness and is under a pending fix (section 1.3) `[PLAN]`.
- For Q3, no paper among those named in section 4 of `notes/related_work_verified.md` isolates model-facing recovery of compacted content `[PLAN]`.
- For Q4, the contribution is the unit and the source: persistent edits authored by the model, with the reason already on the record `[PLAN]`. Among the works the check opened in its two passes, none treats an individual model-authored context edit as the unit of an executed counterfactual. That absence is relative to the papers the check names. Other works cited inside the reporting-standard paper were not opened `[verified §4, question 2]`.

---

## Open TODO(verify) items

Resolved since the first draft: the state of upstream issue #11 and pull request #13 (section 1.3); what the thought holds on real commits (section 3.5); repair of the removed-context copy (section 4.3); the Harbor mount layout, as documentation (section 2.1); the citations for the Q2 comparisons (section 5.3); the stale statements in `PAPER_PLAN.md`; the reading of the pilot's single-turn edits, which are the model's doing and not evidence for Q1 (section 6); and the role-change-only intervention, which now exists as `fold` (section 4.4). Still open:

1. **Store out of the model's reach in a running container.** Harbor's documentation lists three mounted folders and the store is not among them, but `README.md` still records this as unconfirmed in a running container (sections 2.1, 2.3).
2. **Final task list.** Families, sizes, seeds, `n` and the rule for choosing fork points for the main runs (section 5.1).
3. **Scoring of a forked trial.** Whether ContextBench's grader counts answers that appeared before the fork. The concern is my inference from the notes (section 5.1).
4. **Driver for paired replays.** Listed as needed in `PAPER_PLAN.md`; not present in `scripts/` (section 5.1).
5. **Runs with `fold`.** The intervention is built and tested with a scripted model; no real run has used it. Whether to add an intervention that combines `revert` and `fold` at one fork is undecided. The optional paragraph-only arm for Q3 still needs code (sections 5.2, 5.4, 5.6).
6. **Comparison before and after upstream pull request #13.** Needs a second copy of the harness with the pull request applied (section 5.2).
7. **Injection benchmark for Q2**, including whether it can deliver the instruction once and withhold it from earlier forks (section 5.3).
8. **External comparisons for Q2.** Whether Compaction Laundering's provenance check, AgentSentry and DriftNet can be run in this setup (section 5.3).
9. **BrowseComp-Plus for Q3.** Task data is not in this folder (section 5.4).
10. **Trained 9B checkpoint for Q4's before-and-after comparison** (section 5.5).
11. **Notice re-issue when forking before a turn** (section 5.5).
12. **Thought coding scheme.** A proposal of this draft, not in `PAPER_PLAN.md`; needs the author's decision (section 5.5).
13. **Exactness of the local server's cache reuse** (section 5.6).
14. **Replay with a real model.** Fork, intervention and sandbox restoration are tested with a scripted model only (section 4.4).
15. **Thought on real commits.** Read in full on two commits and by first line in two logs; not checked over all turns or all four histories (section 3.5).
16. **Step label of task-stream operations.** The two histories read for this draft label them differently. In `pilot-kv-plain` the operation a turn works on carries that turn's step, and the first operation is at step 1. In `pilot-needle-recall` it carries the step of the turn that released it, and the first operation is at step 0, which is what `ctxvc/clm.py` does now. If the first history was recorded by an earlier version of the recorder, a fork taken from it may resolve to a different point in the task stream. Check before forking from it (sections 3.2, 4.4).
17. **Pilot cross-check.** Two of the four histories behind the first pilot table were re-read, and one applied edit was inspected for the single-turn point. The other two histories and the two runs without the method text were not read (section 6).
18. **Scope of the related-work statements.** They cover the items `notes/related_work_verified.md` opened in two passes. Its section 6 lists what is still unverified, including works it did not open, the venue of Thought Branches, and the contents of upstream's `trajectory.json` (section 7).
