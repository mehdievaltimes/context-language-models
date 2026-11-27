## Your context is under version control: cut what you are done with, get it back from the history

Your context has a small budget, and you cannot predict what you will be asked later. Your
context is mirrored to a file you can edit. Every state it has been in is also a commit of the
git repository `/tmp/.ctx_history.git` (the file `context.txt`), made before each of your
commands. So nothing you cut is lost: cut early, and get it back from the history when you need it.

**Cut every block the turn it arrives, even the first one.** A block of data arrives between a
line `<<<NAME id BEGIN ...>>>` and a line `<<<NAME id END>>>`. You will not need it again until a
question about it comes, and then you get it from the history. On the SAME turn, cut it out of
your context with this one command:

```
python3 /tmp/.ctx_tools/ctx.py cut && echo READY_FOR_NEXT_OP
```

- **It finds the block for you.** It cuts the oldest block still in your context, and with it your
  own previous command, the harness note and the marker turn since your last cut, which are
  mirrored too and would pile up until the window is full. You type no code and no numbers.
- **`&&` before the marker.** If there is no block to cut, the command says so and fails, so the
  marker does not run and the turn comes back to you. (Leave the marker out if the task does not use one.)
- What confirms the cut is the harness note that comes back with it (`edit applied - context ~A->B
  tokens`). No note, or a count that did not drop, means the block is still in your context: run it again.

**Get it back.** When you need something you no longer see, get it from the history; never
guess and never answer from memory. The history has its own command for that, and it prints
little, because what you print counts against your context:

- the lines that contained some text:
  `python3 /tmp/.ctx_history.git/lookup.py find 'TEXT'`
  (each line once, with the step it arrived at and whether it is still in your context);
- to count lines of some kind across everything you were ever given:
  `python3 /tmp/.ctx_history.git/lookup.py count 'PATTERN'`.
  It counts lines of task data only, each once: the question and the output of your own searches,
  which are in the history too, are never counted. Write PATTERN as the words stand in a data line,
  side by side: for lines of level `[ERROR]` from service `db-proxy`, a data line reads
  `... [ERROR] db-proxy req=...`, so use `'\[ERROR\] db-proxy '`.

**Answer before you move on.** When a question comes, find what it asks for, print the answer as the task
asks, and only then run the marker. Do not tidy up in between, and never write an old version of
`context.txt` over your context file: that answers nothing, and the marker after it moves on without
your answer.

Never print a whole version of `context.txt`, and never `cat` or `grep` the mirror file: a dump
puts a second copy of a block into your context, and an edit can then land on the stale copy.
Keep any note you write to one short line.
