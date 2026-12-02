# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Harness-side housekeeping of the message list.

Three rules, all off unless the agent is configured to use them, that stop the
context filling with material nobody needs in front of the model:

* **Spent edit turns** (:func:`drop_spent_edit_turns`). A command that edited the
  context has done its work once the edit is applied: what it changed is in the
  context, and the command text and the harness note about it only describe that
  change. The newest few such turns are kept so the model can see what it last did
  and that it landed; older ones are removed.
* **Overflow page-out** (:func:`page_out_oldest`). When the context is over its
  limit, whole turns are taken out, oldest first, until it fits again. Text the model
  has not touched goes before text it has rewritten (which it chose to keep in that
  form), and within each the agent's own commands and their outputs go before user
  messages. The turn in progress (from the newest command on) always stays, so a
  message that has just arrived is still sent. The caller saves what is returned,
  so nothing is lost.

* **Stale reasoning** (:func:`drop_old_reasoning`). A reply's ``reasoning_content``
  is kept only on the newest few assistant turns. Chat templates of reasoning models
  do not send the reasoning of earlier turns back to the model, so on older turns it
  is text that counts against the budget without being read.

All three work on whole messages, keep a tool call together with its result, and never
touch the protected prefix. Dependency-free (stdlib only).
"""

from __future__ import annotations

from typing import Any, Callable

from .context_string import EDITED_KEY


def unit_len(messages: list[dict[str, Any]], i: int) -> int:
    """How many messages form one unit at ``i``: an assistant tool call together
    with the tool results that answer it, otherwise the single message."""
    m = messages[i]
    n = 1
    if m.get("role") == "assistant" and m.get("tool_calls"):
        ids = {(tc or {}).get("id") for tc in m["tool_calls"]}
        while (
            i + n < len(messages)
            and messages[i + n].get("role") == "tool"
            and messages[i + n].get("tool_call_id") in ids
        ):
            n += 1
    return n


def drop_spent_edit_turns(
    messages: list[dict[str, Any]],
    edit_call_ids: list[str],
    keep: int = 1,
    protect: int = 2,
) -> int:
    """Remove (in place) the turns of applied context edits, except the newest ``keep``.

    ``edit_call_ids`` are the tool-call ids of the commands whose edit was applied,
    oldest first. A turn is removed only while it is still a call with exactly its
    own result after it, and only if neither message carries text the model put
    there: a later edit can fold a summary into the result, or the text of a turn it
    merged into the call, and that text is the model's to keep. The ids handled are
    removed from ``edit_call_ids``. Returns the number of messages removed."""
    n_spent = len(edit_call_ids) - max(0, int(keep))
    if n_spent <= 0:
        return 0
    spent = set(edit_call_ids[:n_spent])
    del edit_call_ids[:n_spent]
    removed = 0
    i = protect
    while i < len(messages):
        m = messages[i]
        calls = m.get("tool_calls") or []
        if (
            m.get("role") == "assistant"
            and len(calls) == 1
            and (calls[0] or {}).get("id") in spent
            and unit_len(messages, i) == 2
            and not _is_curated(messages, i, 2)
        ):
            del messages[i:i + 2]
            removed += 2
            continue
        i += 1
    return removed


def drop_old_reasoning(messages: list[dict[str, Any]], keep: int = 1, protect: int = 2) -> int:
    """Remove ``reasoning_content`` (in place) from every assistant message except the
    newest ``keep``. Returns the number of characters removed."""
    removed = 0
    seen = 0
    for m in reversed(messages[protect:]):
        if m.get("role") != "assistant":
            continue
        seen += 1
        if seen > max(0, int(keep)) and m.get("reasoning_content"):
            removed += len(str(m["reasoning_content"]))
            m.pop("reasoning_content")
    return removed


def _tail_start(messages: list[dict[str, Any]], protect: int) -> int:
    """Index of the newest command the model ran. It, its output and whatever came
    after it are the turn in progress and are never paged out: a message that arrived
    after that command has not been acted on yet, even if the model has since replied
    without running anything."""
    for i in range(len(messages) - 1, protect - 1, -1):
        if messages[i].get("role") == "assistant" and messages[i].get("tool_calls"):
            return i
    return protect


def _is_curated(messages: list[dict[str, Any]], i: int, n: int) -> bool:
    return any(m.get(EDITED_KEY) for m in messages[i:i + n])


def page_out_oldest(
    messages: list[dict[str, Any]],
    *,
    protect: int,
    count: Callable[[list[dict[str, Any]]], int],
    target: int,
    curated_target: int | None = None,
) -> list[dict[str, Any]]:
    """Take whole turns out of ``messages`` (in place) until ``count(messages)`` is at
    most ``target``, and return them in their original order.

    Four passes, each oldest first: the agent's own untouched turns (a command with
    its output, or an assistant message), untouched user messages, then the same two
    kinds among the turns the model has rewritten. Rewritten turns are taken only
    down to ``curated_target`` (default ``target``): pass the limit itself there, so
    that text the model chose to keep leaves only as far as fitting requires. If the
    context is still too large, a fifth pass takes the model's replies that ran no
    command from the turn in progress. The protected prefix, the newest command with
    its output, and every message that arrived after it always stay, so the result
    can still be over the target when those alone are."""
    taken: list[tuple[int, dict[str, Any]]] = []
    # Original position of each message still in the list, for the returned order.
    pos = list(range(len(messages)))

    for curated in (False, True):
        goal = target if not curated or curated_target is None else curated_target
        for own_turns in (True, False):
            i = protect
            while count(messages) > goal:
                tail = _tail_start(messages, protect)
                while i < tail:
                    n = unit_len(messages, i)
                    if (
                        (messages[i].get("role") != "user") == own_turns
                        and _is_curated(messages, i, n) == curated
                        and i + n <= tail
                    ):
                        break
                    i += n
                if i >= tail:
                    break
                taken.extend(zip(pos[i:i + n], messages[i:i + n]))
                del messages[i:i + n]
                del pos[i:i + n]

    # Last resort, inside the turn in progress: the model's own replies that ran no
    # command, oldest first. Without this a streak of long replies could never be
    # shortened and the run would end. Messages that arrived are never taken, and
    # neither is the newest command with its output.
    goal = target if curated_target is None else curated_target
    i = _tail_start(messages, protect)
    while count(messages) > goal and i < len(messages) - 1:
        m = messages[i]
        if m.get("role") == "assistant" and not m.get("tool_calls"):
            taken.append((pos[i], m))
            del messages[i]
            del pos[i]
            continue
        i += 1
    return [m for _, m in sorted(taken, key=lambda t: t[0])]
