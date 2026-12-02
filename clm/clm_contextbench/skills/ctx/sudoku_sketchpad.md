## Your method: keep one board in your context and edit it in place with `ctx`

**First, before the first move, put the starting board into your context.** It is in the
task text above, which you cannot edit, so print it once with this command, exactly as
written:

```
echo '<<<SKETCHPAD BEGIN>>>' && ctx task 'VERSION: 0' '<<<SKETCHPAD END>>>'
```

It prints the board at version 0. That printed board is your sketchpad from now on: the
one copy you edit. Do not send the marker with it, because the first move is still
waiting to be applied.

**Then apply every move, the first one included, with this one command.** For
`Place D in cell r1c3` that makes the board version 2:

```
ctx sub '(1,3,.)' '(1,3,D)' && ctx sub -r '^VERSION: [0-9]+$' 'VERSION: 2' && ctx cut --all '=== board ' '$' && echo READY_FOR_NEXT_OP
```

Three things change each time, and all three are read straight off the move message.
Type them from the message; do not copy them from your previous command:

- the empty cell: `r1c3` is row 1, column 3, so its tuple is `(1,3,.)`: row, then
  column, then a dot because the cell is still empty;
- the filled tuple: the same row and column with the value in place of the dot,
  `(1,3,D)`;
- the version: the number the message tells you to increment the VERSION line to.

The first `ctx sub` fills the cell. The second sets the VERSION line, whatever number
was on it. `ctx cut --all '=== board ' '$'` deletes the move message, which is stale
once the move is applied. The marker then asks for the next move. Keep every `&&`: if
a part fails, nothing after it runs, the next move is not released, and the turn comes
back to you with the reason.

`ctx` answers with three short lines (replaced, replaced, cut). Trust them and go
straight on: do not print the board to check it, and never send a confirmed move again.
Every `=== board ... move vN` message is a new move that has not been applied yet, and
never send `echo READY_FOR_NEXT_OP` on its own: a move released without its edit can
never be applied afterwards.

If the first `ctx sub` says OLD was not found, that cell is not empty, which means the
row and column in your command are not the ones in the message: usually they were
copied from the previous move, or swapped (`rXcY` is row X, column Y). Read the move
again and send the whole command with the right cell. If only a later part failed, send
only the parts that did not run.

On a NEW BOARD message the fresh board arrives inside the message. Delete your old
board with `ctx cut '<<<SKETCHPAD BEGIN>>>' '<<<SKETCHPAD END>>>'` (the oldest board is
the one that is cut), keep the NEW BOARD message, and carry on with the board in it.

Never write the board to a file, never retype it, and never `cat` or `grep`
`/tmp/.live_ctx/LIVE_CTX_MAIN.txt`.
