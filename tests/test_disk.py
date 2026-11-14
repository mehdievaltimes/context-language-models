"""The sandbox's files in the history: the scan, the stored tree, and the tools that read it.

No model, no Harbor: commands run in a local shell and the "sandbox" is a temp folder.

    python3 -m unittest tests.test_disk
"""

import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ctxvc import DiskWatch, Store, disk_states, on_disk
from ctxvc.disk import DiskError


class LocalEnv:
    """The three calls DiskWatch makes on a Harbor environment."""

    def __init__(self):
        self.execs = self.downloads = self.uploads = 0

    async def exec(self, command, timeout_sec=None, **kw):
        self.execs += 1
        r = subprocess.run(["/bin/bash", "-c", command], capture_output=True, text=True, timeout=timeout_sec)
        return SimpleNamespace(stdout=r.stdout, stderr=r.stderr, return_code=r.returncode)

    async def upload_file(self, source_path, target_path):
        self.uploads += 1
        shutil.copyfile(source_path, target_path)

    async def download_file(self, source_path, target_path):
        self.downloads += 1
        shutil.copyfile(source_path, target_path)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.box = self.root / "box"
        self.box.mkdir()
        self.ctx = self.root / "ctx"
        self.ctx.mkdir()
        (self.ctx / "context.txt").write_text("the context\n")
        (self.box / "old.txt").write_text("here before the run\n")
        self.store = Store.init(self.root / "history.git")
        self.env = LocalEnv()
        self.step = 0

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def watch(self, **kw):
        return DiskWatch(self.store, self.root / "host", roots=[str(self.box)], scratch=str(self.root / "scratch"), **kw)

    def sh(self, command):
        subprocess.run(["/bin/bash", "-c", command], cwd=self.box, check=True)

    def scan(self, w):
        return asyncio.run(w.scan(self.env))

    def run_and_commit(self, w, command, **kw):
        """One turn: the model's command runs, the sandbox is scanned, the event is committed."""
        self.step += 1
        self.sh(command)
        self.scan(w)
        notes = w.take_notes()
        return self.store.commit(self.ctx, step=self.step, actor="model", kind="exec", cause={"command": command},
                                 disk=w.tree(), extra={"disk": notes} if notes else None, **kw)

    def p(self, name):
        return f"{self.box}/{name}"

    def rel(self, name):
        return self.p(name).lstrip("/")


class ScanTest(Base):
    def test_only_what_changed_after_the_baseline_is_recorded(self):
        w = self.watch()
        self.assertIsNone(w.tree())  # nothing is claimed before the starting point is taken
        with self.assertRaises(DiskError):
            self.scan(w)
        asyncio.run(w.baseline(self.env))
        self.assertEqual(self.scan(w), {"written": [], "removed": [], "not_stored": []})
        self.assertEqual(w.tree().manifest, {})  # old.txt was there already and nobody touched it
        self.assertEqual(self.env.downloads, 0)  # a quiet turn costs one command and no copy

        self.sh("echo 'K1 = red' > store.dat; mkdir sub; echo x > sub/tool.sh; chmod +x sub/tool.sh")
        self.assertEqual(self.scan(w)["written"], [self.p("store.dat"), self.p("sub/tool.sh")])
        tree = w.tree()
        self.assertEqual(self.store.text(tree.manifest[self.rel("store.dat")]), "K1 = red\n")
        self.assertEqual({rel: mode for mode, _, rel in tree.entries},
                         {self.rel("store.dat"): "100644", self.rel("sub/tool.sh"): "100755"})

        self.sh("echo 'K2 = blue' >> store.dat; echo more >> old.txt")  # a file from before the run, now written
        self.assertEqual(self.scan(w)["written"], [self.p("old.txt"), self.p("store.dat")])
        self.assertEqual(self.store.text(w.tree().manifest[self.rel("store.dat")]), "K1 = red\nK2 = blue\n")

        self.sh("rm store.dat; mv sub/tool.sh sub/renamed.sh")
        out = self.scan(w)
        self.assertEqual(out["removed"], [self.p("store.dat"), self.p("sub/tool.sh")])
        self.assertEqual(out["written"], [self.p("sub/renamed.sh")])
        self.assertEqual(sorted(w.tree().manifest), sorted([self.rel("old.txt"), self.rel("sub/renamed.sh")]))

    def test_awkward_names(self):
        w = self.watch()
        asyncio.run(w.baseline(self.env))
        names = ["two words.txt", "it's \"quoted\".txt", "new\nline.txt", ".git/config", "ünï.txt", "$HOME;rm -rf x.txt"]
        for n in names:
            (self.box / n).parent.mkdir(exist_ok=True)
            (self.box / n).write_text(n)
        self.assertEqual(self.scan(w)["written"], sorted(self.p(n) for n in names))
        ev = self.store.commit(self.ctx, step=1, actor="model", kind="exec", disk=w.tree())
        self.assertEqual(self.store.text(ev.disk[self.rel("new\nline.txt")]), "new\nline.txt")
        self.assertEqual(self.store.verify(), [])  # a folder called .git is stored like any other
        os.remove(self.box / "new\nline.txt")
        os.remove(self.box / "it's \"quoted\".txt")
        self.assertEqual(self.scan(w)["removed"], sorted([self.p("new\nline.txt"), self.p("it's \"quoted\".txt")]))

    def test_large_files_are_named_but_not_stored(self):
        w = self.watch(max_file=100)
        asyncio.run(w.baseline(self.env))
        self.sh("head -c 100 /dev/zero > fits.bin; head -c 101 /dev/zero > big.bin; echo small > grows.txt")
        self.assertEqual(self.scan(w)["not_stored"], [self.p("big.bin")])
        self.assertEqual(sorted(w.tree().manifest), [self.rel("fits.bin"), self.rel("grows.txt")])
        self.assertIn("larger than 100 bytes", w.take_notes()["not_stored"][self.p("big.bin")])
        self.assertIsNone(w.take_notes())  # handed over once

        self.sh("head -c 500 /dev/zero >> grows.txt")  # a stored file outgrows the limit: the old copy is not kept as current
        self.assertEqual(self.scan(w)["not_stored"], [self.p("grows.txt")])
        self.assertEqual(sorted(w.tree().manifest), [self.rel("fits.bin")])
        self.sh("rm big.bin; echo small again > grows.txt")
        out = self.scan(w)
        self.assertEqual((out["removed"], out["written"]), ([self.p("big.bin")], [self.p("grows.txt")]))
        self.assertEqual(w.unstored, {})

    def test_one_command_that_writes_too_much_is_named_not_copied(self):
        w = self.watch(max_total=20_000)
        asyncio.run(w.baseline(self.env))
        self.sh("for i in 1 2 3 4 5 6; do head -c 5000 /dev/zero > f$i.bin; done")
        out = self.scan(w)
        self.assertEqual((out["written"], len(out["not_stored"]), self.env.downloads), ([], 6, 0))
        self.sh("echo later > f1.bin")
        self.assertEqual(self.scan(w)["written"], [self.p("f1.bin")])

    def test_the_marker_in_the_sandbox_is_not_trusted(self):
        w = self.watch()
        asyncio.run(w.baseline(self.env))
        self.sh("echo one > a.txt")
        self.scan(w)
        # Dated into the future, the marker would hide every later write.
        self.sh(f"touch -t 203001010000 {self.root}/scratch/mark; echo two > b.txt")
        self.assertIn(self.p("b.txt"), self.scan(w)["written"])
        self.assertTrue(w.take_notes()["marker_reset"])
        # Deleted with the whole scratch folder: same.
        self.sh(f"rm -rf {self.root}/scratch; echo three > c.txt")
        out = self.scan(w)
        self.assertIn(self.p("c.txt"), out["written"])
        self.assertNotIn(self.p("a.txt"), out["written"])  # seen again, unchanged: not reported as written
        # The rebuilt marker is a second early on purpose, so in a test this fast it can also
        # catch old.txt, written just before the baseline. Nothing the run wrote is missed.
        self.assertLessEqual({self.rel(n) for n in ("a.txt", "b.txt", "c.txt")}, set(w.tree().manifest))

    def test_many_tracked_files_go_through_an_uploaded_list(self):
        import ctxvc.disk as disk
        saved, disk.INLINE = disk.INLINE, 10
        self.addCleanup(setattr, disk, "INLINE", saved)
        w = self.watch()
        asyncio.run(w.baseline(self.env))
        self.sh("echo a > a.txt; echo b > 'b c.txt'")
        self.scan(w)
        self.sh("rm 'b c.txt'")
        self.assertEqual(self.scan(w)["removed"], [self.p("b c.txt")])
        self.assertGreater(self.env.uploads, 0)

    def test_nothing_readable_is_left_in_the_sandbox_between_scans(self):
        import ctxvc.disk as disk
        w = self.watch()
        asyncio.run(w.baseline(self.env))
        self.sh("echo 'K1 = red' > store.dat")
        self.scan(w)
        left = sorted(p.name for p in (self.root / "scratch").iterdir())
        self.assertEqual(left, ["mark"])  # an empty file: no list of paths, no archive of contents
        self.assertEqual((self.root / "scratch" / "mark").read_bytes(), b"")
        self.assertEqual(self.env.downloads, 0)  # a small change comes back in the scan's own output

        saved, disk.INLINE_TAR = disk.INLINE_TAR, 100  # a larger one is copied out, then removed
        self.addCleanup(setattr, disk, "INLINE_TAR", saved)
        self.sh("echo 'K2 = blue' >> store.dat")
        self.assertEqual(self.scan(w)["written"], [self.p("store.dat")])
        self.assertEqual(self.env.downloads, 1)
        self.assertEqual(self.store.text(w.tree().manifest[self.rel("store.dat")]), "K1 = red\nK2 = blue\n")
        self.assertEqual(sorted(p.name for p in (self.root / "scratch").iterdir()), ["mark"])

    def test_folders_can_be_left_out(self):
        w = DiskWatch(self.store, self.root / "host", roots=[str(self.box)], prune=[self.p("skip")],
                      scratch=str(self.box / ".scratch"))  # the scan's own folder, inside the watched one
        asyncio.run(w.baseline(self.env))
        self.sh("mkdir skip keep; echo x > skip/a.txt; echo y > keep/b.txt")
        self.assertEqual(self.scan(w)["written"], [self.p("keep/b.txt")])

    def test_a_scan_that_cannot_run_raises(self):
        class Broken(LocalEnv):
            async def exec(self, command, timeout_sec=None, **kw):
                return SimpleNamespace(stdout="", stderr="sh: find: not found", return_code=127)

        w = self.watch()
        asyncio.run(w.baseline(self.env))
        with self.assertRaisesRegex(DiskError, "find: not found"):
            asyncio.run(w.scan(Broken()))


class HistoryTest(Base):
    def history(self):
        """A note that claims more than the file holds."""
        w = self.watch()
        self.store.commit(self.ctx, step=0, actor="system", kind="init")  # before the baseline: no record
        asyncio.run(w.baseline(self.env))
        a = self.run_and_commit(w, "echo 'K1 = red' > store.dat")
        b = self.run_and_commit(w, "echo 'K2 = blue' >> store.dat")
        (self.ctx / "context.txt").write_text("the context\nnote: K1 and K2 are stored in store.dat\n")
        c = self.run_and_commit(w, "echo '# header' > store.dat")  # overwrites both
        d = self.run_and_commit(w, "rm store.dat; echo done > log.txt")
        return a, b, c, d

    def test_each_commit_carries_the_files(self):
        a, b, c, d = self.history()
        log = self.store.log()
        self.assertIsNone(log[0].disk)
        self.assertEqual([None if s is None else sorted(s) for s in disk_states(log)],
                         [None, [self.rel("store.dat")], [self.rel("store.dat")], [self.rel("store.dat")], [self.rel("log.txt")]])
        self.assertEqual(self.store.text(log[2].disk[self.rel("store.dat")]), "K1 = red\nK2 = blue\n")
        self.assertEqual(self.store.verify(), [])
        show = self.store.show(c.sha)
        self.assertIn("+note: K1 and K2 are stored in store.dat", show)  # the claim, and in the same commit ...
        self.assertIn("-K1 = red", show)  # ... what the command did to the file
        self.assertIn("+# header", show)
        tree = subprocess.run(["git", "--git-dir", str(self.store.git_dir), "ls-tree", "-r", "--name-only", c.sha],
                              capture_output=True, text=True).stdout.split("\n")
        self.assertIn(f"disk/{self.rel('store.dat')}", tree)
        self.assertIn("ctx/context.txt", tree)

    def test_where_a_value_was_on_disk(self):
        a, b, c, d = self.history()
        flips = [(e.sha, there, paths) for e, there, paths in on_disk(self.store, "K1 = red")]
        self.assertEqual(flips, [(a.sha, True, [self.p("store.dat")]), (c.sha, False, [self.p("store.dat")])])
        self.assertEqual([(e.sha, there) for e, there, _ in on_disk(self.store, "# header")], [(c.sha, True), (d.sha, False)])
        self.assertEqual(on_disk(self.store, "never written"), [])

    def test_copy_of_a_run_with_files_attached(self):
        """What a backfill writes: the same events on another branch, each with a disk state."""
        self.store.commit(self.ctx, step=0, actor="system", kind="init")
        plain = self.store.commit(self.ctx, step=1, actor="model", kind="exec", thought="save it",
                                  cause={"command": "echo hi > f"}, extra={"harness": {"n": 1}})
        w = self.watch()
        asyncio.run(w.baseline(self.env))
        for ev in self.store.log():
            if ev.kind == "exec":
                self.sh("echo hi > f")
                self.scan(w)
            self.store.copy_event(ev, "disk/main", disk=w.tree(), extra={"backfill": {"from": ev.sha}})
        copy = self.store.log("disk/main")
        self.assertEqual([(e.step, e.actor, e.kind, e.thought, e.cause, e.files, e.time) for e in copy],
                         [(e.step, e.actor, e.kind, e.thought, e.cause, e.files, e.time) for e in self.store.log()])
        self.assertEqual(copy[1].extra, {"harness": {"n": 1}, "backfill": {"from": plain.sha}})
        self.assertEqual([sorted(e.disk) for e in copy], [[], [self.rel("f")]])
        self.assertEqual(self.store.verify("disk/main"), [])
        self.assertIsNone(self.store.log()[1].disk)  # the original is as it was

    def test_command_line(self):
        a, b, c, d = self.history()
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}

        def cli(*args):
            return subprocess.run(["python3", "-m", "ctxvc", *args], capture_output=True, text=True, env=env)

        git = str(self.store.git_dir)
        found = cli("find", git, "K2 = blue").stdout
        self.assertIn(f"ON DISK  at {b.sha[:8]}", found)
        self.assertIn(f"OFF DISK at {c.sha[:8]}", found)
        self.assertIn("COMMAND", found)
        self.assertNotIn("DISK", cli("find", git, "K2 = blue", "--context-only").stdout)
        listing = cli("disk", git, "--rev", b.sha).stdout
        self.assertIn(f"{self.p('store.dat')}   last changed at {b.sha[:8]}", listing)
        self.assertEqual(cli("disk", git, "--rev", b.sha, "--path", self.p("store.dat")).stdout, "K1 = red\nK2 = blue\n")
        self.assertEqual(cli("disk", git, "--path", self.p("store.dat")).returncode, 1)  # gone by the end
        log = cli("log", git).stdout
        self.assertIn(f"disk: +{self.p('store.dat')}", log)
        self.assertIn(f"disk: +{self.p('log.txt')} -{self.p('store.dat')}", log)
        self.assertIn("+# header", cli("show", git, c.sha).stdout)
        self.assertEqual(cli("verify", git).returncode, 0)
        other = Store.init(self.root / "plain.git")
        other.commit(self.ctx, step=0, actor="system", kind="init")
        other.close()
        self.assertIn("no record of the sandbox's files", cli("disk", str(self.root / "plain.git")).stdout)


if __name__ == "__main__":
    unittest.main()
