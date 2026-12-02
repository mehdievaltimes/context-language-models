# What this project is doing, in plain language

**In one sentence:** when a model is allowed to tidy its own context, it loses things. We keep a recording of every change to that context and ask two questions. Can the recording show exactly how something was lost? And will the model go back to the recording to get it back?

## The idea

- **A model's context is a small desk.** Not everything fits on it.
- **CLM, the paper we build on, lets the model tidy its own desk.** The context is a text file the model can edit, so it can delete what it thinks it no longer needs.
- **Two things go wrong.** What it throws away by mistake is gone, and nobody can see what it threw away or why.

## What ctxvc adds

Every time something changes the desk, the harness takes a photo and files it in a cabinet. The photo is a git commit and the cabinet is a git repository.

There is one original and, optionally, one copy:

| | Where it lives | Who uses it | Can the model change it? |
|---|---|---|---|
| **The original** | On the host, outside the container: `runs/trials/<trial>/ctxvc/history.git` | Us. Read a run back, find the step where something was lost, rewind and re-run | No. The model cannot reach it |
| **The copy** | Inside the container | The model. Look up what it used to have | It can damage its copy. The original is unaffected |

- **The original is always recorded.**
- **The copy is a switch,** and it has had two forms:
  - `ctxvc_recall=true`: a folder, `/tmp/.ctx_removed/`, holding the text that was removed from the context. Sections 3 to 10 of the results use this one.
  - `ctxvc_git=true`: the whole history as a git repository, `/tmp/.ctx_history.git`. Section 11 uses this one.

## How a photo is taken

- **The context is text in one file** (`LIVE_CTX_MAIN.txt`), so a photo is a commit of that file.
- **A commit is made at every event:** the task delivers something, the model runs a command, the model edits its context, the harness accepts or rejects that edit, the harness sends a reminder, the harness rolls turns back.
- **Each commit says who did it and at which step.** For a model edit it also keeps the command and the reason the model gave.
- **This is ctxvc's own code on top of plain git.** Harbor only starts the Docker container, runs the task and grades it. It takes no snapshots.

## How rewinding works (a "fork")

A fork continues a recorded run from an earlier commit, on a new branch. It is not a saved container. The state is rebuilt:

1. **Context:** taken from the commit, exactly as it was.
2. **Files in the container:** a fresh container is started and the recorded commands are re-run in order. Each output is compared with the one recorded.
3. **Task:** advanced to the operation the original run had reached.
4. **Then the model continues from there.**

Two continuations from the same commit that differ in one thing are a paired experiment. For example: the same moment, with the copy and without it.

The rebuilt state is checked, not assumed. In the forks so far most re-run commands matched, and the ones that differed were listings and searches that write nothing (results, section 4).

## What is not changed

The CLM code, the model, the tasks and the grader are used as they are. ctxvc wraps the CLM harness from outside and edits none of it.

When the model's copy is switched on, two things are added:

1. **A paragraph in the system prompt** that says the copy exists and how to read it. Without it the model has no way to know.
2. **For the git form, git in the container,** so those tasks use an image with git installed (`ctxvc-git`).

A **method text** is a separate, optional thing: step-by-step instructions appended to the task. Whether it is there is something an experiment varies, not part of the recording.

## Why not use an existing tool

Each existing tool lacks something we need. This summary follows [PAPER_PLAN.md](../PAPER_PLAN.md#the-claim), which has the links.

| Tool | What it has | What it lacks for us |
|---|---|---|
| The CLM harness's own log | A snapshot at each model call, with the edit command and the reasoning | The file as the model left it, edits the harness rejected, and turns dropped by a rollback |
| nachalnik | An event log, with undo and fork for the model | Blame (who wrote this text) and bisect (which step broke it) |
| context-audit | A hash-chained log of diffs for a CLM-style file | Its one run did not use the CLM harness |
| Scroll | A read-only log written by the harness, with recovery by address | Listed in the plan as prior work, with no gap named |

What we need in one place:

1. **A complete record.** The main finding is a note the model wrote that says data was saved when it was not. Showing that takes every edit as the model made it, with its command and its reason, including the edits that were rejected.
2. **Rewind and re-run.** To show that the copy repairs a loss, the same moment has to be run several times with it and several times without.
3. **No change to the paper's code.** Then the results compare directly with the paper's.

The tool is not the claim of the paper. A commit log for a context exists in pieces already. The claim is what the log lets us see.

## The results so far, as one story

The section numbers are those of [results.md](results.md). Sections 1 to 11 use the key-value task, section 12 the log-triage task, section 13 both and section 14 log triage; the two tasks are described below.

| Section | What was tried | What happened |
|---|---|---|
| 1 | Give the model the paper's step-by-step method text | Full marks, nothing lost. Nothing to study |
| 2 | Give it no instructions and no reminders | It never tidied. The context filled up. Score 0 |
| 3 | Only remind it that the context is filling up, and drop the newest turns when it overflows | It tidied on its own and **lost data in all three runs** |
| 4 | Rewind to the moment a lost value was asked for. Three continuations with the copy, three without | With the copy 5 of 6 correct, without it 0 of 6 |
| 5 | At the moment of an edit, tell the model where the removed text went | No change. The model did not look |
| 6 | Trace one note through a run | **The model's notes said all nine batches were saved. One was.** The claim started at step 2 and survived every later edit, even after the model noticed |
| 7, 8 | Record the files in the container as well | The notes can be put beside the disk at each commit. Reading the commands alone gets the disk wrong |
| 9 | Refuse any edit that deletes data saved nowhere | The right edits were refused. The score stayed 0, because the model still did not save or look |
| 10 | When the model's search misses, say where the line is | 5 of 6 |
| 11 | Give the history as a git repository | Told only that it exists: 0 of 6 and never used. Told exactly how: 5 of 6 |
| 12 | The same on a second task, log triage, beside the paper's own method, on three seeds | Paper's method (move each batch to a file): 15 of 18. Git, told exactly how: 7 of 18, with lookups almost as good (7 of 9 against 9 of 9) and every count wrong, because of a mistake in the count command we gave it. With the command corrected: 16 of 18 answers found, as with the paper's method, and 10 of 18 scored, because one run never printed its answers in the required form. No method: 3 of 18 |
| 13 | Section 12's git method on a desktop GPU, with a command that cuts a batch by name, one that counts only the task's data, and a line saying where the data is; five runs per arm and seed | Cut by command: 80 of 90 against 60, and it never broke, where the cut the model typed broke in 5 of 30 runs. Search by command: every question right in the 11 runs whose cut held. Both commands: every answer found, 84 of 90; told also to answer before moving on, 73. The paper's method, run the same way: 73 of 90, with a batch that never reached a file in 5 of 15 runs. Told where its data is: no help |
| 14 | The same comparison on the Mac: the paper's method, git with both commands, and the commands without the method text; five runs per arm and seed | Both commands: 88 of 90. The paper's method: 67 of 90, with a batch that never reached a file in 6 of 15 runs, three times right after the model's reasoning said it was saved. Over both machines the commands lead by 1.07 questions a run (p = 0.002). The commands described in the system prompt but no method text: used twice in 15 runs, 8 of 90 |

## Where that leaves us

**The record always had the lost data. What decided the score was whether the model looked.** It looked when it was told exactly where (section 10) or exactly how (section 11), and almost never on its own.

**Looking also needs a clean search.** On the second task (section 12) the model was told how and did search the history. Its lookups were almost as good as with the paper's method, which keeps the data in files. Its counts were all wrong: the history also holds the model's own text, the question among it, and the count command we gave it counted that too. With the command corrected, it found as many right answers as the paper's method (16 of 18), and the remaining misses were again its own words matching the search, or answers it never printed. The paper's method lost points in its own way: in one run the model skipped saving a batch, its reasoning said the batch was saved, and it cut it.

**And it needs tools it cannot get wrong.** On a second machine (section 13) the cut the model typed broke in 5 of 30 runs, and those runs lost more than half their points. A command that makes the same cut by name never broke, and a search that counts only the task's data got every question right whenever the cut held. Given both, the model found every answer in all 15 runs and scored 84 of 90; what it lost, it lost in writing the answers down. A paragraph telling it to answer before moving on did not help (73 of 90). The paper's own method, which moves each batch to a file, also scored 73: in 5 of its 15 runs one batch never reached a file, and in 3 of those the model then cut it from its context too, the slip of section 12 again. It took five runs per arm and seed to see this: one round alone had overstated the gap.

**And the record shows when the model's word is wrong.** On the Mac (section 14) the same comparison came out the same way: both commands 88 of 90, the paper's method 67, and over both machines the gap holds (p = 0.002). Most of the paper's losses are batches that never reached a file, and six times across the two machines the model's reasoning said such a batch was saved. Only the record of the sandbox's files shows it was not. Given the commands without the method text, the model almost never used them and scored 8 of 90: describing a tool is not the same as telling the model how to use it.

Two questions are open: whether something shorter than the method text gets the model to look, and how to make what it finds short and clean.

## Words that keep coming up

| Word | Meaning |
|---|---|
| Context | The text the model can see when it produces its next step |
| Budget | How large the context may get. In these runs 8,192 tokens, with a hard limit at 7,168 |
| Edit | The model changing its own context file |
| Reminder (nudge) | A message from the harness that the context is filling up |
| Rollback | The harness dropping the newest turns because the context went over the limit |
| Key-value task | The model is given 180 lines `SET <key> = <value>` in 9 batches, more than fits. Then it is asked for 6 of the values |
| Log-triage task | The model is given 240 log lines in 12 batches. Then it is asked 6 questions: the message of one line, or how many lines are of some kind |
| Seed (42, 43, 44) | Which set of random data. A different seed is the same task with different keys and values |
| Arm | One group in a comparison, for example "with the method text" |
| Method text (skill) | Step-by-step instructions appended to the task |
| Recall | The first form of the model's copy: the folder of removed text |
| Fork | Rewind to a commit and continue from there |
| Trial | One run of one task |
| Harness | The program around the model: it sends the context, runs the model's commands and enforces the budget |
| Harbor | The framework that runs a trial in a Docker container and grades it |
