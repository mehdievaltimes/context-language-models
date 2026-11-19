"""`lookup.py`: the model's way into the text that left its context. Runs inside the sandbox.

Standard library only, so it can be copied into any container with python3. It reads the
removed-context copy that sits beside it (`step-NNNN.txt` and `LOG.txt`, see clm.Removed) and
changes nothing. Output is short on purpose: whatever it prints counts against the model's
context, and printing is how text is restored (it arrives at the end, as a new observation,
so the part of the context before it is untouched).

    python3 lookup.py find PATTERN [-i] [-n N] [--given]   lines that were removed and match
    python3 lookup.py show STEP [FROM[:TO]]                a removed turn, or some of its lines
    python3 lookup.py log                                  every removal, who made it, and why

`find` marks each hit `given` when it sat in a task or tool-output turn and `wrote` when it
sat in a turn the model wrote, so a search for a task key is not answered with the model's
own earlier statements about it. `--given` leaves the second kind out.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CHARS = 1600  # printed per command, unless -c says otherwise
LINE = 240    # printed per line
HITS = 5

_STEP = re.compile(r"^# removed at step (\d+) by (.+)$")
_TURN = re.compile(r"^\[\[CTX_TURN\s+(\d+)\s+role=([A-Za-z]+)\]\]\s*$")
_GIVEN = {"user", "tool"}


def entries(folder: Path):
    """(file name, line number, step, who removed it, turn role, text) for every line of the copy."""
    for f in sorted(folder.glob("step-*.txt")):
        step, who, role = 0, "", ""
        for n, text in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            m = _STEP.match(text)
            if m:
                step, who, role = int(m.group(1)), m.group(2), ""
                continue
            t = _TURN.match(text)
            if t:
                role = t.group(2)
                continue
            if text.strip() and not text.startswith("[[no turn header]]"):
                yield f.name, n, step, who, role, text


def short(text: str, width: int = LINE) -> str:
    text = text.rstrip()
    return text if len(text) <= width else text[: width - 1] + "…"


def matcher(pattern: str, ignore_case: bool):
    flags = re.IGNORECASE if ignore_case else 0
    try:
        return re.compile(pattern, flags)
    except re.error:
        return re.compile(re.escape(pattern), flags)


def find(folder: Path, pattern: str, ignore_case: bool, limit: int, given_only: bool, chars: int) -> str:
    rx = matcher(pattern, ignore_case)
    seen: set[tuple[bool, str]] = set()
    hits, total = [], 0
    for name, n, step, who, role, text in entries(folder):
        total += 1
        if not rx.search(text):
            continue
        given = role in _GIVEN
        if given_only and not given:
            continue
        if (given, text) in seen:
            continue
        seen.add((given, text))
        hits.append((not given, step, name, n, who, short(text)))
    if not hits:
        return (f"no removed line matches {pattern!r} ({total} lines searched). "
                "It may still be in your context or in a file you wrote, or it was never removed.\n")
    hits.sort()
    out, used, shown = [], 0, 0
    for wrote, step, name, n, who, text in hits[:limit]:
        row = f"{name}:{n}  {'wrote' if wrote else 'given'}  {text}"
        if out and used + len(row) > chars:
            break
        out.append(row)
        used += len(row) + 1
        shown += 1
    if shown < len(hits):
        out.append(f"[{len(hits) - shown} more matches not shown: narrow the pattern, or use -n]")
    return "\n".join(out) + "\n"


def show(folder: Path, step: int, span: str | None, chars: int) -> tuple[str, str]:
    """(text, notice). The text is raw, so it can be redirected into a file; the notice goes to stderr."""
    path = folder / f"step-{step:04d}.txt"
    if not path.exists():
        have = sorted(p.name[5:9] for p in folder.glob("step-*.txt"))
        return "", f"nothing was removed at step {step}; removals: {', '.join(have) or 'none yet'}"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    first, last = 1, len(lines)
    if span:
        a, _, b = span.partition(":")
        first = int(a) if a else 1
        last = int(b) if b else (first if ":" not in span else len(lines))
    first, last = max(first, 1), min(last, len(lines))
    out, used = [], 0
    for i in range(first, last + 1):
        row = short(lines[i - 1], 400)
        if out and used + len(row) > chars:
            return "\n".join(out) + "\n", f"[stopped at line {i - 1} of {len(lines)}: show {step} {i}:{last} for the rest]"
        out.append(row)
        used += len(row) + 1
    return "\n".join(out) + "\n", ""


def log(folder: Path, chars: int) -> str:
    path = folder / "LOG.txt"
    if not path.exists():
        return "nothing has been removed yet\n"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    out, used = [short(lines[0], 100)], 0
    for line in lines[1:]:
        parts = [p.strip() for p in line.split("|", 4)]
        row = " | ".join(parts[:3] + [short(parts[4], 100)]) if len(parts) == 5 else short(line, 140)
        if used + len(row) > chars:
            out.append("[older removals not shown: use show STEP]")
            break
        out.append(row)
        used += len(row) + 1
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lookup.py", description="Search the text removed from your context.")
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent), help=argparse.SUPPRESS)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-c", "--chars", type=int, default=CHARS, help=f"most characters to print (default {CHARS})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("find", parents=[common], help="lines that were removed and match a regular expression")
    p.add_argument("pattern")
    p.add_argument("-i", action="store_true", help="ignore case")
    p.add_argument("-n", type=int, default=HITS, help=f"most matches to show (default {HITS})")
    p.add_argument("--given", action="store_true", help="only lines from the task or tool output")
    p = sub.add_parser("show", parents=[common], help="a removed turn, or lines FROM:TO of it")
    p.add_argument("step", type=int)
    p.add_argument("span", nargs="?", help="FROM:TO line numbers, as printed by find")
    sub.add_parser("log", parents=[common], help="every removal, who made it and why")
    a = ap.parse_args(argv)

    folder = Path(a.dir)
    if a.cmd == "find":
        sys.stdout.write(find(folder, a.pattern, a.i, max(a.n, 1), a.given, a.chars))
    elif a.cmd == "show":
        try:
            text, notice = show(folder, a.step, a.span, a.chars)
        except ValueError:
            ap.error("span is FROM:TO, two line numbers")
        sys.stdout.write(text)
        if notice:
            sys.stderr.write(notice + "\n")
            return 0 if text else 1
    else:
        sys.stdout.write(log(folder, a.chars))
    return 0


if __name__ == "__main__":
    sys.exit(main())
