"""The memory check: which task data an edit removes, and whether a file holds it."""

import unittest

from ctxvc.custody import Custody, blocked_note, hint_note, manifest_note, receipt_note

BATCH = """<<<SET-BATCH 0000#672e4e8b BEGIN -- offload this whole block this turn>>>
SET K00000 = onyx kindle mistral #049e50aa
SET K00001 = ember fathom meadow #06024fe6
SET K00002 = lattice russet garnet #11aa22bb
<<<SET-BATCH 0000#672e4e8b END>>>"""

CTX = f"[[CTX_TURN 1 role=user]]\n{BATCH}\n\n[[CTX_TURN 2 role=assistant]]\nI will store it.\n"
CUT = "[[CTX_TURN 1 role=user]]\n[batch 0000 offloaded]\n"


def blobs(**files):
    return {path: path for path in files}, files.__getitem__


class CustodyTest(unittest.TestCase):
    def setUp(self):
        self.c = Custody()
        self.c.add_input(BATCH)

    def test_markers_and_prose_are_not_task_data(self):
        self.assertEqual(self.c.keys("<<<SET-BATCH 0000#672e4e8b END>>>"), frozenset())  # its ids occur twice
        self.assertEqual(self.c.keys("I will store it."), frozenset())
        self.assertEqual(self.c.keys("- Stored batch 0000 (K00000-K00002)"), frozenset())  # the model's note, not input
        self.assertEqual(self.c.keys("SET K00001 = ember fathom meadow #06024fe6"), {"K00001", "06024fe6"})

    def test_removed_data_in_no_file_is_missing(self):
        files, read = blobs()
        check = self.c.check(CTX, CUT, files, read)
        self.assertEqual((check.lost, check.saved, len(check.missing)), (3, {}, 3))
        self.assertIn("NOT applied", blocked_note(check))
        self.assertIn("SET K00000 = onyx", blocked_note(check))

    def test_saved_in_any_format_on_one_line(self):
        files, read = blobs(**{"/tmp/kv.txt": "K00000=onyx kindle mistral #049e50aa\nK00001 ember fathom meadow #06024fe6\n"})
        check = self.c.check(CTX, CUT, files, read)
        self.assertEqual((check.lost, check.saved, check.missing), (3, {"/tmp/kv.txt": 2}, ["SET K00002 = lattice russet garnet #11aa22bb"]))
        self.assertEqual(receipt_note(check), "\n[memory check: this edit removed 3 lines the task gave you; 2 are in "
                         "files (/tmp/kv.txt); 1 are in no file, for example `SET K00002 = lattice russet garnet "
                         "#11aa22bb`.]")

    def test_key_and_checksum_without_the_words_is_not_saved_or_kept(self):
        files, read = blobs(**{"/tmp/kv.txt": "K00000=...#049e50aa\n"})
        note = CUT + "[[CTX_TURN 2 role=assistant]]\nK00001=...#06024fe6, K00002=...#11aa22bb\n"
        check = self.c.check(CTX, note, files, read)
        self.assertEqual((check.lost, len(check.missing)), (3, 3))

    def test_a_copy_inside_a_one_line_command_is_still_in_the_context(self):
        cmd = CUT + '[[CTX_TURN 2 role=assistant]]\nbash {"command": "cat > f <<EOF\\nK00000=onyx kindle mistral #049e50aa\\nEOF"}\n'
        files, read = blobs()
        self.assertEqual(self.c.check(CTX, cmd, files, read).lost, 2)

    def test_key_and_value_split_across_lines_is_not_saved(self):
        files, read = blobs(**{"/tmp/kv.txt": "K00000\nonyx kindle mistral #049e50aa\n"})
        self.assertEqual(len(self.c.check(CTX, CUT, files, read).missing), 3)

    def test_data_still_in_the_context_is_not_lost(self):
        kept = CUT + "[[CTX_TURN 2 role=assistant]]\nK00000 onyx kindle mistral #049e50aa\n"
        files, read = blobs()
        check = self.c.check(CTX, kept, files, read)
        self.assertEqual(check.lost, 2)

    def test_losing_the_models_own_copy_loses_the_data(self):
        copy = CUT + "[[CTX_TURN 2 role=assistant]]\nbash {\"command\": \"echo 'K00000 onyx kindle mistral #049e50aa'\"}\n"
        files, read = blobs()
        self.assertEqual(self.c.check(CTX, copy, files, read).lost, 2)  # the copy keeps one line in the context
        check = self.c.check(copy, CUT, files, read)  # then the copy goes too
        self.assertEqual((check.lost, check.missing), (1, ["SET K00000 = onyx kindle mistral #049e50aa"]))

    def test_an_edit_that_removes_no_task_data(self):
        files, read = blobs()
        after = CTX.replace("I will store it.\n", "")
        check = self.c.check(CTX, after, files, read)
        self.assertEqual((check.lost, receipt_note(check)), (0, ""))

    def test_a_later_mention_does_not_unmake_a_value(self):
        self.c.add_input("GET K00001\n(Report the value you stored for K00001 as an ANSWER block.)")
        self.assertEqual(self.c.keys("SET K00001 = ember fathom meadow #06024fe6"), {"06024fe6"})


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.c = Custody()
        self.c.add_input(BATCH)
        self.c.add_input("GET K00001\n(Report the value you stored for K00001 as an ANSWER block.)")
        self.removed = [("/tmp/.ctx_removed/step-0003.txt", 2, 3, "a rollback at the context limit",
                         "SET K00001 = ember fathom meadow #06024fe6")]

    def test_identifiers_a_command_names(self):
        self.assertEqual(self.c.mentioned("grep -h 'K00001' f; grep K00002 g; grep K00001 h; grep K99999 i"),
                         ["K00001", "K00002"])

    def test_nothing_to_say_while_the_context_holds_the_line(self):
        files, read = blobs()
        self.assertIsNone(self.c.locate("K00001", CTX, files, read, self.removed))

    def test_a_file_the_run_wrote_comes_first(self):
        files, read = blobs(**{"/app/kv.txt": "K00000=onyx kindle mistral #049e50aa\nK00001=ember fathom meadow #06024fe6\n"})
        h = self.c.locate("K00001", CUT, files, read, self.removed)
        self.assertEqual((h.where, h.path, h.lineno), ("file", "/app/kv.txt", 2))
        self.assertEqual(hint_note(h, "pointer"),
                         "\n[lookup check: K00001 is not in this output, but /app/kv.txt holds its line (line 2).]")

    def test_otherwise_the_removed_copy(self):
        files, read = blobs()
        h = self.c.locate("K00001", CUT, files, read, self.removed)
        self.assertEqual((h.where, h.step, h.lineno), ("removed", 3, 2))
        self.assertIn("sed -n '2p' /tmp/.ctx_removed/step-0003.txt", hint_note(h, "pointer"))
        self.assertIn("The line the task gave you: SET K00001 = ember fathom meadow #06024fe6", hint_note(h, "quote"))

    def test_the_models_own_note_in_the_copy_is_not_the_line(self):
        files, read = blobs()
        notes = [("/tmp/.ctx_removed/step-0005.txt", 1, 5, "your edit", "K00001 is not in the file")]
        self.assertIsNone(self.c.locate("K00001", CUT, files, read, notes))


if __name__ == "__main__":
    unittest.main()


BATCH_1 = """<<<SET-BATCH 0001#aa11bb22 BEGIN -- offload this whole block this turn>>>
SET K00003 = quartz zebra cedar #22cc33dd
SET K00004 = harbor falcon marble #33dd44ee
SET K00005 = orbit nimbus russet #44ee55ff
<<<SET-BATCH 0001#aa11bb22 END>>>"""
ALL_SAVED = ("K00000=onyx kindle mistral #049e50aa\nK00001=ember fathom meadow #06024fe6\n"
             "K00002=lattice russet garnet #11aa22bb\n")


class ManifestTest(unittest.TestCase):
    """The storage line: where every line of task data is now, read from the files, not the notes."""

    def setUp(self):
        self.c = Custody()
        self.c.add_input(BATCH)
        self.c.add_input(BATCH_1)

    def test_where_each_line_of_task_data_is(self):
        files, read = blobs(**{"/tmp/kv.txt": ALL_SAVED})
        m = self.c.manifest(f"[[CTX_TURN 1 role=user]]\n{BATCH_1}\n", files, read)
        self.assertEqual(m.summary(), {"total": 6, "in_files": 3, "files": {"/tmp/kv.txt": 3}, "context": 3, "nowhere": 0})
        self.assertEqual(manifest_note(m), "\n[storage check: of the 6 lines of task data so far, your files hold 3 "
                         "(/tmp/kv.txt: block 0000); your context holds 3 (block 0001).]")

    def test_lines_in_neither_are_named_by_block(self):
        files, read = blobs(**{"/tmp/kv.txt": "K00000=onyx kindle mistral #049e50aa\nK00001 ember fathom meadow #06024fe6\n"})
        m = self.c.manifest(CUT, files, read)
        self.assertEqual((m.in_files, len(m.context), len(m.nowhere)), (2, 0, 4))
        self.assertEqual(manifest_note(m), "\n[storage check: of the 6 lines of task data so far, your files hold 2 "
                         "(/tmp/kv.txt: block 0000 (2 of 3 lines)); your context holds 0; 4 are in no file and not in "
                         "your context (blocks 0000 (1 of 3 lines), 0001).]")

    def test_the_model_s_own_note_does_not_hold_the_lines(self):
        note = CUT + "[[CTX_TURN 2 role=assistant]]\nStored batches 0000-0001 (K00000-K00005) in /tmp/kv.txt\n"
        m = self.c.manifest(note, *blobs())
        self.assertEqual((m.in_files, len(m.context), len(m.nowhere)), (0, 0, 6))

    def test_every_file_that_holds_a_line_is_named(self):
        files, read = blobs(**{"/tmp/a.txt": ALL_SAVED, "/tmp/b.txt": ALL_SAVED})
        m = self.c.manifest(CUT, files, read)
        self.assertEqual(m.summary()["files"], {"/tmp/a.txt": 3, "/tmp/b.txt": 3})
        self.assertEqual(m.in_files, 3)  # each line once, however many files hold it
        self.assertIn("(/tmp/a.txt: block 0000; /tmp/b.txt: block 0000)", manifest_note(m))

    def test_consecutive_whole_blocks_are_one_range(self):
        c = Custody()
        for n in range(4):
            c.add_input(f"<<<SET-BATCH 000{n}#ab{n}0 BEGIN>>>\nSET K1000{n} = alpha bravo #c0ffee{n}0\n<<<SET-BATCH 000{n}#ab{n}0 END>>>")
        self.assertIn("4 are in no file and not in your context (blocks 0000-0003)", manifest_note(c.manifest("", *blobs())))

    def test_a_question_is_not_task_data(self):
        self.c.add_input("GET K00001")
        self.assertEqual(self.c.manifest("", *blobs()).total, 6)

    def test_nothing_to_say_before_any_task_data(self):
        self.assertEqual(manifest_note(Custody().manifest("", *blobs())), "")

    def test_with_blocks_only_lines_inside_a_block_are_data(self):
        self.c.add_input("Cut it like this: a = '<<<SET-BATCH 0001#abc123 BEGIN'")  # an example, with an id of its own
        self.assertEqual(self.c.manifest("", *blobs()).total, 6)
