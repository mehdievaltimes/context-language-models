"""`ctx.py`: the model's commands for editing its own context. Runs inside the sandbox (`ctxvc_edit=true`).

Standard library only. It edits the file the harness mirrors the context to, as the method texts'
python snippets do, but by name: the model types no code, and each edit says what it did. The
harness then reads the file back and applies it like any other edit of the model's.

    python3 ctx.py list                                  the blocks of task data in your context
    python3 ctx.py cut [BLOCK] [--only]                  cut a block (the oldest one if none is named)
    python3 ctx.py save [BLOCK] [--to FILE] [--only]     write a block to a file, read it back, then cut it

A block runs from a line `<<<NAME id BEGIN ...>>>` to the line `<<<NAME id END>>>`. BLOCK is its id
(`0007#5a1e3511`) or the part before `#` (`0007`, or `7`). In its place the context keeps one line,
`[block 0007 cut]` or `[block 0007 saved to FILE]`. `cut` and `save` also cut everything between the
last such line and the block (the model's turns and the harness's notes since its last cut), unless
--only is given. Nothing is changed if the block is not there, or if the file does not read back as
written; the command then exits 1, so `... && echo READY_FOR_NEXT_OP` does not move on.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

CONTEXT = "/tmp/.live_ctx/LIVE_CTX_MAIN.txt"  # ctxvc writes the harness's path here when it installs the file
SAVE_DIR = "/tmp/ctx_saved"

BLOCK = re.compile(r"^<<<(\S+) (\S+) BEGIN[^\n]*>>>[ \t]*\n.*?^<<<\1 \2 END>>>[ \t]*$", re.S | re.M)
# A line of its own, as this command writes it. The receipt quotes it mid-sentence, so a receipt
# still in the context is not taken for the last cut.
MARK = re.compile(r"^\[block (\S+) (?:cut|saved to [^\]\n]+)\][ \t]*$", re.M)
TURN = re.compile(r"^\[\[CTX_TURN\s+\d+\s+role=", re.M)


def number(block_id: str) -> str:
    """`0007#5a1e3511` -> `0007`."""
    return block_id.split("#")[0]


def rows(m: re.Match) -> int:
    """Lines of a block between its BEGIN and END lines."""
    return m.group(0).count("\n") - 1


def pick(found: list[re.Match], wanted: str | None) -> re.Match | None:
    if wanted is None:
        return found[0] if found else None
    for m in found:
        bid, n = m.group(2), number(m.group(2))
        if wanted in (bid, n) or (wanted.isdigit() and n.isdigit() and int(wanted) == int(n)):
            return m
    return None


def listing(text: str) -> str:
    found = list(BLOCK.finditer(text))
    done = len(MARK.findall(text))
    if not found:
        return f"no block of task data is in your context ({done} cut or saved earlier).\n"
    names = ", ".join(f"{number(m.group(2))} ({rows(m)} lines)" for m in found)
    return f"{len(found)} block{'s' if len(found) > 1 else ''} in your context: {names}. {done} cut or saved earlier.\n"


def edit(path: Path, wanted: str | None, only: bool, save_to: str | None, save: bool) -> tuple[int, str]:
    text = path.read_text(encoding="utf-8")
    found = list(BLOCK.finditer(text))
    m = pick(found, wanted)
    if m is None:
        have = ", ".join(number(b.group(2)) for b in found) or "none"
        what = f"block {wanted}" if wanted else "block of task data"
        return 1, f"no {what} in your context (blocks in it: {have}). Nothing was changed.\n"
    start, end = m.span()
    n = number(m.group(2))
    if save:
        target = Path(save_to) if save_to else Path(SAVE_DIR) / f"block-{n}.txt"
        body = m.group(0) + "\n"
        try:
            if target.exists() and target.read_text(encoding="utf-8", errors="replace") != body:
                return 1, f"{target} already holds something else: name another file with --to. Nothing was changed.\n"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8")
            if target.read_text(encoding="utf-8") != body:
                return 1, f"{target} did not read back as written. Nothing was cut.\n"
        except OSError as e:
            return 1, f"could not write {target}: {e.strerror or e}. Nothing was cut.\n"
        mark = f"[block {n} saved to {target}]"
    else:
        mark = f"[block {n} cut]"
    marks = [] if only else list(MARK.finditer(text, 0, start))
    prev = marks[-1] if marks else None
    head = text[: prev.end()] + "\n" if prev else text[:start]
    turns = len(TURN.findall(text, prev.end(), start)) if prev else 0
    tmp = path.with_name(path.name + ".ctx-tmp")
    tmp.write_text(head + mark + text[end:], encoding="utf-8")
    os.replace(tmp, path)
    did = f"saved block {n} ({rows(m)} lines) to {target}, read it back, and cut it" if save \
        else f"cut block {n} ({rows(m)} lines; not saved)"
    since = f", with the {turns} turn{'s' if turns != 1 else ''} since your last cut" if turns else ""
    return 0, f"{did}{since}. In its place: {mark}\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ctx.py", description="Cut blocks of task data out of your context by name.")
    ap.add_argument("--file", default=CONTEXT, help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the blocks of task data in your context")
    for name, what in (("cut", "cut a block"), ("save", "write a block to a file, read it back, then cut it")):
        p = sub.add_parser(name, help=what)
        p.add_argument("block", nargs="?", help="its id, or the part before #; the oldest block if left out")
        p.add_argument("--only", action="store_true", help="cut only the block, not your turns since the last cut")
        if name == "save":
            p.add_argument("--to", help=f"the file to write (default {SAVE_DIR}/block-ID.txt)")
    a = ap.parse_args(argv)

    path = Path(a.file)
    if not path.exists():
        sys.stderr.write(f"no context file at {path}\n")
        return 2
    if a.cmd == "list":
        sys.stdout.write(listing(path.read_text(encoding="utf-8")))
        return 0
    code, message = edit(path, a.block, a.only, getattr(a, "to", None), a.cmd == "save")
    (sys.stdout if code == 0 else sys.stderr).write(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
