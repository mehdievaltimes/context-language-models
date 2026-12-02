"""ClmAgent's overflow page-out, with a fake sandbox. Skipped where Harbor is absent."""

import asyncio
import tempfile
import unittest
from pathlib import Path

try:
    from clm_harness.clm_agent.harness import ClmAgent
except Exception:  # noqa: BLE001 - Harbor / litellm not installed
    ClmAgent = None


class _Box:
    def __init__(self):
        self.files = {}

    async def upload_file(self, src, dst):
        self.files[dst] = Path(src).read_text()


def _call(i):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": f"c{i}", "type": "function",
                            "function": {"name": "bash", "arguments": '{"command": "x"}'}}]}


@unittest.skipIf(ClmAgent is None, "needs harbor and litellm")
class OverflowTests(unittest.TestCase):
    def agent(self, **kw):
        return ClmAgent(logs_dir=Path(tempfile.mkdtemp()), model_name="openai/x",
                        context_budget_tokens=3000, context_budget_reserve_tokens=1000,
                        cost_metric="usd", **kw)

    def test_oldest_turns_move_to_a_file_and_the_run_goes_on(self):
        agent = self.agent(overflow_policy="archive")
        box = _Box()
        words = " ".join(f"w{i}" for i in range(400))            # ~800 tokens
        messages = [
            {"role": "system", "content": "sys"}, {"role": "user", "content": "task"},
            {"role": "user", "content": "FIRST " + words},
            _call(1), {"role": "tool", "tool_call_id": "c1", "content": "OUT1 " + words},
            {"role": "user", "content": "SECOND " + words},
            _call(2), {"role": "tool", "tool_call_id": "c2", "content": "ok"},
            {"role": "user", "content": "NEWEST " + words},
        ]
        self.assertGreater(agent._budget.count(messages), agent._budget.strict_target)
        asyncio.run(agent._page_out(messages, box))

        self.assertLessEqual(agent._budget.count(messages), agent._budget.strict_target)
        # A pinned note sits right after the task and names the file.
        self.assertEqual(agent._protect, 3)
        note = messages[2]["content"]
        self.assertIn("overflow-0001.txt", note)
        (path, saved), = box.files.items()
        self.assertTrue(path.endswith("/archive/overflow-0001.txt"))
        # The model's own output went first, then the oldest message; the turn in
        # progress and the message that has just arrived are still in the context.
        self.assertIn("OUT1 w0", saved)
        self.assertIn("FIRST w0", saved)
        kept = " ".join(str(m.get("content")) for m in messages)
        self.assertIn("NEWEST w0", kept)
        self.assertEqual(messages[-3]["tool_calls"][0]["id"], "c2")
        self.assertEqual(agent._budget.evaluate(messages).action, "continue")
        self.assertEqual((agent.n_overflow_pageouts, agent.n_turns_paged_out > 0), (1, True))

        # A second overflow updates the same note instead of adding another.
        messages += [_call(3), {"role": "tool", "tool_call_id": "c3", "content": "X " + words},
                     {"role": "user", "content": "LATER " + words}]
        asyncio.run(agent._page_out(messages, box))
        self.assertEqual(agent._protect, 3)
        self.assertIn("overflow-0002.txt", messages[2]["content"])
        self.assertEqual(sum("CONTEXT OVERFLOW" in str(m.get("content")) for m in messages), 1)

    def test_off_by_default(self):
        agent = self.agent()
        self.assertEqual(agent.overflow_policy, "stop")
        self.assertIsNone(agent.keep_edit_turns)
        self.assertFalse(agent.ctx_tool)


if __name__ == "__main__":
    unittest.main()
