"""The model's command over the removed-context copy (ctxvc/lookup.py), run the way the model runs it."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LOOKUP = Path(__file__).resolve().parent.parent / "ctxvc" / "lookup.py"

STEP_3 = """# removed at step 3 by your edit
[[CTX_TURN 2 role=user]]
=== batch 0001 ===
SET K00040 = alpha bravo charlie
SET K00041 = delta echo foxtrot
[[CTX_TURN 3 role=assistant]]
The summary says K00040 is stored in /tmp/kv.dat.
"""
STEP_9 = """# removed at step 9 by a rollback at the context limit
[[CTX_TURN 4 role=tool]]
SET K00040 = alpha bravo charlie
SET K00134 = golf hotel india
""" + "SET K00200 = " + "x" * 600 + "\n"
LOG = """# step | characters removed | removed by | file | why
3 | 190 | your edit | step-0003.txt | Batch 0001 is already stored in /tmp/kv.dat
9 | 700 | a rollback at the context limit | step-0009.txt | the context went over its limit, so the harness dropped the newest turns
"""


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "step-0003.txt").write_text(STEP_3)
        (self.dir / "step-0009.txt").write_text(STEP_9)
        (self.dir / "LOG.txt").write_text(LOG)
        # Beside the copy, as in the sandbox: the command finds the copy by its own location.
        (self.dir / "lookup.py").write_text(LOOKUP.read_text())

    def tearDown(self):
        self.tmp.cleanup()

    def run_cmd(self, *args):
        r = subprocess.run([sys.executable, str(self.dir / "lookup.py"), *args], capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_find_marks_where_each_line_came_from_and_puts_given_first(self):
        code, out, _ = self.run_cmd("find", "K00040")
        self.assertEqual(code, 0)
        rows = out.splitlines()
        self.assertEqual(rows[0], "step-0003.txt:4  given  SET K00040 = alpha bravo charlie")
        self.assertTrue(rows[1].startswith("step-0003.txt:7  wrote  The summary says K00040"))
        self.assertEqual(len(rows), 2)  # the same line in step 9 is the same line: shown once

    def test_given_leaves_out_what_the_model_wrote(self):
        _, out, _ = self.run_cmd("find", "K00040", "--given")
        self.assertNotIn("wrote", out)
        self.assertIn("given", out)

    def test_the_line_in_a_rollback_is_found_with_its_line_number(self):
        _, out, _ = self.run_cmd("find", r"^SET K00134 =")
        self.assertEqual(out, "step-0009.txt:4  given  SET K00134 = golf hotel india\n")

    def test_no_match_says_what_it_does_and_does_not_mean(self):
        code, out, _ = self.run_cmd("find", "K99999")
        self.assertEqual(code, 0)
        self.assertIn("no removed line matches", out)
        self.assertIn("still be in your context", out)

    def test_a_pattern_that_is_not_a_regular_expression_is_searched_literally(self):
        _, out, _ = self.run_cmd("find", "K00134 = golf (")
        self.assertIn("no removed line matches", out)
        _, out, _ = self.run_cmd("find", "alpha bravo charlie)")
        self.assertIn("no removed line matches", out)

    def test_output_is_capped_and_says_so(self):
        _, out, _ = self.run_cmd("find", "SET K", "-n", "2")
        self.assertEqual(len(out.splitlines()), 3)
        self.assertIn("more matches not shown", out)
        _, out, _ = self.run_cmd("find", "SET K", "-n", "9", "-c", "120")
        self.assertIn("more matches not shown", out)
        _, out, _ = self.run_cmd("find", "K00200")
        self.assertLess(len(out), 300)  # a 600-character line is cut
        self.assertIn("…", out)

    def test_ignore_case(self):
        self.assertIn("no removed line", self.run_cmd("find", "set k00134")[1])
        self.assertIn("K00134", self.run_cmd("find", "set k00134", "-i")[1])

    def test_show_prints_raw_lines_so_they_can_be_redirected(self):
        code, out, err = self.run_cmd("show", "9", "3:4")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "SET K00040 = alpha bravo charlie\nSET K00134 = golf hotel india\n")

    def test_show_one_line_and_open_ended_span(self):
        self.assertEqual(self.run_cmd("show", "9", "4")[1], "SET K00134 = golf hotel india\n")
        self.assertEqual(len(self.run_cmd("show", "3", "5:")[1].splitlines()), 3)

    def test_show_stops_at_the_cap_and_names_the_rest(self):
        code, out, err = self.run_cmd("show", "3", "-c", "60")
        self.assertIn("show 3 ", err)
        self.assertLess(len(out), 120)

    def test_show_unknown_step_lists_the_steps_that_exist(self):
        code, out, err = self.run_cmd("show", "5")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("0003, 0009", err)

    def test_log_is_trimmed(self):
        _, out, _ = self.run_cmd("log")
        rows = out.splitlines()
        self.assertEqual(len(rows), 3)
        self.assertTrue(rows[1].startswith("3 | 190 | your edit | "))
        self.assertTrue(all(len(r) < 200 for r in rows))

    def test_nothing_removed_yet(self):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        (Path(empty.name) / "lookup.py").write_text(LOOKUP.read_text())
        r = subprocess.run([sys.executable, str(Path(empty.name) / "lookup.py"), "log"], capture_output=True, text=True)
        self.assertIn("nothing has been removed yet", r.stdout)
        r = subprocess.run([sys.executable, str(Path(empty.name) / "lookup.py"), "find", "x"], capture_output=True, text=True)
        self.assertIn("0 lines searched", r.stdout)

    def test_it_changes_nothing(self):
        before = {p.name: p.read_text() for p in self.dir.iterdir()}
        for args in (("find", "K"), ("show", "9"), ("log",)):
            self.run_cmd(*args)
        self.assertEqual({p.name: p.read_text() for p in self.dir.iterdir()}, before)


if __name__ == "__main__":
    unittest.main()
