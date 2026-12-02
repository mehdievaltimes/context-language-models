#!/usr/bin/env python3
# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""ctx: one-line edits of the live context file, by anchors.

The harness copies this file into the sandbox as ``<ctx_dir>/bin/ctx`` when the agent
is run with ``ctx_tool=true``. It is the same edit the model would otherwise write as
a Python heredoc, with the parts that go wrong taken care of:

* text is found by short anchors, first START and then END after it in the same turn;
* the model's own commands are not searched, and messages it was sent are searched
  before command outputs, so an anchor quoted in an earlier command or in an error
  message is never mistaken for the text it names;
* nothing is written unless the whole command succeeds, and the file is replaced in
  one step, so a failed command cannot leave the context half edited;
* ``offload`` appends, so reusing a file name never loses what was there (a command
  that is sent again after a failure appends its block again).

    ctx offload FILE START END [NOTE]   move START..END into FILE, leave NOTE
    ctx cut START END [NOTE]            delete START..END, leave NOTE if given
    ctx sub OLD NEW                     replace OLD with NEW
    ctx find TEXT                       which turns hold TEXT
    ctx turns                           the turns and their sizes
    ctx task START END                  print START..END of the pinned task text

The pinned prefix (system prompt and task statement) is not in the editable file. The
harness writes a read-only copy next to it, and ``ctx task`` prints a region of that
copy, so text the task gave can be brought into the editable context without being
retyped.

Standard library only; runs on any python3.
"""

import os
import re
import sys
import tempfile
from pathlib import Path

HEADER = re.compile(r"^\[\[CTX_TURN\s+(\d+)\s+role=([A-Za-z]+)\]\][ \t]*$", re.M)
# A header-shaped line of turn text is stored with one extra leading backslash.
ESCAPED = re.compile(r"^\\(\\*)(?=\[\[CTX_TURN\s+\d+\s+role=[A-Za-z]+\]\]\s*$)", re.M)

USAGE = """usage:
  ctx offload FILE START END [NOTE]   move the text from START through END into FILE
                                      (appended), leaving NOTE or a pointer to FILE
  ctx cut START END [NOTE]            delete the text from START through END
                                      (both: --all for every such block in the messages
                                      you were sent, not only the first)
  ctx sub [-r] [--last|--all] OLD NEW replace OLD with NEW (-r: OLD is a regex)
  ctx find TEXT                       show which turns contain TEXT
  ctx turns                           list the turns with their sizes
  ctx task START END                  print the text from START through END of your
                                      task statement (it is not in the editable file)
START is taken at its first occurrence and END at the first one after it in the same
turn; END may be $ for the end of that turn. Messages you were sent are searched
before the outputs of your commands. Your own commands are not searched unless you
add --mine."""


def mirror_path() -> Path:
    env = os.environ.get("CLM_CTX_FILE")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "LIVE_CTX_MAIN.txt"


def task_path() -> Path:
    return mirror_path().with_name("LIVE_CTX_TASK.txt")


def read_exact(path: Path) -> str:
    """The file as it is. No newline translation: a carriage return in a turn must
    survive an edit of some other turn."""
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        return fh.read()


def fail(msg: str) -> "NoReturn":  # noqa: F821
    sys.stderr.write(f"ctx: {msg}\n")
    sys.exit(1)


def turns_of(text: str) -> list:
    """``(number, role, body start, body end)`` for every turn in the file."""
    out = []
    heads = list(HEADER.finditer(text))
    for k, m in enumerate(heads):
        start = m.end() + 1 if text[m.end():m.end() + 1] == "\n" else m.end()
        end = heads[k + 1].start() if k + 1 < len(heads) else len(text)
        while end > start and text[end - 1] == "\n":
            end -= 1
        out.append((int(m.group(1)), m.group(2).lower(), start, max(start, end)))
    return out


def searchable(turns: list, mine: bool, text: str = "") -> list:
    """The turns an anchor may match, in the order they are tried.

    Messages the model was sent come first, then the outputs of its commands; within
    each, oldest first. So an anchor that names a block of the task is found in the
    message that delivered it even when a later command output quotes it. The model's
    own commands are left out unless ``mine``, and so are this tool's own replies
    (they quote the anchors of the command they answer)."""
    def own_reply(t) -> bool:
        return t[1] == "tool" and text[t[2]:t[3]].lstrip().startswith("ctx:")

    users = [t for t in turns if t[1] not in ("assistant", "tool")]
    tools = [t for t in turns if t[1] == "tool" and not own_reply(t)]
    return users + tools + ([t for t in turns if t[1] == "assistant"] if mine else [])


def short(s: str, n: int = 70) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def near_misses(text: str, turns: list, anchor: str) -> str:
    """Up to three lines of the context that share the anchor's longest word."""
    words = sorted(re.findall(r"[A-Za-z0-9_#-]{3,}", anchor), key=len, reverse=True)
    for w in words[:3]:
        hits = []
        for n, role, a, b in turns:
            for line in text[a:b].split("\n"):
                if w in line:
                    hits.append(f"  turn {n} ({role}): {short(line)}")
                    if len(hits) == 3:
                        break
            if len(hits) == 3:
                break
        if hits:
            return "\nLines that contain " + repr(w) + ":\n" + "\n".join(hits)
    return ""


def locate(text: str, turns: list, start: str, end: str, mine: bool, every: bool = False):
    """``[(turn, i, j), ...]``: the first START that has END after it in the same turn,
    or with ``every`` each such region (never overlapping), in file order.

    ``every`` stays within one kind of turn: every block in the messages the model
    was sent, and command outputs only when no message holds one. An output that
    quotes a block (a grep of a saved file, say) is then not moved along with it."""
    if not start:
        fail("START is empty")
    pool = searchable(turns, mine, text)
    found = []
    seen_start = None
    kind = None      # with ``every``: only turns of the kind that held the first block
    for t in pool:
        n, role, a, b = t
        if found and (role == "tool") != kind:
            break
        i = text.find(start, a, b)
        while i != -1:
            seen_start = seen_start or t
            j = b if end == "$" else text.find(end, i + len(start), b)
            if j == -1:
                i = text.find(start, i + 1, b)
                continue
            j = j if end == "$" else j + len(end)
            found.append((t, i, j))
            kind = role == "tool"
            if not every:
                return found
            i = text.find(start, j, b)
    if found:
        return sorted(found, key=lambda f: f[1])
    if seen_start is None:
        where = "" if mine else " (your own commands are not searched)"
        fail(f"START not found in your context{where}: {start!r}"
             + near_misses(text, pool, start) + "\nNothing was changed.")
    fail(f"END {end!r} not found after START in turn {seen_start[0]} "
         f"({seen_start[1]}). Use $ as END to take everything to the end of that turn."
         "\nNothing was changed.")


#: ``ctx task`` prints at most this much, so it cannot pour the task text into the context.
TASK_MAX_CHARS = 8000


def write_back(path: Path, text: str) -> None:
    """Replace the file in one step, so a failure cannot leave it half written."""
    fd, tmp = tempfile.mkstemp(prefix=".ctx_", dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    os.replace(tmp, path)


def pop_flags(args: list, names: tuple) -> set:
    found = {a for a in args if a in names}
    args[:] = [a for a in args if a not in names]
    return found


def cmd_region(verb: str, args: list) -> None:
    flags = pop_flags(args, ("--mine", "--all"))
    if verb == "offload":
        if len(args) not in (3, 4):
            fail(f"offload takes FILE START END [NOTE]; you gave {len(args)} argument(s). "
                 "Example: ctx offload /tmp/out.txt 'first words' 'last words' '[moved]'")
        dest, start, end = args[0], args[1], args[2]
        note = args[3] if len(args) == 4 else f"[offloaded to {dest}]"
    else:
        if len(args) not in (2, 3):
            fail(f"cut takes START END [NOTE]; you gave {len(args)} argument(s). "
                 "Example: ctx cut 'first words' 'last words'")
        dest, start, end = None, args[0], args[1]
        note = args[2] if len(args) == 3 else ""
    path = mirror_path()
    text = read_exact(path)
    turns = turns_of(text)
    regions = locate(text, turns, start, end, "--mine" in flags, "--all" in flags)
    moved = [text[i:j] for _, i, j in regions]
    if dest is not None:
        # Saved before the context is changed, so the text exists somewhere at every
        # moment. Always appended: if the harness discards this command's edit and the
        # model sends it again, the block is stored twice, which is the safe way round
        # (the tool cannot tell a retry from the same text arriving a second time).
        out = Path(dest)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "a", encoding="utf-8", newline="") as fh:
            for region in moved:
                fh.write(ESCAPED.sub(lambda m: m.group(1), region).rstrip("\n") + "\n")
    for _, i, j in reversed(regions):
        text = text[:i] + note + text[j:]
    write_back(path, text)
    size = (f"{sum(r.count(chr(10)) + 1 for r in moved)} line(s), "
            f"{sum(len(r) for r in moved)} chars")
    where = ", ".join(dict.fromkeys(f"turn {t[0]} ({t[1]})" for t, _, _ in regions))
    blocks = "" if len(regions) == 1 else f"{len(regions)} blocks, "
    if dest is not None:
        print(f"ctx: moved {blocks}{size} from {where} to {dest}")
    else:
        print(f"ctx: cut {blocks}{size} from {where}")


def cmd_sub(args: list) -> None:
    flags = pop_flags(args, ("-r", "--last", "--all", "--mine"))
    if len(args) != 2:
        fail(f"sub takes OLD NEW; you gave {len(args)} argument(s). "
             "Example: ctx sub 'old text' 'new text'")
    old, new = args
    if not old:
        fail("OLD is empty")
    path = mirror_path()
    text = read_exact(path)
    turns = turns_of(text)
    pool = searchable(turns, "--mine" in flags, text)
    try:
        pattern = re.compile(old if "-r" in flags else re.escape(old), re.M)
    except re.error as exc:
        fail(f"OLD is not a valid regular expression ({exc})")
    hits = []  # (turn number, role, start, end)
    # Messages before command outputs: the first kind of turn that holds OLD is the
    # only one edited, so a copy quoted in an output is not changed along with it.
    for kinds in (("user", "system"), ("tool",), ("assistant",)):
        for n, role, a, b in pool:
            if role not in kinds:
                continue
            # A line-anchored pattern must see the turn as its own text.
            for m in pattern.finditer(text[a:b]):
                if m.end() > m.start():
                    hits.append((n, role, a + m.start(), a + m.end()))
        if hits:
            break
    hits.sort(key=lambda h: h[2])
    if not hits:
        where = "" if "--mine" in flags else " (your own commands are not searched)"
        fail(f"OLD not found in your context{where}: {old!r}"
             + near_misses(text, pool, old) + "\nNothing was changed.")
    if len(hits) > 1 and not flags & {"--last", "--all"}:
        places = ", ".join(f"turn {n} ({role})" for n, role, _, _ in hits[:6])
        fail(f"OLD occurs {len(hits)} times ({places}). Make it longer so it is unique, "
             "or add --last for the newest one or --all for every one."
             "\nNothing was changed.")
    chosen = hits if "--all" in flags else hits[-1:]
    for _, _, a, b in reversed(chosen):
        text = text[:a] + new + text[b:]
    write_back(path, text)
    where = ", ".join(sorted({f"turn {n} ({role})" for n, role, _, _ in chosen}))
    print(f"ctx: replaced {len(chosen)} occurrence(s) in {where}")


def cmd_find(args: list) -> None:
    flags = pop_flags(args, ("--mine",))
    if len(args) != 1 or not args[0]:
        fail("find takes one argument, the TEXT to look for")
    needle = args[0]
    text = read_exact(mirror_path())
    shown = 0
    total = 0
    for n, role, a, b in sorted(searchable(turns_of(text), "--mine" in flags, text)):
        i = text.find(needle, a, b)
        while i != -1:
            total += 1
            if shown < 12:
                line_a = text.rfind("\n", a, i) + 1
                line_b = text.find("\n", i, b)
                line = text[max(line_a, a):b if line_b == -1 else line_b]
                own = " [your own command]" if role == "assistant" else ""
                print(f"turn {n} ({role}){own}: {short(line, 100)}")
                shown += 1
            i = text.find(needle, i + len(needle), b)
    if not total:
        where = "" if "--mine" in flags else " (your own commands are not searched)"
        fail(f"not found in your context{where}: {needle!r}")
    if total > shown:
        print(f"... and {total - shown} more")


def cmd_turns(args: list) -> None:
    text = read_exact(mirror_path())
    rows = [(n, role, b - a, short(text[a:b], 60)) for n, role, a, b in turns_of(text)]
    total = sum(r[2] for r in rows)
    print(f"{len(rows)} turns, ~{total // 4} tokens after the task text")
    if len(rows) > 30:
        keep = {r[0] for r in sorted(rows, key=lambda r: r[2], reverse=True)[:30]}
        print("(the 30 largest)")
        rows = [r for r in rows if r[0] in keep]
    for n, role, size, head in rows:
        print(f"turn {n:<4} {role:<9} ~{size // 4:>6} tok  {head}")


def cmd_task(args: list) -> None:
    if len(args) != 2 or not args[0]:
        fail(f"task takes START END; you gave {len(args)} argument(s). "
             "Example: ctx task 'first words' 'last words'")
    start, end = args
    path = task_path()
    if not path.is_file():
        fail(f"no task text at {path}")
    text = read_exact(path)
    i = text.find(start)
    if i == -1:
        fail(f"START not found in the task text: {start!r}")
    while i != -1:
        j = len(text) if end == "$" else text.find(end, i + len(start))
        if j != -1:
            region = text[i:j if end == "$" else j + len(end)]
            if len(region) > TASK_MAX_CHARS:
                fail(f"that region of the task text is {len(region)} chars; ctx task prints "
                     f"at most {TASK_MAX_CHARS}. Choose a START and END closer together.")
            sys.stdout.write(region.rstrip("\n") + "\n")
            return
        i = text.find(start, i + 1)
    fail(f"END {end!r} not found after START in the task text")


def main(argv: list) -> None:
    if len(argv) < 2 or argv[1] in ("-h", "--help", "help"):
        print(USAGE)
        sys.exit(0 if len(argv) >= 2 else 1)
    verb, args = argv[1], list(argv[2:])
    if verb != "task" and not mirror_path().is_file():
        fail(f"no context file at {mirror_path()}")
    if verb in ("offload", "cut"):
        cmd_region(verb, args)
    elif verb == "sub":
        cmd_sub(args)
    elif verb == "find":
        cmd_find(args)
    elif verb == "turns":
        cmd_turns(args)
    elif verb == "task":
        cmd_task(args)
    else:
        fail(f"unknown command {verb!r}\n" + USAGE)


if __name__ == "__main__":
    main(sys.argv)
