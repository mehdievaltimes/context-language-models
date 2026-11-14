"""A minimal context-editing agent loop that commits every context event.

The model's whole state is the context directory: one JSON message per line in
`context.jsonl`, which the model may rewrite with any shell command. The harness
owns the history and commits after each event:

    model/append    the model's action for this turn is written to the context
    model/edit      its command ran and changed the context   (model/exec if it did not)
    harness/rollback  the edit left the context unreadable, so it was restored
    tool/append     the command's output is written to the context
    harness/remind  the harness warned that the budget is nearly used
    model/answer    the final answer

Because the context directory is the whole state, any end-of-turn commit can be
checked out and the run continued from there (see replay.py).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .store import Event, Store

CONTEXT_FILE = "context.jsonl"


class ContextError(ValueError):
    pass


@dataclass
class Action:
    thought: str = ""
    command: str | None = None  # shell command; may edit the context file
    answer: str | None = None  # final answer; ends the run


@dataclass
class Result:
    answer: str | None
    steps: int
    branch: str
    head: str
    finished: bool


Policy = Callable[[list[dict], dict], Action]


def approx_tokens(text: str) -> int:
    return (len(text) + 3) // 4


def read_messages(path: Path) -> list[dict]:
    out = []
    try:
        text = path.read_text()
    except (OSError, UnicodeDecodeError) as e:
        raise ContextError(f"context file unreadable: {e}") from e
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            m = json.loads(line)
        except ValueError as e:
            raise ContextError(f"line {n} is not JSON: {e}") from e
        if not (isinstance(m, dict) and isinstance(m.get("role"), str) and isinstance(m.get("content"), str)):
            raise ContextError(f"line {n} needs string fields 'role' and 'content'")
        out.append(m)
    return out


def append_message(path: Path, message: dict) -> None:
    lead = ""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            lead = "" if f.read(1) == b"\n" else "\n"
    with open(path, "a") as f:
        f.write(lead + json.dumps(message, ensure_ascii=False) + "\n")


class Sandbox:
    """Runs the model's shell with write access to the context directory and a scratch dir only.

    Uses macOS sandbox-exec. Elsewhere it runs unconfined (`confined` is False): put the
    store on a mount the agent's container cannot write.
    """

    def __init__(self, writable: list[Path]):
        self.writable = [Path(w).resolve() for w in writable]
        self.confined = sys.platform == "darwin" and shutil.which("sandbox-exec") is not None

    def _profile(self) -> str:
        allowed = " ".join(f'(subpath "{w}")' for w in self.writable)
        return (
            "(version 1)(allow default)(deny file-write*)"
            f'(allow file-write* {allowed} (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/fd/"))'
        )

    def run(self, command: str, cwd: Path, env: dict, timeout: float) -> tuple[int, str]:
        argv = ["/bin/bash", "-c", command]
        if self.confined:
            argv = ["sandbox-exec", "-p", self._profile(), *argv]
        try:
            r = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=timeout)
            return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")
        except subprocess.TimeoutExpired as e:
            return 124, ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace") + "\n[timed out]"


class Harness:
    def __init__(
        self,
        store: Store,
        workdir: str | os.PathLike,
        policy: Policy,
        *,
        branch: str = "main",
        agent: str = "main",
        budget: int = 32_000,
        remind_margin: int = 2_048,
        keep_reasoning: bool = False,
        recall: bool = False,
        max_steps: int = 100,
        max_output: int = 20_000,
        timeout: float = 60.0,
        count_tokens: Callable[[str], int] = approx_tokens,
        env: dict | None = None,
    ):
        self.store, self.policy, self.branch, self.agent = store, policy, branch, agent
        self.work = Path(workdir).resolve()
        self.work.mkdir(parents=True, exist_ok=True)
        self.ctx = self.work / CONTEXT_FILE
        self.budget, self.remind_margin, self.keep_reasoning = budget, remind_margin, keep_reasoning
        self.max_steps, self.max_output, self.timeout, self.count_tokens = max_steps, max_output, timeout, count_tokens
        self.extra_env = dict(env or {})
        self.step_no = 1
        self.answer: str | None = None
        self._reminded = False
        self._aux = Path(tempfile.mkdtemp(prefix="ctxvc-aux-")).resolve()
        (self._aux / "tmp").mkdir()
        (self._aux / "bin").mkdir()
        self.sandbox = Sandbox([self.work, self._aux / "tmp"])
        self.recall = recall
        if recall:
            self._install_recall()

    # ----------------------------------------------------------------- setup

    def _install_recall(self) -> None:
        """Give the model's shell a read-only `ctx-history` command over its own history."""
        script = self._aux / "bin" / "ctx-history"
        pkg_parent = Path(__file__).resolve().parent.parent
        script.write_text(
            "#!/bin/sh\n"
            f'PYTHONPATH="{pkg_parent}" PYTHONDONTWRITEBYTECODE=1 exec "{sys.executable}" -m ctxvc.recall '
            f'--store "{self.store.git_dir}" --branch "{self.branch}" "$@"\n'
        )
        script.chmod(0o755)

    def _env(self) -> dict:
        return {
            **self.extra_env,
            "PATH": f"{self._aux / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin:/usr/local/bin:/opt/homebrew/bin",
            "HOME": str(self.work),
            "TMPDIR": str(self._aux / "tmp"),
            "CONTEXT_FILE": str(self.ctx),
            "LANG": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }

    def _commit(self, actor: str, kind: str, **kw) -> Event:
        return self.store.commit(self.work, step=self.step_no, actor=actor, kind=kind,
                                 agent=self.agent, branch=self.branch, **kw)

    def start(self, system: str, user: str) -> None:
        self.step_no = 0
        append_message(self.ctx, {"role": "system", "content": system})
        self._commit("system", "init")
        append_message(self.ctx, {"role": "user", "content": user})
        self._commit("user", "append")
        self.step_no = 1

    @classmethod
    def resume(cls, store: Store, rev: str, workdir: str | os.PathLike, policy: Policy, *, branch: str, **kw) -> "Harness":
        """Continue from an end-of-turn commit on a new branch."""
        if store.head(branch) is None:
            store.fork(rev, branch)
        store.checkout(rev, workdir)
        h = cls(store, workdir, policy, branch=branch, **kw)
        h.step_no = store.event(rev).step + 1
        return h

    # ------------------------------------------------------------------ loop

    def tokens(self) -> int:
        return self.count_tokens(self.ctx.read_text(errors="replace")) if self.ctx.exists() else 0

    def _restore(self, rev: str) -> None:
        for p in self.work.iterdir():
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
        self.store.checkout(rev, self.work)

    def step(self) -> bool:
        """Run one turn. Returns True when the run is over."""
        used = self.tokens()
        over = used > self.budget - self.remind_margin
        if over and not self._reminded:
            append_message(self.ctx, {
                "role": "harness",
                "content": f"Context is at about {used} of {self.budget} tokens. Edit {CONTEXT_FILE} now to make room.",
            })
            self._commit("harness", "remind", cause={"note": "budget reminder", "tokens": used})
        self._reminded = over

        messages = read_messages(self.ctx)
        action = self.policy(messages, {"step": self.step_no, "tokens": used, "budget": self.budget})
        thought = action.thought or None

        if action.answer is not None:
            append_message(self.ctx, {"role": "assistant", "content": action.answer, "final": True})
            self._commit("model", "answer", thought=thought)
            self.answer = action.answer
            return True

        command = action.command or "true"
        said = {"role": "assistant", "content": command}
        if self.keep_reasoning and thought:
            said["reasoning"] = thought
        append_message(self.ctx, said)
        before = self._commit("model", "append", cause={"command": command}, thought=thought)

        code, output = self.sandbox.run(command, self.work, self._env(), self.timeout)
        self._commit("model", "exec", kind_if_changed="edit", cause={"command": command, "exit": code}, thought=thought)

        try:
            read_messages(self.ctx)
        except ContextError as e:
            self._restore(before.sha)
            self._commit("harness", "rollback", cause={"note": f"edit rejected: {e}", "restored": before.sha})
            output += f"\n[harness] Your edit left {CONTEXT_FILE} unreadable ({e}); it was restored."

        if len(output) > self.max_output:
            output = output[: self.max_output] + f"\n[truncated {len(output) - self.max_output} chars]"
        append_message(self.ctx, {"role": "tool", "content": output})
        self._commit("tool", "append", cause={"tool": "bash", "command": command, "exit": code})
        self.step_no += 1
        return False

    def run(self) -> Result:
        done = False
        while not done and self.step_no <= self.max_steps:
            done = self.step()
        return Result(self.answer, self.step_no, self.branch, self.store.head(self.branch), done)

    def close(self) -> None:
        shutil.rmtree(self._aux, ignore_errors=True)
