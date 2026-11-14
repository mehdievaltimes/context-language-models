"""Counterfactual replay: fork the trajectory at a commit, change one thing, run it again.

The context directory is the agent's whole state, so the state at any end-of-turn
commit can be restored exactly. To ask "did this edit matter?":

    1. fork a branch at the end of the turn where the edit happened
    2. apply an intervention (undo the edit, put a deleted span back, delete a kept one)
    3. let the same policy continue to the end, n times
    4. compare the outcomes with n runs forked at the same point and left alone

Step 4 matters: a sampled model does not repeat itself, so the baseline is the
distribution of outcomes from the unmodified fork, not the single original run.
Every replay is a branch in the store, so its thoughts and edits are inspectable
like the original's.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from .harness import Harness, Policy, Result
from .store import Event, Store

Intervention = Callable[[Path], None]  # edits the checked-out context directory in place


class ReplayError(RuntimeError):
    pass


def end_of_turn(store: Store, rev: str, branch: str = "main") -> Event:
    """The last event of the turn that `rev` belongs to."""
    target = store.event(rev)
    events = store.log(branch)
    if target.sha not in {e.sha for e in events}:
        raise ReplayError(f"{rev} is not on {branch}")
    return [e for e in events if e.step == target.step][-1]


def revert(store: Store, edit_rev: str) -> Intervention:
    """Undo one edit while keeping everything written after it.

    If the file was only appended to since the edit, the result is exact: the pre-edit
    file plus those appends. Otherwise it is a three-way merge, which raises on conflict.
    """
    edit = store.event(edit_rev)
    if edit.parent is None:
        raise ReplayError("cannot revert the first commit")
    parent = store.event(edit.parent)

    def apply(work: Path) -> None:
        for path in edit.changed(parent):
            target = work / path
            was, became = parent.files.get(path), edit.files.get(path)
            if became is None:  # the edit deleted this file: put it back
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(store.blob(was))
                continue
            if not target.exists():
                continue
            if was is None:  # the edit created this file: remove it if untouched since
                if target.read_bytes() == store.blob(became):
                    target.unlink()
                continue
            ours, edited, original = target.read_bytes(), store.blob(became), store.blob(was)
            if ours.startswith(edited):  # only appends since the edit: the usual case, and exact
                if original and not original.endswith(b"\n"):
                    original += b"\n"
                target.write_bytes(original + ours[len(edited):])
                continue
            with tempfile.TemporaryDirectory() as tmp:
                base, theirs = Path(tmp) / "base", Path(tmp) / "theirs"
                base.write_bytes(store.blob(became))
                theirs.write_bytes(store.blob(was))
                r = subprocess.run(["git", "merge-file", "-p", str(target), str(base), str(theirs)], capture_output=True)
                if r.returncode != 0:
                    raise ReplayError(f"reverting {edit.sha[:10]} conflicts with later changes to {path}")
                target.write_bytes(r.stdout)

    return apply


def replay(
    store: Store,
    rev: str,
    policy: Policy,
    *,
    name: str,
    intervene: Intervention | None = None,
    n: int = 1,
    source_branch: str = "main",
    workroot: str | Path | None = None,
    **harness_kw,
) -> list[Result]:
    """Fork at the end of `rev`'s turn, optionally intervene, and run to completion `n` times.

    Branches are named cf/<name>/<i>. With intervene=None this resamples the continuation.
    """
    at = end_of_turn(store, rev, source_branch)
    results = []
    root = Path(workroot) if workroot else Path(tempfile.mkdtemp(prefix="ctxvc-replay-"))
    for i in range(n):
        branch = f"cf/{name}/{i}"
        work = root / name / str(i)
        h = Harness.resume(store, at.sha, work, policy, branch=branch, **harness_kw)
        try:
            if intervene is not None:
                intervene(work)
                h.step_no -= 1
                h._commit("researcher", "intervene", cause={"note": name, "forked_from": at.sha})
                h.step_no += 1
            results.append(h.run())
        finally:
            h.close()
    return results
