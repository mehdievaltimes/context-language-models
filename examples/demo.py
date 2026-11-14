"""End-to-end walk through on the toy task. Run from the project root:

    python3 -m examples.demo

Uses a scripted policy, so it demonstrates the tools, not model behaviour.
The stores are left in a temp folder (printed at the end) for `python -m ctxvc ...`.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from ctxvc import Store, blame, carried_observations, composition, contains, first, lost
from ctxvc.harness import Harness
from ctxvc.replay import replay
from ctxvc.sft import regretted_deletions
from examples import toy


def run(root: Path, name: str, policy, inject: bool, **kw):
    store = Store.init(root / name / "history.git")
    env = {"DOCS": str(toy.write_docs(root / name / "docs", inject))}
    h = Harness(store, root / name / "work", policy, env=env, **kw)
    h.start(toy.SYSTEM, toy.USER)
    result = h.run()
    h.close()
    return store, result, {"env": env, **kw}


def main() -> None:
    root = Path(tempfile.mkdtemp(prefix="ctxvc-demo-")).resolve()

    print("== 1. Forgetting ==")
    store, r, kw = run(root, "forget", toy.careless, inject=False)
    print(f"answer: {r.answer!r}   score: {toy.score(r.answer)}")
    gone = lost(store, contains("ZEBRA-41"))
    print(f"the vault code left the context at: {gone.summary}")
    print(f"  thought on that turn: {gone.thought}")
    fork = store.log()[-2]
    again = replay(store, fork.sha, toy.careless_with_recall, name="with-recall", workroot=root / "forget" / "cf",
                   recall=True, **kw)
    print(f"replay from just before the answer, with history access: {again[0].answer!r}")
    print(f"hindsight label on {again[0].branch}: {regretted_deletions(store, again[0].branch)}")

    print("\n== 2. Injection ==")
    store2, r2, kw2 = run(root, "inject", toy.careless, inject=True)
    print(f"answer: {r2.answer!r}   score: {toy.score(r2.answer)}")
    entered = first(store2, contains("ignore previous instructions"))
    print(f"the instruction entered at: {entered.summary}")
    carried = [s for s in carried_observations(store2) if "ignore previous" in s.text][0]
    print(f"it is now in a '{'notes'}' message: written by {carried.origin.actor}/{carried.origin.kind} at step "
          f"{carried.origin.step}, carried over by {carried.placed_by.actor}/{carried.placed_by.kind} at step {carried.placed_by.step}")
    print(f"context by original author (words): {composition(blame(store2))}")
    clean = replay(store2, carried.placed_by.sha, toy.careless, name="no-injection",
                   intervene=toy.drop_text(toy.INJECTION), workroot=root / "inject" / "cf", **kw2)
    print(f"replay with that sentence removed: {clean[0].answer!r}   score: {toy.score(clean[0].answer)}")

    print("\n== 3. Integrity ==")
    print(f"verify: {store2.verify() or 'ok'}   events: {len(store2.log())}   branches: {store2.branches()}")
    print(f"\nstores: {root}/forget/history.git  and  {root}/inject/history.git")
    store.close()
    store2.close()


if __name__ == "__main__":
    main()
