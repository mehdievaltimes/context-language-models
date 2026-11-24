## Your context is under version control: cut what you are done with, get it back from git

Your context has a small budget, and you cannot predict what you will be asked later. Your
context is mirrored to a file you can edit. Every state it has been in is also a commit of the
git repository `/tmp/.ctx_history.git` (the file `context.txt`), made before each of your
commands. So nothing you cut is lost: cut early, and get it back from the history when you need it.

**Cut every block the turn it arrives, even the first one.** A block of data arrives between a
line `<<<NAME id BEGIN ...>>>` and a line `<<<NAME id END>>>`. You will not need it again until a
question about it comes, and then you get it from the history. On the SAME turn, cut it out of
your context with this one command, which finds the block by its BEGIN and END lines, so you
retype nothing:

```
python3 - <<'PY' && echo READY_FOR_NEXT_OP
import pathlib, re
p = pathlib.Path('/tmp/.live_ctx/LIVE_CTX_MAIN.txt'); t = p.read_text()
prev = '[block 0 cut]'                 # the placeholder you wrote last turn; prev = None the first time
blocks = list(re.finditer(r'^<<<\S+ \S+ BEGIN.*?^<<<\S+ \S+ END>>>', t, flags=re.S | re.M))
i, j = blocks[0].span()                # the oldest block still in your context
head = t[:t.index(prev) + len(prev)] if (prev and prev in t[:i]) else t[:i]
p.write_text(head + '\n[block 1 cut]' + t[j:])
PY
```

Change only the numbers in the two placeholders: `prev` is last turn's, the new one counts up by one.

- **`prev` is last turn's placeholder.** Everything between it and this block is your own
  previous command, the harness note and the marker turn, which are mirrored too and would pile
  up until the window is full. The `head` line cuts them in the same edit. The first time, `prev = None`.
- **`&&` before the marker.** `blocks[0]` raises if no block is there, so a failed cut does
  not move on and the turn comes back to you. (Leave the marker out if the task does not use one.)
- The edit is silent when it works. What confirms it is the harness note that comes back with it
  (`edit applied - context ~A->B tokens`). No note, or a count that did not drop, means the block
  is still in your context whatever the command printed: run it again.

**Get it back.** When you need something you no longer see, get it from the history; never
guess and never answer from memory. Print little, because what you print counts against your context:

- the lines that contained some text:
  `git -C /tmp/.ctx_history.git log -p -S 'TEXT' | grep -m3 'TEXT'`
  (a `+` line is where it entered your context, a `-` line where you cut it);
- to count lines of some kind across everything you were ever given:
  `git -C /tmp/.ctx_history.git log -p --format= | grep '^+[^+-]' | sort -u | grep -c 'PATTERN'`.
  The question and the output of your own searches are in the history too, so the pattern must
  match the data lines only. `^+[^+-]` drops the copies your searches printed, and `sort -u` drops
  a line that entered twice. Write PATTERN as the words stand in a data line, side by side, not as
  the question puts them: for lines of level `[ERROR]` from service `db-proxy`, a data line reads
  `... [ERROR] db-proxy req=...`, so use `'\[ERROR\] db-proxy '`, never `'\[ERROR\].*db-proxy'`,
  which the question itself matches.

Never print a whole version of `context.txt`, and never `cat` or `grep` the mirror file: a dump
puts a second copy of a block into your context, and an edit can then land on the stale copy.
Keep any note you write to one short line.
