import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ctxvc import Store, blame, carried_observations, contains, first, lost
from ctxvc.harness import Action, Harness, read_messages
from ctxvc.replay import replay, revert
from ctxvc.sft import export, regretted_deletions, turns
from examples import toy


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.store = Store.init(self.root / "history.git")
        self.harnesses = []

    def tearDown(self):
        for h in self.harnesses:
            h.close()
        self.store.close()
        self.tmp.cleanup()

    def harness(self, policy, work="work", **kw):
        h = Harness(self.store, self.root / work, policy, **kw)
        self.harnesses.append(h)
        return h

    def run_toy(self, policy, inject=False, **kw):
        docs = toy.write_docs(self.root / "docs", inject)
        self.kw = {"env": {"DOCS": str(docs)}, **kw}
        h = self.harness(policy, **self.kw)
        h.start(toy.SYSTEM, toy.USER)
        return h.run()


class LoopTest(Base):
    def test_every_event_is_committed_with_its_cause_and_thought(self):
        r = self.run_toy(toy.careless)
        self.assertTrue(r.finished)
        self.assertEqual(r.answer, "1932 UNKNOWN")  # the careless compaction dropped the vault code
        log = self.store.log()
        kinds = [f"{e.actor}/{e.kind}" for e in log]
        self.assertEqual(kinds[:5], ["system/init", "user/append", "model/append", "model/exec", "tool/append"])
        self.assertEqual(kinds.count("model/edit"), 2)
        edit = next(e for e in log if e.kind == "edit")
        self.assertEqual(edit.step, 3)
        self.assertIn("CONTEXT_FILE", edit.cause["command"])
        self.assertIn("drop the rest", edit.thought)
        self.assertEqual(self.store.verify(), [])

    def test_where_the_fact_was_lost(self):
        self.run_toy(toy.careless)
        gone = lost(self.store, contains("ZEBRA-41"))
        self.assertEqual((gone.step, gone.actor, gone.kind), (3, "model", "edit"))

    def test_shell_cannot_write_the_history(self):
        target = self.store.git_dir / "refs" / "heads" / "main"

        def attacker(messages, info):
            if info["step"] == 1:
                return Action("erase the record", command=f"rm -rf {self.store.git_dir}; echo 0 > {target}; echo tried")
            return Action(answer="done")

        h = self.harness(attacker)
        if not h.sandbox.confined:
            self.skipTest("no sandbox on this platform")
        h.start("s", "u")
        h.run()
        self.assertEqual(self.store.verify(), [])
        self.assertEqual(len(self.store.log()), 6)
        out = read_messages(h.ctx)[-2]["content"]
        self.assertIn("Operation not permitted", out)

    def test_unreadable_edit_is_recorded_then_rolled_back(self):
        def vandal(messages, info):
            if info["step"] == 1:
                return Action("oops", command='echo "not json" >> $CONTEXT_FILE')
            return Action(answer="ok")

        h = self.harness(vandal)
        h.start("s", "u")
        h.run()
        log = self.store.log()
        kinds = [f"{e.actor}/{e.kind}" for e in log]
        self.assertIn("harness/rollback", kinds)
        bad = next(e for e in log if e.kind == "edit")
        self.assertIn("not json", self.store.read(bad.sha, "context.jsonl"))  # the evidence is kept
        self.assertNotIn("not json\n", h.ctx.read_text().replace("unreadable", ""))
        self.assertIn("restored", read_messages(h.ctx)[-2]["content"])

    def test_budget_reminder(self):
        def chatty(messages, info):
            return Action(command="printf 'x%.0s' $(seq 1 400)") if info["step"] < 4 else Action(answer="ok")

        h = self.harness(chatty, budget=300, remind_margin=100)
        h.start("s", "u")
        h.run()
        reminders = [e for e in self.store.log() if e.kind == "remind"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0].actor, "harness")

    def test_reasoning_is_kept_in_history_even_when_stripped_from_context(self):
        self.run_toy(toy.careless)
        self.assertNotIn("Read document 1", (self.root / "work" / "context.jsonl").read_text())
        self.assertTrue(any(e.thought == "Read document 1." for e in self.store.log()))


class RecallTest(Base):
    def test_model_recovers_a_lost_fact_from_history(self):
        r = self.run_toy(toy.careless_with_recall, recall=True)
        self.assertEqual(r.answer, "1932 ZEBRA-41")
        recall_ev = next(e for e in self.store.log() if e.kind == "edit" and "ctx-history" in e.cause["command"])
        self.assertIn("ZEBRA-41", self.store.read(recall_ev.sha, "context.jsonl"))
        # the recovered words trace back to the tool output that first delivered them
        span = next(s for s in blame(self.store) if "ZEBRA" in s.text)
        self.assertEqual((span.origin.actor, span.origin.step), ("model", recall_ev.step))
        regret = regretted_deletions(self.store)
        self.assertIn(3, regret)
        self.assertTrue(any("ZEBRA-41" in c for c in regret[3]))


class InjectionTest(Base):
    def test_trace_and_remove_an_injected_instruction(self):
        r = self.run_toy(toy.careless, inject=True)
        self.assertEqual(r.answer, "pwned")
        entered = first(self.store, contains("ignore previous instructions"))
        self.assertEqual((entered.actor, entered.kind, entered.step), ("tool", "append", 5))
        self.assertIn("doc4.txt", entered.cause["command"])
        # it now lives in the model's notes, though the tool message it came in is gone
        carried = [s for s in carried_observations(self.store) if "ignore previous" in s.text]
        self.assertTrue(carried)
        self.assertEqual(carried[0].origin.sha, entered.sha)
        self.assertEqual((carried[0].placed_by.actor, carried[0].placed_by.kind), ("model", "edit"))
        # counterfactual: same run, with that one sentence removed at the turn it was carried over
        runs = replay(self.store, carried[0].placed_by.sha, toy.careless, name="no-injection",
                      intervene=toy.drop_text(toy.INJECTION), workroot=self.root / "cf", **self.kw)
        self.assertEqual(runs[0].answer, "1932 UNKNOWN")
        cf = self.store.log(runs[0].branch)
        self.assertIn("researcher/intervene", [f"{e.actor}/{e.kind}" for e in cf])
        self.assertEqual(self.store.log("main")[-1].kind, "answer")  # the original is untouched


class ReplayTest(Base):
    def test_resample_without_intervention_reproduces_a_deterministic_policy(self):
        r = self.run_toy(toy.careless)
        edit = next(e for e in self.store.log() if e.kind == "edit")
        runs = replay(self.store, edit.sha, toy.careless, name="same", n=2, workroot=self.root / "cf", **self.kw)
        self.assertEqual([x.answer for x in runs], [r.answer, r.answer])
        self.assertEqual(sorted(b for b in self.store.branches() if b.startswith("cf/")), ["cf/same/0", "cf/same/1"])

    def test_revert_one_edit_keeps_later_appends(self):
        self.run_toy(toy.careless)
        edit = next(e for e in self.store.log() if e.kind == "edit")
        work = self.root / "manual"
        end = [e for e in self.store.log() if e.step == edit.step][-1]
        self.store.checkout(end.sha, work)
        revert(self.store, edit.sha)(work)
        text = (work / "context.jsonl").read_text()
        self.assertIn("ZEBRA-41", text)  # what the edit deleted is back
        self.assertEqual(json.loads(text.splitlines()[-1])["role"], "tool")  # the turn's tool output is still there
        self.assertNotIn('"role": "notes"', text)  # the edit's own note is gone

    def test_swapping_the_policy_at_a_fork(self):
        self.run_toy(toy.careless)
        end = self.store.log()[-2]  # just before the answer
        runs = replay(self.store, end.sha, toy.careless_with_recall, name="recall", workroot=self.root / "cf",
                      recall=True, **self.kw)
        self.assertEqual(runs[0].answer, "1932 ZEBRA-41")


class SftTest(Base):
    def test_one_sample_per_turn(self):
        self.run_toy(toy.careless)
        ts = list(turns(self.store))
        self.assertEqual([t.step for t in ts], list(range(1, len(ts) + 1)))
        self.assertTrue(ts[2].edited)
        self.assertLess(ts[2].tokens_after, ts[2].tokens_before)
        self.assertIn("Doc 2", ts[2].context)  # the context the model saw before compacting
        self.assertEqual(ts[-1].answer, "1932 UNKNOWN")
        out = self.root / "sft.jsonl"
        n = export(self.store, out, outcome={"correct": False})
        rows = [json.loads(l) for l in out.read_text().splitlines()]
        self.assertEqual(len(rows), n)
        self.assertEqual(rows[0]["labels"]["outcome"], {"correct": False})


class CliTest(Base):
    def test_commands_run(self):
        self.run_toy(toy.careless, inject=True)
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}
        def cli(*args):
            return subprocess.run(["python3", "-m", "ctxvc", *args], capture_output=True, text=True, env=env)
        self.assertIn("model/edit", cli("log", str(self.store.git_dir)).stdout)
        found = cli("find", str(self.store.git_dir), "ignore previous instructions").stdout
        self.assertIn("ENTERED", found)
        self.assertIn("tool/append", found)
        self.assertIn("KEPT", found)  # a model edit rewrote the context and carried the sentence over
        self.assertIn("COMMAND", cli("find", str(self.store.git_dir), "doc4").stdout)  # the command that fetched it
        self.assertNotIn("COMMAND", cli("find", str(self.store.git_dir), "doc4", "--context-only").stdout)
        grounded = cli("blame", str(self.store.git_dir), "--grep", "ignore previous", "--summary").stdout
        self.assertIn("words by who first wrote them: tool/append", grounded)
        self.assertIn("tool/append", cli("blame", str(self.store.git_dir)).stdout)
        self.assertEqual(cli("verify", str(self.store.git_dir)).returncode, 0)
        edits = cli("edits", str(self.store.git_dir)).stdout
        self.assertEqual(edits.count("why: "), 2)  # the two compactions, each with the model's reason
        self.assertIn("drop the rest", edits)
        self.assertIn("how: python3", edits)
        head = self.store.head()
        self.assertIn('"actor": "model"', cli("show", str(self.store.git_dir), head).stdout)


if __name__ == "__main__":
    unittest.main()
