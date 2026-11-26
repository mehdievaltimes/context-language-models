"""`lookup.py` beside the history repository: the model's way into every version of its context.
Runs inside the sandbox (`ctxvc_git=true ctxvc_lookup=true`).

Standard library and the `git` command only. It reads the repository it sits in (see clm.History:
one commit per change to the context, holding the file `context.txt`, with a message that starts
`step N: ` and says what made the change) and changes nothing. What it prints counts against the
model's context, so it prints little.

    python3 lookup.py find PATTERN [-i] [-n N] [--all]   lines that entered the context and match
    python3 lookup.py count PATTERN [-i]                 how many lines of task data match

Every line is labelled by where it came from: `data` for a line inside a block of task data (between
the block's BEGIN and END lines), `task` for other task input such as a question, and with --all
also `output` for a command's output, `you` for the model's own turns and edits, and `harness` for
the harness's notices. `find` searches only `data` and `task` unless given --all. `count` counts
`data` lines only, each once, so the questions, the output of the model's own searches and its
notes, which the history also holds, are never counted.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

CHARS = 1600  # printed per command, unless -c says otherwise
LINE = 240    # printed per line
HITS = 5
FILE = "context.txt"

_SUBJECT = re.compile(r"^step (\d+): (.*)$")
_BEGIN = re.compile(r"^<<<(\S+) (\S+) BEGIN\b.*>>>\s*$")
_END = re.compile(r"^<<<(\S+) (\S+) END>>>\s*$")
_TURN = re.compile(r"^\[\[CTX_TURN\s+\d+\s+role=[A-Za-z]+\]\]\s*$")
ORDER = {"data": 0, "task": 1, "output": 2, "you": 3, "harness": 4}


def source_of(what: str) -> str:
    """Where the lines a commit added came from, from what its message says made the change."""
    if what.startswith(("new task input", "task")):
        return "task"
    if what.startswith("output of"):
        return "output"
    if what.startswith(("your turn", "your edit")):
        return "you"
    return "harness"


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)


def lines(repo: Path):
    """(step, source, block, text) for every line a commit added to the context, oldest first."""
    r = git(repo, "log", "--reverse", "-p", "-U0", "--no-color", "--no-renames", "--format=%x1e%s", "--", FILE)
    if r.returncode != 0:  # a repository with no commits yet
        return
    step, source, block, in_hunk = 0, "harness", None, False
    for raw in r.stdout.decode("utf-8", errors="replace").split("\n"):
        if raw.startswith("\x1e"):
            m = _SUBJECT.match(raw[1:])
            step, what = (int(m.group(1)), m.group(2)) if m else (step, raw[1:])
            source, block, in_hunk = source_of(what), None, False
            continue
        if raw.startswith("diff --git"):
            in_hunk = False
            continue
        if raw.startswith("@@"):
            in_hunk = True
            continue
        if not in_hunk or not raw.startswith("+"):
            continue
        text = raw[1:]
        if not text.strip() or _TURN.match(text):
            continue
        if source == "task":
            b = _BEGIN.match(text)
            if b:
                block = f"{b.group(1)} {b.group(2)}"
                continue
            if block and _END.match(text):
                block = None
                continue
        yield step, ("data" if source == "task" and block else source), block, text


def current(repo: Path) -> set[str]:
    """The lines of the context as it is now: the newest commit."""
    r = git(repo, "show", f"HEAD:{FILE}")
    return set(r.stdout.decode("utf-8", errors="replace").splitlines()) if r.returncode == 0 else set()


def short(text: str, width: int = LINE) -> str:
    text = text.rstrip()
    return text if len(text) <= width else text[: width - 3] + "..."


def matcher(pattern: str, ignore_case: bool):
    flags = re.IGNORECASE if ignore_case else 0
    try:
        return re.compile(pattern, flags)
    except re.error:
        return re.compile(re.escape(pattern), flags)


def find(repo: Path, pattern: str, ignore_case: bool, limit: int, everything: bool, chars: int) -> str:
    rx = matcher(pattern, ignore_case)
    hits, seen, total = [], set(), 0
    for step, source, _, text in lines(repo):
        if not everything and source not in ("data", "task"):
            continue
        total += 1
        if (source, text) in seen or not rx.search(text):
            continue
        seen.add((source, text))
        hits.append((ORDER[source], step, source, text))
    if not hits:
        if everything:
            return f"no line in your history matches {pattern!r} ({total} lines searched).\n"
        return (f"no line the task gave you matches {pattern!r} ({total} lines searched). "
                "--all also searches command outputs and your own turns.\n")
    hits.sort()
    now = current(repo)
    out, used = [], 0
    for _, step, source, text in hits[:limit]:
        where = "in context" if text in now else "not in context"
        row = f"{source:<6} step {step:<4} {where:<14} {short(text)}"
        if out and used + len(row) > chars:
            break
        out.append(row)
        used += len(row) + 1
    if len(out) < len(hits):
        out.append(f"[{len(hits) - len(out)} more matches not shown: narrow the pattern, or use -n]")
    return "\n".join(out) + "\n"


def count(repo: Path, pattern: str, ignore_case: bool) -> tuple[str, str]:
    """(stdout, stderr): the number on its own, so a command can use it, and what was counted."""
    rx = matcher(pattern, ignore_case)
    blocks, seen, matched = set(), set(), 0
    for _, source, block, text in lines(repo):
        if source != "data" or (block, text) in seen:
            continue
        seen.add((block, text))
        blocks.add(block)
        matched += bool(rx.search(text))
    if not seen:
        return "0\n", "[no block of task data in your history yet: nothing to count]\n"
    return (f"{matched}\n",
            f"[{matched} of the {len(seen)} lines of task data ({len(blocks)} blocks) match {pattern!r}; "
            "each line counted once, and nothing but task data is counted]\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lookup.py", description="Search every version of your context.")
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent), help=argparse.SUPPRESS)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--chars", type=int, default=CHARS, help=f"most characters to print (default {CHARS})")
    common.add_argument("-i", action="store_true", help="ignore case")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("find", parents=[common], help="lines that entered your context and match a regular expression")
    p.add_argument("pattern")
    p.add_argument("-n", type=int, default=HITS, help=f"most matches to show (default {HITS})")
    p.add_argument("--all", action="store_true", help="also search command outputs and your own turns")
    p = sub.add_parser("count", parents=[common], help="how many lines of task data match a regular expression")
    p.add_argument("pattern")
    a = ap.parse_args(argv)

    repo = Path(a.dir)
    try:
        if a.cmd == "find":
            sys.stdout.write(find(repo, a.pattern, a.i, max(a.n, 1), a.all, a.chars))
        else:
            out, note = count(repo, a.pattern, a.i)
            sys.stdout.write(out)
            sys.stderr.write(note)
    except FileNotFoundError:
        sys.stderr.write("git is not installed in this sandbox\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
