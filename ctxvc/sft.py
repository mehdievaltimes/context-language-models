"""Turn the history into supervised samples for context editing.

Because the context is rewritten rather than grown, every turn is a
self-contained sample: (context at the start of the turn) -> (thought, action).
The history also gives hindsight labels that cost nothing to compute.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

from .harness import CONTEXT_FILE, approx_tokens
from .store import Event, Store


@dataclass
class Turn:
    step: int
    context: str  # the context file as the model saw it
    thought: str | None
    command: str | None
    answer: str | None
    edited: bool  # the command changed the context
    used_recall: bool  # the command read the history
    rolled_back: bool  # the harness rejected the edit
    tokens_before: int
    tokens_after: int
    labels: dict = field(default_factory=dict)


def turns(store: Store, rev: str = "main", path: str = CONTEXT_FILE) -> Iterator[Turn]:
    events = store.log(rev)
    by_step: dict[int, list[Event]] = {}
    for e in events:
        by_step.setdefault(e.step, []).append(e)
    steps = sorted(by_step)
    for prev_step, step in zip(steps, steps[1:]):
        evs = by_step[step]
        acts = [e for e in evs if e.actor == "model"]
        if not acts:
            continue
        seen = by_step[prev_step][-1]
        for e in evs:  # a reminder at the top of the turn is part of what the model saw
            if e.actor == "model":
                break
            seen = e
        before = store.text(seen.files[path]) if path in seen.files else ""
        after_ev = evs[-1]
        after = store.text(after_ev.files[path]) if path in after_ev.files else ""
        command = next((e.cause.get("command") for e in acts if e.cause and e.cause.get("command")), None)
        final = next((e for e in acts if e.kind == "answer"), None)
        answer = None
        if final is not None:
            answer = json.loads(store.text(final.files[path]).splitlines()[-1])["content"]
        yield Turn(
            step=step, context=before, thought=acts[0].thought, command=command, answer=answer,
            edited=any(e.kind == "edit" for e in acts),
            used_recall=bool(command and "ctx-history" in command),
            rolled_back=any(e.kind == "rollback" for e in evs),
            tokens_before=approx_tokens(before), tokens_after=approx_tokens(after),
        )


def regretted_deletions(store: Store, rev: str = "main", path: str = CONTEXT_FILE) -> dict[int, list[str]]:
    """Message contents a model edit removed that later came back (re-fetched or recalled).

    A deletion the run had to pay to undo is a cheap hindsight label for "should have kept this".
    Returns {step of the deleting edit: [content, ...]}.
    """
    def contents(ev: Event) -> list[str]:
        out = []
        for line in (store.text(ev.files[path]).splitlines() if path in ev.files else []):
            try:
                c = json.loads(line).get("content")
            except (ValueError, AttributeError):
                c = line
            if isinstance(c, str) and c.strip():
                out.append(c.strip())
        return out

    events = store.log(rev)
    pending: dict[str, int] = {}
    regretted: dict[int, list[str]] = {}
    prev: list[str] = []
    for e in events:
        cur = contents(e)
        whole = "\n".join(cur)
        for c, step in list(pending.items()):
            if c in whole:
                regretted.setdefault(step, []).append(c)
                del pending[c]
        if e.actor == "model" and e.kind == "edit":
            for c in prev:
                if c not in whole:
                    pending.setdefault(c, e.step)
        prev = cur
    return regretted


def export(store: Store, out: str | Path, rev: str = "main", outcome: dict | None = None) -> int:
    """Write one JSON sample per turn. `outcome` (e.g. {"correct": true}) is attached to each for filtering."""
    regret = regretted_deletions(store, rev)
    n = 0
    with open(out, "w") as f:
        for t in turns(store, rev):
            t.labels = {"regretted_deletions": regret.get(t.step, []), **({"outcome": outcome} if outcome else {})}
            f.write(json.dumps(asdict(t), ensure_ascii=False) + "\n")
            n += 1
    return n
