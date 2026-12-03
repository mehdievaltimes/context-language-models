# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Check a model endpoint the way the CLM harness will use it, before paying for a run.

    PYTHONPATH=clm python clm/clm_contextbench/scripts/check_endpoint.py <api_base> <model>

for example

    PYTHONPATH=clm python clm/clm_contextbench/scripts/check_endpoint.py \\
        https://api.deepinfra.com/v1/openai openai/Qwen/Qwen3.5-9B

The key is read from ``OPENAI_API_KEY`` (export it in the shell; it is never printed).
Two calls are made with the harness's own request settings: the ``bash`` tool, thinking
switched on through ``chat_template_kwargs``, temperature 0.7, top-p 0.95, up to 8,192
output tokens. The second call sends the first reply back, with its reasoning and its
tool call, followed by a tool result, which is the shape of every later call of a run.
Each line of the report says what the harness needs and whether the endpoint gave it.
The whole check uses about a thousand tokens.

Exit status 0 when every required line passes, 1 otherwise.
"""
import json
import os
import sys
import time

import litellm

from clm_harness.utils.tool_schemas import BASH_TOOL

if len(sys.argv) != 3:
    sys.exit(__doc__)
api_base, model = sys.argv[1], sys.argv[2]
api_key = os.environ.get("OPENAI_API_KEY") or "EMPTY"

failed = []
thinking = []


def line(ok: bool, what: str, detail: str = "", required: bool = True) -> None:
    mark = "ok  " if ok else ("FAIL" if required else "note")
    print(f"  [{mark}] {what}" + (f": {detail}" if detail else ""))
    if not ok and required:
        failed.append(what)


def call(messages: list) -> tuple:
    t0 = time.time()
    resp = litellm.completion(
        model=model, api_base=api_base, api_key=api_key, messages=messages,
        tools=[BASH_TOOL], temperature=0.7, top_p=0.95, max_tokens=8192,
        num_retries=0, drop_params=True, timeout=300,
        extra_body={"chat_template_kwargs": {"enable_thinking": True}},
    )
    return resp, time.time() - t0


def report(resp, seconds: float) -> dict:
    choice = resp.choices[0]
    msg = choice.message.model_dump()
    usage = getattr(resp, "usage", None)
    calls = msg.get("tool_calls") or []
    command = None
    if calls:
        try:
            command = json.loads(calls[0]["function"]["arguments"])["command"]
        except Exception as exc:
            line(False, "the tool call's arguments are JSON with a `command`",
                 f"{type(exc).__name__}: {calls[0]['function'].get('arguments')!r:.200}")
    line(bool(calls), "the reply is a `bash` tool call",
         repr(command) if command else f"finish_reason={choice.finish_reason}, "
         f"content={msg.get('content')!r:.200}")
    reasoning = msg.get("reasoning_content") or ""
    thinking.append(len(reasoning))
    line(bool(reasoning), "the reply carries its thinking as `reasoning_content`",
         f"{len(reasoning)} characters" if reasoning else "none in this reply",
         required=False)
    if "<think>" in (msg.get("content") or ""):
        line(False, "thinking is kept out of `content`", "found <think> in content")
    prompt = getattr(usage, "prompt_tokens", None)
    line(bool(prompt), "the reply reports token usage",
         f"{prompt} in, {getattr(usage, 'completion_tokens', None)} out, {seconds:.1f}s")
    return msg


SYSTEM = {"role": "system", "content": "You act only by calling the bash tool."}
FIRST = {"role": "user", "content": "List the files in /tmp with one bash command."}
SECOND = {"role": "user", "content":
          "Now use ONE bash command with a python3 heredoc (python3 - <<'PY' ... PY) that "
          "prints the sum of 17 and 25, and on the same command line add: "
          "&& echo READY_FOR_NEXT_OP"}

print(f"endpoint {api_base}  model {model}  key {'set' if api_key != 'EMPTY' else 'not set'}")
print("call 1: a first turn")
try:
    resp, seconds = call([SYSTEM, FIRST])
except Exception as exc:
    sys.exit(f"  [FAIL] the call itself: {type(exc).__name__}: {str(exc)[:500]}")
first = report(resp, seconds)

print("call 2: the first reply sent back, then a tool result and a new instruction")
first["content"] = first.get("content") or ""
history = [SYSTEM, FIRST, first]
tool_calls = first.get("tool_calls") or []
if tool_calls:
    history.append({"role": "tool", "tool_call_id": tool_calls[0].get("id") or "",
                    "content": "exit_code: 0\nstdout:\nnotes.txt\nscratch\n"})
history.append(SECOND)
try:
    resp, seconds = call(history)
except Exception as exc:
    sys.exit(f"  [FAIL] the call itself (the endpoint may reject `reasoning_content` or "
             f"tool turns in the history): {type(exc).__name__}: {str(exc)[:500]}")
second = report(resp, seconds)
calls = second.get("tool_calls") or []
if calls:
    try:
        command = json.loads(calls[0]["function"]["arguments"])["command"]
        line("<<" in command and "READY_FOR_NEXT_OP" in command,
             "a heredoc and the marker fit in one command", required=False)
    except Exception:
        pass

print("both calls")
line(any(thinking), "thinking is on and comes back as `reasoning_content`",
     "" if any(thinking) else "neither reply had any: thinking is off, or the endpoint "
     "returns it under another name; the 2 December runs had it on")
if failed:
    sys.exit("\nNOT READY: " + "; ".join(dict.fromkeys(failed)))
print("\nready: the endpoint answers the way the harness needs")
