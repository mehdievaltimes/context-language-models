"""Where each delivered value went, and what the model's own notes said about it.

    python3 examples/kv_ledger.py STORE [--branch B] [--since REV]

For a ContextBench kv_store run recorded through ctxvc.clm. Everything is read from
the history: no model and no sandbox are needed.

  custody     per SET batch: the step it was delivered, whether any model call ran while
              it was in the context, the commands that carried its values to the shell
              (and the files they wrote to), the event that first removed it from the
              context, and the tool outputs in which a value came back
  overwrites  commands that truncated a file which had already received values
  files       when the history records the sandbox's files (ctxvc_disk, or a backfilled
              branch disk/<branch>): the events at which values reached a file or were
              lost from one, read from the files themselves instead of the command text
  notes       what the model left in its context at each edit, the reason it gave,
              and who first wrote the words of those notes (--since REV: only the
              edits after that event, for a fork)

Without a record of the sandbox's files, what a file held is read off the commands
and off whatever the model later printed from it. With one, each edit's notes are
shown beside what was on the disk at that commit.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ctxvc import Store, blame, disk_states  # noqa: E402

MIRROR = "LIVE_CTX_MAIN.txt"
SET = re.compile(r"SET (K\d{5}) = [^\n#\\]*(#[0-9a-f]{8})")
CHECKSUM = re.compile(r"#[0-9a-f]{8}")
REDIRECT = re.compile(r"(?<![0-9&>])(>>?)\s*([/~\w.\-]+)")
VALUE_LINE = re.compile(r"^\s*(?:SET )?K\d{5} ?[=:] ")
BATCH = 20


def span(keys) -> str:
    """K00000-K00059, K00100-K00119"""
    nums = sorted(int(k[1:]) for k in keys)
    runs: list[list[int]] = []
    for n in nums:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(f"K{lo:05d}-K{hi:05d}" if hi > lo else f"K{lo:05d}" for lo, hi in runs) or "-"


def steps(xs) -> str:
    return ", ".join(str(x) for x in sorted(set(xs))) or "never"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("store")
    ap.add_argument("--branch", default="main")
    ap.add_argument("--since", help="show only the notes written after this event")
    a = ap.parse_args()
    store = Store(a.store)
    try:
        events = store.log(a.branch)
        text = [store.text(e.files[MIRROR]) if MIRROR in e.files else "" for e in events]
        seen: dict[str, set] = {}
        present = [seen.setdefault(e.files.get(MIRROR, ""), set(CHECKSUM.findall(t))) for e, t in zip(events, text)]

        delivered: dict[str, tuple[int, str]] = {}  # key -> (event index, checksum)
        for i, t in enumerate(text):
            for key, cs in SET.findall(t):
                delivered.setdefault(key, (i, cs))
        if not delivered:
            print("no SET operations in this history")
            return 1

        def targets(command: str) -> list[tuple[str, str]]:
            found = [(m, p) for m, p in REDIRECT.findall(command) if p != "/dev/null" and not p.endswith(MIRROR)]
            return list(dict.fromkeys(found))

        # The sandbox's files at each event, as the keys whose values they hold: {path: {key}}.
        key_of = {cs: key for key, (_, cs) in delivered.items()}
        held: dict[str, set] = {}

        def keys_in(blob: str) -> set:
            if blob not in held:
                held[blob] = {key_of[cs] for cs in CHECKSUM.findall(store.text(blob)) if cs in key_of}
            return held[blob]

        disk = [None if st is None else {"/" + path: keys_in(blob) for path, blob in st.items() if keys_in(blob)}
                for st in disk_states(events)]
        recorded = any(d is not None for d in disk)
        on_disk = [set().union(*d.values()) if d else set() for d in disk]

        def files_at(i: int) -> str:
            return "; ".join(f"{path}: {span(keys)} ({len(keys)})" for path, keys in sorted(disk[i].items())) or "no delivered value"

        execs = [(i, e, e.cause["command"]) for i, e in enumerate(events)
                 if e.actor == "model" and e.kind == "exec" and (e.cause or {}).get("command")]
        outputs = []  # (event index, what the tool printed)
        for i, e in enumerate(events):
            if e.actor == "tool" and i:
                new = text[i][len(text[i - 1]):] if text[i].startswith(text[i - 1]) else text[i][text[i].rfind("[[CTX_TURN"):]
                outputs.append((i, set(CHECKSUM.findall(new))))

        print(f"{a.branch}: {len(events)} events, {events[-1].step} steps, "
              f"{sum(e.actor == 'model' and e.kind == 'edit' for e in events)} model edits, {len(delivered)} values delivered\n")
        print("CUSTODY  (one row per batch of 20 values)")
        print(f"{'values':<14} {'delivered':<10} {'model saw it':<13} {'sent to the shell':<46} {'first left the context':<36} "
              f"{'came back in a tool output':<34}" + ("in a file (recorded)" if recorded else ""))
        calls = [i for i, e in enumerate(events) if e.actor == "model" and (i == 0 or events[i - 1].actor != "model" or events[i - 1].step != e.step)]
        batches: dict[int, list[str]] = {}
        for key in sorted(delivered):
            batches.setdefault(int(key[1:]) // BATCH, []).append(key)
        for keys in batches.values():
            sent, left, back, saw = Counter(), Counter(), Counter(), 0
            for key in keys:
                at, cs = delivered[key]
                saw += any(i > at and cs in present[i - 1] for i in calls)
                for i, e, command in execs:
                    if cs in command:
                        for mode, path in targets(command) or [("", "(no redirect)")]:
                            sent[(e.step, mode, path)] += 1
                flips = [i for i in range(at + 1, len(events)) if cs in present[i - 1] and cs not in present[i]]
                left[flips[0] if flips else None] += 1
                for i, found in outputs:
                    if cs in found:
                        back[events[i].step] += 1
            by_file: dict[tuple, list[int]] = {}
            for (step, mode, path), n in sorted(sent.items()):
                by_file.setdefault((mode, path, n), []).append(step)
            sent_s = "; ".join(f"step {steps(ss)} {mode} {path}" + ("" if n == len(keys) else f" ({n} of {len(keys)})")
                               for (mode, path, n), ss in by_file.items()) or "never"
            left_s = "; ".join(("still there" if i is None else f"step {events[i].step} {events[i].actor}/{events[i].kind} {events[i].sha[:8]}")
                               + ("" if n == len(keys) else f" ({n})") for i, n in sorted(left.items(), key=lambda kv: (kv[0] is None, kv[0] or 0)))
            saw_s = "yes" if saw == len(keys) else "NO" if not saw else f"{saw} of {len(keys)}"
            back_s = f"steps {steps(back)} (up to {max(back.values())} of {len(keys)})" if back else "never"
            file_s = ""
            if recorded:  # the stretches during which at least one of the batch's values was in some file
                parts, start, most = [], None, 0
                for i in range(len(events) + 1):
                    n = len(on_disk[i] & set(keys)) if i < len(events) else 0
                    if n and start is None:
                        start, most = i, n
                    elif n:
                        most = max(most, n)
                    elif start is not None:
                        end = f"lost at step {events[i].step} {events[i].sha[:8]}" if i < len(events) else "still there at the end"
                        parts.append(f"from step {events[start].step}, {end}" + ("" if most == len(keys) else f" ({most} of {len(keys)})"))
                        start = None
                file_s = "; ".join(parts) or "never"
            print(f"{span(keys):<14} step {events[delivered[keys[0]][0]].step:<5} {saw_s:<13} {sent_s:<46} {left_s:<36} {back_s:<34}{file_s}")

        print("\nOVERWRITES  (read from the command text)")
        received: dict[str, set] = {}
        any_over = False
        for i, e, command in execs:
            carried = {k for k, (_, cs) in delivered.items() if cs in command}
            for mode, path in targets(command):
                if mode == ">" and received.get(path):
                    any_over = True
                    print(f"step {e.step} {e.sha[:8]}: > {path}   it had received {span(received[path])} "
                          f"({len(received[path])} values); this command carries {len(carried)}")
                received[path] = (received.get(path, set()) if mode == ">>" else set()) | carried
        if not any_over:
            print("none")
        print("files that received values, by the end: " + ("; ".join(f"{p}: {span(k)} ({len(k)})" for p, k in received.items() if k) or "none"))

        if recorded:
            print("\nFILES  (read from the recorded files)")
            was: dict[str, set] = {}
            for i, e in enumerate(events):
                now = disk[i]
                if now is None or now == was:
                    continue
                for path in sorted(set(was) | set(now)):
                    gained, gone = now.get(path, set()) - was.get(path, set()), was.get(path, set()) - now.get(path, set())
                    if gained or gone:
                        print(f"step {e.step} {e.sha[:8]}: {path}"
                              + (f"   gained {span(gained)} ({len(gained)})" if gained else "")
                              + (f"   LOST {span(gone)} ({len(gone)})" if gone else "")
                              + f"   now holds {len(now.get(path, ()))} values")
                was = now
            print("on disk at the end: " + files_at(len(events) - 1))

        print("\nNOTES  (what the model left in its context at each edit)")
        since = next(i for i, e in enumerate(events) if e.sha == store.resolve(a.since)) if a.since else -1
        for i, e in enumerate(events):
            if not (e.actor == "model" and e.kind == "edit") or i <= since:
                continue
            nxt = events[i + 1] if i + 1 < len(events) else None
            ruling = {"apply": "accepted", "reject": "REJECTED", "rollback": "ROLLED BACK"}.get(nxt.kind if nxt and nxt.actor == "harness" else "", "applied")
            lines = text[i].splitlines()
            data = {n + 1 for n, line in enumerate(lines) if VALUE_LINE.match(line)}
            words = Counter()
            for s in blame(store, e.sha, MIRROR):
                if s.line not in data:
                    words[s.origin.actor] += s.words
            total = sum(words.values())
            who = ", ".join(f"{k} {v}" for k, v in words.most_common() if v)
            print(f"\nstep {e.step} {e.sha[:8]} {ruling}; {total} words of notes, first written by: {who}"
                  + (f"; plus {len(data)} value lines" if data else ""))
            print("   why: " + " ".join((e.thought or "(no reasoning recorded)").split())[:260])
            if recorded:
                print("   on disk at this commit: " + files_at(i))
            for n, line in enumerate(lines):
                if n + 1 not in data and line.strip():
                    print("   | " + line[:120])
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
