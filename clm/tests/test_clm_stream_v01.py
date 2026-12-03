# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""``ClmStreamV01``: the snapshots ``ClmAgent`` takes reach ContextBench's recorder.

Needs Harbor, litellm and ContextBench v0.1 (``contextbench.tokens.SnapshotLog``); the
tests are skipped where any of them is missing. To run them against a v0.1 checkout
while the paper release is the installed one, put the checkout on the path:

    PYTHONPATH=clm:tools/ContextBench-v0.1 python -m unittest clm/tests/test_clm_stream_v01.py
"""

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

RECORDER_DIR = Path(__file__).resolve().parents[1] / "clm_contextbench" / "v01"

try:
    sys.path.insert(0, str(RECORDER_DIR))
    import clm_stream_v01
    from contextbench.graders.base import InvalidRun, check_budget, read_harness_snapshots
    from contextbench.tokens import SnapshotLog, SnapshotWriteError, harness_dir_for
    SKIP = None
except Exception as exc:  # Harbor, litellm or ContextBench v0.1 is not importable here
    SKIP = f"needs Harbor, litellm and ContextBench v0.1: {type(exc).__name__}: {exc}"
finally:
    if str(RECORDER_DIR) in sys.path:
        sys.path.remove(str(RECORDER_DIR))


def _messages(n_words: int = 5) -> list:
    return [{"role": "system", "content": "s"},
            {"role": "user", "content": "SET k = v"},
            {"role": "assistant", "content": "", "reasoning_content": "think",
             "tool_calls": [{"id": "c1", "type": "function", "function": {
                 "name": "bash", "arguments": json.dumps({"command": "echo hi"})}}]},
            {"role": "tool", "tool_call_id": "c1", "content": "word " * n_words}]


@unittest.skipIf(SKIP, SKIP)
class RecorderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs_dir = Path(self.tmp.name) / "agent"
        self.logs_dir.mkdir()

    def agent(self, *, set_up: bool = True, terminated_by: str = "stream_exhausted"):
        """A ``ClmStreamV01`` with only what ``_snap`` and ``cb_finish`` touch."""
        a = clm_stream_v01.ClmStreamV01.__new__(clm_stream_v01.ClmStreamV01)
        a.logs_dir = self.logs_dir
        a._snap_step = 0
        a.cb_budget, a.cb_reserve = 32768, 2048
        if set_up:  # what cb_setup leaves behind
            a.cb_snapshots = SnapshotLog(harness_dir_for(self.logs_dir))
            a.cb_source = types.SimpleNamespace(
                n_delivered=3, n_total=3, done=True, terminated_by=terminated_by,
                write=lambda: None)
        return a

    def manifest(self) -> list:
        path = harness_dir_for(self.logs_dir) / "snapshot_manifest.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_kinds_are_recorded_and_the_run_is_gradable(self):
        a = self.agent()
        for kind in ("agent", "agent", "turn", "agent", "final"):
            a._snap(_messages(), kind)
        a.cb_finish(None)

        lines = self.manifest()
        self.assertEqual([ln["kind"] for ln in lines if "file" in ln],
                         ["sent", "sent", "turn", "sent", "final"])
        self.assertTrue(lines[-1]["closed"])
        self.assertEqual(lines[-1]["n_snapshots"], 5)
        self.assertIsNone(lines[-1]["failed"])
        self.assertEqual(lines[-1]["terminated_by"], "stream_exhausted")

        source = read_harness_snapshots(harness_dir_for(self.logs_dir))
        self.assertEqual(source.n_snapshots, 5)
        self.assertEqual(source.frames[0], _messages())
        info = check_budget(source, 32768, 2048)   # raises InvalidRun on any breach
        self.assertEqual(info["n_snapshots_over_budget"], 0.0)

    def test_the_harness_own_snapshots_are_still_written(self):
        a = self.agent()
        a._snap(_messages(), "agent")
        own = json.loads((self.logs_dir / "context_snapshots" / "turn-0000.json").read_text())
        self.assertEqual(own["kind"], "agent")
        self.assertEqual(a._snap_step, 1)

    def test_only_sent_contexts_count_against_the_budget(self):
        big = _messages(40000)                      # well over 32,768 tokens
        a = self.agent()
        a._snap(_messages(), "agent")
        a._snap(big, "turn")                        # before turns are moved to disk
        a._snap(_messages(), "agent")
        a.cb_finish(None)
        check_budget(read_harness_snapshots(harness_dir_for(self.logs_dir)), 32768, 2048)

        self.tmp.cleanup()
        self.logs_dir.mkdir(parents=True)
        b = self.agent()
        b._snap(big, "agent")                       # a context that was sent
        b._snap(_messages(), "agent")
        b.cb_finish(None)
        with self.assertRaises(InvalidRun):
            check_budget(read_harness_snapshots(harness_dir_for(self.logs_dir)), 32768, 2048)

    def test_nothing_is_recorded_before_setup(self):
        a = self.agent(set_up=False)
        a._snap(_messages(), "agent")               # must not raise
        self.assertFalse(harness_dir_for(self.logs_dir).exists())

    def test_a_failed_write_stops_the_run_but_not_its_last_snapshot(self):
        a = self.agent()
        with mock.patch.object(a.cb_snapshots, "record", side_effect=SnapshotWriteError("x")):
            with self.assertRaises(SnapshotWriteError):
                a._snap(_messages(), "agent")
            with self.assertLogs(clm_stream_v01.logger, level="ERROR"):
                a._snap(_messages(), "final")       # ClmAgent's own logs still get written


if __name__ == "__main__":
    unittest.main()
