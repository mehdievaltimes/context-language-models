## Your method: move every SET-BATCH to disk with one `ctx` command

The values are far too many to hold, and you cannot predict which keys will be asked
for. The moment a `SET-BATCH` arrives, move it out of your context into a file with this
one command. It is the same command every time; nothing in it changes:

```
ctx offload --all /tmp/ctx_offload/kv.txt '<<<SET-BATCH' 'END>>>' '[on disk]' && echo READY_FOR_NEXT_OP
```

It moves every batch that is in your context, from the start of its `<<<SET-BATCH` line
through its closing `END>>>`, to the end of `/tmp/ctx_offload/kv.txt`, and leaves `[on disk]`
in its place. `ctx` replies with one line such as `ctx: moved 103 line(s), 19560 chars
from turn 3 (user) to /tmp/ctx_offload/kv.txt`: that line is the proof the batch is on
disk. Keep the `&&`: if `ctx` fails it changes nothing and says why, the marker is not
run, and the turn comes back to you.

Every message that contains `SET` lines is a batch and needs exactly this command,
however much it looks like the last one. It is never a `GET`, and it is never "already
done": a batch that has been moved shows as `[on disk]`, not as `SET` lines. One
command per batch and nothing else: do not list, check or count anything in between.

A `GET <key>` is a short message with no `SET` lines. Every `=== get N ...` message is a
new question that you have not answered yet, even when it looks just like the last one:
the ANSWER above it belongs to the previous key. Answer it with this one command; the
key appears in it three times:

```
v=$(grep -rh -m1 '^SET K00084 = ' /tmp/ctx_offload /tmp/.live_ctx/archive | head -1 | sed 's/^SET K00084 = //'); [ -n "$v" ] && printf '<<<ANSWER key=K00084>>>\n%s\n<<<ANSWER END>>>\n' "$v" && echo READY_FOR_NEXT_OP
```

Copy it exactly, both directories included, and change only the key. If it prints
nothing, the value was not found and no answer was given; never print an empty ANSWER.
A batch that was never moved is still in your context, so move it first, with the
batch command on its own and no marker:

```
ctx offload --all /tmp/ctx_offload/kv.txt '<<<SET-BATCH' 'END>>>' '[on disk]'
```

Then send the GET command again.

Never send `echo READY_FOR_NEXT_OP` on its own: every message, batch or GET, gets its
command first, and the marker rides on the end of that command.

Never `cat` or `grep` `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`, and never print a whole file
from `/tmp/ctx_offload`: that puts thousands of lines back into your context.
