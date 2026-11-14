"""Find the event where something entered or left the context.

Context properties are not monotone (a fact can be deleted and later restored),
so this scans the whole history and reports every flip rather than binary
searching for one.

The context is only one of the places a string can be. `mentions` finds it in the
commands the model ran (was a value sent to the shell before it was deleted?) and
in the reasoning recorded with each turn (did the model doubt a claim it later kept?).
`kept` finds the model edits that rewrote the context and left it standing. `on_disk`
finds it in the files the model's commands left in the sandbox, when the run recorded them.
"""

from __future__ import annotations

import re
from typing import Callable

from .disk import states as disk_states
from .store import Event, Store

Predicate = Callable[[dict[str, str]], bool]  # {path: text} -> bool


def contains(pattern: str, path: str | None = None, flags: int = 0) -> Predicate:
    """True when the regex matches somewhere in the context (or in one file)."""
    rx = re.compile(pattern, flags)

    def pred(files: dict[str, str]) -> bool:
        items = [files[path]] if path is not None and path in files else ([] if path is not None else files.values())
        return any(rx.search(t) for t in items)

    return pred


def transitions(store: Store, pred: Predicate, rev: str = "main") -> list[tuple[Event, bool]]:
    """Every event at which `pred` changed value, with the new value."""
    out: list[tuple[Event, bool]] = []
    state = False
    cache: dict[tuple, bool] = {}
    for ev in store.log(rev):
        key = tuple(sorted(ev.files.items()))
        if key not in cache:
            cache[key] = bool(pred(store.snapshot(ev)))
        if cache[key] != state:
            state = cache[key]
            out.append((ev, state))
    return out


def first(store: Store, pred: Predicate, rev: str = "main") -> Event | None:
    """The event at which `pred` first became true: where the thing entered."""
    for ev, value in transitions(store, pred, rev):
        if value:
            return ev
    return None


def lost(store: Store, pred: Predicate, rev: str = "main") -> Event | None:
    """The event at which `pred` last became false and stayed false: where the thing was lost."""
    t = transitions(store, pred, rev)
    return t[-1][0] if t and not t[-1][1] else None


def _excerpt(rx: re.Pattern, text: str, width: int = 170) -> str:
    """The line holding the first match, cut to `width` characters around it."""
    m = rx.search(text)
    start, end = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.end())
    line = text[start: end if end != -1 else len(text)]
    at = m.start() - start
    lo = max(0, min(at - width // 3, len(line) - width))
    cut = line[lo: lo + width].strip()
    return ("..." if lo > 0 else "") + cut + ("..." if lo + width < len(line) else "")


def mentions(store: Store, pattern: str, rev: str = "main", flags: int = 0) -> list[tuple[Event, str, str]]:
    """Events whose reasoning or command matches: (event, "thought" | "command", the matching line).

    A turn's reasoning is recorded on each of its events; it is reported once, at the first.
    """
    rx = re.compile(pattern, flags)
    out: list[tuple[Event, str, str]] = []
    last: tuple | None = None
    for ev in store.log(rev):
        if ev.thought and (ev.step, ev.thought) != last:
            last = (ev.step, ev.thought)
            if rx.search(ev.thought):
                out.append((ev, "thought", _excerpt(rx, ev.thought)))
        command = (ev.cause or {}).get("command")
        if command and ev.actor == "model" and ev.kind in ("exec", "edit") and rx.search(command):
            out.append((ev, "command", _excerpt(rx, command)))
    return out


def kept(store: Store, pattern: str, rev: str = "main", flags: int = 0) -> list[tuple[Event, list[str]]]:
    """Model edits that rewrote a file and left the pattern standing in it: (event, the files)."""
    rx = re.compile(pattern, flags)
    out: list[tuple[Event, list[str]]] = []
    prev: Event | None = None
    for ev in store.log(rev):
        if prev is not None and ev.actor == "model" and ev.kind == "edit":
            paths = [p for p in ev.changed(prev) if p in ev.files and p in prev.files
                     and rx.search(store.text(prev.files[p])) and rx.search(store.text(ev.files[p]))]
            if paths:
                out.append((ev, paths))
        prev = ev
    return out


def by_file(store: Store, pattern: str, rev: str = "main", flags: int = 0) -> list[tuple[Event, bool, list[str]]]:
    """Every event at which the pattern entered or left some file: (event, entered, the files).

    A harness may hold the context in more than one file (the copy the model edits and
    the list the next call is built from). An edit the model makes shows in the first
    at once and in the second only when the harness accepts it, so the two are reported
    apart whenever they flip at different events.
    """
    events = store.log(rev)
    order = {e.sha: i for i, e in enumerate(events)}
    flips: dict[tuple[int, bool], list[str]] = {}
    for path in sorted({p for e in events for p in e.files}):
        for ev, present in transitions(store, contains(pattern, path, flags), rev):
            flips.setdefault((order[ev.sha], present), []).append(path)
    return [(events[i], present, paths) for (i, present), paths in sorted(flips.items())]


def on_disk(store: Store, pattern: str, rev: str = "main", flags: int = 0) -> list[tuple[Event, bool, list[str]]]:
    """Every event at which the pattern appeared in, or vanished from, a file in the sandbox:
    (event, appeared, the files). Empty when the run did not record the sandbox's files.
    """
    rx = re.compile(pattern, flags)
    events = store.log(rev)
    hit: dict[str, bool] = {}

    def has(blob: str) -> bool:
        if blob not in hit:
            hit[blob] = bool(rx.search(store.text(blob)))
        return hit[blob]

    out: list[tuple[Event, bool, list[str]]] = []
    prev: dict[str, str] = {}
    for ev, now in zip(events, disk_states(events)):
        if now is None or now is prev:
            continue
        came = sorted("/" + p for p, blob in now.items() if has(blob) and not (p in prev and has(prev[p])))
        went = sorted("/" + p for p, blob in prev.items() if has(blob) and not (p in now and has(now[p])))
        if came:
            out.append((ev, True, came))
        if went:
            out.append((ev, False, went))
        prev = now
    return out
