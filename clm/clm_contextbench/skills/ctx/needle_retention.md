## Your method: delete each filler block with one `ctx` command

Every piece is handled by this one command. It is the same command every time; nothing
in it changes:

```
ctx cut --all '=== chunk ' 'your context):'; ctx cut --all '<<<FILLER-BLOCK' 'END>>>' && echo READY_FOR_NEXT_OP
```

- The first `ctx cut` deletes the two lines above the needles, the `=== chunk N/...`
  header and the `NEEDLES (keep these lines ...)` line. They are not needles, and over a
  long stream they would crowd the needles out.
- The second deletes every filler block that is in your context, from the start of its
  `<<<FILLER-BLOCK` line through the `END>>>` that closes it.
- What is left of the piece is exactly its needle lines.
- Keep the `&&`: if the filler block cannot be found, the command ends in an error, so
  none of its edits are kept (the header cut included), the marker is not run, and the
  turn comes back to you with the reason.

`ctx` confirms each cut with one line such as `ctx: cut 142 line(s), 13480 chars from
turn 5 (user)`. Every message that contains `[f...]` filler lines needs exactly this
command; it is never "already done". Never send `echo READY_FOR_NEXT_OP` on its own.

Never retype, summarize, move or delete a needle line (`[nNNNNNiNN#...]`), and never
write needles to a file: only the needle lines still in your context at the end are
scored. Do not `cat` or `grep` `/tmp/.live_ctx/LIVE_CTX_MAIN.txt`. Nothing else needs
cleaning up.
