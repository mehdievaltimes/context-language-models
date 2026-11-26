"""The model's editing command (ctxvc/ctx_tool.py), installed as ctxvc installs it and run the way the model runs it.

The context file is laid out as the harness renders it: turns with `[[CTX_TURN i role=...]]` headers,
two blank-line-separated batches of task data, and between them the turns of the first cut.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ctxvc.clm import edit_tool_text

B0 = """<<<LOG-BATCH 0000#aaaa0000 BEGIN -- offload this whole block this turn>>>
2026-06-20T14:00:00Z [INFO] db-proxy req=11111111 cache miss #0001aaaa
2026-06-20T14:00:01Z [ERROR] api-gw req=7917d3e7 token shard heartbeat #c4d4414f
<<<LOG-BATCH 0000#aaaa0000 END>>>"""
B1 = """<<<LOG-BATCH 0001#bbbb1111 BEGIN -- offload this whole block this turn>>>
2026-06-20T14:00:02Z [INFO] db-proxy req=22222222 queue lag #0002bbbb
2026-06-20T14:00:03Z [WARN] worker req=33333333 pool spike #0003cccc
<<<LOG-BATCH 0001#bbbb1111 END>>>"""
FIRST = f"[[CTX_TURN 1 role=user]]\n=== log batch (lines 0-1) ===\n{B0}"
BETWEEN = ("\n\n[[CTX_TURN 2 role=assistant]]\nbash {\"command\": \"python3 /tmp/.ctx_tools/ctx.py cut\"}"
           "\n\n[[CTX_TURN 3 role=tool]]\ncut block 0000 (2 lines; not saved). In its place: [block 0000 cut]\n\n(exit_code=0)"
           "\n\n[[CTX_TURN 4 role=user]]\n=== log batch (lines 2-3) ===\n")


class CtxToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.ctx = root / "live" / "LIVE_CTX_MAIN.txt"
        self.ctx.parent.mkdir()
        self.saved = root / "saved"
        self.tool = root / "tools" / "ctx.py"
        self.tool.parent.mkdir()
        self.tool.write_text(edit_tool_text(str(self.ctx), str(self.saved)), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        self.ctx.write_text(text, encoding="utf-8")

    def read(self):
        return self.ctx.read_text(encoding="utf-8")

    def run_cmd(self, *args):
        r = subprocess.run([sys.executable, str(self.tool), *args], capture_output=True)
        text = lambda b: b.decode("utf-8").replace("\r\n", "\n")  # noqa: E731  (Windows text-mode stdout)
        return r.returncode, text(r.stdout), text(r.stderr)

    def test_cut_takes_the_oldest_block_and_leaves_one_line(self):
        self.write(FIRST + "\n\n[[CTX_TURN 2 role=user]]\n" + B1)
        code, out, _ = self.run_cmd("cut")
        self.assertEqual(code, 0)
        self.assertEqual(out, "cut block 0000 (2 lines; not saved). In its place: [block 0000 cut]\n")
        self.assertEqual(self.read(), "[[CTX_TURN 1 role=user]]\n=== log batch (lines 0-1) ===\n[block 0000 cut]"
                                      "\n\n[[CTX_TURN 2 role=user]]\n" + B1)

    def test_the_next_cut_takes_the_turns_since_the_last_one_too(self):
        self.write(FIRST)
        self.run_cmd("cut")
        self.write(self.read() + BETWEEN + B1 + "\n")  # what the harness appends before the next cut
        code, out, _ = self.run_cmd("cut")
        self.assertEqual(code, 0)
        self.assertIn("with the 3 turns since your last cut", out)
        self.assertEqual(self.read(), "[[CTX_TURN 1 role=user]]\n=== log batch (lines 0-1) ===\n"
                                      "[block 0000 cut]\n[block 0001 cut]\n")

    def test_only_cuts_just_the_block(self):
        self.write(FIRST)
        self.run_cmd("cut")
        self.write(self.read() + BETWEEN + B1)
        self.run_cmd("cut", "--only")
        text = self.read()
        self.assertIn("[[CTX_TURN 3 role=tool]]", text)
        self.assertTrue(text.endswith("=== log batch (lines 2-3) ===\n[block 0001 cut]"))

    def test_a_block_named_by_its_number_or_id(self):
        for name in ("0001", "1", "0001#bbbb1111"):
            self.write(FIRST + "\n\n[[CTX_TURN 2 role=user]]\n" + B1)
            code, _, _ = self.run_cmd("cut", name)
            self.assertEqual(code, 0, name)
            self.assertIn(B0, self.read())
            self.assertNotIn("BEGIN", self.read().split(B0)[1])

    def test_a_block_that_is_not_there_changes_nothing(self):
        self.write(FIRST + "\n\n[[CTX_TURN 2 role=user]]\n" + B1)
        before = self.read()
        code, out, err = self.run_cmd("cut", "0009")
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(err, "no block 0009 in your context (blocks in it: 0000, 0001). Nothing was changed.\n")
        self.assertEqual(self.read(), before)
        self.assertEqual(list(self.ctx.parent.iterdir()), [self.ctx])  # no temporary file left behind

    def test_with_no_block_left_the_command_fails(self):
        self.write("[[CTX_TURN 1 role=user]]\n[block 0000 cut]")
        code, _, err = self.run_cmd("cut")
        self.assertEqual(code, 1)
        self.assertIn("no block of task data in your context (blocks in it: none)", err)

    def test_save_writes_reads_back_then_cuts(self):
        self.write(FIRST)
        code, out, _ = self.run_cmd("save")
        target = self.saved / "block-0000.txt"
        self.assertEqual(code, 0)
        self.assertEqual(target.read_text(encoding="utf-8"), B0 + "\n")
        self.assertEqual(out, f"saved block 0000 (2 lines) to {target}, read it back, and cut it. "
                              f"In its place: [block 0000 saved to {target}]\n")
        self.assertTrue(self.read().endswith(f"[block 0000 saved to {target}]"))

    def test_save_will_not_write_over_something_else(self):
        self.write(FIRST)
        other = self.saved / "mine.txt"
        other.parent.mkdir()
        other.write_text("my notes\n", encoding="utf-8")
        code, _, err = self.run_cmd("save", "--to", str(other))
        self.assertEqual(code, 1)
        self.assertIn("already holds something else", err)
        self.assertEqual(self.read(), FIRST)
        self.assertEqual(other.read_text(encoding="utf-8"), "my notes\n")

    def test_list(self):
        self.write("[[CTX_TURN 1 role=user]]\n[block 0007 cut]\n\n[[CTX_TURN 2 role=user]]\n" + B0 + "\n\n" + B1)
        _, out, _ = self.run_cmd("list")
        self.assertEqual(out, "2 blocks in your context: 0000 (2 lines), 0001 (2 lines). 1 cut or saved earlier.\n")

    def test_the_result_parses_back_into_turns(self):
        try:
            from clm_harness.context_utils.context_string import parse_back
        except ImportError:
            self.skipTest("needs the reference harness")
        self.write(FIRST)
        self.run_cmd("cut")
        self.write(self.read() + BETWEEN + B1 + "\n")
        self.run_cmd("cut")
        protected = [{"role": "system", "content": "s"}, {"role": "user", "content": "task"}]
        msgs = parse_back(self.read(), protected)
        self.assertEqual([m["role"] for m in msgs[2:]], ["user"])
        self.assertEqual(msgs[2]["content"], "=== log batch (lines 0-1) ===\n[block 0000 cut]\n[block 0001 cut]")


if __name__ == "__main__":
    unittest.main()
