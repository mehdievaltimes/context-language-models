# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""The ``ctx`` command end to end: installed by ``ContextEnv`` in a local directory that
stands in for the sandbox, run through ``ContextEnv.step`` the way a model's command is.

    PYTHONPATH=clm python -m unittest discover -s clm/tests -v
"""

import tempfile
import types
import unittest
from copy import deepcopy
from pathlib import Path

from clm_harness.context_env.env import ContextEnv
from clm_harness.context_env.paths import Paths
from clm_harness.context_utils.context_string import for_model
from clm_harness.utils.budget import BudgetController

from test_context_env import MIRROR, _Sandbox, _call, _result

BLOCK = "<<<BLOCK 0001 START>>>\njunk one\njunk two\n<<<BLOCK 0001 END>>>"


class CtxThroughTheStepTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.box = _Sandbox(self._tmp.name)
        paths = Paths(types.SimpleNamespace(
            _CTX_DIR="live_ctx", _CTX_FILE=MIRROR, _STATE_DIR="state"))
        self.env = ContextEnv(paths=paths, budget=BudgetController(32768, nudge_ratios=[]),
                              persistent_bash=False, context_budget_tokens=32768)
        self.env.ctx_tool = True
        await self.env.setup_dirs(self.box)
        self.prefix = [
            {"role": "system", "content": "SYSTEM_SENTINEL"},
            {"role": "user", "content": "TASK_SENTINEL"},
        ]
        self.messages = self.prefix + [
            _call("c1", "echo hello"), _result("c1", "hello"),
            {"role": "user", "content": f"=== piece 1 ===\nKEEP ME\n{BLOCK}"},
        ]

    async def asyncTearDown(self):
        self.env.host_mirror.unlink(missing_ok=True)
        self._tmp.cleanup()

    async def step(self, command):
        return await self.env.step(command, self.messages, environment=self.box,
                                   pending=_call("pending", command))

    async def test_the_command_is_installed_inside_the_context_directory_only(self):
        self.assertTrue(self.env.ctx_tool)
        self.assertTrue((Path(self._tmp.name) / "live_ctx" / "bin" / "ctx").is_file())

    async def test_a_cut_reaches_the_conversation(self):
        obs = await self.step("ctx cut '<<<BLOCK' 'END>>>' '[gone]'")
        self.assertTrue(obs.ctx_changed, obs.stdout_block + obs.notes)
        self.assertTrue(obs.touched_ctx)
        self.assertIn("ctx: cut 4 line(s)", obs.stdout_block)
        self.assertIn("edit applied", obs.notes)
        # Only the message that held the block changed; the call and its result are intact.
        self.assertEqual(for_model(self.messages)[:4], self.prefix + [
            _call("c1", "echo hello"), _result("c1", "hello")])
        self.assertEqual(self.messages[4]["content"], "=== piece 1 ===\nKEEP ME\n[gone]")

    async def test_a_chain_that_fails_later_changes_nothing(self):
        before = deepcopy(self.messages)
        obs = await self.step("ctx cut '<<<BLOCK' 'END>>>' && ctx cut 'NO SUCH TEXT' 'X'")
        self.assertFalse(obs.ctx_changed)
        self.assertIn("edit NOT applied", obs.notes)
        self.assertEqual(self.messages, before)

    async def test_a_missing_anchor_is_reported_as_no_change(self):
        before = deepcopy(self.messages)
        obs = await self.step("ctx cut 'NO SUCH TEXT' 'X'")
        self.assertFalse(obs.ctx_changed)
        self.assertTrue(obs.touched_ctx)
        self.assertIn("START not found", obs.stdout_block)
        self.assertIn("NO change", obs.notes)
        self.assertEqual(self.messages, before)

    async def test_looking_at_the_context_is_not_an_edit(self):
        obs = await self.step("ctx find 'KEEP ME'")
        self.assertFalse(obs.ctx_changed)
        self.assertFalse(obs.touched_ctx)
        self.assertEqual(obs.notes, "")
        self.assertIn("turn 3 (user)", obs.stdout_block)

    async def test_a_retried_offload_never_loses_the_block(self):
        # The first attempt fails after ctx has run, so the harness discards the edit...
        obs = await self.step("ctx offload out/blocks.txt '<<<BLOCK' 'END>>>' && false")
        self.assertFalse(obs.ctx_changed)
        self.assertIn("junk one", self.messages[4]["content"])
        # ...and the model sends it again. The block is then on disk (twice, which is
        # the safe way round) and out of the context.
        obs = await self.step("ctx offload out/blocks.txt '<<<BLOCK' 'END>>>'")
        self.assertTrue(obs.ctx_changed, obs.stdout_block + obs.notes)
        saved = (Path(self._tmp.name) / "out" / "blocks.txt").read_text()
        self.assertGreaterEqual(saved.count("junk one"), 1)
        self.assertNotIn("junk one", self.messages[4]["content"])

if __name__ == "__main__":
    unittest.main()
