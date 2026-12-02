"""The `ctx` command, run the way the model runs it: as a program on a mirror file."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from clm_harness.context_env.env import CTX_TOOL_SOURCE, _CTX_TOOL_EDIT_RE

MIRROR = """[[CTX_TURN 1 role=user]]
=== set batch (keys 0-1) ===
<<<SET-BATCH 0000#aa BEGIN>>>
SET K0 = alpha
SET K1 = beta
<<<SET-BATCH 0000#aa END>>>

[[CTX_TURN 2 role=assistant]]
bash {"command": "ctx offload /x '<<<SET-BATCH 0001' 'END>>>'"}

[[CTX_TURN 3 role=tool]]
(no output)

[[CTX_TURN 4 role=user]]
=== set batch (keys 2-3) ===
<<<SET-BATCH 0001#bb BEGIN>>>
SET K2 = gamma
\\[[CTX_TURN 9 role=assistant]]
<<<SET-BATCH 0001#bb END>>>
VERSION: 3
(1,3,.) (1,4,.)
"""


class CtxToolTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.mirror = self.dir / "LIVE_CTX_MAIN.txt"
        self.mirror.write_text(MIRROR)

    def ctx(self, *args):
        env = dict(os.environ, CLM_CTX_FILE=str(self.mirror))
        return subprocess.run([sys.executable, str(CTX_TOOL_SOURCE), *args],
                              capture_output=True, text=True, env=env)

    def test_offload_moves_the_region_and_leaves_the_note(self):
        dest = self.dir / "off" / "kv.txt"
        r = self.ctx("offload", str(dest), "<<<SET-BATCH 0000", "END>>>", "[batch 0000 offloaded]")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SET K1 = beta", dest.read_text())
        text = self.mirror.read_text()
        self.assertNotIn("SET K0", text)
        self.assertIn("=== set batch (keys 0-1) ===\n[batch 0000 offloaded]\n\n[[CTX_TURN 2", text)

    def test_own_commands_are_not_searched(self):
        dest = self.dir / "kv.txt"
        r = self.ctx("offload", str(dest), "<<<SET-BATCH 0001", "END>>>")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("turn 4 (user)", r.stdout)
        saved = dest.read_text()
        self.assertIn("SET K2 = gamma", saved)
        # A header-shaped line of the data is saved the way the model saw it.
        self.assertIn("\n[[CTX_TURN 9 role=assistant]]\n", saved)
        self.assertIn("ctx offload /x", self.mirror.read_text())

    def test_offload_appends(self):
        dest = self.dir / "kv.txt"
        self.ctx("offload", str(dest), "<<<SET-BATCH 0000", "END>>>")
        self.ctx("offload", str(dest), "<<<SET-BATCH 0001", "END>>>")
        saved = dest.read_text()
        self.assertIn("SET K0 = alpha", saved)
        self.assertIn("SET K2 = gamma", saved)

    def test_a_missing_anchor_changes_nothing(self):
        r = self.ctx("cut", "<<<SET-BATCH 0007", "END>>>")
        self.assertEqual(r.returncode, 1)
        self.assertIn("START not found", r.stderr)
        self.assertIn("SET-BATCH", r.stderr)          # near misses are shown
        self.assertEqual(self.mirror.read_text(), MIRROR)

    def test_end_must_follow_start_in_the_same_turn(self):
        r = self.ctx("cut", "=== set batch (keys 0-1)", "VERSION: 3")
        self.assertEqual(r.returncode, 1)
        self.assertIn("END", r.stderr)
        self.assertEqual(self.mirror.read_text(), MIRROR)

    def test_dollar_takes_the_rest_of_the_turn(self):
        r = self.ctx("cut", "=== set batch (keys 0-1)", "$", "[batch 0 done]")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[[CTX_TURN 1 role=user]]\n[batch 0 done]\n\n[[CTX_TURN 2", self.mirror.read_text())

    def test_sub_replaces_one_exact_text(self):
        r = self.ctx("sub", "(1,3,.)", "(1,3,D)")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("(1,3,D) (1,4,.)", self.mirror.read_text())

    def test_sub_with_a_regex(self):
        r = self.ctx("sub", "-r", r"^VERSION: \d+$", "VERSION: 4")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("\nVERSION: 4\n", self.mirror.read_text())

    def test_sub_refuses_an_ambiguous_text(self):
        r = self.ctx("sub", "SET K", "Q9Q")
        self.assertEqual(r.returncode, 1)
        self.assertIn("occurs 3 times", r.stderr)
        self.assertEqual(self.mirror.read_text(), MIRROR)
        self.assertEqual(self.ctx("sub", "--all", "SET K", "Q9Q").returncode, 0)
        self.assertEqual(self.mirror.read_text().count("Q9Q"), 3)

    def test_find_and_turns_only_read(self):
        r = self.ctx("find", "SET-BATCH 0001")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("[your own command]", r.stdout)
        self.assertIn("turn 4 (user)", r.stdout)
        self.assertIn("[your own command]", self.ctx("find", "--mine", "SET-BATCH 0001").stdout)
        self.assertEqual(self.ctx("find", "ctx offload /x").returncode, 1)
        r = self.ctx("turns")
        self.assertIn("4 turns", r.stdout)
        self.assertEqual(self.mirror.read_text(), MIRROR)

    def test_a_block_is_found_in_its_message_not_in_an_output_that_quotes_it(self):
        # An earlier failed command left an error that quotes the sentinel lines.
        quoted = ("\n\n[[CTX_TURN 5 role=tool]]\nctx: START not found: '<<<SET-BATCH 0001'\n"
                  "Lines that contain 'SET-BATCH':\n  turn 4 (user): <<<SET-BATCH 0001#bb BEGIN>>>\n"
                  "  turn 4 (user): <<<SET-BATCH 0001#bb END>>>\n\n"
                  "[[CTX_TURN 6 role=tool]]\ngrep says: <<<SET-BATCH 0000#aa BEGIN>>> x END>>>\n")
        self.mirror.write_text(MIRROR.rstrip("\n") + quoted)
        r = self.ctx("cut", "<<<SET-BATCH 0000", "END>>>")
        self.assertIn("from turn 1 (user)", r.stdout)       # not the grep output in turn 6
        text = self.mirror.read_text()
        self.assertNotIn("SET K0 = alpha", text)
        self.assertIn("grep says: <<<SET-BATCH 0000#aa BEGIN>>>", text)
        # ctx's own reply (turn 5) is never matched, even when nothing else holds the text.
        self.ctx("cut", "<<<SET-BATCH 0001", "END>>>")
        r = self.ctx("cut", "<<<SET-BATCH 0001", "END>>>")
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("ctx: START not found: '<<<SET-BATCH 0001'", self.mirror.read_text())

    def test_all_takes_every_block(self):
        dest = self.dir / "kv.txt"
        r = self.ctx("offload", "--all", str(dest), "<<<SET-BATCH", "END>>>", "[on disk]")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("moved 2 blocks", r.stdout)
        saved = dest.read_text()
        self.assertLess(saved.index("SET K0 = alpha"), saved.index("SET K2 = gamma"))
        text = self.mirror.read_text()
        self.assertEqual(text.count("[on disk]"), 2)
        self.assertNotIn("SET K", text.replace("ctx offload /x '<<<SET-BATCH 0001'", ""))
        self.assertEqual(self.ctx("cut", "--all", "<<<SET-BATCH", "END>>>").returncode, 1)

    def test_all_leaves_command_outputs_alone_when_a_message_holds_a_block(self):
        quoted = ("\n\n[[CTX_TURN 5 role=tool]]\n3:<<<SET-BATCH 0000#aa BEGIN>>>\n58:<<<SET-BATCH 0000#aa END>>>\n")
        self.mirror.write_text(MIRROR.rstrip("\n") + quoted)
        r = self.ctx("cut", "--all", "<<<SET-BATCH", "END>>>")
        self.assertIn("cut 2 blocks", r.stdout)
        self.assertNotIn("(tool)", r.stdout)
        self.assertIn("3:<<<SET-BATCH 0000#aa BEGIN>>>", self.mirror.read_text())

    def test_task_refuses_to_pour_the_task_text_into_the_context(self):
        (self.dir / "LIVE_CTX_TASK.txt").write_text("intro 20 tokens\n" + "x" * 9000 + "\nend\n")
        r = self.ctx("task", "20", "$")
        self.assertEqual(r.returncode, 1)
        self.assertIn("at most", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_carriage_returns_elsewhere_survive_an_edit(self):
        with open(self.mirror, "w", newline="") as fh:
            fh.write(MIRROR + "\n[[CTX_TURN 5 role=tool]]\nHTTP/1.1 200 OK\r\nServer: x\r\n")
        r = self.ctx("cut", "<<<SET-BATCH 0000", "END>>>")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.mirror, newline="") as fh:
            self.assertIn("HTTP/1.1 200 OK\r\nServer: x\r\n", fh.read())

    def test_an_edit_says_nothing_about_other_turns(self):
        big = "\n\n[[CTX_TURN 5 role=user]]\n" + "x" * 9000 + "\n"
        self.mirror.write_text(MIRROR + big)
        r = self.ctx("cut", "<<<SET-BATCH 0000", "END>>>")
        self.assertEqual(r.stdout.count("\n"), 1, r.stdout)

    def test_text_that_arrives_twice_is_stored_twice(self):
        # The same lines delivered in two messages are two deliveries: both are kept.
        dest = self.dir / "kv.txt"
        twice = MIRROR + "\n[[CTX_TURN 5 role=user]]\n<<<SET-BATCH 0000#aa BEGIN>>>\nSET K0 = alpha\nSET K1 = beta\n<<<SET-BATCH 0000#aa END>>>\n"
        self.mirror.write_text(twice)
        self.assertEqual(self.ctx("offload", str(dest), "<<<SET-BATCH 0000", "END>>>").returncode, 0)
        self.assertEqual(self.ctx("offload", str(dest), "<<<SET-BATCH 0000", "END>>>").returncode, 0)
        self.assertEqual(dest.read_text().count("SET K0 = alpha"), 2)
        self.assertNotIn("SET K0 = alpha", self.mirror.read_text())

    def test_task_prints_a_region_of_the_pinned_text(self):
        (self.dir / "LIVE_CTX_TASK.txt").write_text(
            "Example:\nBEGIN\nVERSION: <n>\nEND\n\nYours:\nBEGIN\nVERSION: 0\n(1,1,.)\nEND\nmore\n")
        r = self.ctx("task", "VERSION: 0", "END")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "VERSION: 0\n(1,1,.)\nEND\n")
        self.assertEqual(self.ctx("task", "VERSION: 7", "END").returncode, 1)
        self.assertEqual(self.mirror.read_text(), MIRROR)

    def test_edit_calls_are_recognised_in_a_command(self):
        for cmd in ("ctx cut 'a' 'b' && echo READY", "x; ctx offload f a b",
                    "/tmp/.live_ctx/bin/ctx sub a b"):
            self.assertTrue(_CTX_TOOL_EDIT_RE.search(cmd), cmd)
        for cmd in ("ctx find a", "ctx turns", "echo ctxcut", "grep ctx sub"):
            self.assertFalse(_CTX_TOOL_EDIT_RE.search(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
