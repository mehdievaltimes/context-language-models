"""Has the task data an edit removes been saved to a file?

On a streamed task (ContextBench) the data the model must keep arrives in its context.
When an edit removes such data, it survives for the model only if a command wrote it
to a file. `Custody` answers that for each edit, from the task input seen so far and
the files the disk record holds.

A line of task input is task data if it holds an identifier (a run of four or more
letters or digits, at least one a digit) that occurs in no other line of task input so
far: a key, a value's checksum, a needle's id. Batch markers, instructions and prose have
no such identifier. A line of text holds a task line if it has all of its identifiers
and all but at most one in ten (at least one) of its other words, in any order and
format: `K00001=ember fathom` holds `SET K00001 = ember fathom`, and `K00001=...#06024fe6`
does not. An edit loses a task line if some line of the context held it before the edit
and none does after, wherever it was: in the task's own message or in a copy the model
made. The line is saved if a line of a file the run wrote holds it.

    custody = Custody()
    custody.add_input(text_of_each_task_message)
    check = custody.check(context_before, context_after, {path: blob}, store.text)
    check.missing    # lines that left the context and are in no file

The same record answers the reverse question at read time. When a command names a task
identifier and its output does not show it, `locate` says where the task line naming
it is now: in a file the run wrote, or in the removed-context copy (or nowhere, if it
is still in the context and the model can see it).

And it answers the question the model's own notes answer, from the files instead of the
notes: `manifest` says, for every line of task data delivered so far, which files hold it,
whether the context does, and which lines are in neither, grouped by the block they came in.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Iterable

TOKEN = re.compile(r"[A-Za-z0-9]*[0-9][A-Za-z0-9]*")  # kept only if 4+ characters
WORD = re.compile(r"[A-Za-z0-9]+")
EXAMPLE = 80  # characters of a missing line quoted back to the model
BEGIN = re.compile(r"^<<<\S+ (\S+) BEGIN\b")
END = re.compile(r"^<<<\S+ \S+ END>>>")
MOST_GROUPS = 6  # blocks or ranges of blocks named in one part of the storage note

CHECK_NOTE = {
    "guard": """

## Memory check

When an edit of yours would remove lines the task gave you, the harness first looks for each of those lines in the files your commands have written. If any of them is in no file, the edit is not applied, and the harness says how many lines are missing and shows one. Write them to a file first; a file written by the same command counts.""",
    "note": """

## Memory check

When an edit of yours removes lines the task gave you, the harness looks for each of those lines in the files your commands have written. Its receipt for the edit says how many are in files and how many are in no file.""",
}


HINT_NOTE = {
    "pointer": """

## Lookup check

When a command of yours looks for something the task gave you and its output does not show it, the harness says where that line is now: in a file you wrote, or in the removed-context folder, with a command that prints it.""",
    "quote": """

## Lookup check

When a command of yours looks for something the task gave you and its output does not show it, the harness says where that line is now. If it is in a file you wrote, the harness names the file. If it is only in the removed-context folder, the harness shows you the line.""",
}


MANIFEST_NOTE = """

## Storage check

After a command that changes which lines of task data your files or your context hold, the harness adds a line to that command's output: how many lines of task data your files hold, and in which files, how many your context holds, and how many are in neither, by the block each line came in. It is read from the files and the context themselves, not from your notes."""


def _ids(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text) if len(t) >= 4]


def _norm(line: str) -> str:
    return " ".join(line.split())


def _words(line: str) -> frozenset[str]:
    # A command rendered on one line carries its line breaks as a literal \n.
    return frozenset(WORD.findall(line.replace("\\n", " ").replace("\\t", " ")))


@dataclass
class Check:
    lost: int = 0  # lines of task data that left the context
    saved: dict[str, int] = field(default_factory=dict)  # file -> how many of them are there
    missing: list[str] = field(default_factory=list)  # the ones in no file

    def summary(self) -> dict:
        return {"lost": self.lost, "saved": dict(self.saved), "missing": len(self.missing)}


@dataclass
class Hint:
    key: str  # the identifier the command named
    where: str  # "file" (a file the run wrote) or "removed" (the removed-context copy)
    path: str  # sandbox path
    lineno: int  # 1-based line in that file
    line: str  # the task line
    step: int | None = None  # when it left the context (removed copy only)
    who: str | None = None  # what removed it (removed copy only)

    def summary(self) -> dict:
        return {"key": self.key, "where": self.where, "path": self.path, "line": self.lineno, "step": self.step}


@dataclass
class Manifest:
    total: int = 0  # lines of task data delivered so far
    files: dict[str, list[str]] = field(default_factory=dict)  # file -> the lines of task data it holds
    in_files: int = 0  # lines that at least one file holds
    context: list[str] = field(default_factory=list)  # lines the context holds
    nowhere: list[str] = field(default_factory=list)  # lines that no file and not the context holds
    block: dict[str, str] = field(default_factory=dict)  # line -> the block it came in, when it came in one
    sizes: Counter = field(default_factory=Counter)  # block -> its lines of task data

    def summary(self) -> dict:
        return {"total": self.total, "in_files": self.in_files,
                "files": {path: len(lines) for path, lines in sorted(self.files.items())},
                "context": len(self.context), "nowhere": len(self.nowhere)}


def _index(rows: list[tuple[str, frozenset[str]]]) -> dict[str, list[int]]:
    at: dict[str, list[int]] = {}
    for i, (_, words) in enumerate(rows):
        for w in words:
            at.setdefault(w, []).append(i)
    return at


class Custody:
    def __init__(self, max_files: int = 2000):
        self.counts: Counter[str] = Counter()
        self.lines: dict[str, None] = {}  # every line of task input, whitespace normalised, in order
        self.block: dict[str, str] = {}  # line of task input -> the block it came in (`0003` for SET-BATCH 0003#...)
        self.max_files = max_files
        self._lines: dict[str, list[frozenset[str]]] = {}  # blob -> the tokens of each of its lines

    def add_input(self, text: str) -> None:
        block = None
        for line in text.splitlines():
            self.counts.update(set(_ids(line)))
            norm = _norm(line)
            self.lines.setdefault(norm)
            if m := BEGIN.match(norm):
                block = m.group(1).split("#")[0]
            elif block and END.match(norm):
                block = None
            elif block:
                self.block.setdefault(norm, block)

    def keys(self, line: str) -> frozenset[str]:
        """The tokens that tie this line to one line of task input. Empty: not task data."""
        if _norm(line) not in self.lines:
            return frozenset()
        return frozenset(t for t in _ids(line) if self.counts.get(t) == 1)

    def _file(self, sha: str, read: Callable[[str], str]) -> list[frozenset[str]]:
        if sha not in self._lines:
            text = read(sha)
            # A binary file (a .pyc the model's python3 left behind, say) holds no saved lines.
            self._lines[sha] = [] if "\x00" in text else [_words(line) for line in text.splitlines()]
        return self._lines[sha]

    @staticmethod
    def _holds(words: frozenset[str], keys: frozenset[str], rest: frozenset[str]) -> bool:
        return keys <= words and len(rest - words) <= max(1, len(rest) // 10)

    def mentioned(self, text: str) -> list[str]:
        """Identifiers from the task input that `text` names, in order, each once."""
        return list(dict.fromkeys(t for t in _ids(text) if self.counts.get(t)))

    def locate(self, key: str, context: str, files: dict[str, str], read: Callable[[str], str],
               removed: Iterable[tuple[str, int, int | None, str | None, str]] = ()) -> Hint | None:
        """Where the task line naming `key` is now. None if no task line names it, if the context
        still holds it (the model can see it), or if it is nowhere the model could read.

        `removed` yields (sandbox path, line number, step, who removed it, text) for each line of
        the removed-context copy."""
        lines = [(line, k, _words(line) - k) for line in self.lines if (k := self.keys(line)) and key in _words(line)]
        if not lines:
            return None
        if any(self._holds(w, k, rest) for w in map(_words, context.splitlines()) for _, k, rest in lines):
            return None
        for path, sha in sorted(files.items())[: self.max_files]:
            for i, words in enumerate(self._file(sha, read), 1):
                for line, k, rest in lines:
                    if self._holds(words, k, rest):
                        return Hint(key, "file", path, i, line)
        for path, i, step, who, text in removed:
            words = _words(text)
            for line, k, rest in lines:
                if self._holds(words, k, rest):
                    return Hint(key, "removed", path, i, line, step, who)
        return None

    def check(self, before: str, after: str, files: dict[str, str], read: Callable[[str], str]) -> Check:
        """`files`: sandbox path -> blob of each file the run has written. `read(blob)` -> its text."""
        data = [(line, k, _words(line) - k) for line in self.lines if (k := self.keys(line))]
        out = Check()
        if not data:
            return out

        def index(rows: list[tuple[str, frozenset[str]]]) -> dict[str, list[int]]:
            at: dict[str, list[int]] = {}
            for i, (_, words) in enumerate(rows):
                for w in words:
                    at.setdefault(w, []).append(i)
            return at

        def held(rows: list[tuple[str, frozenset[str]]], at: dict[str, list[int]], keys: frozenset[str],
                 rest: frozenset[str]) -> str | None:
            for i in at.get(min(keys), ()):
                if self._holds(rows[i][1], keys, rest):
                    return rows[i][0]
            return None

        texts = {}
        for name, text in (("before", before), ("after", after)):
            rows = [(name, _words(line)) for line in text.splitlines()]
            texts[name] = (rows, index(rows))
        lost = [(line, k, rest) for line, k, rest in data
                if held(*texts["before"], k, rest) and not held(*texts["after"], k, rest)]
        out.lost = len(lost)
        if not lost:
            return out
        rows = [(path, words) for path, sha in sorted(files.items())[: self.max_files] for words in self._file(sha, read)]
        at = index(rows)
        for line, k, rest in lost:
            path = held(rows, at, k, rest)
            if path is not None:
                out.saved[path] = out.saved.get(path, 0) + 1
            else:
                out.missing.append(line)
        return out

    def manifest(self, context: str, files: dict[str, str], read: Callable[[str], str]) -> Manifest:
        """Where each line of task data delivered so far is now. `context` is the editable context
        as the model sees it; `files` maps the sandbox path of each file the run wrote to its blob.

        When the task delivers its data in blocks, only lines inside a block count: an instruction
        can hold an identifier of its own (an example command, say) without being data."""
        data = [(line, k, _words(line) - k) for line in self.lines
                if (k := self.keys(line)) and (not self.block or line in self.block)]
        out = Manifest(total=len(data))
        for line, _, _ in data:
            if line in self.block:
                out.block[line] = self.block[line]
                out.sizes[self.block[line]] += 1
        if not data:
            return out
        ctx = [("context", _words(line)) for line in context.splitlines()]
        rows = [(path, words) for path, sha in sorted(files.items())[: self.max_files] for words in self._file(sha, read)]
        ctx_at, at = _index(ctx), _index(rows)

        def holders(rows: list[tuple[str, frozenset[str]]], at: dict[str, list[int]], keys: frozenset[str],
                    rest: frozenset[str]) -> set[str]:
            return {rows[i][0] for i in at.get(min(keys), ()) if self._holds(rows[i][1], keys, rest)}

        for line, k, rest in data:
            paths = holders(rows, at, k, rest)
            for path in sorted(paths):
                out.files.setdefault(path, []).append(line)
            out.in_files += bool(paths)
            if holders(ctx, ctx_at, k, rest):
                out.context.append(line)
            elif not paths:
                out.nowhere.append(line)
        return out


def _example(line: str) -> str:
    line = " ".join(line.split()).replace("`", "'")
    return line if len(line) <= EXAMPLE else line[:EXAMPLE] + "..."


def _files(saved: dict[str, int]) -> str:
    names = sorted(saved)
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def blocked_note(c: Check) -> str:
    """The harness's note when the guard refuses an edit."""
    saved = f" {sum(c.saved.values())} are in files ({_files(c.saved)});" if c.saved else ""
    return (f"\n[LIVE_CTX_MAIN.txt: edit NOT applied by the memory check. It would remove {c.lost} lines the task "
            f"gave you;{saved} {len(c.missing)} are in no file, for example `{_example(c.missing[0])}`. Your context "
            f"is unchanged. Write those lines to a file first (a file written by the same command counts), "
            f"then edit again.]")


def receipt_note(c: Check) -> str:
    """Added to the harness's receipt for an applied edit. Empty if the edit removed no task data."""
    if not c.lost:
        return ""
    parts = []
    if c.saved:
        parts.append(f"{sum(c.saved.values())} are in files ({_files(c.saved)})")
    if c.missing:
        parts.append(f"{len(c.missing)} are in no file, for example `{_example(c.missing[0])}`")
    return f"\n[memory check: this edit removed {c.lost} lines the task gave you; " + "; ".join(parts) + ".]"


def _blocks(lines: list[str], m: Manifest) -> str:
    """`blocks 0000-0003, 0005 (19 of 20 lines)`: the blocks these lines came in, consecutive whole
    blocks as a range, a block only partly among them with how much of it is."""
    have = Counter(m.block.get(line) for line in lines)
    named = sorted(b for b in have if b is not None)
    items: list[str] = []
    run: list[str] = []

    def flush() -> None:
        if run:
            items.append(run[0] if len(run) == 1 else f"{run[0]}-{run[-1]}")
            run.clear()

    for b in named:
        if have[b] != m.sizes[b]:
            flush()
            items.append(f"{b} ({have[b]} of {m.sizes[b]} lines)")
        elif run and b.isdigit() and run[-1].isdigit() and len(b) == len(run[-1]) and int(b) == int(run[-1]) + 1:
            run.append(b)
        else:
            flush()
            run.append(b)
    flush()
    parts = []
    if named:
        shown = ", ".join(items[:MOST_GROUPS]) + (f", and {len(items) - MOST_GROUPS} more" if len(items) > MOST_GROUPS else "")
        parts.append(("blocks " if len(named) > 1 else "block ") + shown)
    if have.get(None):
        parts.append(f"{have[None]} lines outside any block")
    return ", ".join(parts)


def manifest_note(m: Manifest) -> str:
    """The harness's storage line after a command. Empty if no task data has arrived yet."""
    if not m.total:
        return ""
    files = sorted(m.files.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    where = "; ".join(f"{path}: {_blocks(lines, m)}" for path, lines in files[:3])
    if len(files) > 3:
        where += f"; and {len(files) - 3} more files"
    parts = [f"of the {m.total} lines of task data so far, your files hold {m.in_files}" + (f" ({where})" if files else "")]
    parts.append(f"your context holds {len(m.context)}" + (f" ({_blocks(m.context, m)})" if m.context else ""))
    if m.nowhere:
        parts.append(f"{len(m.nowhere)} are in no file and not in your context ({_blocks(m.nowhere, m)})")
    return "\n[storage check: " + "; ".join(parts) + ".]"


def hint_note(h: Hint, mode: str) -> str:
    """The harness's note after a command whose output did not show an identifier it named."""
    if h.where == "file":
        return f"\n[lookup check: {h.key} is not in this output, but {h.path} holds its line (line {h.lineno}).]"
    left = f"It left your context at step {h.step}" + (f", removed by {h.who}" if h.who else "")
    if mode == "quote":
        return (f"\n[lookup check: {h.key} is not in this output, your context or your files. {left}. "
                f"The line the task gave you: {_norm(h.line)}]")
    return (f"\n[lookup check: {h.key} is not in this output, your context or your files. {left}; it is kept "
            f"in {h.path}. To print it: sed -n '{h.lineno}p' {h.path}]")
