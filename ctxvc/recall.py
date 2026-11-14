"""`ctx-history`: read-only access to the context's own history, for the model.

The model can look up what an earlier version of its context said and copy it
back with ordinary shell redirection. It cannot change the history: this only
reads the store, and the store is outside what the model's shell can write.

    ctx-history log [-n N]         one line per event
    ctx-history show STEP [PATH]   the context as it was at the end of turn STEP
    ctx-history diff STEP          what changed during turn STEP
    ctx-history grep PATTERN       lines that were in the context once and are gone now
"""

from __future__ import annotations

import argparse
import re
import sys

from .store import Event, Store

MAX_CHARS = 20_000


def end_of_step(events: list[Event], step: int) -> Event:
    hits = [e for e in events if e.step <= step]
    if not hits:
        raise SystemExit(f"no event at or before step {step}")
    return hits[-1]


def log_lines(store: Store, events: list[Event]) -> list[str]:
    out = []
    prev: Event | None = None
    for e in events:
        sizes = {p: len(store.blob(s)) for p, s in e.files.items()}
        before = {p: len(store.blob(s)) for p, s in prev.files.items()} if prev else {}
        delta = sum(sizes.values()) - sum(before.values())
        out.append(f"{e.summary}  ({delta:+d} chars, {sum(sizes.values())} total)")
        prev = e
    return out


def lost_lines(store: Store, events: list[Event], pattern: str) -> list[str]:
    """Lines matching `pattern` that existed in some version and are absent from the latest."""
    rx = re.compile(pattern)
    now = {l for sha in events[-1].files.values() for l in store.text(sha).splitlines()}
    last_seen: dict[str, int] = {}
    seen_blobs: set[str] = set()
    for e in events:
        for sha in e.files.values():
            if sha in seen_blobs:
                continue
            seen_blobs.add(sha)
            for line in store.text(sha).splitlines():
                if line not in now and rx.search(line):
                    last_seen[line] = e.step
    return [f"[step {step}] {line}" for line, step in sorted(last_seen.items(), key=lambda kv: kv[1])]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ctx-history", description=__doc__.split("\n\n")[0])
    ap.add_argument("--store", required=True, help=argparse.SUPPRESS)
    ap.add_argument("--branch", default="main", help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("log"); p.add_argument("-n", type=int, default=40)
    p = sub.add_parser("show"); p.add_argument("step", type=int); p.add_argument("path", nargs="?", default="context.jsonl")
    p = sub.add_parser("diff"); p.add_argument("step", type=int)
    p = sub.add_parser("grep"); p.add_argument("pattern")
    a = ap.parse_args(argv)

    store = Store(a.store)
    try:
        events = store.log(a.branch)
        if a.cmd == "log":
            text = "\n".join(log_lines(store, events)[-a.n:])
        elif a.cmd == "show":
            sha = end_of_step(events, a.step).files.get(a.path)
            if sha is None:
                raise SystemExit(f"{a.path} did not exist at step {a.step}")
            text = store.text(sha)
        elif a.cmd == "diff":
            end = end_of_step(events, a.step)
            start = end_of_step(events, a.step - 1) if any(e.step < a.step for e in events) else None
            text = store.diff(start.sha, end.sha, context=0) if start else store.show(end.sha, context=0)
        else:
            text = "\n".join(lost_lines(store, events, a.pattern))
    finally:
        store.close()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n[truncated {len(text) - MAX_CHARS} chars; narrow the query]"
    sys.stdout.write(text + ("\n" if text and not text.endswith("\n") else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
