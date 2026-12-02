# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""FLOPs of a run from its saved context snapshots (flops_metrics.snapshot_flops).

    PYTHONPATH=clm python -m unittest discover -s clm/tests -v
"""

import io
import json
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from clm_harness.flops_metrics import N_BODY_PARAMS
from clm_harness.flops_metrics.kv_cache_flops import ATTN_GEOMETRY
from clm_harness.flops_metrics.snapshot_flops import (
    call_usage,
    compute_run_flops,
    main,
    write_run_flops,
)

SYS = {"role": "system", "content": "S" * 400}
TASK = {"role": "user", "content": "T" * 400}


def msg(role, text):
    return {"role": role, "content": text}


class SnapshotFlopsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.logs = Path(self._tmp.name) / "agent"
        (self.logs / "context_snapshots").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def snap(self, n, messages, kind="agent", usage=None, **extra):
        payload = {"step": n, "tokens": sum(len(m["content"]) for m in messages) // 4,
                   "kind": kind, **extra, "messages": messages}
        if usage is not None:
            payload["usage"] = usage
        (self.logs / "context_snapshots" / f"turn-{n:04d}.json").write_text(json.dumps(payload))

    def test_the_servers_cached_tokens_are_used_when_every_call_has_them(self):
        self.snap(0, [SYS, TASK], usage={"prompt_tokens": 1000, "cached_tokens": 0, "completion_tokens": 10})
        self.snap(1, [SYS, TASK, msg("user", "x")], usage={"prompt_tokens": 1200, "cached_tokens": 1000, "completion_tokens": 20})
        r = compute_run_flops(self.logs, model_key="9b")
        self.assertEqual(r["prefill_source"], "server_usage_cached")
        self.assertEqual((r["n_llm_calls"], r["naive_prefill_tokens"], r["cache_aware_prefill_tokens"],
                          r["completion_tokens"]), (2, 2200, 1200, 30))
        n_body, (layers, hidden) = N_BODY_PARAMS["9b"], ATTN_GEOMETRY["9b"]
        self.assertAlmostEqual(r["cache_aware_flops_linear"], 2 * n_body * (1200 + 30))
        self.assertAlmostEqual(r["naive_flops_linear"], 2 * n_body * (2200 + 30))
        # attention: only new query rows are recomputed, plus the decode term
        pairs = (1000 ** 2 - 0) / 2 + (1200 ** 2 - 1000 ** 2) / 2
        decode = (30 / 2) * 2200 + 30 ** 2 / (2 * 2)
        self.assertAlmostEqual(r["cache_aware_attn_flops"], 4 * layers * hidden * (pairs + decode))
        self.assertAlmostEqual(r["cache_aware_flops"],
                               r["cache_aware_flops_linear"] + r["cache_aware_attn_flops"])
        self.assertTrue(r["includes_attention"])

    def test_appending_is_cached_and_an_early_edit_is_prefilled_again(self):
        usage = lambda p: {"prompt_tokens": p, "cached_tokens": None, "completion_tokens": 5}
        a, b, c = msg("user", "A" * 400), msg("user", "B" * 400), msg("user", "C" * 400)
        self.snap(0, [SYS, TASK, a], usage=usage(300))
        self.snap(1, [SYS, TASK, a, b], usage=usage(400))                    # append: 3 of 4 cached
        self.snap(2, [SYS, TASK, msg("user", "[moved]" + "x" * 393), b, c], usage=usage(500))  # edit: 2 of 5
        r = compute_run_flops(self.logs)
        self.assertEqual(r["prefill_source"], "snapshot_usage+message_prefix_replay")
        self.assertEqual(r["naive_prefill_tokens"], 1200)
        self.assertEqual(r["cache_aware_prefill_tokens"], 300 + 100 + 300)
        self.assertEqual(r["n_reprefill_turns"], 1)
        self.assertIsNone(r["cache_aware_flops"])          # no model size given
        self.assertEqual(r["peak_prompt_tokens"], 500)

    def test_only_agent_snapshots_are_model_calls(self):
        usage = {"prompt_tokens": 100, "cached_tokens": 0, "completion_tokens": 1}
        self.snap(0, [SYS, TASK], usage=usage)
        self.snap(1, [SYS, TASK, msg("user", "overflowing")], kind="turn")
        self.snap(2, [SYS, TASK], usage=usage)
        self.snap(3, [SYS, TASK], kind="final")
        self.assertEqual(compute_run_flops(self.logs)["n_llm_calls"], 2)

    def test_older_runs_take_usage_from_the_exported_trajectory(self):
        self.snap(0, [SYS, TASK])
        self.snap(1, [SYS, TASK, msg("user", "x" * 100)])
        steps = [{"source": "agent", "metrics": {"prompt_tokens": 900, "completion_tokens": 7}},
                 {"source": "user"},
                 {"source": "agent", "metrics": {"prompt_tokens": 1000, "completion_tokens": 3}}]
        (self.logs / "trajectory.ctx.json").write_text(json.dumps({"segments": [{"steps": steps}]}))
        r = compute_run_flops(self.logs, n_body=1e9)
        self.assertEqual(r["prefill_source"], "trajectory_step_metrics+message_prefix_replay")
        self.assertEqual((r["naive_prefill_tokens"], r["completion_tokens"]), (1900, 10))
        self.assertFalse(r["includes_attention"])          # a bare size has no geometry
        self.assertAlmostEqual(r["naive_flops"], 2 * 1e9 * (1900 + 10))

    def test_without_any_usage_the_recorded_counts_are_used(self):
        self.snap(0, [SYS, TASK], sent_tokens=250)
        (self.logs / "usage.json").write_text(json.dumps({"completion_tokens": 40}))
        r = compute_run_flops(self.logs)
        self.assertEqual(r["prefill_source"], "recorded_token_counts+message_prefix_replay")
        self.assertEqual((r["naive_prefill_tokens"], r["completion_tokens"], r["generation_source"]),
                         (250, 40, "usage_total"))

    def test_write_and_command_line(self):
        self.snap(0, [SYS, TASK], usage={"prompt_tokens": 1000, "cached_tokens": 0, "completion_tokens": 10})
        saved = write_run_flops(self.logs, model_key="9b")
        self.assertEqual(json.loads((self.logs / "flops.json").read_text()), saved)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--model-key", "9b", str(self.logs.parent)]), 0)
        self.assertIn("TOTAL", out.getvalue())
        self.assertIn(self.logs.parent.name, out.getvalue())

    def test_usage_of_a_reply(self):
        details = types.SimpleNamespace(cached_tokens=640)
        reply = types.SimpleNamespace(usage=types.SimpleNamespace(
            prompt_tokens=900, completion_tokens=12, prompt_tokens_details=details))
        self.assertEqual(call_usage(reply),
                         {"prompt_tokens": 900, "cached_tokens": 640, "completion_tokens": 12})
        self.assertEqual(call_usage({"usage": {"prompt_tokens": 5, "completion_tokens": 1}}),
                         {"prompt_tokens": 5, "cached_tokens": None, "completion_tokens": 1})
        self.assertEqual(call_usage(types.SimpleNamespace(usage=None)),
                         {"prompt_tokens": None, "cached_tokens": None, "completion_tokens": None})


if __name__ == "__main__":
    unittest.main()
