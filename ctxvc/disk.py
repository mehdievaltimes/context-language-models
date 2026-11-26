"""The files a model's commands leave in the sandbox, recorded beside its context.

The context history says what the model was shown and what it kept. It does not
say what its commands did to the machine, so a note such as "stored in
/tmp/store.dat" cannot be checked against it. `DiskWatch` closes that gap: after
every command it asks the sandbox which regular files changed, copies them to the
host, and the next commit carries them under `disk/`.

    watch = DiskWatch(store, host_dir, prune=[the context folder, ...])
    await watch.baseline(environment)      # once, before the model's first command
    await watch.scan(environment)          # after each command
    store.commit(ctx_dir, ..., disk=watch.tree())

`environment` is anything with Harbor's `exec(command=, timeout_sec=)`,
`download_file(sandbox_path, host_path)` and `upload_file(host_path, sandbox_path)`.

What is recorded: every regular file under `roots` whose status changed after the
baseline (created, written, renamed, chmod-ed), as it stands when the command
returns, and its removal. What is not: files that already existed and were only
read; a file created and deleted inside one command; symlinks, directories and
special files; the content of a file over `max_file` bytes (the event's
`extra["disk"]` names it instead).

The scan uses the sandbox's own `find`, `tar` and `touch` (GNU or BSD), so it is
only as honest as those programs. The time each scan starts from is held on the
host: deleting or re-dating the scan's marker file in the sandbox makes the next
scan look further back (to one second before the previous scan), never less far.
A model that replaces `find` can still hide a write. The record already made cannot be changed from the sandbox either way.

The scan keeps one folder in the sandbox (`scratch`). Between scans it holds two
empty marker files and nothing else: the lists and the archive of changed files are
removed before the model's next command, so the model cannot find a copy of a file
there that it has since overwritten.
"""

from __future__ import annotations

import base64
import io
import shlex
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

from .store import Event, Store, Tree

SCRATCH = "/tmp/.ctx_disk"
# Never the model's files: kernel folders, and the three files a container runtime rewrites
# whenever it attaches a network.
PRUNE = ("/proc", "/sys", "/dev", "/etc/hostname", "/etc/hosts", "/etc/resolv.conf")
INLINE = 48_000  # longer lists of paths are uploaded as a file instead of written into the command
INLINE_TAR = 256_000  # a larger archive of changed files is copied out instead of printed
_GONE = 'if [ ! -f "$p" ] || [ -L "$p" ]; then printf "%s\\0" "$p"; fi'


class DiskError(RuntimeError):
    pass


def states(events: list[Event]) -> list[dict[str, str] | None]:
    """The sandbox's recorded files at each event (path without the leading slash -> blob).

    An event with no record of its own (a note the harness added before the first scan
    of a forked run, say) takes the last recorded state. None until the first record.
    """
    out: list[dict[str, str] | None] = []
    last: dict[str, str] | None = None
    for e in events:
        if e.disk is not None:
            last = e.disk
        out.append(last)
    return out


def _stamp(epoch: int) -> str:
    return time.strftime("%Y%m%d%H%M.%S", time.gmtime(max(epoch, 0)))


class DiskWatch:
    def __init__(self, store: Store, host_dir: str | Path, *, roots: tuple[str, ...] | list[str] = ("/",),
                 prune: tuple[str, ...] | list[str] = (), scratch: str = SCRATCH, max_file: int = 1 << 20,
                 max_total: int = 64 << 20, timeout: float = 180):
        self.store, self.scratch, self.max_file, self.max_total, self.timeout = store, scratch, max_file, max_total, timeout
        self.roots = [r.rstrip("/") or "/" for r in roots]
        self.prune = sorted({p.rstrip("/") for p in (*PRUNE, *prune, scratch) if p.rstrip("/")})
        self.host = Path(host_dir)
        self.host.mkdir(parents=True, exist_ok=True)
        self.files: dict[str, tuple[str, str]] = {}  # sandbox path -> (mode, blob sha)
        self.unstored: dict[str, str] = {}  # sandbox path -> why its content is not in the record
        self.since: int | None = None  # sandbox clock when the last scan began
        self.scans = 0
        self._notes: dict[str, Any] = {}
        self._tree: Tree | None = None

    @property
    def ready(self) -> bool:
        return self.since is not None

    # ------------------------------------------------------------------ state

    def tree(self) -> Tree | None:
        """The recorded files as a tree for `Store.commit(disk=...)`. None before the baseline."""
        if self.since is None:
            return None
        if self._tree is None:
            rows = sorted((path.lstrip("/"), mode, sha) for path, (mode, sha) in self.files.items())
            self._tree = Tree([(mode, sha, rel) for rel, mode, sha in rows], {rel: sha for rel, _, sha in rows})
        return self._tree

    def take_notes(self) -> dict | None:
        """What the tree cannot show (how long the scan took, files too large to store, a failed
        scan), handed over once and stored in the next commit's `extra["disk"]`."""
        notes, self._notes = self._notes, {}
        return notes or None

    def failed(self, error: BaseException) -> None:
        self._notes["error"] = f"{type(error).__name__}: {error}"[:300]

    # ------------------------------------------------------------------- scan

    async def _exec(self, environment: Any, script: str) -> dict[str, str]:
        r = await environment.exec(command=script, timeout_sec=self.timeout)
        out: dict[str, str] = {}
        for line in (getattr(r, "stdout", "") or "").splitlines():
            if line.startswith("CTXVC "):
                key, _, value = line[6:].partition(" ")
                out[key] = value.strip()
        if "NOW" not in out or not out["NOW"].isdigit():
            err = (getattr(r, "stderr", "") or "").strip().splitlines()
            raise DiskError(f"the sandbox scan did not finish (exit {getattr(r, 'return_code', None)}): "
                            + (err[-1][:200] if err else out.get("FAIL", "no output")))
        return out

    async def baseline(self, environment: Any) -> None:
        """Mark the starting point. Files that change after this call are the run's own."""
        d = shlex.quote(self.scratch)
        # Linux stamps files with a coarse clock (a few milliseconds a tick), and `find -cnewer` wants a strictly
        # later stamp: a file written in the same tick as the marker would be missed. The pause puts any write
        # made after this call returns in a later tick.
        out = await self._exec(environment, f'mkdir -p {d} && touch {d}/mark && sleep 0.02 && echo "CTXVC NOW $(date +%s)"')
        self.since = int(out["NOW"])

    def _find(self, size: str) -> str:
        roots = " ".join(shlex.quote(r) for r in self.roots)
        prune = " -o ".join(f"-path {shlex.quote(p)}" for p in self.prune)
        return f'find {roots} \\( {prune} \\) -prune -o -type f -cnewer "$D/mark" {size} -print0 2>/dev/null'

    async def scan(self, environment: Any) -> dict[str, list[str]]:
        """Bring the record up to date. Returns {"written": [...], "removed": [...], "not_stored": [...]}."""
        if self.since is None:
            raise DiskError("baseline() must run before the first scan")
        began = time.monotonic()
        tracked = sorted(set(self.files) | set(self.unstored))
        inline = " ".join(shlex.quote(p) for p in tracked)
        try:
            inline.encode("utf-8")
            upload = len(inline) > INLINE
        except UnicodeEncodeError:  # a name that is not valid UTF-8 cannot be written into the command
            upload = True
        if upload:
            lst = self.host / "tracked"
            lst.write_bytes(b"".join(p.encode("utf-8", "surrogateescape") + b"\0" for p in tracked))
            await environment.exec(command=f"mkdir -p {shlex.quote(self.scratch)}", timeout_sec=self.timeout)
            await environment.upload_file(str(lst), f"{self.scratch}/tracked")
            gone = f"xargs -0 sh -c 'for p; do {_GONE}; done' sh < \"$D/tracked\" >> \"$D/gone\""
        else:
            gone = f"for p in {inline}; do {_GONE}; done >> \"$D/gone\"" if tracked else ":"
        cap = self.max_file + 1
        script = "\n".join([
            f"D={shlex.quote(self.scratch)}",
            'mkdir -p "$D" 2>/dev/null || { echo "CTXVC FAIL cannot create $D"; exit 0; }',
            'touch "$D/next"',
            "N=$(date +%s)",
            # The marker left by the last scan is trusted only if it is no later than that scan.
            f'TZ=UTC0 touch -t {_stamp(self.since + 1)} "$D/hi"',
            f'if [ ! -f "$D/mark" ] || [ "$D/mark" -nt "$D/hi" ]; then TZ=UTC0 touch -t {_stamp(self.since - 1)} "$D/mark"; '
            'echo "CTXVC RESET 1"; fi',
            f'{self._find(f"-size -{cap}c")} > "$D/small"',
            f'{self._find(f"! -size -{cap}c")} > "$D/big"',
            ': > "$D/gone"',
            gone,
            'mv "$D/next" "$D/mark"',
            'if [ -s "$D/small" ]; then tar -cPf "$D/files.tar" --null -T "$D/small" 2>/dev/null; else : > "$D/files.tar"; fi',
            'for f in small big gone; do echo "CTXVC $f $(base64 < "$D/$f" | tr -d \'\\n\')"; done',
            'B=$(wc -c < "$D/files.tar" | tr -d \' \')',
            'echo "CTXVC BYTES $B"',
            # A small archive comes back in this command's output. A larger one waits to be copied out.
            f'if [ "$B" -le {INLINE_TAR} ]; then echo "CTXVC tar $(base64 < "$D/files.tar" | tr -d \'\\n\')"; fi',
            f'if [ "$B" -le {INLINE_TAR} ] || [ "$B" -gt {self.max_total} ]; then rm -f "$D/files.tar"; fi',
            'rm -f "$D/small" "$D/big" "$D/gone" "$D/tracked" "$D/hi"',
            'echo "CTXVC NOW $N"',
        ])
        out = await self._exec(environment, script)

        def paths(key: str) -> list[str]:
            raw = base64.b64decode(out.get(key, "") or "")
            return [p.decode("utf-8", "surrogateescape") for p in raw.split(b"\0") if p]

        small, big, removed = paths("small"), paths("big"), paths("gone")
        before = (dict(self.files), dict(self.unstored))
        for p in removed:
            self.files.pop(p, None)
            self.unstored.pop(p, None)
        for p in big:
            self.files.pop(p, None)
            self.unstored[p] = f"larger than {self.max_file} bytes"
        written: list[str] = []
        total = int(out.get("BYTES") or 0)
        if small and total > self.max_total:
            for p in small:
                self.files.pop(p, None)
                self.unstored[p] = f"one command changed {total} bytes of files, over the limit of {self.max_total}"
        elif small:
            wanted = set(small)
            got: list[tuple[str, str, bytes]] = []
            with tempfile.TemporaryDirectory(dir=self.host) as tmp:
                if "tar" in out:
                    source: Any = io.BytesIO(base64.b64decode(out["tar"]))
                else:
                    local = Path(tmp) / "files.tar"
                    try:
                        await environment.download_file(f"{self.scratch}/files.tar", str(local))
                    finally:  # not left where the model's next command could read it
                        await environment.exec(command=f"rm -f {shlex.quote(self.scratch)}/files.tar", timeout_sec=self.timeout)
                    source = open(local, "rb")
                with source, tarfile.open(fileobj=source, errors="surrogateescape") as tar:
                    for m in tar:
                        path = "/" + m.name.lstrip("/")
                        if not m.isreg() or path not in wanted:  # only what the scan listed, and only its bytes
                            continue
                        fh = tar.extractfile(m)
                        data = fh.read(self.max_file + 1) if fh is not None else b""
                        if len(data) > self.max_file:  # grew between the listing and the copy
                            self.files.pop(path, None)
                            self.unstored[path] = f"larger than {self.max_file} bytes"
                            continue
                        got.append((path, "100755" if m.mode & 0o111 else "100644", data))
            for (path, mode, _), sha in zip(got, self.store.put_many([data for _, _, data in got])):
                if self.files.get(path) != (mode, sha):  # a wider scan lists files again that did not change
                    written.append(path)
                self.files[path] = (mode, sha)
                self.unstored.pop(path, None)
        not_stored = sorted(p for p in set(big) | set(small) if p in self.unstored)
        if not_stored:
            self._notes["not_stored"] = {p: self.unstored[p] for p in not_stored}
        if "RESET" in out:
            self._notes["marker_reset"] = True
        if (dict(self.files), dict(self.unstored)) != before:
            self._tree = None
        self.since = int(out["NOW"])
        self.scans += 1
        self._notes["seconds"] = round(time.monotonic() - began, 2)  # what recording the disk cost this turn
        return {"written": sorted(written), "removed": sorted(removed), "not_stored": not_stored}
