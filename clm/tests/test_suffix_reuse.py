# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Estimate of prefill under Suffix Cache Reuse (flops_metrics.suffix_reuse).

    PYTHONPATH=clm python -m unittest discover -s clm/tests -v
"""

import json
import tempfile
import unittest
from pathlib import Path

from clm_harness.flops_metrics.snapshot_flops import compute_run_flops
from clm_harness.flops_metrics.suffix_reuse import prompt_lines, replay


def block(tag, n_lines, width=20):
    """``n_lines`` distinct lines of ``width`` characters each."""
    return "\n".join(f"{tag}{i:04d}".ljust(width, ".") for i in range(n_lines))


def user(text):
    return {"role": "user", "content": text}


def size(messages):
    """The prompt size at which every line weighs exactly its own length."""
    return sum(max(1, len(line)) for line in prompt_lines(messages))


def run(*prompts, **kwargs):
    return replay([(m, size(m)) for m in prompts], count=len, **kwargs)


HEAD = [{"role": "system", "content": block("sys", 40)}, user(block("task", 40))]   # 1626 tokens


class PromptLinesTests(unittest.TestCase):
    def test_reasoning_is_kept_only_after_the_last_user_message(self):
        first = {"role": "assistant", "content": "", "reasoning_content": "thinking one",
                 "tool_calls": [{"id": "c1", "type": "function",
                                 "function": {"name": "bash", "arguments": '{"command": "ls"}'}}]}
        result = {"role": "tool", "tool_call_id": "c1", "content": "a.txt"}
        within_op = [user("op 0"), first, result]
        self.assertIn("thinking one", prompt_lines(within_op))
        next_op = within_op + [user("op 1")]
        self.assertNotIn("thinking one", prompt_lines(next_op))
        self.assertIn("thinking one", prompt_lines(next_op, drop_earlier_reasoning=False))
        # The call and its result are laid out the same in both, so they can survive.
        self.assertIn('{"arguments": "{\\"command\\": \\"ls\\"}", "name": "bash"}',
                      prompt_lines(next_op))
        self.assertIn("a.txt", prompt_lines(next_op))


class ReplayTests(unittest.TestCase):
    def test_appending_relocates_nothing(self):
        a = HEAD + [user(block("a", 30))]
        b = a + [user(block("b", 30))]
        r = run(a, b)
        self.assertEqual(r["n_calls_changed"], 0)
        self.assertEqual(r["relocated_tokens"], 0)
        self.assertEqual(r["scr_prefill_tokens"], r["prefix_cache_prefill_tokens"])
        self.assertEqual(r["prefix_hit_tokens"], size(a))
        self.assertEqual(r["scr_attn_pairs"], r["prefix_cache_attn_pairs"])

    def test_text_after_an_edit_is_relocated_without_its_tail(self):
        kept = block("kept", 30)                                   # 30 lines of 20 = 600 tokens
        a = HEAD + [user(block("gone", 30) + "\n" + kept)]
        b = HEAD + [user("[on disk]\n" + kept)]
        r = run(a, b)
        self.assertEqual(r["n_calls_changed"], 1)
        self.assertEqual(r["n_calls_relocated"], 1)
        # The surviving run is the kept block and the closing line of the message.
        survived = 600 + len("<|im_end|>")
        self.assertEqual(r["relocated_tokens"], survived - 16)
        # prompt = prefix hit + relocated + forwarded, for the run as a whole.
        self.assertEqual(r["prompt_tokens"],
                         r["prefix_hit_tokens"] + r["relocated_tokens"] + r["scr_prefill_tokens"])
        # Only the placeholder and the span's tail are computed in the second call.
        second_call = r["scr_prefill_tokens"] - size(a)
        self.assertEqual(second_call, len("[on disk]") + 16)
        self.assertLess(r["scr_attn_pairs"], r["prefix_cache_attn_pairs"])

    def test_short_survivors_are_computed_again(self):
        a = HEAD + [user(block("gone", 30) + "\n" + block("kept", 2))]     # 40 + 10 tokens survive
        b = HEAD + [user("[on disk]\n" + block("kept", 2))]
        r = run(a, b)
        self.assertEqual(r["n_calls_changed"], 1)
        self.assertEqual(r["relocated_tokens"], 0)

    def test_only_the_longest_spans_are_relocated(self):
        # Eight surviving blocks of growing size, each after a line that changed.
        parts = [(f"old{i}", block(f"keep{i}x", 4 + i)) for i in range(8)]
        a = HEAD + [user("\n".join(f"{sep}\n{body}" for sep, body in parts))]
        b = HEAD + [user("\n".join(f"new{i}\n{body}" for i, (_, body) in enumerate(parts)))]
        r = run(a, b)
        self.assertEqual(r["n_spans_relocated"], 6)
        longest = sorted((20 * (4 + i) for i in range(8)), reverse=True)[:6]
        longest[0] += len("<|im_end|>")          # the last block runs to the end of the message
        self.assertEqual(r["relocated_tokens"], sum(longest) - 6 * 16)
        everything = run(a, b, max_spans=99)
        self.assertEqual(everything["n_spans_relocated"], 8)

    def test_nothing_is_relocated_without_a_long_shared_prefix(self):
        kept = block("kept", 30)
        short_head = [{"role": "system", "content": "S"}, user("T")]
        a = short_head + [user(block("gone", 30) + "\n" + kept)]
        b = short_head + [user("[on disk]\n" + kept)]
        r = run(a, b)
        self.assertEqual(r["n_calls_changed"], 1)
        self.assertEqual(r["relocated_tokens"], 0)
        self.assertGreater(run(a, b, min_shared_prefix_tokens=0)["relocated_tokens"], 0)

    def test_a_prefix_cached_by_an_older_call_is_not_counted_twice(self):
        kept = block("kept", 30)
        first = HEAD + [user("[on disk]\n" + kept)]
        detour = HEAD + [user(block("gone", 30) + "\n" + kept)]
        r = run(first, detour, first)      # the third prompt is the first one again
        self.assertEqual(r["n_calls_changed"], 2)
        # The third call is a full prefix hit, so nothing is left to relocate for it;
        # the second call relocates the kept block.
        self.assertEqual(r["n_calls_relocated"], 1)
        self.assertEqual(r["prefix_hit_tokens"],
                         size(HEAD) + len("<|im_start|>user") + size(first))


class RecordTests(unittest.TestCase):
    def test_flops_record_has_the_estimate(self):
        kept = block("kept", 30)
        prompts = [HEAD + [user(block("gone", 30) + "\n" + kept)],
                   HEAD + [user("[on disk]\n" + kept)]]
        with tempfile.TemporaryDirectory() as tmp:
            snaps = Path(tmp) / "context_snapshots"
            snaps.mkdir()
            for i, messages in enumerate(prompts):
                (snaps / f"turn-{i:04d}.json").write_text(json.dumps({
                    "kind": "agent", "messages": messages,
                    # Large enough for the shared head to pass the 1024-token rule.
                    "usage": {"prompt_tokens": 4000, "completion_tokens": 10}}))
            record = compute_run_flops(tmp, model_key="9b")
        est = record["suffix_cache_reuse"]
        self.assertNotIn("error", est)
        self.assertEqual(est["n_calls_relocated"], 1)
        self.assertEqual(est["prefix_cache_prefill_tokens"] - est["relocated_tokens"],
                         est["scr_prefill_tokens"])
        self.assertLess(est["scr_flops"], est["prefix_cache_flops"])
        self.assertLess(est["prefix_cache_flops"], record["naive_flops"])
        self.assertEqual(est["scr_vs_prefix_cache"],
                         round(est["scr_flops"] / est["prefix_cache_flops"], 4))
        # Without a model size the token counts are there and the FLOPs are not.
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "context_snapshots").mkdir()
            self.assertIsNone(compute_run_flops(tmp)["suffix_cache_reuse"]["scr_flops"])


if __name__ == "__main__":
    unittest.main()
