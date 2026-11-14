"""Append-only store for an agent's context directory, backed by a bare git repo.

The store lives OUTSIDE the directory the model can write. The harness calls
`commit()` after every event that may have changed the context. Nothing in the
model's directory is interpreted: files are hashed raw (no .gitignore, no
.gitattributes, no filters), symlinks are recorded and never followed, and
special files are skipped, so the model cannot hide content from the history
or stall the snapshot.

Each commit's tree is:
    event.json   the machine-readable record (step, actor, kind, cause, thought, manifest)
    ctx/...      the context directory exactly as it was
    disk/...     optional: the files the model's commands have left in the sandbox (see disk.py)

The commit message carries the same thing for humans, so plain `git log -p`
on the store reads as a trace of thoughts and the edits they produced.
"""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import tarfile
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

EVENT_FILE = "event.json"
CTX = "ctx"
DISK = "disk"
ZERO = "0" * 40
_ESC = "%ctxvc"  # suffix added to path components git refuses to store (".git")

ACTORS = ("system", "user", "model", "tool", "harness", "researcher")


class StoreError(RuntimeError):
    pass


@dataclass(frozen=True)
class Tree:
    """A hashed set of files, ready to be committed."""

    entries: list[tuple[str, str, str]]  # (mode, blob sha, path)
    manifest: dict[str, str]  # path -> blob sha
    skipped: list[str] = field(default_factory=list)  # special files that were not read


@dataclass(frozen=True)
class Event:
    """One commit: one event that may have changed the context."""

    sha: str
    parent: str | None
    step: int  # turn index in the trajectory
    actor: str  # who changed the context: system|user|model|tool|harness|researcher
    kind: str  # init|append|edit|exec|strip|remind|rollback|intervene|...
    agent: str  # which agent's turn this was (subagents are other context files)
    cause: dict | None  # what did it, e.g. {"command": "sed -i ..."} or {"tool": "bash", "exit": 0}
    thought: str | None  # reasoning emitted on this turn, kept here even if stripped from context
    files: dict[str, str] = field(default_factory=dict)  # path -> blob sha, the full manifest
    skipped: list[str] = field(default_factory=list)  # special files not snapshotted
    time: float = 0.0
    extra: dict = field(default_factory=dict)
    # Files in the sandbox that the run has written, path -> blob sha. None when the
    # sandbox was not recorded at this event (the last recorded state still holds).
    disk: dict[str, str] | None = None

    def changed(self, prev: "Event | None") -> list[str]:
        """Paths whose content differs from `prev` (added, modified or removed)."""
        before = prev.files if prev else {}
        paths = set(before) | set(self.files)
        return sorted(p for p in paths if before.get(p) != self.files.get(p))

    @property
    def summary(self) -> str:
        c = self.cause or {}
        text = c.get("command") or c.get("note") or c.get("tool") or ""
        first = str(text).strip().splitlines()[0] if str(text).strip() else ""
        return f"[{self.step:04d}] {self.actor}/{self.kind}" + (f": {first[:72]}" if first else "")


def _esc_component(c: str) -> str:
    return c + _ESC if c.lower() == ".git" or c.endswith(_ESC) else c


def _esc_path(p: str) -> str:
    return "/".join(_esc_component(c) for c in p.split("/"))


def _unesc_path(p: str) -> str:
    return "/".join(c[: -len(_ESC)] if c.endswith(_ESC) else c for c in p.split("/"))


class Store:
    def __init__(self, git_dir: str | os.PathLike):
        self.git_dir = Path(git_dir).resolve()
        if not (self.git_dir / "objects").is_dir():
            raise StoreError(f"not a ctxvc store: {self.git_dir}")
        self._cat: subprocess.Popen | None = None
        self._blob_cache: dict[str, bytes] = {}

    # ------------------------------------------------------------------ setup

    @classmethod
    def init(cls, git_dir: str | os.PathLike) -> "Store":
        git_dir = Path(git_dir).resolve()
        git_dir.parent.mkdir(parents=True, exist_ok=True)
        if git_dir.exists() and any(git_dir.iterdir()):
            raise StoreError(f"refusing to init over non-empty {git_dir}")
        subprocess.run(
            ["git", "init", "-q", "--bare", "--initial-branch=main", str(git_dir)],
            check=True,
            env=cls._base_env(),
        )
        s = cls(git_dir)
        # Keep a reflog of every ref move, never auto-prune, never rewrite content.
        for k, v in {
            "core.logAllRefUpdates": "always",
            "gc.auto": "0",
            "gc.reflogExpire": "never",
            "gc.reflogExpireUnreachable": "never",
            "core.autocrlf": "false",
            "core.protectHFS": "false",
            "core.protectNTFS": "false",
        }.items():
            s._git("config", k, v)
        return s

    @staticmethod
    def _base_env() -> dict:
        env = dict(os.environ)
        # Ignore the user's and the system's git configuration (hooks, signing, attributes).
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        for k in ("GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_DIR"):
            env.pop(k, None)
        return env

    def _git(self, *args: str, input: bytes | None = None, env: dict | None = None, check: bool = True) -> bytes:
        e = self._base_env()
        e["GIT_DIR"] = str(self.git_dir)
        if env:
            e.update(env)
        r = subprocess.run(["git", *args], input=input, capture_output=True, env=e)
        if check and r.returncode != 0:
            raise StoreError(f"git {' '.join(args[:3])} failed: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout

    def close(self) -> None:
        if self._cat is not None:
            try:
                self._cat.stdin.close()
                self._cat.wait(timeout=5)
            except Exception:
                self._cat.kill()
            self._cat.stdout.close()
            self._cat = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    # --------------------------------------------------------------- writing

    def hash_tree(self, workdir: str | os.PathLike) -> Tree:
        """Store every file under `workdir` as a blob and return the resulting tree."""
        regular: list[tuple[str, str, str]] = []  # (rel, abs, mode)
        links: list[tuple[str, str]] = []  # (rel, target)
        skipped: list[str] = []
        for root, dirs, names in os.walk(workdir, followlinks=False):
            dirs.sort()
            for d in list(dirs):  # a symlink to a directory is an entry, not a directory
                p = os.path.join(root, d)
                if os.path.islink(p):
                    links.append((os.path.relpath(p, workdir), os.readlink(p)))
                    dirs.remove(d)
            for n in sorted(names):
                p = os.path.join(root, n)
                rel = os.path.relpath(p, workdir)
                try:
                    st = os.lstat(p)
                except FileNotFoundError:
                    continue
                if stat.S_ISLNK(st.st_mode):
                    links.append((rel, os.readlink(p)))
                elif stat.S_ISREG(st.st_mode):
                    regular.append((rel, p, "100755" if st.st_mode & 0o111 else "100644"))
                else:  # fifo, socket, device: reading it could block forever
                    skipped.append(rel)

        entries: list[tuple[str, str, str]] = []
        manifest: dict[str, str] = {}
        batch = [r for r in regular if "\n" not in r[1]]
        if batch:
            out = self._git(
                "hash-object", "-w", "--no-filters", "--stdin-paths",
                input=("\n".join(a for _, a, _ in batch) + "\n").encode("utf-8", "surrogateescape"),
            ).decode().split()
            if len(out) != len(batch):
                raise StoreError("hash-object returned an unexpected number of ids")
            for (rel, _, mode), sha in zip(batch, out):
                entries.append((mode, sha, rel))
        for rel, a, mode in regular:
            if "\n" in a:
                with open(a, "rb") as f:
                    sha = self._git("hash-object", "-w", "--no-filters", "--stdin", input=f.read()).decode().strip()
                entries.append((mode, sha, rel))
        for rel, target in links:
            sha = self._git(
                "hash-object", "-w", "--stdin", input=target.encode("utf-8", "surrogateescape")
            ).decode().strip()
            entries.append(("120000", sha, rel))
        for _, sha, rel in entries:
            manifest[rel.replace(os.sep, "/")] = sha
        return Tree(entries, manifest, skipped)

    def put_many(self, blobs: list[bytes]) -> list[str]:
        """Store raw contents as blobs. Returns their ids, in order."""
        if not blobs:
            return []
        with tempfile.TemporaryDirectory() as tmp:
            names = [os.path.join(tmp, f"{i:08d}") for i in range(len(blobs))]
            for name, data in zip(names, blobs):
                with open(name, "wb") as f:
                    f.write(data)
            out = self._git("hash-object", "-w", "--no-filters", "--stdin-paths",
                            input=("\n".join(names) + "\n").encode()).decode().split()
        if len(out) != len(blobs):
            raise StoreError("hash-object returned an unexpected number of ids")
        return out

    def commit(
        self,
        workdir: str | os.PathLike,
        *,
        step: int,
        actor: str,
        kind: str,
        cause: dict | None = None,
        thought: str | None = None,
        agent: str = "main",
        branch: str = "main",
        extra: dict | None = None,
        now: float | None = None,
        kind_if_changed: str | None = None,
        disk: "str | os.PathLike | Tree | None" = None,
    ) -> Event:
        """Snapshot `workdir` as the next commit on `branch`. Always commits, even if nothing changed:
        a turn where the model chose not to edit is still a data point.

        `kind_if_changed` replaces `kind` when the context differs from the parent commit, so a
        command that touched the context is recorded as an edit without the caller diffing first.

        `disk` is a second set of files stored beside the context, under `disk/`: what the
        model's commands have left in the sandbox. A folder, or a tree already hashed.
        """
        workdir = Path(workdir)
        if self.git_dir == workdir.resolve() or workdir.resolve() in self.git_dir.parents:
            raise StoreError("the store must live outside the context directory")
        ctx = self.hash_tree(workdir)
        parent = self.head(branch)
        if kind_if_changed and (parent is None or self.event(parent).files != ctx.manifest):
            kind = kind_if_changed
        if disk is not None and not isinstance(disk, Tree):
            disk = self.hash_tree(disk)
        return self._write(branch, parent, ctx, disk, step=step, actor=actor, kind=kind, agent=agent, cause=cause,
                           thought=thought, extra=extra or {}, now=time.time() if now is None else now)

    def copy_event(self, ev: Event, branch: str, *, disk: Tree | None = None, extra: dict | None = None) -> Event:
        """Commit a copy of `ev` (same record, same context) as the next commit on `branch`.

        Used to write a second branch that repeats a recorded run with something added to
        each event, such as the sandbox's files rebuilt from the recorded commands. `disk`
        replaces the copy's sandbox files; `extra` is merged into its `extra`.
        """
        if disk is None and ev.disk is not None:
            disk = Tree(self._entries(ev.sha, DISK), dict(ev.disk))
        return self._write(branch, self.head(branch), Tree(self._entries(ev.sha, CTX), dict(ev.files), list(ev.skipped)), disk,
                           step=ev.step, actor=ev.actor, kind=ev.kind, agent=ev.agent, cause=ev.cause,
                           thought=ev.thought, extra={**ev.extra, **(extra or {})}, now=ev.time)

    def _entries(self, sha: str, top: str) -> list[tuple[str, str, str]]:
        """(mode, blob sha, path) for every file a commit stores under `top`."""
        out = []
        for row in self._git("ls-tree", "-r", "-z", sha, "--", top).split(b"\0"):
            if row:
                meta, name = row.split(b"\t", 1)
                mode, _, blob = meta.decode().split()
                out.append((mode, blob, _unesc_path(name.decode("utf-8", "surrogateescape")[len(top) + 1:])))
        return out

    def _write(self, branch: str, parent: str | None, ctx: Tree, disk: Tree | None, *, step: int, actor: str,
               kind: str, agent: str, cause: dict | None, thought: str | None, extra: dict, now: float) -> Event:
        record = {
            "step": step,
            "actor": actor,
            "kind": kind,
            "agent": agent,
            "cause": cause,
            "thought": thought,
            "files": ctx.manifest,
            "skipped": ctx.skipped,
            "time": now,
            "extra": extra,
        }
        if disk is not None:
            record["disk"] = disk.manifest
        blob = self._git(
            "hash-object", "-w", "--stdin",
            input=json.dumps(record, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8", "surrogateescape"),
        ).decode().strip()

        with tempfile.TemporaryDirectory() as tmp:
            idx = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
            lines = [f"100644 {blob}\t{EVENT_FILE}\0".encode()]
            for top, tree in ((CTX, ctx), (DISK, disk)):
                for mode, sha, rel in (tree.entries if tree is not None else ()):
                    path = f"{top}/{_esc_path(rel.replace(os.sep, '/'))}"
                    lines.append(f"{mode} {sha}\t".encode() + path.encode("utf-8", "surrogateescape") + b"\0")
            self._git("update-index", "--add", "-z", "--index-info", input=b"".join(lines), env=idx)
            tree_sha = self._git("write-tree", env=idx).decode().strip()
            stored = self._git("ls-files", "-z", env=idx).split(b"\0")
            if len([s for s in stored if s]) != len(lines):
                raise StoreError("git dropped a path from the snapshot; refusing to commit an incomplete record")

        ev = Event(sha="", parent=parent, step=step, actor=actor, kind=kind, agent=agent, cause=cause, thought=thought,
                   files=ctx.manifest, skipped=ctx.skipped, time=now, extra=extra,
                   disk=disk.manifest if disk is not None else None)
        msg = ev.summary + "\n\n" + ((thought.strip() + "\n") if thought and thought.strip() else "")
        date = f"{int(now)} +0000"
        env = {
            "GIT_AUTHOR_NAME": actor, "GIT_AUTHOR_EMAIL": f"{actor}@{agent}", "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_NAME": "ctxvc", "GIT_COMMITTER_EMAIL": "harness@ctxvc", "GIT_COMMITTER_DATE": date,
        }
        args = ["commit-tree", tree_sha] + (["-p", parent] if parent else [])
        sha = self._git(*args, input=msg.encode("utf-8", "surrogateescape"), env=env).decode().strip()
        # Compare-and-swap: the branch only ever moves forward from the head we built on.
        self._git("update-ref", f"refs/heads/{branch}", sha, parent or ZERO)
        return Event(**{**ev.__dict__, "sha": sha})

    def fork(self, rev: str, branch: str) -> str:
        """Create `branch` at `rev` (for a counterfactual run). Fails if the branch exists."""
        sha = self.resolve(rev)
        self._git("update-ref", f"refs/heads/{branch}", sha, ZERO)
        return sha

    # --------------------------------------------------------------- reading

    def resolve(self, rev: str) -> str:
        return self._git("rev-parse", "--verify", "-q", f"{rev}^{{commit}}").decode().strip()

    def head(self, branch: str = "main") -> str | None:
        out = self._git("rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).decode().strip()
        return out or None

    def branches(self) -> list[str]:
        out = self._git("for-each-ref", "--format=%(refname:short)", "refs/heads").decode()
        return [b for b in out.splitlines() if b]

    def blob(self, sha: str) -> bytes:
        if sha in self._blob_cache:
            return self._blob_cache[sha]
        if self._cat is None or self._cat.poll() is not None:
            e = self._base_env()
            e["GIT_DIR"] = str(self.git_dir)
            self._cat = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=e)
        p = self._cat
        p.stdin.write(sha.encode() + b"\n")
        p.stdin.flush()
        header = p.stdout.readline().split()
        if len(header) != 3:
            raise StoreError(f"object not found: {sha}")
        size = int(header[2])
        data = p.stdout.read(size)
        p.stdout.read(1)
        if len(self._blob_cache) > 4096:
            self._blob_cache.clear()
        self._blob_cache[sha] = data
        return data

    def text(self, sha: str) -> str:
        return self.blob(sha).decode("utf-8", "replace")

    def log(self, rev: str = "main") -> list[Event]:
        """Events from the first commit to `rev`, oldest first."""
        out = self._git("rev-list", "--first-parent", "--reverse", "--parents", rev).decode()
        return [self._event(*line.split()[:2]) for line in out.splitlines()]

    def _event(self, sha: str, parent: str | None = None) -> Event:
        rec = json.loads(self.blob(f"{sha}:{EVENT_FILE}"))
        return Event(
            sha=sha, parent=parent, step=rec["step"], actor=rec["actor"],
            kind=rec["kind"], agent=rec.get("agent", "main"), cause=rec.get("cause"), thought=rec.get("thought"),
            files=rec.get("files", {}), skipped=rec.get("skipped", []), time=rec.get("time", 0.0),
            extra=rec.get("extra", {}), disk=rec.get("disk"),
        )

    def event(self, rev: str) -> Event:
        return self._event(*self._git("rev-list", "--parents", "-n", "1", rev).decode().split()[:2])

    def read(self, rev: str, path: str) -> str | None:
        """Content of `path` in the context as of `rev`, or None if it did not exist."""
        sha = self.event(rev).files.get(path)
        return None if sha is None else self.text(sha)

    def snapshot(self, ev: Event) -> dict[str, str]:
        return {p: self.text(s) for p, s in ev.files.items()}

    def diff(self, a: str, b: str, path: str | None = None, context: int = 3, tree: str = CTX) -> str:
        """Unified diff between two revisions: of the context, or (tree="disk") of the sandbox's files."""
        spec = f"{tree}/{_esc_path(path.lstrip('/'))}" if path else tree
        return self._git("diff", "--no-renames", f"-U{context}", a, b, "--", spec).decode("utf-8", "replace")

    def show(self, rev: str, context: int = 3) -> str:
        """What this one event changed, in the context and in the sandbox's files."""
        ev = self.event(rev)
        if ev.parent is None:
            return self._git("show", "--format=", f"-U{context}", ev.sha, "--", CTX, DISK).decode("utf-8", "replace")
        out = self.diff(ev.parent, ev.sha, context=context)
        # An event without a sandbox record says nothing about the files, so there is nothing to show.
        if ev.disk is not None and self.event(ev.parent).disk is not None:
            out += self.diff(ev.parent, ev.sha, context=context, tree=DISK)
        return out

    def checkout(self, rev: str, dest: str | os.PathLike) -> None:
        """Materialise the context as of `rev` into the empty directory `dest`."""
        dest = Path(dest)
        dest.mkdir(parents=True, exist_ok=True)
        if any(dest.iterdir()):
            raise StoreError(f"checkout target is not empty: {dest}")
        sha = self.resolve(rev)
        if not self.event(sha).files:
            return
        data = self._git("archive", "--format=tar", f"{sha}:{CTX}")
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar.getmembers():
                m.name = _unesc_path(m.name)
            tar.extractall(dest, filter="tar")

    # ------------------------------------------------------------- integrity

    def verify(self, branch: str = "main", expect: str | None = None) -> list[str]:
        """Check the history. Returns a list of problems (empty means sound).

        `expect` is a head the harness recorded earlier, somewhere the model cannot
        reach: history is intact only if that commit is still an ancestor of the head.
        """
        problems: list[str] = []
        fsck = subprocess.run(["git", "fsck", "--no-dangling", "--no-progress"], capture_output=True,
                              env={**self._base_env(), "GIT_DIR": str(self.git_dir)})
        if fsck.returncode != 0:
            problems.append("fsck: " + fsck.stderr.decode(errors="replace").strip())
        head = self.head(branch)
        if head is None:
            return problems + [f"branch {branch} does not exist"]
        if expect is not None:
            ok = subprocess.run(["git", "merge-base", "--is-ancestor", expect, head], capture_output=True,
                                env={**self._base_env(), "GIT_DIR": str(self.git_dir)}).returncode == 0
            if not ok:
                problems.append(f"history rewritten: anchor {expect[:12]} is not an ancestor of {head[:12]}")
        last = -1
        for ev in self.log(branch):
            if ev.step < last:
                problems.append(f"{ev.sha[:12]}: step went backwards ({last} -> {ev.step})")
            last = ev.step
            for top, manifest in ((CTX, ev.files), (DISK, ev.disk or {})):
                stored = {path: blob for _, blob, path in self._entries(ev.sha, top)}
                if stored != manifest:
                    problems.append(f"{ev.sha[:12]}: manifest does not match the stored tree ({top})")
            who = self._git("show", "-s", "--format=%cn", ev.sha).decode().strip()
            if who != "ctxvc":
                problems.append(f"{ev.sha[:12]}: not committed by the harness ({who})")
        return problems
