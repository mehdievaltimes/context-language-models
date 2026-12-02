# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""``ClmAgent.run`` end to end, on a machine without Harbor, litellm or pydantic.

The loop under test is the real one. Three things stand in for what is missing:

* **Six stub modules**, for the imports of ``clm_agent/harness.py`` that are not
  installed here: ``litellm``, the three Harbor modules it names, and this package's
  trajectory export and its models (which need pydantic). They are put in
  ``sys.modules`` only while a test class of this file runs and are taken out again
  afterwards, together with every ``clm_harness`` module that was imported against
  them, so no other test sees them.
* **The model** is a script: ``_query_with_retry`` returns the next command.
* **The sandbox** is a temporary directory with the three calls ``ContextEnv`` makes.

Where Harbor or litellm is installed the stubs would shadow a real package, so every
test here is skipped; ``test_agent_overflow.py`` runs against the real ones there.

    PYTHONPATH=clm python -m unittest discover -s clm/tests -v
"""

import asyncio
import contextlib
import copy
import importlib
import importlib.util
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

from clm_harness.context_utils.context_string import for_model

HARNESS = "clm_harness.clm_agent.harness"
STUB_NAMES = (
    "litellm",
    "harbor.agents.base",
    "harbor.environments.base",
    "harbor.models.agent.context",
    "clm_harness.agent_trajectory_format.harness_export",
    "clm_harness.agent_trajectory_format.models",
)


# ----------------------------------------------------------------- the stubs
def real_packages_importable() -> bool:
    """Whether Harbor or litellm is installed, in which case nothing is stubbed."""
    try:
        return any(importlib.util.find_spec(name) is not None for name in ("harbor", "litellm"))
    except (ImportError, ValueError):  # something half-installed, or a foreign stub
        return True


class _AnyException:
    """``litellm.exceptions``: every attribute is an exception class of that name.
    The harness only ever names them in ``except`` clauses."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        cls = type(name, (Exception,), {})
        setattr(self, name, cls)
        return cls


def _no_model_call(*args, **kwargs):
    raise AssertionError("the scripted agent must never reach litellm.completion")


class _BaseAgent:
    """What ``ClmAgent`` uses of Harbor's ``BaseAgent``: it stores these two."""

    def __init__(self, logs_dir=None, model_name=None, **kwargs):
        self.logs_dir = Path(logs_dir)
        self.model_name = model_name


def _stub_modules() -> dict:
    def module(name, **attrs):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        return mod

    return {
        "litellm": module(
            "litellm", exceptions=_AnyException(), completion=_no_model_call,
            register_model=lambda *a, **k: None, completion_cost=lambda *a, **k: 0.0),
        "harbor.agents.base": module("harbor.agents.base", BaseAgent=_BaseAgent),
        "harbor.environments.base": module(
            "harbor.environments.base", BaseEnvironment=type("BaseEnvironment", (), {})),
        "harbor.models.agent.context": module(
            "harbor.models.agent.context", AgentContext=type("AgentContext", (), {})),
        "clm_harness.agent_trajectory_format.harness_export": module(
            "clm_harness.agent_trajectory_format.harness_export",
            export_ctx_trajectory=lambda *a, **k: None, response_metrics=lambda response: {}),
        "clm_harness.agent_trajectory_format.models": module(
            "clm_harness.agent_trajectory_format.models",
            Agent=type("Agent", (), {"__init__": lambda self, **kw: self.__dict__.update(kw)}),
            Trajectory=type("Trajectory", (), {}),
            segment_context_before=lambda *a, **k: []),
    }


def _restore_modules(before: dict) -> None:
    """Put ``sys.modules`` back: drop the stubs and every ``clm_harness`` module that
    was imported while they were in place (it holds references to them), and remove
    the attribute the import system set for it on its parent package."""
    for name in [n for n in sys.modules if n not in before]:
        if name in STUB_NAMES or name == "clm_harness" or name.startswith("clm_harness."):
            mod = sys.modules.pop(name)
            parent, _, child = name.rpartition(".")
            owner = sys.modules.get(parent)
            if owner is not None and getattr(owner, child, None) is mod:
                delattr(owner, child)
    for name in STUB_NAMES:
        if name in before:
            sys.modules[name] = before[name]
        else:
            sys.modules.pop(name, None)


@contextlib.contextmanager
def stubbed_harness():
    """The ``clm_agent.harness`` module, imported against the stubs. On exit
    ``sys.modules`` is as it was, so a later import of the harness fails (or
    succeeds) exactly as it would have without this file, and so is the process
    environment (importing the harness sets a placeholder API key)."""
    before = dict(sys.modules)
    environ = dict(os.environ)
    sys.modules.update(_stub_modules())
    try:
        yield importlib.import_module(HARNESS)
    finally:
        _restore_modules(before)
        for key in set(os.environ) - set(environ):
            del os.environ[key]


def enter_stubbed_harness(stubs):
    """Enter :func:`stubbed_harness`, or skip the caller's test when the harness has
    come to need a package that is neither installed nor stubbed here. A broken
    import inside ``clm_harness`` itself is not skipped: that is a failure."""
    try:
        return stubs.__enter__()
    except ModuleNotFoundError as exc:
        if (exc.name or "").split(".")[0] == "clm_harness":
            raise
        raise unittest.SkipTest(
            f"the harness imports {exc.name!r}, which is neither installed nor stubbed here")


# --------------------------------------------------------------- the sandbox
class Sandbox:
    """The three calls ``ContextEnv`` makes on a Harbor environment, on this machine.
    Paths are absolute: each run points the harness at its own directory."""

    async def exec(self, command, timeout_sec=None):
        proc = subprocess.run(["bash", "-c", command], capture_output=True,
                              timeout=timeout_sec or 30)
        # Bytes decoded as they are, the way a container exec hands them over: a
        # carriage return in the output stays one.
        return types.SimpleNamespace(
            stdout=proc.stdout.decode("utf-8", "replace"),
            stderr=proc.stderr.decode("utf-8", "replace"),
            return_code=proc.returncode,
        )

    async def upload_file(self, src, dst):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)

    async def download_file(self, src, dst):
        shutil.copyfile(src, dst)


class SandboxWithoutPython(Sandbox):
    """A sandbox that cannot run the ``ctx`` command: its interpreter is missing."""

    async def upload_file(self, src, dst):
        await super().upload_file(src, dst)
        if Path(dst).name == "ctx":
            text = Path(dst).read_text(encoding="utf-8")
            Path(dst).write_text(
                text.replace("#!/usr/bin/env python3", "#!/nonexistent/python3", 1),
                encoding="utf-8")


# ----------------------------------------------------------------- the model
def scripted_agent_class(harness):
    """``ClmAgent`` with a script for a model, through the two hooks ``ClmStream``
    also overrides: ``_query_with_retry`` and ``_is_successful_submit``."""

    class ScriptedAgent(harness.ClmAgent):
        def play(self, script, arrivals=None):
            """``script``: one entry per model call, a bash command or ``None`` for
            a reply without a tool call; it must end with a command, after which the
            run stops. ``arrivals``: ``{n: text}``, a user message that arrives right
            after the command of call ``n`` (the way ``ClmStream`` delivers an op)."""
            self.script = list(script)
            self.arrivals = dict(arrivals or {})
            self.sent = []          # the messages of every request, in order
            self.loop_messages = None

        async def _query_with_retry(self, model, messages):
            self.loop_messages = messages       # the list the loop owns
            self.sent.append(copy.deepcopy(for_model(messages)))
            n = len(self.sent)
            command = self.script[n - 1] if n <= len(self.script) else "true"
            message = {"role": "assistant", "content": f"THOUGHT {n}",
                       "reasoning_content": f"reasoning {n}", "tool_calls": None}
            if command is not None:
                message["tool_calls"] = [{
                    "id": f"call_{n}", "type": "function",
                    "function": {"name": "bash", "arguments": json.dumps({"command": command})},
                }]
            reply = types.SimpleNamespace(model_dump=lambda: message)
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=reply)], usage=None)

        def _is_successful_submit(self, command, result, tool_content):
            n = len(self.sent)
            if n in self.arrivals:
                self.loop_messages.append({"role": "user", "content": self.arrivals[n]})
            return n >= len(self.script)

    return ScriptedAgent


# ------------------------------------------------------------ reading a run
def legal(messages):
    """``None`` if every tool call is directly followed by exactly its own results
    and no tool result stands alone; otherwise what is wrong."""
    i = 0
    while i < len(messages):
        m = messages[i]
        if m["role"] == "tool":
            return f"tool result {i} follows no call"
        if m["role"] == "assistant" and m.get("tool_calls"):
            ids = sorted(tc["id"] for tc in m["tool_calls"])
            j = i + 1
            while j < len(messages) and messages[j]["role"] == "tool":
                j += 1
            if sorted(t.get("tool_call_id") for t in messages[i + 1:j]) != ids:
                return f"call {i} is not followed by exactly its results"
            i = j
            continue
        i += 1
    return None


def text_of(messages):
    return "\n".join(str(m.get("content")) for m in messages)


def call_ids(messages):
    return [tc["id"] for m in messages for tc in m.get("tool_calls") or []]


def result_of(messages, call_id):
    return next(m["content"] for m in messages
                if m["role"] == "tool" and m.get("tool_call_id") == call_id)


class StubbedLoopCase(unittest.TestCase):
    """Imports the harness against the stubs for the duration of the class."""

    @classmethod
    def setUpClass(cls):
        if real_packages_importable():
            raise unittest.SkipTest(
                "Harbor or litellm is installed: the stubs would shadow a real package")
        stubs = stubbed_harness()
        cls.harness = enter_stubbed_harness(stubs)
        cls.addClassCleanup(stubs.__exit__, None, None, None)
        cls.Agent = scripted_agent_class(cls.harness)
        # The loop logs each overflow as a warning; keep the test output clean.
        log = logging.getLogger("clm_harness")
        cls.addClassCleanup(log.setLevel, log.level)
        log.setLevel(logging.CRITICAL)

    def run_script(self, script, *, arrivals=None, sandbox=None, **kwargs):
        """Run ``script`` in a fresh sandbox directory; ``{mirror}`` in a command is
        the path of the context file. Returns ``(agent, root)``: the run's files are
        under ``root/logs``, the context directory is ``root/live_ctx``."""
        root = Path(tempfile.mkdtemp(prefix="clm_loop_"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        # Where the mirror lives is read from the harness module when it is used
        # (context_env/paths.py), so each run gets its own directory.
        self.harness._CTX_DIR = f"{root}/live_ctx"
        self.harness._CTX_FILE = f"{root}/live_ctx/LIVE_CTX_MAIN.txt"
        self.harness._STATE_DIR = f"{root}/state"
        settings = dict(
            context_budget_tokens=20000, context_budget_reserve_tokens=500, max_steps=40,
            nudge_ratios="", persistent_nudge_ratio=None, finalize_nudge_turns=0,
            max_num_retry_on_limit=0, cost_metric="usd", emit_ctx_trajectory=False,
        )
        settings.update(kwargs)
        agent = self.Agent(logs_dir=root / "logs", model_name="openai/scripted", **settings)
        mirror = getattr(agent, "_host_mirror", None)   # a host temp file; run() removes it
        if mirror is not None:
            self.addCleanup(mirror.unlink, missing_ok=True)
        agent.play(
            [c if c is None else c.replace("{mirror}", self.harness._CTX_FILE) for c in script],
            arrivals)
        box = sandbox or Sandbox()

        async def go():
            await agent.setup(box)
            await agent.run("TASK STATEMENT", box, types.SimpleNamespace())

        asyncio.run(go())
        self.assertGreaterEqual(len(agent.sent), len(agent.script), "the run stopped early")
        for n, request in enumerate(agent.sent, start=1):
            self.assertIsNone(legal(request), f"request {n}")
        return agent, root

    @staticmethod
    def logged(root, name):
        return json.loads((root / "logs" / name).read_text(encoding="utf-8"))

    def command_log(self, root):
        """timing.json's record of each command, in order."""
        return [t for t in self.logged(root, "timing.json") if "return_code" in t]

    def assertHolds(self, needle, text, where=""):
        """``assertIn`` for long texts: a failure names the needle, not the haystack."""
        self.assertTrue(needle in text, f"{needle!r} is missing {where}".strip())

    def assertLacks(self, needle, text, where=""):
        self.assertFalse(needle in text, f"{needle!r} is still there {where}".strip())


# ---------------------------------------------------------------- the tests
class KeepEditTurnsTests(StubbedLoopCase):
    def test_older_edit_turn_goes_newest_stays_ordinary_output_is_kept(self):
        agent, root = self.run_script([
            "printf 'KEEP-1\\nSTALE-A\\nSTALE-B\\n'",          # 1  ordinary
            "sed -i '/^STALE-A$/d' {mirror}",                   # 2  edit
            "echo ORDINARY-3",                                  # 3  ordinary
            "sed -i '/^STALE-B$/d' {mirror}",                   # 4  edit
            "echo ORDINARY-5",                                  # 5  ordinary
            "echo done",                                        # 6
        ], keep_edit_turns=1)
        sent = agent.sent
        usage = self.logged(root, "usage.json")
        self.assertEqual(
            (usage["n_ctx_syncs"], usage["n_edit_turns_dropped"], usage["keep_edit_turns"]),
            (2, 1, 1))

        # After the first edit its turn is the newest editing turn: still there, with
        # the harness's receipt, and the edit itself has landed.
        self.assertIn("call_2", call_ids(sent[2]))
        self.assertIn("edit applied", result_of(sent[2], "call_2"))
        self.assertEqual(result_of(sent[2], "call_1").split("\n")[:2], ["KEEP-1", "STALE-B"])

        # After the second edit the first one's command and receipt are gone, and
        # the second one's are there.
        for later in (sent[4], sent[5], self.logged(root, "trajectory.json")):
            self.assertNotIn("call_2", call_ids(later))
            self.assertNotIn("call_2", [m.get("tool_call_id") for m in later])
            self.assertIn("call_4", call_ids(later))
            self.assertIn("edit applied", result_of(later, "call_4"))

        # The output of a command that was not an edit never leaves.
        for n, request in enumerate(sent, start=1):
            if n >= 2:
                self.assertIn("KEEP-1", result_of(request, "call_1"), f"request {n}")
            if n >= 4:
                self.assertIn("ORDINARY-3", result_of(request, "call_3"), f"request {n}")
            if n >= 6:
                self.assertIn("ORDINARY-5", result_of(request, "call_5"), f"request {n}")
        self.assertNotIn("STALE-B", result_of(sent[5], "call_1"))

    def test_a_summary_written_into_an_older_edit_turn_is_kept(self):
        # The second edit replaces the turns after the first editing turn with a
        # summary that has no header of its own, so the summary becomes part of the
        # first edit's result. That turn is now the model's text and must stay.
        summarise = (
            "python3 - <<'PY'\n"
            "p = '{mirror}'\n"
            "s = open(p, newline='').read()\n"
            "a = s.index('[[CTX_TURN 5 role=assistant]]')\n"
            "open(p, 'w', newline='').write(s[:a] + 'SUMMARY-OF-TURNS-5-AND-6\\n')\n"
            "PY"
        )
        agent, root = self.run_script([
            "echo WORK-OUTPUT-1",                               # 1
            "sed -i 's/^WORK-OUTPUT-1$/work 1: fine/' {mirror}",  # 2  edit
            "echo WORK-OUTPUT-3",                               # 3
            summarise,                                          # 4  edit
            "echo done",                                        # 5
        ], keep_edit_turns=1)
        self.assertEqual(self.logged(root, "usage.json")["n_ctx_syncs"], 2)
        for later in (agent.sent[4], self.logged(root, "trajectory.json")):
            self.assertHolds("SUMMARY-OF-TURNS-5-AND-6", text_of(later))
            self.assertHolds("work 1: fine", text_of(later))
            self.assertLacks("WORK-OUTPUT-3", text_of(later))
        # What the edit removed is in the archive, not gone.
        archived = "".join(p.read_text(encoding="utf-8")
                           for p in (root / "live_ctx" / "archive").glob("edit-*.txt"))
        self.assertHolds("WORK-OUTPUT-3", archived, "in the archive of removed text")


class CarriageReturnTests(StubbedLoopCase):
    def test_a_carriage_return_in_an_output_does_not_turn_commands_into_edits(self):
        agent, root = self.run_script([
            "printf 'HTTP/1.1 200 OK\\r\\nServer: x\\r\\nSTALE-A\\nSTALE-B\\n'",   # 1
            "false",                                            # 2  fails, edits nothing
            "echo the-answer-is-42",                            # 3  succeeds, edits nothing
            "sed -i '/^STALE-A$/d' {mirror}",                   # 4  edit
            "sed -i '/^STALE-B$/d' {mirror}",                   # 5  edit
            "echo done",                                        # 6
        ], keep_edit_turns=1)
        sent = agent.sent
        self.assertIn("200 OK\r\nServer: x", result_of(sent[1], "call_1"))

        # Neither command that left the file alone is taken for an edit of it.
        log = self.command_log(root)
        self.assertEqual([t["ctx_synced"] for t in log], [False, False, False, True, True, False])
        self.assertEqual(log[1]["return_code"], 1)
        self.assertNotIn("LIVE_CTX_MAIN", result_of(sent[2], "call_2"))
        self.assertNotIn("LIVE_CTX_MAIN", result_of(sent[3], "call_3"))
        usage = self.logged(root, "usage.json")
        self.assertEqual(
            (usage["n_ctx_syncs"], usage["n_ctx_failed"], usage["n_edit_turns_dropped"]),
            (2, 0, 1))

        # So its output is still there once an older editing turn has been dropped,
        # and the carriage return came through both edits untouched.
        last = sent[5]
        self.assertNotIn("call_4", call_ids(last))
        self.assertIn("call_5", call_ids(last))
        self.assertIn("the-answer-is-42", result_of(last, "call_3"))
        self.assertTrue(result_of(last, "call_1").startswith(
            "HTTP/1.1 200 OK\r\nServer: x\r\n\n(exit_code=0)"), result_of(last, "call_1")[:60])


class OverflowArchiveTests(StubbedLoopCase):
    def test_the_run_goes_on_and_what_just_arrived_is_still_sent(self):
        # Each command prints roughly a thousand tokens and a message arrives after
        # it, so a 5500-token limit is crossed several times over. Call 5 is a reply
        # without a tool call: the message that arrived before it is still unanswered.
        def numbers(k):
            return f"echo OUT-{k}; seq 1000 1700 | tr '\\n' ' '"

        script = [numbers(1), numbers(2), numbers(3), numbers(4), None,
                  numbers(6), numbers(7), "echo done"]
        arrivals = {n: f"ARRIVAL-{n} " + "note " * 200 for n in (1, 2, 3, 4, 6, 7)}
        agent, root = self.run_script(
            script, arrivals=arrivals, overflow_policy="archive",
            context_budget_tokens=6000, context_budget_reserve_tokens=500)
        usage = self.logged(root, "usage.json")

        # The run went on to the end of the script instead of stopping at the limit.
        self.assertEqual(len(agent.sent), len(script))
        self.assertFalse(usage["budget_finalized"])
        self.assertGreaterEqual(usage["n_overflow_pageouts"], 1)
        self.assertGreater(usage["n_turns_paged_out"], 0)

        # What left the context is in the sandbox, word for word, oldest first.
        files = sorted((root / "live_ctx" / "archive").glob("overflow-*.txt"))
        self.assertEqual(len(files), usage["n_overflow_pageouts"])
        first = files[0].read_text(encoding="utf-8")
        self.assertHolds("OUT-1\n1000 1001 1002 ", first, "in the first overflow file")

        # One pinned notice, right after the system prompt and the task.
        final = self.logged(root, "trajectory.json")
        notices = [i for i, m in enumerate(final) if "CONTEXT OVERFLOW" in str(m.get("content"))]
        self.assertEqual(notices, [2])
        self.assertHolds(files[-1].name, final[2]["content"], "in the pinned notice")
        self.assertLacks("OUT-1\n", text_of(final), "in the final context")

        # Every request holds the message that arrived after the last command,
        # including the one sent after the reply that ran nothing.
        newest = {2: 1, 3: 2, 4: 3, 5: 4, 6: 4, 7: 6, 8: 7}
        for n, k in newest.items():
            self.assertHolds(f"ARRIVAL-{k} ", text_of(agent.sent[n - 1]), f"in request {n}")


class CtxToolTests(StubbedLoopCase):
    def test_usage_says_the_tool_is_absent_when_the_sandbox_cannot_run_it(self):
        agent, root = self.run_script(["ctx turns", "echo done"], ctx_tool=True,
                                      sandbox=SandboxWithoutPython())
        usage = self.logged(root, "usage.json")
        self.assertIs(usage["ctx_tool"], False)
        self.assertIs(usage["ctx_tool_requested"], True)
        # It is not advertised either, and it does not run.
        self.assertNotIn("ctx offload", agent.sent[0][0]["content"])
        self.assertNotEqual(self.command_log(root)[0]["return_code"], 0)

    def test_the_tool_is_found_by_name_whatever_the_command_does_to_the_shell(self):
        for persistent in (True, False):
            with self.subTest(persistent_bash=persistent):
                agent, root = self.run_script([
                    "ctx turns",
                    # A command may move and may replace PATH; ctx is still found.
                    'cd / && export PATH="$(dirname "$(command -v python3)"):/usr/bin:/bin"',
                    "pwd; ctx turns",
                    "(exit 7)",
                    "echo done",
                ], ctx_tool=True, persistent_bash=persistent)
                usage = self.logged(root, "usage.json")
                self.assertIs(usage["ctx_tool"], True)
                self.assertIn("ctx offload", agent.sent[0][0]["content"])
                # Both `ctx turns` ran, and a failing command reports its own status.
                log = self.command_log(root)
                self.assertEqual([t["return_code"] for t in log], [0, 0, 0, 7, 0])
                if persistent:   # the working directory carries over to the next command
                    self.assertTrue(result_of(agent.sent[3], "call_3").startswith("/\n"))
                # Nothing was written outside the sandbox directory for it.
                self.assertTrue((root / "live_ctx" / "bin" / "ctx").is_file())


class FlopsRecordTests(StubbedLoopCase):
    def test_every_run_leaves_a_flops_record(self):
        script = ["echo one", "echo two", "echo three"]
        agent, root = self.run_script(script, flops_model_key="9b")
        flops = self.logged(root, "flops.json")
        self.assertEqual(flops["n_llm_calls"], len(agent.sent))
        self.assertGreater(flops["cache_aware_flops"], 0)
        # Nothing was edited, so each call only prefills what was appended.
        self.assertLess(flops["cache_aware_prefill_tokens"], flops["naive_prefill_tokens"])
        self.assertEqual(flops["n_reprefill_turns"], 0)
        # Without a model size the token counts are still there.
        agent, root = self.run_script(script)
        flops = self.logged(root, "flops.json")
        self.assertIsNone(flops["cache_aware_flops"])
        self.assertGreater(flops["naive_prefill_tokens"], 0)


class StubHygieneTests(unittest.TestCase):
    def test_the_stubs_leave_sys_modules_as_it_was(self):
        if real_packages_importable():
            self.skipTest("Harbor or litellm is installed: nothing is stubbed")
        before = dict(sys.modules)
        environ = dict(os.environ)
        stubs = stubbed_harness()
        harness = enter_stubbed_harness(stubs)
        try:
            self.assertTrue(hasattr(harness, "ClmAgent"))
            self.assertIn(HARNESS, sys.modules)
        finally:
            stubs.__exit__(None, None, None)
        self.assertEqual(dict(os.environ), environ)
        ours = ("clm_harness", "harbor", "litellm")
        self.assertEqual(
            {n: m for n, m in sys.modules.items() if n.startswith(ours)},
            {n: m for n, m in before.items() if n.startswith(ours)})
        package = sys.modules.get("clm_harness.clm_agent")
        self.assertFalse(hasattr(package, "harness"))
        # So the harness is as unimportable as before, and a test that skips
        # without Harbor (test_agent_overflow.py) still does.
        with self.assertRaises(ImportError):
            importlib.import_module(HARNESS)
        self.assertNotIn(HARNESS, sys.modules)


if __name__ == "__main__":
    unittest.main()
