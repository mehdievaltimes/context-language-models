## Your method: move every LOG-BATCH to disk with one `ctx` command

The log is far too large to hold. The moment a `LOG-BATCH` arrives, move it out of your
context into a file with this one command. It is the same command every time; nothing
in it changes:

```
ctx offload --all /tmp/ctx_offload/log.txt '<<<LOG-BATCH' 'END>>>' '[on disk]' && echo READY_FOR_NEXT_OP
```

It moves every batch that is in your context, from the start of its `<<<LOG-BATCH` line
through its closing `END>>>`, to the end of `/tmp/ctx_offload/log.txt`, and leaves `[on disk]`
in its place. `ctx` replies with one line such as `ctx: moved 57 line(s), 6180 chars
from turn 3 (user) to /tmp/ctx_offload/log.txt`: that line is the proof the batch is on
disk. Keep the `&&`: if `ctx` fails it changes nothing and says why, the marker is not
run, and the turn comes back to you.

Every message that contains log lines is a batch and needs exactly this command,
however much it looks like the last one. It is never "already done": a batch that has
been moved shows as `[on disk]`, not as log lines. One command per batch and nothing
else: do not list, check or count anything in between.

A `QUERY` is a short message with no log lines. Every `=== query N ...` message is a
new question that you have not answered yet, even when it looks just like the last one:
the ANSWER above it belongs to the previous query. There are two kinds, and each is
answered by one command.

A lookup (`What is the message of the log line with req=386fa116?`): the answer is the
message of that line and nothing else, which is the text after `req=386fa116 ` up to the
end of the line. The date, the level, the service and the id are not part of it; the
`cut` below removes them. Change the id and the query number:

```
a=$(cat /tmp/ctx_offload/log.txt /tmp/.live_ctx/archive/overflow-*.txt 2>/dev/null | grep -m1 -E '^[0-9]{4}-.* req=386fa116 ' | cut -d' ' -f5-); [ -n "$a" ] && printf '<<<ANSWER qid=0>>>\n%s\n<<<ANSWER END>>>\n' "$a" && echo READY_FOR_NEXT_OP
```

A count (`How many [INFO] log lines are from service "auth-svc"?`): the answer is one
number and nothing else. Change the level, the service and the query number:

```
n=$(cat /tmp/ctx_offload/log.txt /tmp/.live_ctx/archive/overflow-*.txt 2>/dev/null | grep -E '^[0-9]{4}-' | sort -u | grep -c '\[INFO\] auth-svc req='); printf '<<<ANSWER qid=12>>>\n%s\n<<<ANSWER END>>>\n' "$n" && echo READY_FOR_NEXT_OP
```

Copy these commands exactly and change only what the query names. If a lookup prints
nothing, the line was not found and no answer was given; never print an empty ANSWER.
A batch that was never moved is still in your context, so move it first, with the
batch command on its own and no marker (`ctx offload --all /tmp/ctx_offload/log.txt
'<<<LOG-BATCH' 'END>>>' '[on disk]'`), then send the lookup again.

Never send `echo READY_FOR_NEXT_OP` on its own: every message, batch or query, gets its
command first, and the marker rides on the end of that command.

Never `cat` or `grep` `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`, and never print a whole file
from `/tmp/ctx_offload`: that puts thousands of lines back into your context.
