"""Command line for reading a ctxvc store.

    python -m ctxvc log     STORE [--branch B]            every event: step, who, what, thought
    python -m ctxvc edits   STORE [--branch B] [--path P] every edit the model made: why, how, and its effect
    python -m ctxvc show    STORE REV                     one event in full, with its diff
    python -m ctxvc blame   STORE [--rev R] [--path P] [--grep RE] [--summary]
                                                          who first wrote each part of the context
    python -m ctxvc find    STORE PATTERN [--branch B] [--context-only]
                                                          where a pattern entered or left the context, the edits
                                                          that kept it, the reasoning and commands that mention it,
                                                          and the sandbox files it was in (if the run recorded them)
    python -m ctxvc disk    STORE [--rev R] [--path P]    the files the model's commands had left in the sandbox
                                                          at an event: the list, or one file's content
    python -m ctxvc verify  STORE [--branch B] [--expect SHA]
    python -m ctxvc export  STORE OUT.jsonl [--branch B]  one training sample per turn

The store is a plain bare git repository, so `git --git-dir=STORE log -p -- ctx` works too.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from . import bisect, provenance, sft
from .disk import states as disk_states
from .recall import log_lines
from .store import Store


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ctxvc", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("log", "edits", "show", "blame", "find", "disk", "verify", "export"):
        p = sub.add_parser(name)
        p.add_argument("store")
        if name == "show":
            p.add_argument("rev")
        if name == "find":
            p.add_argument("pattern")
            p.add_argument("--context-only", action="store_true", help="leave out reasoning and commands")
        if name == "export":
            p.add_argument("out")
        if name == "disk":
            p.add_argument("--rev")
            p.add_argument("--path", help="print this file instead of the list")
        if name == "blame":
            p.add_argument("--rev")
            p.add_argument("--path")
            p.add_argument("--grep", help="only the lines matching this regex")
            p.add_argument("--summary", action="store_true", help="count the words shown by who first wrote them")
        if name == "edits":
            p.add_argument("--path", help="measure the effect on this file only")
        if name == "verify":
            p.add_argument("--expect")
        p.add_argument("--branch", default="main")
    a = ap.parse_args(argv)
    store = Store(a.store)
    try:
        if a.cmd == "log":
            events = store.log(a.branch)
            was: dict[str, str] = {}
            for e, line, now in zip(events, log_lines(store, events), disk_states(events)):
                print(f"{e.sha[:8]} {line}")
                if e.thought and e.kind != "exec":
                    print(f"         thought: {e.thought.strip().splitlines()[0][:100]}")
                if now is not None and now != was:  # what this event's command did to the sandbox's files
                    marks = [("-" if p not in now else "+" if p not in was else "~") + "/" + p
                             for p in sorted(set(was) | set(now)) if was.get(p) != now.get(p)]
                    print(f"         disk: {' '.join(marks[:8])}" + (f" (+{len(marks) - 8} more)" if len(marks) > 8 else ""))
                    was = now
        elif a.cmd == "edits":
            events = store.log(a.branch)
            size = lambda ev: sum(len(store.blob(b)) for f, b in ev.files.items() if a.path in (None, f))  # noqa: E731
            n = 0
            for i, e in enumerate(events):
                if not (e.actor == "model" and e.kind == "edit"):
                    continue
                n += 1
                nxt = events[i + 1] if i + 1 < len(events) else None
                ruling = nxt.kind if nxt is not None and nxt.actor == "harness" and nxt.kind in ("apply", "reject", "rollback") else None
                kept = nxt if ruling == "apply" else (events[i - 1] if ruling in ("reject", "rollback") and i else e)
                before = size(events[i - 1]) if i else 0
                outcome = {"apply": "accepted", "reject": "REJECTED", "rollback": "ROLLED BACK", None: "applied"}[ruling]
                why = " ".join((e.thought or "(no reasoning recorded)").split())
                how = ((e.cause or {}).get("command") or "").strip().splitlines()
                print(f"{e.sha[:8]}  step {e.step}  {outcome}: {before} -> {size(kept)} characters")
                print(f"   why: {why[:400]}")
                print(f"   how: {how[0][:140] if how else '(no command)'}" + (f"  (+{len(how) - 1} more lines)" if len(how) > 1 else ""))
            if not n:
                print("the model made no edits")
        elif a.cmd == "show":
            e = store.event(a.rev)
            print(json.dumps({k: getattr(e, k) for k in ("sha", "parent", "step", "actor", "kind", "agent", "cause", "thought")},
                             indent=1, ensure_ascii=False))
            print(store.show(e.sha))
        elif a.cmd == "blame":
            lines: dict[tuple, list] = {}
            for s in provenance.blame(store, a.rev or a.branch, a.path):
                lines.setdefault((s.path, s.line), []).append(s)
            rx = re.compile(a.grep) if a.grep else None
            shown = []
            for (path, line), spans in lines.items():
                if rx and not rx.search("".join(s.text for s in spans)):
                    continue
                print(f"{path}:{line}")
                for s in spans:
                    tag = f"{s.origin.step:04d} {s.origin.actor}/{s.origin.kind}"
                    if s.moved_by:
                        tag += f" (copied here at {s.moved_by.step:04d})"
                    elif s.placed_by.sha != s.origin.sha:
                        tag += f" (line rewritten at {s.placed_by.step:04d})"
                    print(f"   {tag:<46} | {s.text.rstrip()}")
                shown += spans
            if a.summary:
                total = provenance.composition(shown)
                print("words by who first wrote them: " + (", ".join(f"{k} {v}" for k, v in sorted(total.items(), key=lambda kv: -kv[1])) or "none"))
        elif a.cmd == "find":
            order = {e.sha: i for i, e in enumerate(store.log(a.branch))}
            rows = [(order[e.sha], 2, f"{'ENTERED' if present else 'LEFT   '} at {e.sha[:8]} {e.summary}  ({', '.join(paths)})")
                    for e, present, paths in bisect.by_file(store, a.pattern, a.branch)]
            if not rows:
                print("never in the context")
            rows += [(order[e.sha], 3, f"KEPT    at {e.sha[:8]} [{e.step:04d}] {e.actor}/{e.kind} rewrote {', '.join(paths)} and left it in")
                     for e, paths in bisect.kept(store, a.pattern, a.branch)]
            if not a.context_only:
                rows += [(order[e.sha], 0 if where == "thought" else 1, f"{where.upper():<7} at {e.sha[:8]} [{e.step:04d}] {text}")
                         for e, where, text in bisect.mentions(store, a.pattern, a.branch)]
                rows += [(order[e.sha], 1.5, f"{'ON DISK ' if there else 'OFF DISK'} at {e.sha[:8]} {e.summary}  ({', '.join(paths)})")
                         for e, there, paths in bisect.on_disk(store, a.pattern, a.branch)]
            for _, _, row in sorted(rows):
                print(row)
        elif a.cmd == "disk":
            events = store.log(a.rev or a.branch)
            history = disk_states(events)
            now = history[-1]
            if now is None:
                print("this history has no record of the sandbox's files (record with ctxvc_disk, or backfill)")
                return 1
            if a.path:
                blob = now.get(a.path.lstrip("/"))
                if blob is None:
                    print(f"{a.path} was not among the files the run had written at this event")
                    return 1
                sys.stdout.write(store.text(blob))
            else:
                changed: dict[str, int] = {}  # path -> the event that last changed it
                was = {}
                for i, state in enumerate(history):
                    if state is not None and state is not was:
                        changed.update({p: i for p, blob in state.items() if was.get(p) != blob})
                        was = state
                e = events[-1]
                print(f"files written by the run, as of {e.sha[:8]} [{e.step:04d}] {e.actor}/{e.kind}: {len(now)}")
                for p in sorted(now):
                    c = events[changed[p]]
                    print(f"{len(store.blob(now[p])):>9}  /{p}   last changed at {c.sha[:8]} [{c.step:04d}] {c.actor}/{c.kind}")
        elif a.cmd == "verify":
            problems = store.verify(a.branch, a.expect)
            print("\n".join(problems) if problems else f"ok: {len(store.log(a.branch))} events, head {store.head(a.branch)}")
            return 1 if problems else 0
        elif a.cmd == "export":
            print(f"wrote {sft.export(store, a.out, a.branch)} samples to {a.out}")
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
