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

    def test_a_turn_that_holds_the_models_text_is_kept(self):
        # A later edit folded a summary into the old editing turn's result.
        kept = dict(result(1, "[edit applied]\n\nSUMMARY: parser.py:142 drops quoted commas"),
                    _clm_edited=True)
        msgs = PREFIX + [call(1), kept, call(2), result(2)]
        ids = ["c1", "c2"]
        self.assertEqual(drop_spent_edit_turns(msgs, ids, keep=1, protect=2), 0)
        self.assertIn("SUMMARY", msgs[3]["content"])
        # The same when the text was merged into the call itself.
        merged = dict(call(1), content="KEY-INSIGHT: answer is 42", _clm_edited=True)
        msgs = PREFIX + [merged, result(1), call(2), result(2)]
        self.assertEqual(drop_spent_edit_turns(msgs, ["c1", "c2"], keep=1, protect=2), 0)
        self.assertEqual(len(msgs), 6)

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

    def test_a_message_the_model_has_not_acted_on_stays(self):
        # The model answered the newest message with text and no command; the message
        # is still waiting, so it must not leave although it is the only untouched one.
        needles = dict(user("N" * 100), _clm_edited=True)
        msgs = PREFIX + [call(1), result(1), needles, user("PENDING " + "P" * 300),
                         {"role": "assistant", "content": "I will now cut the filler."},
                         user("(No tool call in your last turn.)")]
        taken = page_out_oldest(msgs, protect=2, count=size, target=50)
        # Only the model's own reply can go; the waiting message and the notes stay.
        self.assertEqual([m["role"] for m in taken], ["assistant"])
        kept = " ".join(str(m.get("content")) for m in msgs)
        self.assertIn("PENDING", kept)
        self.assertIn("N" * 100, kept)

    def test_a_streak_of_replies_without_a_command_can_be_shortened(self):
        def reply(tag):
            return {"role": "assistant", "content": tag + "r" * 200}
        nudge = "(No tool call in your last turn.)"
        msgs = PREFIX + [call(1), result(1), user("ARRIVED " + "A" * 50),
                         reply("1"), user(nudge), reply("2"), user(nudge), reply("3"), user(nudge)]
        taken = page_out_oldest(msgs, protect=2, count=size, target=420)
        # Oldest replies first; the command, its output, the message that arrived and
        # the nudges all stay.
        self.assertEqual([m["content"][:1] for m in taken], ["1", "2"])
        self.assertEqual([m.get("role") for m in msgs[2:]],
                         ["assistant", "tool", "user", "user", "user", "assistant", "user"])
        self.assertIn("ARRIVED", msgs[4]["content"])

    def test_rewritten_turns_leave_only_as_far_as_fitting_needs(self):
        notes = [dict(user(f"{i}" * 100), _clm_edited=True) for i in range(6)]
        msgs = PREFIX + notes + [call(1), result(1), user("X" * 200)]
        # 807 characters; "well under" would be 300, but fitting only needs 650.
        taken = page_out_oldest(msgs, protect=2, count=size, target=300, curated_target=650)
        self.assertEqual([m["content"][:1] for m in taken], ["0", "1"])
        self.assertLessEqual(size(msgs), 650)

    def test_nothing_is_taken_when_it_already_fits(self):
        msgs = PREFIX + [user("A"), call(1), result(1)]
        self.assertEqual(page_out_oldest(msgs, protect=2, count=size, target=10 ** 6), [])


if __name__ == "__main__":
    unittest.main()
