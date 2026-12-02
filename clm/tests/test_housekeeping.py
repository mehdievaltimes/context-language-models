"""Housekeeping rules: spent edit turns and overflow page-out."""

import unittest

from clm_harness.context_utils.housekeeping import (
    drop_old_reasoning,
    drop_spent_edit_turns,
    page_out_oldest,
    unit_len,
)


def call(i, cmd="x"):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": f"c{i}", "type": "function",
                            "function": {"name": "bash", "arguments": '{"command": "%s"}' % cmd}}]}


def result(i, text="ok"):
    return {"role": "tool", "tool_call_id": f"c{i}", "content": text}


def user(text):
    return {"role": "user", "content": text}


PREFIX = [{"role": "system", "content": "sys"}, user("task")]


def size(messages):
    return sum(len(m.get("content") or "") for m in messages)


class SpentEditTurnTests(unittest.TestCase):
    def test_keeps_only_the_newest_edit_turn(self):
        msgs = PREFIX + [user("op0"), call(1), result(1), user("op1"),
                         call(2), result(2), user("op2"), call(3), result(3), user("op3")]
        ids = ["c1", "c2", "c3"]
        removed = drop_spent_edit_turns(msgs, ids, keep=1, protect=2)
        self.assertEqual(removed, 4)
        self.assertEqual(ids, ["c3"])
        self.assertEqual([m.get("content") or m["tool_calls"][0]["id"] for m in msgs[2:]],
                         ["op0", "op1", "op2", "c3", "ok", "op3"])

    def test_turns_that_are_not_edits_stay(self):
        msgs = PREFIX + [call(1), result(1), call(2), result(2), call(3), result(3)]
        ids = ["c1", "c3"]            # c2 answered a question; it was not an edit
        drop_spent_edit_turns(msgs, ids, keep=1, protect=2)
        self.assertEqual([m["tool_calls"][0]["id"] for m in msgs if m.get("tool_calls")],
                         ["c2", "c3"])

    def test_a_turn_the_model_rewrote_is_left_alone(self):
        flattened = {"role": "assistant", "content": 'bash {"command": "edit"}'}
        msgs = PREFIX + [flattened, user("note"), call(2), result(2)]
        ids = ["c1", "c2"]
        self.assertEqual(drop_spent_edit_turns(msgs, ids, keep=1, protect=2), 0)
        self.assertEqual(len(msgs), 6)
        self.assertEqual(ids, ["c2"])

    def test_nothing_happens_within_the_keep_window(self):
        msgs = PREFIX + [call(1), result(1)]
        ids = ["c1"]
        self.assertEqual(drop_spent_edit_turns(msgs, ids, keep=1, protect=2), 0)
        self.assertEqual(ids, ["c1"])

    def test_the_protected_prefix_is_never_touched(self):
        msgs = [PREFIX[0], PREFIX[1], call(1), result(1), call(2), result(2)]
        drop_spent_edit_turns(msgs, ["c1", "c2"], keep=0, protect=4)
        self.assertEqual(len(msgs), 4)


class ReasoningTests(unittest.TestCase):
    def test_only_the_newest_turn_keeps_its_reasoning(self):
        a, b, c = (dict(call(i), reasoning_content=f"thinking {i}") for i in (1, 2, 3))
        msgs = PREFIX + [a, result(1), b, result(2), user("op"), c, result(3)]
        removed = drop_old_reasoning(msgs, keep=1, protect=2)
        self.assertEqual(removed, len("thinking 1") + len("thinking 2"))
        self.assertEqual([m.get("reasoning_content") for m in msgs if m["role"] == "assistant"],
                         [None, None, "thinking 3"])
        self.assertEqual(drop_old_reasoning(msgs, keep=1, protect=2), 0)


class PageOutTests(unittest.TestCase):
    def test_own_turns_go_before_user_messages(self):
        msgs = PREFIX + [user("A" * 100), call(1), result(1, "B" * 100), user("C" * 100),
                         call(2), result(2, "D" * 100), user("E" * 100)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=410)
        self.assertEqual([m.get("tool_call_id") or (m.get("tool_calls") or [{}])[0].get("id")
                          for m in taken], ["c1", "c1"])
        self.assertEqual([m.get("content", "")[:1] for m in msgs[2:]], ["A", "C", "", "D", "E"])

    def test_then_the_oldest_user_messages(self):
        msgs = PREFIX + [user("A" * 100), call(1), result(1, "B" * 100), user("C" * 100),
                         call(2), result(2, "D" * 100), user("E" * 100)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=220)
        # Returned in the order they were in the conversation.
        self.assertEqual([(m.get("content") or "")[:1] for m in taken], ["A", "", "B", "C"])
        self.assertEqual([(m.get("content") or "")[:1] for m in msgs[2:]], ["", "D", "E"])

    def test_the_turn_in_progress_always_stays(self):
        msgs = PREFIX + [user("A" * 10), call(1), result(1, "B" * 500), user("C" * 500)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=50)
        self.assertEqual([(m.get("content") or "")[:1] for m in taken], ["A"])
        self.assertEqual(len(msgs), 5)           # prefix, call, result, newest message

    def test_a_call_leaves_with_its_result(self):
        msgs = PREFIX + [call(1), result(1, "B" * 100), call(2), result(2)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=10)
        self.assertEqual(len(taken), 2)
        self.assertEqual(unit_len(msgs, 2), 2)
        self.assertEqual(msgs[2]["tool_calls"][0]["id"], "c2")

    def test_text_the_model_rewrote_goes_last(self):
        board = dict(result(1, "B" * 100), _clm_edited=True)
        notes = dict(user("N" * 100), _clm_edited=True)
        msgs = PREFIX + [call(1), board, notes, user("C" * 100), call(2),
                         result(2, "D" * 100), user("E" * 100), call(3), result(3)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=250)
        # The untouched command output and the untouched message leave; the board and
        # the notes the model wrote stay although they are older.
        self.assertEqual([(m.get("content") or "")[:1] for m in taken], ["C", "", "D", "E"])
        self.assertEqual([(m.get("content") or "")[:1] for m in msgs[2:]], ["", "B", "N", "", "o"])
        taken = page_out_oldest(msgs, protect=2, count=size, target=120)
        self.assertEqual([(m.get("content") or "")[:1] for m in taken], ["", "B"])

    def test_nothing_is_taken_when_it_already_fits(self):
        msgs = PREFIX + [user("A"), call(1), result(1)]
        self.assertEqual(page_out_oldest(msgs, protect=2, count=size, target=10 ** 6), [])


if __name__ == "__main__":
    unittest.main()
