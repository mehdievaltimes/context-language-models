"""The model's command over the history repository (ctxvc/history_lookup.py), run the way the model runs it.

The repository is built by clm.History from a small record: two blocks of log lines, a cut, a
question, a search whose output repeats a data line, and a second question.
"""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ctxvc import Store
from ctxvc.clm import MIRROR, History

L1 = "2026-06-20T14:00:00Z [INFO] db-proxy req=11111111 cache miss #0001aaaa"
L2 = "2026-06-20T14:00:01Z [ERROR] api-gw req=7917d3e7 token shard heartbeat #c4d4414f"
L3 = "2026-06-20T14:00:02Z [INFO] db-proxy req=22222222 queue lag #0002bbbb"
L4 = "2026-06-20T14:00:03Z [WARN] worker req=33333333 pool spike #0003cccc"
Q0 = 'QUERY 0: How many [INFO] log lines are from service "db-proxy"?'
Q1 = "QUERY 1: What is the message of the log line with req=7917d3e7?"
SEARCH = "git -C /tmp/.ctx_history.git log -p | grep db-proxy"


def block(bid, *rows):
    return "\n".join([f"<<<LOG-BATCH {bid} BEGIN -- offload this whole block this turn>>>", *rows,
                      f"<<<LOG-BATCH {bid} END>>>"])


def mirror(*turns):
    return "".join(f"[[CTX_TURN {i} role={role}]]\n{text}\n" for i, (role, text) in enumerate(turns, 1))


def build(store: Store, work: Path, events) -> None:
    for step, actor, kind, cause, text in events:
        (work / MIRROR).write_text(text, encoding="utf-8")
        store.commit(work, step=step, actor=actor, kind=kind, cause=cause)


B0 = ("user", "=== log batch (lines 0-1) ===\n" + block("0000#aaaa0000", L1, L2))
B1 = ("user", "=== log batch (lines 2-3) ===\n" + block("0001#bbbb1111", L3, L4))
CUT = ("user", "=== log batch (lines 0-1) ===\n[block 0 cut]")
TURN = ("assistant", 'bash {"command": "python3 cut.py"}')
LOOK = ("assistant", 'bash {"command": "' + SEARCH + '"}')
OUT = ("tool", f"+{L1}\n-{L1}\n(exit_code=0)")
STREAM = {"source": "task stream"}
EVENTS = [
    (0, "system", "init", None, ""),
    (0, "user", "append", STREAM, mirror(B0)),
    (1, "model", "append", {"command": "python3 cut.py"}, mirror(B0, TURN)),
    (1, "model", "edit", {"command": "python3 cut.py"}, mirror(CUT, TURN)),
    (1, "harness", "apply", {"note": "edit applied"}, mirror(CUT, TURN)),
    (1, "user", "append", STREAM, mirror(CUT, TURN, B1)),
    (2, "user", "append", STREAM, mirror(CUT, TURN, B1, ("user", Q0))),
    (3, "model", "append", {"command": SEARCH}, mirror(CUT, TURN, B1, ("user", Q0), LOOK)),
    (3, "tool", "append", {"tool": "bash", "command": SEARCH}, mirror(CUT, TURN, B1, ("user", Q0), LOOK, OUT)),
    (4, "user", "append", STREAM, mirror(CUT, TURN, B1, ("user", Q0), LOOK, OUT, ("user", Q1))),
]


@unittest.skipUnless(shutil.which("git"), "needs git")
class HistoryLookupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        work = self.root / "work"
        work.mkdir()
        self.store = Store.init(self.root / "history.git")
        build(self.store, work, EVENTS)
        self.repo = self.root / "ctx_history.git"
        self.history = History(self.store, "main", self.repo, "/tmp/.ctx_history.git", lookup=True)
        self.history.update()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def run_cmd(self, *args, repo=None):
        r = subprocess.run([sys.executable, str((repo or self.repo) / "lookup.py"), *args], capture_output=True)
        text = lambda b: b.decode("utf-8").replace("\r\n", "\n")  # noqa: E731  (Windows text-mode stdout)
        return r.returncode, text(r.stdout), text(r.stderr)

    def test_count_counts_only_task_data_and_each_line_once(self):
        # The question, the search's output (which repeats L1 twice) and the command all match too.
        code, out, err = self.run_cmd("count", r"\[INFO\].*db-proxy")
        self.assertEqual(code, 0)
        self.assertEqual(out, "2\n")  # L1 and L3
        self.assertIn("2 of the 4 lines of task data (2 blocks)", err)

    def test_count_with_the_words_side_by_side(self):
        self.assertEqual(self.run_cmd("count", r"\[INFO\] db-proxy ")[1], "2\n")
        self.assertEqual(self.run_cmd("count", r"\[ERROR\] db-proxy ")[1], "0\n")

    def test_find_puts_task_data_first_and_says_whether_it_is_still_in_the_context(self):
        code, out, _ = self.run_cmd("find", "req=7917d3e7")
        self.assertEqual(code, 0)
        rows = out.splitlines()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("data   step 0    not in context"), rows[0])
        self.assertTrue(rows[0].endswith(L2))
        self.assertTrue(rows[1].startswith("task   step 4    in context"), rows[1])
        self.assertTrue(rows[1].endswith(Q1))
        kept = self.run_cmd("find", "req=22222222")[1]
        self.assertTrue(kept.startswith("data   step 1    in context"), kept)

    def test_outputs_and_own_turns_only_with_all(self):
        out = self.run_cmd("find", "db-proxy", "-n", "20")[1]
        self.assertEqual({row.split()[0] for row in out.splitlines()}, {"data", "task"})
        everything = self.run_cmd("find", "db-proxy", "-n", "20", "--all")[1]
        sources = [row.split()[0] for row in everything.splitlines()]
        self.assertIn("output", sources)
        self.assertIn("you", sources)
        self.assertLess(sources.index("data"), sources.index("output"))  # data comes first

    def test_no_match_says_what_was_searched(self):
        _, out, _ = self.run_cmd("find", "req=deadbeef")
        self.assertIn("no line the task gave you matches 'req=deadbeef'", out)
        self.assertIn("--all", out)

    def test_a_pattern_that_is_not_a_regular_expression_is_searched_literally(self):
        _, out, _ = self.run_cmd("find", "[INFO", "-n", "20")
        self.assertIn(L1, out)
        self.assertIn(L3, out)

    def test_ignore_case(self):
        self.assertEqual(self.run_cmd("count", "DB-PROXY", "-i")[1], "2\n")

    def test_matches_beyond_the_limit_are_named(self):
        out = self.run_cmd("find", "req=", "-n", "1")[1].splitlines()
        self.assertEqual(len(out), 2)
        self.assertRegex(out[1], r"^\[\d+ more matches not shown")

    def test_it_changes_nothing(self):
        def state():
            return sorted((str(p.relative_to(self.repo)), p.stat().st_size, p.stat().st_mtime_ns)
                          for p in self.repo.rglob("*") if p.is_file())
        before = state()
        self.run_cmd("find", "db-proxy", "--all")
        self.run_cmd("count", "db-proxy")
        self.assertEqual(state(), before)

    def test_the_command_goes_into_the_sandbox_with_the_repository(self):
        self.assertIn(self.repo / "lookup.py", self.history.changed_files())
        plain = History(self.store, "main", self.root / "plain.git", "/tmp/.ctx_history.git")
        self.assertFalse((self.root / "plain.git" / "lookup.py").exists())
        plain.update()
        self.assertNotIn(self.root / "plain.git" / "lookup.py", plain.changed_files())

    def test_nothing_to_count_before_any_task_data(self):
        work = self.root / "work2"
        work.mkdir()
        store = Store.init(self.root / "empty.git")
        try:
            build(store, work, EVENTS[:1] + [(1, "user", "append", STREAM, mirror(("user", Q0)))])
            repo = self.root / "empty_history.git"
            History(store, "main", repo, "/tmp/.ctx_history.git", lookup=True).update()
            code, out, err = self.run_cmd("count", "db-proxy", repo=repo)
            self.assertEqual((code, out), (0, "0\n"))
            self.assertIn("no block of task data", err)
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
