"""Record, recall and replay for the reference CLM harness.

Targets facebookresearch/context-language-models at commit 4831982. Nothing
upstream is modified: `instrument()` wraps the harness's own ContextEnv and
BudgetController objects, and `versioned(ClmAgent)` returns a subclass that
does that wiring and adds two overrides.

    harbor trial start ... -a ctxvc.clm:VersionedClmAgent     (ctxvc and clm/ on PYTHONPATH)

RECORD. In that harness the context is a message list held on the host. Before
each command the editable part is rendered to a file in the sandbox; afterwards
the file is read back and, if it changed and passes the size gate, parsed into a
new message list. The store commits three files:

    LIVE_CTX_MAIN.txt   the editable region exactly as the model sees it
    PINNED.txt          the pinned prefix (system prompt, task, rollback ledger)
    messages.json       the exact message list, for restoring a state

Events, in the order the harness produces them (step = index of the model call):

    system/init, user/append          the opening prompt and task
    harness/remind                    budget nudge, final-turn or finalize notice
    harness/rollback                  newest turns dropped at the context limit
    model/exec                        the command ran and left the file alone
    model/edit                        the file as the model left it (raw, before the harness parses it)
    harness/apply | harness/reject    what the harness made of that edit
    model/append, tool/append         the turn's assistant message and tool output
    researcher/intervene              a change made at a fork (replay only)

RECALL (`ctxvc_recall=true`). Everything removed from the context, by a model
edit or a rollback, is copied into a folder in the sandbox, one file per turn,
and the system prompt says so. The copy is derived from the host history, so
the model can damage its copy but not the record. With `ctxvc_lookup=true` a small
command, `lookup.py` (lookup.py in this package), sits beside the copy: `find` searches it,
`show` prints part of a turn, `log` lists the removals. Its output is capped, and `find`
says whether a line came from the task or tool output or from the model itself.

REPLAY (`ctxvc_fork=<commit>`). Continue from the end of that commit's turn on a
new branch `cf/<name>/<i>` of the same store, optionally after an intervention
(`ctxvc_intervention`): `revert` (undo the edit made in that turn), `fold` (apply only
the harness's role change, no text change), `drop:<regex>` (delete matching text) or
`module:function` (any change to the message list).
The message list and the harness's own counters are restored. The sandbox is rebuilt
by re-running every recorded command in the fresh container, each against the context
file it originally saw; a `harness/restore` commit reports how many outputs matched the
recorded ones. On a ContextBench task the operation stream is advanced to the fork point.

DISK (`ctxvc_disk=true`, or a colon-separated list of folders to watch). After every
command the sandbox is asked which files changed, and the commit for that command
carries them under `disk/` (see disk.py). The model's notes about what it saved can
then be checked against what was on the disk at that commit. At a fork, the rebuilt
sandbox's files are compared with the recorded ones and the `harness/restore` commit
says how many match.

BACKFILL (`ctxvc_fork=<last commit> ctxvc_backfill=true`). For a run recorded without
DISK: re-run its commands in a fresh container, scan after each, and write a branch
`disk/<branch>` that repeats every event of the run with the files attached. No model
is called. Each copied command says whether its output matched the recorded one, which
is the evidence that the rebuilt files are the files the run had.

CHECK (`ctxvc_check=note|guard`, needs DISK, ContextBench tasks). When an edit removes
lines the task stream delivered, look for each of them in the files the run has written
(see custody.py). `note`: the edit's receipt says how many are in files and how many are
in no file. `guard`: an edit that would remove task data found in no file is not applied,
and the model is told which lines are missing. The system prompt describes the rule.

HINT (`ctxvc_hint=pointer|quote`, needs RECALL, ContextBench tasks). When a command names
an identifier the task gave (a key, say) and its output does not show it, and the task
line naming it is no longer in the context, the harness says where that line is: in a
file the run wrote (needs DISK), or in the removed-context copy, with the `sed` command
that prints it (`pointer`) or the line itself (`quote`).

MANIFEST (`ctxvc_manifest=true`, needs DISK, ContextBench tasks). After a command that changes
which lines of task data the files or the context hold, its output gets one line read from the
disk record and the context: how many lines of task data the files hold and which files, how
many the context holds, and which are in neither, by block. The model's own notes say the same
thing, and are often wrong; this line cannot be edited into agreement with them.

EDIT (`ctxvc_edit=true`). A small command, `ctx.py` (ctx_tool.py in this package), is put in the
sandbox and described in the system prompt: `cut` and `save` take a block of task data out of the
context file by name, the way the method texts' python snippets do, so the model types no code. It
edits the mirror like any command, and the harness applies the edit as usual. A command that uses
it is flagged `cause.edit_tool`.

GIT (`ctxvc_git=true`). Every version of the editable context is also a commit of a second
git repository, derived from the record and copied into the sandbox (see History), and the
system prompt says how to search it with ordinary git (`log -S`, `show`). It needs git in
the task image (scripts/make_git_image.sh). A command that reads it is flagged `cause.history`.
With `ctxvc_lookup=true` a small command, `lookup.py` (history_lookup.py in this package), sits in
the repository and the system prompt describes it in place of the git recipes: `find` searches the
lines the task gave, and `count` counts lines of task data, each once, so the questions, the
model's own searches and its notes are never counted.
"""

from __future__ import annotations

import copy
import importlib
import json
import logging
import re
import shlex
import shutil
import subprocess
import tarfile
import textwrap
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .custody import (CHECK_NOTE, HINT_NOTE, MANIFEST_NOTE, Custody, Hint, blocked_note, hint_note, manifest_note,
                      receipt_note)
from .disk import DiskWatch, states as disk_states
from .store import Event, Store

MIRROR = "LIVE_CTX_MAIN.txt"
PINNED = "PINNED.txt"
MESSAGES = "messages.json"

log = logging.getLogger(__name__)
Messages = list[dict[str, Any]]

_HEADER = re.compile(r"^\[\[CTX_TURN\s+\d+\s+role=[A-Za-z]+\]\]\s*$")

RECALL_NOTE = """

## Removed context

Anything removed from your context, by your own edits or by a rollback at the context limit, is kept in `{dir}/step-NNNN.txt` (one file per turn in which something was removed; `{dir}/LOG.txt` lists them, with the reason you gave for each edit). Text is kept as it was, except that a command you ran is shown one line per line and very long lines are wrapped. These files are outside your context and cost nothing until you read them, but whatever you print from them counts against your context. If you need something you deleted, search for that one thing and keep the output short, for example `grep -h 'pattern' {dir}/step-*.txt | sort -u | head -3`, and copy back only what you need."""

LOOKUP_NOTE = """

## Removed context

Anything removed from your context, by your own edits or by a rollback at the context limit, is kept outside it in `{dir}`. Read it with `python3 {dir}/lookup.py`:

- `find PATTERN` searches everything removed (a regular expression; `-i` ignores case, `-n N` shows N matches, `--given` skips lines you wrote yourself). Each match shows the file and line, whether the line came from the task or a tool's output (`given`) or from you (`wrote`), and the line.
- `show STEP [FROM:TO]` prints a removed turn, or only those lines of it.
- `log` lists every removal, with the reason you gave for each edit.

What it prints counts against your context, so it prints little: search for one thing at a time. To get something back, print it and copy it where you need it (`python3 {dir}/lookup.py show 9 80:90 >> notes.txt`)."""
LOOKUP_SCRIPT = Path(__file__).with_name("lookup.py")

HISTORY_NOTE = """

## Context history

Every version of your context is kept outside it, as commits in a git repository at `{dir}`. Each commit is one change to your context, saved as the file `context.txt`, and its message gives the step and what made the change: new task input, the output of a command, your own edit (with the reason you gave), or a rollback at the context limit. Reading it costs nothing until you print something, and whatever you print counts against your context, so search for one thing at a time and keep the output short:

- `git -C {dir} log -p -S 'TEXT' | grep -m3 'TEXT'` prints the lines holding TEXT as they entered (`+`) or left (`-`) your context, newest first.
- `git -C {dir} log --oneline -S 'TEXT'` lists the commits where TEXT entered or left it, and `git -C {dir} show COMMIT~1:context.txt | grep -m3 'TEXT'` prints it as it was just before COMMIT.
- `git -C {dir} log --oneline -10` lists the latest changes.

Never print a whole version of `context.txt`. To keep something you find, copy just that line where you need it.

To go back to an earlier version, write it over your context file instead of printing it (`git -C {dir} show COMMIT:context.txt > <your context file>`). Your context then reads as it did at that commit, and whatever arrived after it is gone from your context but stays in this history."""

HISTORY_LOOKUP_NOTE = """

## Context history

Every version of your context is kept outside it, as commits in a git repository at `{dir}`: one commit per change, from new task input, the output of a command, your own edit or a rollback at the context limit. Search it with `python3 {dir}/lookup.py`:

- `find PATTERN` prints the lines the task gave you that match (a regular expression; `-i` ignores case, `-n N` shows N matches, `--all` also searches command outputs and your own turns). Each match says where the line came from (`data` for a line inside a block of task data, `task` for other task input such as a question), the step it arrived at, and whether it is still in your context.
- `count PATTERN` prints how many lines of task data match, each line counted once. Questions, the output of your searches and your own notes are never counted.

Reading the history costs nothing until you print something, and whatever you print counts against your context, so search for one thing at a time. To keep something you find, copy just that line where you need it.

To go back to an earlier version, write it over your context file instead of printing it: `git -C {dir} log --oneline -10` lists the latest changes, and `git -C {dir} show COMMIT:context.txt > <your context file>` restores one. Your context then reads as it did at that commit, and whatever arrived after it is gone from your context but stays in this history."""
HISTORY_LOOKUP_SCRIPT = Path(__file__).with_name("history_lookup.py")

EDIT_NOTE = """

## Editing commands

Besides editing `{ctx}` yourself, you can cut a block of task data out of your context by name with `python3 {tool}` (a block runs from a line `<<<NAME id BEGIN ...>>>` to its `END` line):

- `cut [BLOCK]` cuts the block, the oldest one in your context if you name none, and leaves one line in its place, `[block ID cut]`. It also cuts your own turns and the harness's notes since your last cut, which would otherwise pile up (`--only` cuts just the block).
- `save [BLOCK] [--to FILE]` first writes the block to a file (`{saved}/block-ID.txt` unless you name one) and reads it back, then cuts it, leaving `[block ID saved to FILE]` in its place.
- `list` shows the blocks in your context.

If the block is not there, or the file does not read back as written, nothing is changed and the command fails, so `python3 {tool} cut && echo READY_FOR_NEXT_OP` does not move on. The harness's note after the command says whether the edit was applied, as for any edit of yours."""
EDIT_SCRIPT = Path(__file__).with_name("ctx_tool.py")


def edit_tool_text(context_file: str, save_dir: str) -> str:
    """The sandbox's copy of ctx_tool.py, pointed at this harness's context file."""
    text = EDIT_SCRIPT.read_text(encoding="utf-8")
    for old, new in (('CONTEXT = "/tmp/.live_ctx/LIVE_CTX_MAIN.txt"', f"CONTEXT = {context_file!r}"),
                     ('SAVE_DIR = "/tmp/ctx_saved"', f"SAVE_DIR = {save_dir!r}")):
        if old not in text:
            raise RuntimeError(f"ctx_tool.py no longer has the line {old!r}")
        text = text.replace(old, new, 1)
    return text


def _content(msg: dict) -> str:
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(p if isinstance(p, str) else str(p.get("text", "")) for p in c if isinstance(p, (str, dict)))
    return ""


def thought_of(msg: dict) -> str | None:
    """What the model said before acting: its reasoning, then any visible text."""
    parts = [p for p in (msg.get("reasoning_content"), _content(msg)) if isinstance(p, str) and p.strip()]
    return "\n".join(parts) or None


def command_of(msg: dict) -> str | None:
    for tc in msg.get("tool_calls") or []:
        args = ((tc or {}).get("function") or {}).get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                return None
        if isinstance(args, dict) and args.get("command") is not None:
            return str(args["command"])
    return None


# ------------------------------------------------------------------- record


class Recorder:
    """Commits the harness's message list. Each public method is one hook point."""

    def __init__(self, store: Store, staging: str | Path, render: Callable[[Messages, int], str], *,
                 branch: str = "main", strict: bool = False, state: Callable[[], dict] | None = None,
                 recall_dir: str | None = None, is_task_input: Callable[[dict], bool] | None = None,
                 disk: DiskWatch | None = None, history_dir: str | None = None, tool_path: str | None = None):
        self.store, self.render, self.branch, self.strict = store, render, branch, strict
        self.state, self.recall_dir, self.disk, self.history_dir = state, recall_dir, disk, history_dir
        self.tool_path = tool_path  # the sandbox's editing command (ctxvc_edit)
        # True for a user-role message that is task input (e.g. a benchmark's next operation)
        # rather than a harness notice. Such messages are committed as user/append.
        self.is_task_input = is_task_input or (lambda m: False)
        self.staging = Path(staging)
        self.staging.mkdir(parents=True, exist_ok=True)
        self.last: Messages | None = None
        self.thought: str | None = None
        self.command: str | None = None
        self.decision: Any = None
        self.gaps = 0  # hooks that failed; the next commit carries the count
        self.task_steps = 0  # upstream's task-step counter (free compaction turns do not count)
        self._stepped: int | None = None

    # ---------------------------------------------------------------- commits

    def _commit(self, messages: Messages, protect: int, *, step: int, actor: str, kind: str,
                cause: dict | None = None, thought: str | None = None, mirror: str | None = None) -> Event:
        pinned = "\n\n".join(f"[[PINNED {i} role={m.get('role', 'user')}]]\n{_content(m)}"
                             for i, m in enumerate(messages[:protect], 1))
        (self.staging / PINNED).write_text(pinned + "\n", encoding="utf-8")
        text = self.render(messages, protect) if mirror is None else mirror
        (self.staging / MIRROR).write_text(text if text.endswith("\n") or not text else text + "\n", encoding="utf-8")
        (self.staging / MESSAGES).write_text(json.dumps(messages, indent=1, ensure_ascii=False, default=str) + "\n",
                                             encoding="utf-8")
        extra: dict[str, Any] = {"gaps": self.gaps} if self.gaps else {}
        if self.state is not None:
            extra["harness"] = {"task_steps": self.task_steps, "protect": protect, **self.state()}
        notes = self.disk.take_notes() if self.disk is not None else None
        if notes:
            extra["disk"] = notes
        ev = self.store.commit(self.staging, step=step, actor=actor, kind=kind, cause=cause, thought=thought,
                               branch=self.branch, extra=extra or None,
                               disk=self.disk.tree() if self.disk is not None else None)
        self.last = copy.deepcopy(messages)
        return ev

    def _safely(self, fn: Callable[[], None]) -> None:
        """A recorder that can crash a long run is worse than a gap, so by default failures are counted."""
        try:
            fn()
        except Exception:
            if self.strict:
                raise
            self.gaps += 1
            log.exception("ctxvc: recording failed; the next commit will carry gaps=%d", self.gaps)

    def _init(self, messages: Messages, protect: int) -> None:
        self._commit(messages[:1], 1, step=0, actor="system", kind="init")
        if len(messages) > 1:
            self._commit(messages[:protect], protect, step=0, actor="user", kind="append")
        extra = messages[protect:]
        if extra and all(self.is_task_input(m) for m in extra):
            self._tail(messages, protect, 0)
        elif extra:
            self._commit(messages, protect, step=0, actor="harness", kind="resume",
                         cause={"note": "context replayed from an earlier run"})

    def _tail(self, messages: Messages, protect: int, step: int) -> None:
        """Commit whatever was appended since the last commit, one event per message."""
        if self.last is None:
            return self._init(messages, protect)
        if messages == self.last:
            return
        n = len(self.last)
        if messages[:n] != self.last:
            self._commit(messages, protect, step=step, actor="harness", kind="update",
                         cause={"note": "context changed outside a recorded event"})
            return
        prev_role = None
        for i in range(n, len(messages)):
            role = messages[i].get("role")
            state = messages[: i + 1]
            if role == "assistant":
                if self._stepped != step:  # a turn with no command (no tool call, or a status query) costs a step
                    self.task_steps += 1
                    self._stepped = step
                self._commit(state, protect, step=step, actor="model", kind="append",
                             cause={"command": self.command}, thought=self.thought)
            elif role == "tool":
                self._commit(state, protect, step=step, actor="tool", kind="append",
                             cause={"tool": "bash", "command": self.command})
            elif self.is_task_input(messages[i]):  # released by this turn; the next turn works on it
                self._commit(state, protect, step=step, actor="user", kind="append",
                             cause={"source": "task stream"})
            else:  # a harness notice: a reply to this turn, or a reminder ahead of the next one
                reply = prev_role == "assistant"
                note = _content(messages[i]).strip().splitlines()[0][:160] if _content(messages[i]).strip() else ""
                self._commit(state, protect, step=step if reply else step + 1, actor="harness",
                             kind="append" if reply else "remind", cause={"note": note})
            prev_role = role

    # ------------------------------------------------------------------ hooks

    def before_evaluate(self, messages: Messages, protect: int, step: int) -> None:
        """Top of a loop iteration: the previous turn's appends are now in `messages`."""
        self._safely(lambda: self._tail(messages, protect, step))

    def after_evaluate(self, decision: Any) -> None:
        self.decision = decision

    def before_call(self, messages: Messages, protect: int, step: int) -> None:
        """Just before the model is called: commit what the budget check did."""
        def run() -> None:
            if self.last is None:
                return self._init(messages, protect)
            if messages == self.last:
                return
            dec = self.decision
            cause = {"action": getattr(dec, "action", None), **(getattr(dec, "log", None) or {})}
            n = len(self.last)
            if messages[:n] == self.last:
                for i in range(n, len(messages)):
                    self._commit(messages[: i + 1], protect, step=step, actor="harness", kind="remind", cause=cause)
            else:
                kind = "rollback" if cause["action"] == "rollback" else "update"
                self._commit(messages, protect, step=step, actor="harness", kind=kind,
                             cause={**cause, "turns_before": n, "turns_after": len(messages)})
        self._safely(run)

    def after_call(self, msg: dict) -> None:
        self.thought, self.command = thought_of(msg), command_of(msg)

    def after_step(self, command: str, before: Messages, rendered: str | None, read_back: str | None,
                   obs: Any, messages: Messages, protect: int, step: int) -> None:
        """After the command ran and the harness reconciled the file with the message list."""
        def run() -> None:
            result = getattr(obs, "result", None)
            code = getattr(result, "return_code", None)
            changed = bool(getattr(obs, "ctx_changed", False))
            quiet = not (getattr(result, "stdout", "") or "").strip() and not (getattr(result, "stderr", "") or "").strip()
            self._stepped = step
            if not (changed and quiet and code == 0):  # upstream: only a silent, successful compaction is free
                self.task_steps += 1
            base: dict[str, Any] = {"command": command, "exit": code}
            if self.recall_dir and self.recall_dir in command:
                base["recall"] = True
                if f"{self.recall_dir}/lookup.py" in command:
                    base["lookup"] = True
            if self.history_dir and self.history_dir in command:
                base["history"] = True
                if f"{self.history_dir}/lookup.py" in command:
                    base["lookup"] = True
            hints =getattr(obs, "ctxvc_hint", None)
            if hints:
                base["hint"] = hints
            stored = getattr(obs, "ctxvc_manifest", None)
            if stored:
                base["manifest"] = stored
            if self.tool_path and self.tool_path in command:
                base["edit_tool"] = True
            edited = rendered is not None and read_back is not None and read_back.strip() != rendered.strip()
            if not edited:
                self._commit(messages, protect, step=step, actor="model", kind="exec", thought=self.thought,
                             cause={**base, "touched_ctx": bool(getattr(obs, "touched_ctx", False))})
                return
            self._commit(before, protect, step=step, actor="model", kind="edit", cause=base,
                         thought=self.thought, mirror=read_back)
            note = (getattr(obs, "notes", "") or "").strip()
            check = getattr(obs, "ctxvc_check", None)
            extra = {"check": check} if check else {}
            if changed:
                roles = lambda ms: dict(Counter(str(m.get("role")) for m in ms[protect:]))  # noqa: E731
                self._commit(messages, protect, step=step, actor="harness", kind="apply",
                             cause={"note": note, "roles_before": roles(before), "roles_after": roles(messages), **extra})
            else:
                self._commit(before, protect, step=step, actor="harness", kind="reject", cause={"note": note, **extra})
        self._safely(run)

    def finish(self, messages: Messages, protect: int, step: int) -> None:
        self._safely(lambda: self._tail(messages, protect, step))


# ------------------------------------------------------------------- recall


_CALL = re.compile(r"^(.*?)\b(\w+) (\{\"command\".*\})\s*$")
MAX_LINE = 400  # no line in the removed copy is longer than this


def _readable(line: str) -> list[str]:
    """Lines for the removed copy, short enough that a search returns the match and little else.

    The mirror renders a tool call as ONE line, `bash {"command": "...\\n..."}`, however long the
    command was, and such a line can also turn up inside tool output (a search that matched the
    context file, say). The command is shown as it was typed, one line per line. Any line still
    longer than MAX_LINE is wrapped at spaces.
    """
    out = [line]
    m = _CALL.match(line)
    if m:
        try:
            args = json.loads(m.group(3))
        except ValueError:
            args = None
        if isinstance(args, dict) and isinstance(args.get("command"), str):
            out = [f"{m.group(1)}{m.group(2)} command:"] + args["command"].splitlines()
    short: list[str] = []
    for l in out:
        if len(l) <= MAX_LINE:
            short.append(l)
        else:
            short.extend(textwrap.wrap(l, MAX_LINE, break_long_words=True, break_on_hyphens=False,
                                       replace_whitespace=False, drop_whitespace=True) or [""])
    return short


def removed_text(before: str, after: str) -> str:
    """Lines of `before` that are gone from `after`, grouped under the turn header they sat in."""
    a, b = before.splitlines(), after.splitlines()
    headers: list[str | None] = []
    current = None
    for line in a:
        if _HEADER.match(line):
            current = line
        headers.append(current)
    out: list[str] = []
    shown: object = object()
    for tag, i1, i2, _, _ in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag not in ("delete", "replace"):
            continue
        for i in range(i1, i2):
            if _HEADER.match(a[i]) or not a[i].strip():
                continue
            if headers[i] != shown:
                if out:
                    out.append("")
                out.append(headers[i] or "[[no turn header]]")
                shown = headers[i]
            out.extend(_readable(a[i]))
    return "\n".join(out)


def receipt_pointer(sandbox_dir: str, step: int) -> str:
    """The line added to the harness's edit receipt: where the text this edit removed can be found."""
    return (f"\n[the text this edit removed is kept in {sandbox_dir}/step-{step:04d}.txt; "
            f"{sandbox_dir}/LOG.txt lists every removal and why]")


def _why(thought: str | None) -> str:
    """The model's own reason for an edit, on one line, for its history log."""
    text = " ".join((thought or "").split())
    return (text[:240] + "...") if len(text) > 240 else (text or "(no reasoning recorded)")


class Removed:
    """A copy, inside the sandbox, of everything removed from the context so far.

    Built from the host history each turn, so it also covers the turns before a fork.
    The model can read it with ordinary tools. Changing it changes only the copy.
    """

    def __init__(self, store: Store, branch: str, host_dir: str | Path, sandbox_dir: str, lookup: bool = False):
        self.store, self.branch, self.sandbox_dir = store, branch, sandbox_dir
        self.host = Path(host_dir)
        self.host.mkdir(parents=True, exist_ok=True)
        self.log_file = self.host / "LOG.txt"
        self.log_file.write_text("# step | characters removed | removed by | file | why\n", encoding="utf-8")
        self.done = 0
        self.pending: set[Path] = {self.log_file}
        if lookup:  # the model's command for reading the copy goes in beside it
            shutil.copyfile(LOOKUP_SCRIPT, self.host / LOOKUP_SCRIPT.name)
            self.pending.add(self.host / LOOKUP_SCRIPT.name)
        self.ready = False

    def _mirror(self, ev: Event) -> str:
        sha = ev.files.get(MIRROR)
        return self.store.text(sha) if sha else ""

    def update(self, limit: int | None = None) -> None:
        """Bring the copy up to date: with the whole branch, or with its first `limit` events."""
        events = self.store.log(self.branch)[:limit]
        i = self.done
        while i < len(events):
            e = events[i]
            if e.actor == "model" and e.kind == "edit":
                if i + 1 >= len(events):
                    break  # the harness has not yet said whether it applied the edit
                if events[i + 1].kind == "apply" and i > 0:
                    self._add(e.step, self._mirror(events[i - 1]), self._mirror(e), "your edit", _why(e.thought))
            elif e.kind == "rollback" and i > 0:
                self._add(e.step, self._mirror(events[i - 1]), self._mirror(e), "a rollback at the context limit",
                          "the context went over its limit, so the harness dropped the newest turns")
            i += 1
        self.done = i

    def _add(self, step: int, before: str, after: str, who: str, why: str) -> None:
        text = removed_text(before, after)
        if not text:
            return
        f = self.host / f"step-{step:04d}.txt"
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(f"# removed at step {step} by {who}\n{text}\n")
        with open(self.log_file, "a", encoding="utf-8") as fh:
            fh.write(f"{step} | {len(text)} | {who} | {f.name} | {why}\n")
        self.pending |= {f, self.log_file}

    def entries(self):
        """(sandbox path, line number, step, who removed it, text) for every line of the copy."""
        for f in sorted(self.host.glob("step-*.txt")):
            step, who = None, None
            for i, text in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                m = re.match(r"# removed at step (\d+) by (.+)$", text)
                if m:
                    step, who = int(m.group(1)), m.group(2)
                    continue
                yield f"{self.sandbox_dir}/{f.name}", i, step, who, text

    async def sync(self, environment: Any, limit: int | None = None) -> None:
        self.update(limit)
        if not self.ready:
            await environment.exec(command=f"mkdir -p {self.sandbox_dir}", timeout_sec=10)
            self.ready = True
        for f in sorted(self.pending):
            await environment.upload_file(str(f), f"{self.sandbox_dir}/{f.name}")
        self.pending.clear()


# ------------------------------------------------------------------ history

HISTORY_FILE = "context.txt"
_HISTORY_AUTHOR = b"ctxvc <ctxvc@localhost>"


def readable_context(text: str) -> str:
    """The context as the history repository stores it: every line as the removed copy shows it."""
    lines = [short for line in text.splitlines() for short in _readable(line)]
    return "\n".join(lines) + "\n" if lines else ""


def _lines_gone(before: str, after: str) -> int:
    """Lines of text that left the context. Turn headers do not count: an edit relabels tool turns."""
    a, b = before.splitlines(), after.splitlines()
    return sum(1 for tag, i1, i2, _, _ in SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
               if tag in ("delete", "replace") for i in range(i1, i2) if a[i].strip() and not _HEADER.match(a[i]))


def _first_line(text: Any, n: int = 60) -> str:
    s = str(text or "").strip()
    first = s.splitlines()[0] if s else ""
    return first[:n] + ("..." if len(first) > n or "\n" in s else "")


class History:
    """The versions of the context, as a git repository inside the sandbox (`ctxvc_git=true`).

    The record (store.py) is a git repository too, but it holds the harness's bookkeeping and must
    stay out of the model's reach. This is a second repository derived from it: one commit per change
    to the editable context, holding one file, `context.txt` (the context as the model saw it, each
    line as the removed copy shows it), with a message giving the step, what made the change and, for
    the model's own edits, the reason it gave. The model reads it with ordinary git, for example
    `git -C <dir> log -p -S 'K00134' | grep -m3 'K00134'`.

    Rebuilt from the host record each turn, so it also covers the turns before a fork. The copy in
    the sandbox grows by one pack per turn; the model can damage it but not the record. With
    `lookup`, the repository also holds the model's command for searching it, `lookup.py`.
    """

    def __init__(self, store: Store, branch: str, host_dir: str | Path, sandbox_dir: str, lookup: bool = False):
        self.store, self.branch, self.sandbox_dir = store, branch, sandbox_dir
        self.host = Path(host_dir)
        if self.host.exists():  # derived data: a stale copy would put old commits under new ones
            shutil.rmtree(self.host)
        self.host.mkdir(parents=True)
        self._git("init", "-q", "--bare", "--template=", "--initial-branch=main")
        self._git("config", "gc.auto", "0")
        if lookup:  # uploaded with the repository's own files at the first sync
            shutil.copyfile(HISTORY_LOOKUP_SCRIPT, self.host / "lookup.py")
        self.done = 0  # events of the branch already looked at
        self.commits = 0
        self.last: str | None = None  # context.txt of the newest commit
        self.reason: str | None = None  # the model's reasoning on the edit whose verdict comes next
        self.sent: dict[str, tuple[int, int]] = {}  # file in the repository -> (size, mtime) last uploaded
        self.ready = False

    def _git(self, *args: str, input: bytes | None = None) -> bytes:
        env = Store._base_env()
        env["GIT_DIR"] = str(self.host)
        r = subprocess.run(["git", *args], input=input, capture_output=True, env=env, cwd=self.host)
        if r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args[:2])} failed: {r.stderr.decode(errors='replace').strip()}")
        return r.stdout

    def _message(self, e: Event, before: str, after: str) -> str:
        c, what, body = e.cause or {}, "", ""
        if e.kind == "apply":
            what, body = "your edit", f"Reason you gave: {_why(self.reason)}"
        elif e.kind == "rollback":
            what = "rollback at the context limit (the harness dropped the newest turns)"
        elif e.actor == "user":
            what = "new task input" if c.get("source") == "task stream" else "task"
        elif e.actor == "model" and e.kind == "append":
            what = f"your turn: {_first_line(c.get('command'))}" if c.get("command") else "your turn"
        elif e.actor == "tool":
            what = f"output of: {_first_line(c.get('command'))}"
        elif e.actor == "harness" and e.kind in ("remind", "append"):
            what = f"harness notice: {_first_line(c.get('note'))}"
        elif e.actor == "system":
            what = "start"
        else:
            what = "context changed by the harness"
        gone = _lines_gone(before, after) if e.kind not in ("append", "remind", "init") else 0
        subject = f"step {e.step}: {what}" + (f" ({gone} line{'s' if gone > 1 else ''} removed)" if gone else "")
        return subject + (f"\n\n{body}" if body else "") + "\n"

    def update(self, limit: int | None = None) -> int:
        """Commit the context's changes on the whole branch, or on its first `limit` events. Returns how many."""
        events = self.store.log(self.branch)[:limit]
        out = bytearray()
        n = 0
        for e in events[self.done:]:
            if e.actor == "model" and e.kind == "edit":  # the file as the model left it; the verdict comes next
                self.reason = e.thought
                continue
            sha = e.files.get(MIRROR)
            text = readable_context(self.store.text(sha)) if sha else ""
            if text == self.last:
                continue
            msg, data = self._message(e, self.last or "", text).encode(), text.encode()
            when = b"%d +0000" % int(e.time or 0)
            out += b"commit refs/heads/main\n"
            out += b"author " + _HISTORY_AUTHOR + b" " + when + b"\n"
            out += b"committer " + _HISTORY_AUTHOR + b" " + when + b"\n"
            out += b"data %d\n" % len(msg) + msg + b"\n"
            if n == 0 and self.commits:  # continue the branch already in the repository
                out += b"from refs/heads/main^0\n"
            out += f"M 100644 inline {HISTORY_FILE}\n".encode() + b"data %d\n" % len(data) + data + b"\n"
            self.last = text
            n += 1
        self.done = max(self.done, len(events))
        if n:
            self._git("fast-import", "--quiet", input=bytes(out))
            self.commits += n
        return n

    def changed_files(self) -> list[Path]:
        """Files of the host repository that the sandbox's copy does not have yet."""
        out = []
        for p in sorted(self.host.rglob("*")):
            if p.is_file():
                st = p.stat()
                if self.sent.get(str(p.relative_to(self.host))) != (st.st_size, st.st_mtime_ns):
                    out.append(p)
        return out

    async def sync(self, environment: Any, limit: int | None = None) -> None:
        self.update(limit)
        dest = shlex.quote(self.sandbox_dir)
        if not self.ready:
            await environment.exec(command=f"mkdir -p {dest}", timeout_sec=10)
            self.ready = True
        files = self.changed_files()
        if not files:
            return
        bundle = self.host.parent / f"{self.host.name}.upload.tar"
        with tarfile.open(bundle, "w") as tar:
            for p in files:
                tar.add(p, arcname=str(p.relative_to(self.host)), recursive=False)
        try:
            await environment.upload_file(str(bundle), f"{self.sandbox_dir}/.incoming.tar")
            r = await environment.exec(command=f"cd {dest} && tar -xf .incoming.tar --no-same-owner && rm -f .incoming.tar",
                                       timeout_sec=60)
            if getattr(r, "return_code", 0) != 0:
                raise RuntimeError(f"could not unpack the history copy: {(getattr(r, 'stderr', '') or '')[:200]}")
        finally:
            bundle.unlink(missing_ok=True)
        for p in files:
            st = p.stat()
            self.sent[str(p.relative_to(self.host))] = (st.st_size, st.st_mtime_ns)


async def _watch(rec: Recorder, environment: Any, scan: bool = True) -> dict | None:
    """Bring the record of the sandbox's files up to date. A failure is a gap, not a crash."""
    disk = rec.disk
    if disk is None:
        return None
    try:
        if not disk.ready:
            await disk.baseline(environment)
            return None
        return await disk.scan(environment) if scan else None
    except Exception as e:
        if rec.strict:
            raise
        rec.gaps += 1
        disk.failed(e)
        log.exception("ctxvc: could not scan the sandbox's files")
        return None


MAX_HINTS = 3  # identifiers explained after one command


def _lookups(custody: Custody, command: str, obs: Any, seen: dict, rec: Recorder, removed: Removed | None,
             scan: dict | None) -> list[Hint]:
    """Task identifiers the command named that its output does not show, with where their lines are."""
    if scan and any("__pycache__" not in p for p in scan.get("written", []) + scan.get("removed", [])):
        return []  # a command that wrote files was storing, not looking something up
    rendered, back = seen.get("rendered"), seen.get("read_back")
    if rendered is None or getattr(obs, "touched_ctx", False) or (back is not None and back.strip() != rendered.strip()):
        return []  # an edit of the context names identifiers in its notes, not in a search
    context = rendered
    result = getattr(obs, "result", None)
    output = (getattr(result, "stdout", "") or "") + (getattr(result, "stderr", "") or "")
    files = {path: sha for path, (_, sha) in rec.disk.files.items()} if rec.disk is not None else {}
    found: list[Hint] = []
    for key in custody.mentioned(command):
        if key in output:
            continue
        h = custody.locate(key, context, files, rec.store.text, removed.entries() if removed is not None else ())
        if h is not None:
            found.append(h)
            if len(found) == MAX_HINTS:
                break
    return found


def instrument(ctx_env: Any, budget: Any, rec: Recorder, step: Callable[[], int],
               removed: Removed | None = None, custody: Custody | None = None, guard: bool = False,
               hint: str | None = None, history: History | None = None, manifest: bool = False) -> None:
    """Wrap a ContextEnv and a BudgetController in place so every context event reaches `rec`.

    `step` returns the index of the current model call (ClmAgent.n_lm_calls). With `custody`
    (needs `rec.disk`), every edit is checked for task data it removes; with `guard`, an edit
    that would remove task data found in no file is handed back to the harness as no change. With
    `hint` (pointer | quote), a command whose output does not show a task identifier it named is
    told where the task line naming it is now. With `manifest`, a command after which the files or
    the context hold different task data than before gets a line saying where all of it is now.
    """
    seen: dict[str, Any] = {}
    shown: dict[str, Any] = {"manifest": None}  # the storage line last added to an output
    write, read, do_step, evaluate = ctx_env.write_mirror, ctx_env.read_mirror, ctx_env.step, budget.evaluate

    async def write_mirror(environment: Any, messages: Messages) -> str:
        seen["rendered"] = await write(environment, messages)
        return seen["rendered"]

    async def read_mirror(environment: Any) -> str | None:
        back = seen["read_back"] = await read(environment)
        rendered = seen.get("rendered")
        if custody is None or back is None or rendered is None or back.strip() == rendered.strip():
            return back
        # The command has run and the harness is about to apply its edit. Scan now, so that a
        # file written by this same command counts as saved.
        seen["scanned"] = True
        seen["scan"] = await _watch(rec, environment)
        if seen["scan"] is None:
            return back  # no up-to-date record of the files: no check, rather than a wrong one
        try:
            files = {path: sha for path, (_, sha) in rec.disk.files.items()}
            seen["check"] = check = custody.check(rendered, back, files, rec.store.text)
        except Exception:
            if rec.strict:
                raise
            rec.gaps += 1
            log.exception("ctxvc: the memory check failed; the edit goes to the harness unchecked")
            return back
        if guard and check.missing:
            seen["blocked"] = True
            return rendered  # the harness sees an unchanged file: nothing is applied
        return back

    async def step_(command: str, messages: Messages, *, environment: Any, pending: dict | None = None) -> Any:
        before = copy.deepcopy(messages)
        seen.clear()
        if pending is not None:
            rec.after_call(pending)
        if removed is not None:
            try:
                await removed.sync(environment)
            except Exception:
                if rec.strict:
                    raise
                rec.gaps += 1
                log.exception("ctxvc: could not refresh the removed-context copy")
        if history is not None:
            try:
                await history.sync(environment)
            except Exception:
                if rec.strict:
                    raise
                rec.gaps += 1
                log.exception("ctxvc: could not refresh the context history")
        await _watch(rec, environment, scan=False)  # the starting point, if nothing set it earlier
        obs = await do_step(command, messages, environment=environment, pending=pending)
        # What the command left on the disk goes into this turn's commits.
        scan = seen.get("scan") if seen.get("scanned") else await _watch(rec, environment)
        if (removed is not None and getattr(obs, "ctx_changed", False) and seen.get("rendered") is not None
                and seen.get("read_back") is not None and removed_text(seen["rendered"], seen["read_back"])):
            obs.notes = (obs.notes or "") + receipt_pointer(removed.sandbox_dir, step())
        check = seen.get("check")
        if check is not None:
            obs.ctxvc_check = {**check.summary(), "blocked": bool(seen.get("blocked"))}
            if seen.get("blocked"):
                obs.notes = blocked_note(check)  # in place of upstream's "your edit matched nothing"
            elif getattr(obs, "ctx_changed", False):
                obs.notes = (obs.notes or "") + receipt_note(check)
        if hint and custody is not None:
            try:
                found = _lookups(custody, command, obs, seen, rec, removed, scan)
            except Exception:
                if rec.strict:
                    raise
                rec.gaps += 1
                log.exception("ctxvc: the lookup check failed")
                found = []
            if found:
                obs.notes = (obs.notes or "") + "".join(hint_note(h, hint) for h in found)
                obs.ctxvc_hint = [h.summary() for h in found]
        if manifest and custody is not None and rec.disk is not None and rec.disk.ready:
            try:
                # The context the model sees next: its edit if the harness applied it, else what it was.
                context = seen.get("read_back") if getattr(obs, "ctx_changed", False) else seen.get("rendered")
                files = {path: sha for path, (_, sha) in rec.disk.files.items()}
                m = custody.manifest(context or "", files, rec.store.text)
                show = bool(m.total) and m.summary() != shown["manifest"]
                if show:
                    obs.notes = (obs.notes or "") + manifest_note(m)
                    shown["manifest"] = m.summary()
                obs.ctxvc_manifest = {**m.summary(), "shown": show}
            except Exception:
                if rec.strict:
                    raise
                rec.gaps += 1
                log.exception("ctxvc: the storage check failed")
        rec.after_step(command, before, seen.get("rendered"), seen.get("read_back"), obs, messages,
                       ctx_env.protect, step())
        return obs

    def evaluate_(messages: Messages) -> Any:
        rec.before_evaluate(messages, ctx_env.protect, step())
        decision = evaluate(messages)
        rec.after_evaluate(decision)
        return decision

    ctx_env.write_mirror, ctx_env.read_mirror, ctx_env.step, budget.evaluate = write_mirror, read_mirror, step_, evaluate_


# ------------------------------------------------------------------- replay


class ForkError(RuntimeError):
    pass


def end_of_turn(store: Store, rev: str, branch: str) -> Event:
    target = store.event(rev)
    events = store.log(branch)
    if target.sha not in {e.sha for e in events}:
        raise ForkError(f"{rev} is not on branch {branch}")
    return [e for e in events if e.step == target.step][-1]


def intervene(store: Store, at: Event, branch: str, messages: Messages, protect: int,
              spec: str | None, recall_dir: str | None = None) -> tuple[Messages, dict | None]:
    """Apply an intervention to the message list at a fork. Returns (new messages, cause)."""
    if not spec:
        return messages, None
    if spec == "receipt":
        # As if the harness's receipt for the edit made in this turn had named the removed-text file.
        turn = [e for e in store.log(branch) if e.step == at.step]
        if not any(e.kind == "apply" for e in turn) or not recall_dir:
            raise ForkError(f"no applied edit in the turn at step {at.step}, or recall is off")
        out = copy.deepcopy(messages)
        target = next((m for m in reversed(out[protect:]) if m.get("role") == "tool"
                       and "edit applied" in _content(m)), None)
        if target is None:
            raise ForkError("the edit's receipt is no longer in the context")
        pointer = receipt_pointer(recall_dir, at.step)
        if pointer in _content(target):
            raise ForkError("the receipt already names the file")
        target["content"] = _content(target) + pointer
        return out, {"intervention": "receipt", "step": at.step}
    if spec == "revert" or spec.startswith("revert:"):
        events = store.log(branch)
        turn = [e for e in events if e.step == at.step]
        edit = next((e for i, e in enumerate(turn[:-1]) if e.kind == "edit" and turn[i + 1].kind == "apply"), None)
        if edit is None or (":" in spec and not edit.sha.startswith(spec.split(":", 1)[1])):
            raise ForkError(f"no applied edit to revert in the turn at step {at.step}")
        applied = json.loads(store.read(turn[turn.index(edit) + 1].sha, MESSAGES))
        if messages[: len(applied)] != applied:
            raise ForkError("the context changed again after that edit; cannot revert it alone")
        original = json.loads(store.read(edit.parent, MESSAGES))
        return original + messages[len(applied):], {"intervention": "revert", "edit": edit.sha}
    if spec == "fold":
        # What the harness's parser does to the context on ANY accepted edit, with no text changed:
        # separates the effect of the role change from the effect of the model's own edit.
        from clm_harness.context_utils.context_string import parse_back, render_editable

        roles = lambda ms: dict(Counter(str(m.get("role")) for m in ms[protect:]))  # noqa: E731
        out = parse_back(render_editable(messages, protect), messages[:protect])
        if out == messages:
            raise ForkError("nothing to fold: the context is already in the parser's normal form")
        return out, {"intervention": "fold", "roles_before": roles(messages), "roles_after": roles(out)}
    if spec.startswith("drop:"):
        rx, n = re.compile(spec[5:]), 0
        out = copy.deepcopy(messages)
        for m in out[protect:]:
            if isinstance(m.get("content"), str):
                m["content"], k = rx.subn("", m["content"])
                n += k
        if not n:
            raise ForkError(f"pattern matched nothing in the editable context: {spec[5:]}")
        return out, {"intervention": "drop", "pattern": spec[5:], "matches": n}
    module, _, func = spec.partition(":")
    fn = getattr(importlib.import_module(module), func)
    return fn(copy.deepcopy(messages), protect), {"intervention": spec}


def sandbox_plan(store: Store, branch: str, at: Event) -> list[tuple[int, str, str, str | None, int]]:
    """Every command run up to `at`: (step, command, the context file it saw, its recorded output,
    the position of its event on the branch)."""
    events = store.log(branch)
    end = next(i for i, e in enumerate(events) if e.sha == at.sha)
    plan = []
    for i, e in enumerate(events[: end + 1]):
        if not (e.actor == "model" and e.kind in ("exec", "edit") and (e.cause or {}).get("command")) or i == 0:
            continue
        sha = events[i - 1].files.get(MIRROR)
        out = next((x for x in events[i + 1: end + 1]
                    if x.step == e.step and x.actor == "tool" and x.kind == "append"), None)
        recorded = json.loads(store.read(out.sha, MESSAGES))[-1].get("content") if out else None
        plan.append((e.step, e.cause["command"], store.text(sha) if sha else "", recorded, i))
    return plan


def open_store(root: str | Path) -> tuple[Store, str]:
    """Open or create `<root>/history.git`. Returns the store and a branch this run can start on."""
    git = Path(root) / "history.git"
    store = Store(git) if (git / "objects").is_dir() else Store.init(git)
    taken, branch, n = set(store.branches()), "main", 1
    while branch in taken:
        n += 1
        branch = f"run-{n}"
    return store, branch


def _flag(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def versioned(base: type) -> type:
    """Subclass of the reference `ClmAgent` that records every context event.

    Agent kwargs (all optional):
      ctxvc_dir           where the store lives. Default: a `ctxvc` folder beside the trial's agent
                          log folder. Must be on the host and NOT mounted into the sandbox.
      ctxvc_strict        raise instead of counting a gap when recording fails.
      ctxvc_recall        give the model a copy of everything removed from its context.
      ctxvc_fork          a commit: continue from the end of its turn on a new branch. `ctxvc_dir`
                          must then point at the store that holds it. Pass the same `max_steps`
                          and `lm_call_cap` as the original run; what it already used is subtracted.
      ctxvc_fork_branch   the branch that commit is on (default main).
      ctxvc_name          label for the new branch, cf/<name>/<i> (default "replay").
      ctxvc_intervention  revert | fold | receipt | drop:<regex> | module:function, applied at the fork.
      ctxvc_disk          true: record the files each command leaves anywhere in the sandbox.
                          Or a colon-separated list of folders to watch instead of `/`.
      ctxvc_backfill      with ctxvc_fork=<last commit of a run>: call no model. Re-run the run's
                          commands in the fresh sandbox and write branch disk/<branch>, a copy of
                          the run with the sandbox's files attached to every event.
      ctxvc_check         note | guard: check each edit for task data it removes against the files
                          the run has written (needs ctxvc_disk; ContextBench tasks).
      ctxvc_hint          pointer | quote: after a command whose output does not show a task
                          identifier it named, say where that task line is (needs ctxvc_recall).
      ctxvc_manifest      true: after a command that changes which task data the files or the context
                          hold, add a line saying where all of it is now, read from the disk record
                          (needs ctxvc_disk; ContextBench tasks).
      ctxvc_edit          true: put `ctx.py` (list, cut, save) in the sandbox and describe it in the system
                          prompt: commands that cut a block of task data out of the context by name.
      ctxvc_lookup      true: put `lookup.py` (find, show, log) beside the removed-context copy and
                          describe it in the system prompt in place of the grep recipe. With ctxvc_git, put
                          a `lookup.py` (find, count) in the history repository too, described in place of
                          the git recipes. Needs ctxvc_recall or ctxvc_git.
      ctxvc_git           true: keep every version of the context as commits of a git repository in the
                          sandbox, and describe in the system prompt how to search it with git
                          (needs git in the task image: scripts/make_git_image.sh).
    """

    stream_agent = hasattr(base, "cb_setup")  # a ContextBench agent: operations arrive from a stream

    class VersionedClmAgent(base):  # type: ignore[misc, valid-type]
        def __init__(self, logs_dir: Path, *args: Any, ctxvc_dir: str | None = None, ctxvc_strict: Any = False,
                     ctxvc_recall: Any = False, ctxvc_fork: str | None = None, ctxvc_fork_branch: str = "main",
                     ctxvc_name: str = "replay", ctxvc_intervention: str | None = None, ctxvc_disk: Any = False,
                     ctxvc_backfill: Any = False, ctxvc_check: str | None = None, ctxvc_hint: str | None = None,
                     ctxvc_lookup: Any = False, ctxvc_git: Any = False, ctxvc_manifest: Any = False,
                     ctxvc_edit: Any = False, **kwargs: Any) -> None:
            super().__init__(logs_dir, *args, **kwargs)
            import clm_harness.clm_agent.harness as upstream
            from clm_harness.context_utils.context_string import render_editable

            root = Path(ctxvc_dir) if ctxvc_dir else Path(logs_dir).resolve().parent / "ctxvc"
            recall = _flag(ctxvc_recall)
            backfill = _flag(ctxvc_backfill)
            if backfill and (not ctxvc_fork or ctxvc_intervention or recall):
                raise ForkError("ctxvc_backfill needs ctxvc_fork (the run's last commit) and takes no "
                                "intervention and no recall: it repeats the run as it was")
            ctx_parent = PurePosixPath(self._ctx.paths.ctx_dir).parent
            sandbox_dir = str(ctx_parent / ".ctx_removed")
            watch = str(ctxvc_disk).strip()
            roots = (["/"] if _flag(watch) or backfill and watch.lower() in ("", "false", "0", "no", "off", "none")
                     else [] if watch.lower() in ("", "false", "0", "no", "off", "none")
                     else [d for d in watch.split(":") if d])
            lookup = _flag(ctxvc_lookup)
            git = _flag(ctxvc_git)
            if lookup and (not (recall or git) or backfill):
                raise ForkError("ctxvc_lookup needs ctxvc_recall or ctxvc_git (the command reads the removed-context "
                                "copy or the history repository) and no backfill")
            note = (LOOKUP_NOTE if lookup else RECALL_NOTE).format(dir=sandbox_dir)
            if git and backfill:
                raise ForkError("ctxvc_git takes no backfill: a backfill repeats the run as it was")
            history_dir = str(ctx_parent / ".ctx_history.git")
            history_notes = (HISTORY_NOTE.format(dir=history_dir), HISTORY_LOOKUP_NOTE.format(dir=history_dir))
            history_note = history_notes[1] if lookup else history_notes[0]
            check =str(ctxvc_check or "").strip().lower()
            check = "" if check in ("", "false", "0", "no", "off", "none") else check
            if check and (check not in CHECK_NOTE or not roots or backfill):
                raise ForkError(f"ctxvc_check={ctxvc_check!r}: use note or guard, with ctxvc_disk on and no backfill")
            hint = str(ctxvc_hint or "").strip().lower()
            hint = "" if hint in ("", "false", "0", "no", "off", "none") else hint
            if hint and (hint not in HINT_NOTE or not recall or backfill):
                raise ForkError(f"ctxvc_hint={ctxvc_hint!r}: use pointer or quote, with ctxvc_recall on and no backfill")
            manifest = _flag(ctxvc_manifest)
            if manifest and (not roots or backfill):
                raise ForkError("ctxvc_manifest needs ctxvc_disk (the files are read from the disk record) and no backfill")
            custody = Custody() if check or hint or manifest else None
            memory = ((CHECK_NOTE[check] if check else "") + (HINT_NOTE[hint] if hint else "")
                      + (MANIFEST_NOTE if manifest else ""))
            memory_notes = (*CHECK_NOTE.values(), *HINT_NOTE.values(), MANIFEST_NOTE)
            edit = _flag(ctxvc_edit)
            if edit and backfill:
                raise ForkError("ctxvc_edit takes no backfill: a backfill repeats the run as it was")
            tool_dir = str(ctx_parent / ".ctx_tools")
            tool_path = f"{tool_dir}/ctx.py"
            save_dir = str(ctx_parent / "ctx_saved")
            edit_note = EDIT_NOTE.format(ctx=self._ctx.paths.ctx_file, tool=tool_path, saved=save_dir)
            had_edit = False  # at a fork: whether the run being continued had the editing commands
            # (sandbox folder, sandbox path, host copy, whether this run has it); also set when only the rebuild needs it
            self._ctxvc_tool: tuple[str, str, str, bool] | None = None
            self._ctxvc_offset = 0
            self._ctxvc_ops = 0  # task-stream operations already delivered at the fork
            self._ctxvc_plan: list[tuple[int, str, str, str | None, int]] = []
            self._ctxvc_backfill: tuple[Store, list[Event], str] | None = None
            self._ctxvc_was: dict[str, str] | None = None  # the sandbox's recorded files at the fork point
            self._ctxvc_removed: Removed | None = None  # the removed-context copy of the run being rebuilt
            self._ctxvc_history: History | None = None  # the history repository of the run being rebuilt
            self._ctxvc_git = git
            start: Messages | None = None
            cause: dict | None = None
            saved: dict = {}

            if ctxvc_fork:
                store = Store(root / "history.git")
                at = end_of_turn(store, ctxvc_fork, ctxvc_fork_branch)
                state: Messages = json.loads(store.read(at.sha, MESSAGES))
                saved = (at.extra or {}).get("harness") or {}
                protect = int(saved.get("protect", self._protect))
                start, cause = intervene(store, at, ctxvc_fork_branch, state, protect, ctxvc_intervention,
                                         recall_dir=sandbox_dir if recall else None)
                # Bring the recall and memory-check paragraphs of the pinned prompt in line with this
                # run: add them, replace an older wording, or take them out when off for this fork.
                original, mark = _content(start[0]), "\n\n## Removed context"
                had_history = any(n in original for n in history_notes)
                had_history_lookup = history_notes[1] in original
                system = original
                for paragraph in history_notes:
                    system = system.replace(paragraph, "")
                for paragraph in memory_notes:
                    system = system.replace(paragraph, "")
                had_edit = edit_note in original
                system = system.replace(edit_note, "")
                had = mark in system
                with_recall = system.split(mark)[0] + (note if recall else "")
                wanted = with_recall + memory + (history_note if git else "") + (edit_note if edit else "")
                if wanted != original:
                    start = copy.deepcopy(start)
                    start[0]["content"] = wanted
                    cause = dict(cause or {})
                    if with_recall != system:
                        cause["recall"] = ("updated" if had else "enabled") if recall else "disabled"
                    if "".join(q for q in memory_notes if q in original) != memory:
                        cause["memory"] = {"check": check or None, "hint": hint or None, "manifest": manifest}
                    if had_history != git:
                        cause["history"] = "enabled" if git else "disabled"
                    elif git and had_history_lookup != lookup:
                        cause["history"] = "lookup enabled" if lookup else "lookup disabled"
                    if had_edit != edit:
                        cause["edit_tool"] = "enabled" if edit else "disabled"
                history = store.log(ctxvc_fork_branch)
                history = history[: next(i for i, e in enumerate(history) if e.sha == at.sha) + 1]
                if custody is not None:  # the task input delivered before the fork
                    for e in history:
                        if e.actor == "user" and e.kind == "append" and (e.cause or {}).get("source") == "task stream":
                            custody.add_input(_content(json.loads(store.read(e.sha, MESSAGES))[-1]))
                if backfill:
                    branch, i = f"disk/{ctxvc_fork_branch}", 1
                    while branch in store.branches():
                        i += 1
                        branch = f"disk/{ctxvc_fork_branch}-{i}"
                    self._ctxvc_backfill = (store, history, branch)
                else:
                    label, i = re.sub(r"[^A-Za-z0-9_.-]", "-", ctxvc_name) or "replay", 0
                    while f"cf/{label}/{i}" in store.branches():
                        i += 1
                    branch = f"cf/{label}/{i}"
                    store.fork(at.sha, branch)
                self._ctxvc_offset = at.step
                self._restore_harness(saved, protect)
                if backfill:
                    self.max_steps = 0  # the loop makes no model call; the work is done in setup
                self._ctxvc_ops = int(saved.get("ops_delivered") or 0)
                self._ctxvc_plan = sandbox_plan(store, ctxvc_fork_branch, at)
                self._ctxvc_was = disk_states(history)[-1]
                if had:  # its commands could read the removed-context copy, so the rebuild provides it
                    self._ctxvc_removed = Removed(store, ctxvc_fork_branch,
                                                  root / f"removed-rebuild-{branch.replace('/', '_')}", sandbox_dir,
                                                  lookup=f"{sandbox_dir}/lookup.py" in original)
                if had_history:  # its commands could read the history repository, so the rebuild provides it
                    self._ctxvc_history = History(store, ctxvc_fork_branch,
                                                  root / f"history-rebuild-{branch.replace('/', '_')}", history_dir,
                                                  lookup=had_history_lookup)
            else:
                store, branch = open_store(root)

            # A ContextBench stream agent delivers each operation as a user message. Remember
            # those texts so the record can tell task input from harness notices.
            stream_texts: set[str] = set()
            if stream_agent:
                make = self.cb_user_turns

                def cb_user_turns(texts: list[str]) -> list[dict[str, str]]:
                    stream_texts.update(texts)
                    if custody is not None:
                        for text in texts:
                            custody.add_input(text)
                    return make(texts)

                self.cb_user_turns = cb_user_turns  # type: ignore[method-assign]

            tag = branch.replace("/", "_")
            if edit or had_edit:  # had_edit alone: the rebuild re-runs commands that used it
                host_tool = root / f"tools-{tag}" / "ctx.py"
                host_tool.parent.mkdir(parents=True, exist_ok=True)
                host_tool.write_text(edit_tool_text(self._ctx.paths.ctx_file, save_dir), encoding="utf-8")
                self._ctxvc_tool = (tool_dir, tool_path, str(host_tool), edit)
            # Left out of the scan: kernel folders, Harbor's log mounts (written from the host),
            # and the harness's own working folders.
            disk = DiskWatch(store, root / f"disk-{tag}", roots=roots, scratch=str(ctx_parent / ".ctx_disk"),
                             prune=["/logs", self._ctx.paths.ctx_dir, upstream._STATE_DIR, sandbox_dir,
                                    history_dir, tool_dir]) if roots else None
            self._rec = Recorder(store, root / f"staging-{tag}", render_editable, branch=branch,
                                 strict=_flag(ctxvc_strict) or backfill, state=self._harness_state,
                                 recall_dir=sandbox_dir if recall else None, disk=disk,
                                 is_task_input=lambda m: m.get("role") == "user" and _content(m) in stream_texts,
                                 history_dir=history_dir if git else None, tool_path=tool_path)
            if ctxvc_fork:
                self._rec.task_steps = int(saved.get("task_steps", 0))
                self._rec.last = copy.deepcopy(state)
                if start != state and not backfill:
                    self._rec._commit(start, protect, step=at.step, actor="researcher", kind="intervene",
                                      cause={**(cause or {}), "forked_from": at.sha})
            removed = Removed(store, branch, root / f"removed-{tag}", sandbox_dir, lookup=lookup) if recall else None
            history = History(store, branch, root / f"history-{tag}", history_dir, lookup=lookup) if git else None
            instrument(self._ctx, self._budget, self._rec, lambda: self._ctxvc_offset + self.n_lm_calls, removed,
                       custody=custody, guard=check == "guard", hint=hint or None, history=history, manifest=manifest)

            opening = self._resume.replay

            def replay(messages: Messages, **kw: Any) -> Messages:
                """Upstream calls this once to get its starting message list."""
                if start is not None:
                    return copy.deepcopy(start)
                out = opening(messages, **kw)
                if recall or memory or git or edit:
                    extra = (note if recall else "") + memory + (history_note if git else "") + (edit_note if edit else "")
                    out[0] = {**out[0], "content": _content(out[0]) + extra}
                return out

            self._resume.replay = replay

        @staticmethod
        def name() -> str:
            return "clm-agent-ctxvc"

        def _harness_state(self) -> dict:
            """The loop state a replay needs besides the message list."""
            b = self._budget
            return {
                "n_lm_calls": self._ctxvc_offset + self.n_lm_calls,
                "ledger_index": self._ledger_index,
                "rolled_back_cmds": list(self._rolled_back_cmds),
                "ops_delivered": getattr(getattr(self, "cb_source", None), "n_delivered", None),
                "budget": {
                    "nudged": sorted(getattr(b, "_nudged", ())),
                    "finalized": bool(getattr(b, "_finalized", False)),
                    "consec_rollbacks": int(getattr(b, "_consec_rollbacks", 0)),
                    "n_retry_on_limit": b.n_retry_on_limit,
                    "n_turns_rolled_back": b.n_turns_rolled_back,
                    "n_nudges": b.n_nudges,
                    "tok_ratio": b.tok_ratio,
                },
            }

        def _restore_harness(self, saved: dict, protect: int) -> None:
            self._protect = self._ctx.protect = self._budget.protect_prefix = protect
            self._ledger_index = saved.get("ledger_index")
            self._rolled_back_cmds = list(saved.get("rolled_back_cmds") or [])
            b, s = self._budget, saved.get("budget") or {}
            b._nudged = set(s.get("nudged") or [])
            b._finalized = bool(s.get("finalized", False))
            b._consec_rollbacks = int(s.get("consec_rollbacks", 0))
            b.n_retry_on_limit = int(s.get("n_retry_on_limit", 0))
            b.n_turns_rolled_back = int(s.get("n_turns_rolled_back", 0))
            b.n_nudges = int(s.get("n_nudges", 0))
            b.tok_ratio = float(s.get("tok_ratio", 1.0))
            self.max_steps = max(1, self.max_steps - int(saved.get("task_steps", 0)))
            if self.lm_call_cap:
                self.lm_call_cap = max(1, self.lm_call_cap - int(saved.get("n_lm_calls", 0)))

        async def setup(self, environment: Any) -> None:
            await super().setup(environment)
            if not stream_agent:
                await self._prepare_sandbox(environment)

        async def cb_setup(self, environment: Any, **kw: Any) -> Any:
            """ContextBench: restore after the stream file is gone, as it was when the commands first ran."""
            source = await super().cb_setup(environment, **kw)
            await self._prepare_sandbox(environment)
            return source

        async def _prepare_sandbox(self, environment: Any) -> None:
            """Once the task's own setup is over: note the disk's starting point, then rebuild if forking."""
            if self._ctxvc_git or self._ctxvc_history is not None:
                found = await environment.exec(command="command -v git", timeout_sec=10)
                if getattr(found, "return_code", 1) != 0:
                    raise RuntimeError("ctxvc_git needs git in the sandbox: build the image with "
                                       "scripts/make_git_image.sh and package the tasks with IMAGE=ctxvc-git:3.12-slim")
            if self._ctxvc_tool is not None:  # the editing commands, before any recorded command is re-run
                tool_dir, tool_path, host_tool, _ = self._ctxvc_tool
                await environment.exec(command=f"mkdir -p {shlex.quote(tool_dir)}", timeout_sec=10)
                await environment.upload_file(host_tool, tool_path)
            await _watch(self._rec, environment, scan=False)
            if self._ctxvc_backfill:
                await self._backfill(environment)
            elif self._ctxvc_plan:
                await self._restore_sandbox(environment)
            if self._ctxvc_tool is not None and not self._ctxvc_tool[3]:
                # This arm runs without the editing commands: they were there for the rebuild only.
                await environment.exec(command=f"rm -rf {shlex.quote(self._ctxvc_tool[0])}", timeout_sec=30)

        def cb_initial_turns(self) -> list[str]:
            """ContextBench: at a fork, advance the stream past the operations already in the context."""
            if not self._ctxvc_ops:
                return super().cb_initial_turns()
            src = self.cb_source
            src.first_turn(turn=0)
            while src.n_delivered < self._ctxvc_ops:
                n = src.n_delivered
                src.pending("echo READY_FOR_NEXT_OP", 0)
                if src.n_delivered == n:
                    raise ForkError("could not advance the task stream to the fork point")
            return []

        async def _rerun(self, environment: Any, command: str, mirror: str, recorded: str | None, index: int,
                         note: dict | None = None) -> bool:
            """Run one recorded command against the context file it first saw. True if its output is the same.

            `note` receives how long it took and, when the output differs, the start of what it printed.
            """
            if self._ctxvc_removed is not None:  # the removed-context copy as it stood before this command
                await self._ctxvc_removed.sync(environment, limit=index)
            if self._ctxvc_history is not None:  # the same for the history repository
                await self._ctxvc_history.sync(environment, limit=index)
            self._ctx.host_mirror.write_text(mirror, encoding="utf-8")
            await environment.upload_file(str(self._ctx.host_mirror), self._ctx.paths.ctx_file)
            began = time.monotonic()
            result = await self._ctx.execute(command, environment)
            printed = self._ctx.format_tool_result(result)
            same = recorded is not None and recorded.startswith(printed)
            if note is not None:
                note.update(output_matched=same, seconds=round(time.monotonic() - began, 1))
                if not same:
                    note["output"] = printed[:600]
            return same

        async def _restore_sandbox(self, environment: Any) -> None:
            """Rebuild the sandbox's files and shell state by re-running the recorded commands."""
            matched, differed = 0, []
            for step, command, mirror, recorded, index in self._ctxvc_plan:
                if await self._rerun(environment, command, mirror, recorded, index):
                    matched += 1
                else:
                    differed.append(step)
            rec = self._rec
            if self._ctxvc_removed is not None and self._ctxvc_removed.ready and not rec.recall_dir:
                # This arm runs without recall: the copy was there for the rebuild only.
                await environment.exec(command=f"rm -rf {self._ctxvc_removed.sandbox_dir}", timeout_sec=30)
            if self._ctxvc_history is not None and self._ctxvc_history.ready:
                # Built for the rebuild only. With ctxvc_git on, this run's own copy is sent whole at its first step.
                await environment.exec(command=f"rm -rf {shlex.quote(self._ctxvc_history.sandbox_dir)}", timeout_sec=30)
            cause = {"note": "sandbox rebuilt by re-running the recorded commands",
                     "commands": len(self._ctxvc_plan), "outputs_matched": matched,
                     "steps_with_different_output": differed[:100]}
            if await _watch(rec, environment) is not None:
                now, was = rec.disk.tree().manifest, self._ctxvc_was
                cause["files"] = len(now)
                if was is not None:  # the original recorded its files too: are these the same ones?
                    off = sorted(p for p in set(was) | set(now) if was.get(p) != now.get(p))
                    cause["files_matched"] = len(set(was) | set(now)) - len(off)
                    cause["files_different"] = ["/" + p for p in off[:100]]
            rec._safely(lambda: rec._commit(rec.last, self._ctx.protect, step=self._ctxvc_offset, actor="harness",
                                            kind="restore", cause=cause))

        async def _backfill(self, environment: Any) -> None:
            """Write a copy of the run in which every event carries the sandbox's files as they were then."""
            store, history, branch = self._ctxvc_backfill
            disk = self._rec.disk
            plan = {index: (command, mirror, recorded) for _, command, mirror, recorded, index in self._ctxvc_plan}
            same = 0
            for index, ev in enumerate(history):
                extra: dict[str, Any] = {"backfill": {"from": ev.sha}}
                if index in plan:
                    same += await self._rerun(environment, *plan[index], index, note=extra["backfill"])
                    await disk.scan(environment)
                    notes = disk.take_notes()
                    if notes:
                        extra["disk"] = notes
                store.copy_event(ev, branch, disk=disk.tree(), extra=extra)
            log.warning("ctxvc: wrote %s: %d events, %d commands re-run, %d with the recorded output",
                        branch, len(history), len(plan), same)

        async def _query_with_retry(self, model: str, messages: Messages) -> Any:
            self._rec.before_call(messages, self._ctx.protect, self._ctxvc_offset + self.n_lm_calls)
            response = await super()._query_with_retry(model, messages)
            try:
                self._rec.after_call(response.choices[0].message.model_dump())
            except Exception:  # the loop extracts the same message itself; this copy is only for the record
                pass
            return response

        def _snap(self, messages: Messages, kind: str) -> None:
            if kind == "final" and not self._ctxvc_backfill:
                self._rec.finish(messages, self._ctx.protect, self._ctxvc_offset + self.n_lm_calls)
            return super()._snap(messages, kind)

    return VersionedClmAgent


def __getattr__(name: str) -> Any:
    # Resolved lazily so this module imports without Harbor (or ContextBench) installed.
    if name == "VersionedClmAgent":
        from clm_harness.clm_agent.harness import ClmAgent as base
    elif name == "VersionedClmStream":  # the reference agent on ContextBench tasks
        from clm_contextbench import ClmStream as base
    else:
        raise AttributeError(name)
    cls = versioned(base)
    cls.__name__ = cls.__qualname__ = name
    globals()[name] = cls
    return cls
