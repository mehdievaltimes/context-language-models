# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Context-as-a-string round-trip: render the message log to an editable string
and map an arbitrarily-edited string back to a legal chat-template message list.

Used by ``clm_agent``, which lets the model rewrite its own context as free
text by editing a mirror file on disk via bash. The editable region (turns after
the protected system+task prefix) is rendered with per-turn role headers so roles
survive arbitrary edits (turns numbered 1,2,3,... from the top of the editable
region — the hidden system+task prefix is not counted)::

    [[CTX_TURN 1 role=assistant]]
    <the turn's text, exactly as the model saw it>

    [[CTX_TURN 2 role=tool]]
    <observation ...>

The model edits the turns' TEXT (content it has already seen); the headers ride
along untouched. :func:`parse_back` is deliberately tolerant: it re-pins the
protected prefix from the originals (so the system/task contract can't be
corrupted), recovers turns from whatever headers remain (stray leading/inter-
header text becomes a user note), drops emptied turns, and merges consecutive
same-role turns so the result is faithful to chat-template rules.

Two rules keep the round trip from changing more than the model edited:

* **Headers cannot be forged by content.** A line of a turn's text that reads as
  a header is written with a leading backslash (:func:`escape_headers`) and read
  back without it, so only the headers the harness wrote, or the model added on
  purpose, delimit turns. A tool output cannot open an ``assistant`` turn.
* **Untouched turns come back as they were.** Given the messages the file was
  rendered from (``originals``), a block whose header and text are unchanged maps
  back to its original message, tool-call structure included, and an edited tool
  result stays a tool result while its call is intact. Only what the model
  changed, and a call or result whose partner it changed, is reconstructed as
  plain role+text.

Without ``originals`` every turn is reconstructed as plain role+text.

Dependency-free (stdlib only) so it is unit-testable without the serving stack.
"""

from __future__ import annotations

import re
from typing import Any

# Distinctive, line-anchored turn header. Unlikely to collide with real content;
# if the model damages one, parse_back still recovers the rest best-effort.
_HEADER_RE = re.compile(r"^\[\[CTX_TURN\s+(\d+)\s+role=([A-Za-z]+)\]\]\s*$", re.M)
_VALID_ROLES = {"system", "user", "assistant", "tool"}

#: Set on a message whose text the model has rewritten through the mirror. It marks
#: text the model curated, which housekeeping removes last. Private to the harness:
#: :func:`for_model` drops it before a message is sent.
EDITED_KEY = "_clm_edited"


def for_model(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``messages`` without the harness's private keys, for sending to a model."""
    if not any(EDITED_KEY in m for m in messages):
        return messages
    return [{k: v for k, v in m.items() if k != EDITED_KEY} for m in messages]

# A line of turn text that reads as a header, behind any number of escaping
# backslashes. Rendering adds one backslash, parsing removes one, so text that
# already holds an escaped header (a dump of the mirror) survives the round trip.
_HEADER_SHAPE = r"\[\[CTX_TURN\s+\d+\s+role=[A-Za-z]+\]\]\s*$"
_ESCAPE_RE = re.compile(r"^(\\*)(?=" + _HEADER_SHAPE + ")", re.M)
_UNESCAPE_RE = re.compile(r"^\\(\\*)(?=" + _HEADER_SHAPE + ")", re.M)


def escape_headers(text: str) -> str:
    """Make every header-shaped line of ``text`` inert by prefixing a backslash."""
    return _ESCAPE_RE.sub(lambda m: "\\" + m.group(1), text)


def unescape_headers(text: str) -> str:
    """Undo :func:`escape_headers`."""
    return _UNESCAPE_RE.sub(lambda m: m.group(1), text)


def _lf(text: str) -> str:
    """``text`` with every line ending as ``\\n``. A tool that rewrites the file in text
    mode turns ``\\r\\n`` into ``\\n`` in turns it never meant to touch; compared this
    way those turns still count as unchanged and keep their original bytes."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def content_text(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and part.get("type") in (None, "text") and isinstance(
                part.get("text"), str
            ):
                parts.append(part["text"])
            else:
                return None
        return "".join(parts)
    return None


def rendered_text(msg: dict[str, Any]) -> str:
    """The text the model saw for a turn: reasoning, then content, then the issued
    command (tool_calls name + args). Bash observations don't echo the command, so
    this makes a turn's command part of its editable text."""
    parts: list[str] = []
    rc = msg.get("reasoning_content")
    if isinstance(rc, str) and rc:
        parts.append(rc)
    ct = content_text(msg.get("content"))
    if ct:
        parts.append(ct)
    for tc in msg.get("tool_calls") or []:
        fn = (tc or {}).get("function") or {}
        args = fn.get("arguments")
        if not isinstance(args, str):
            import json

            try:
                args = json.dumps(args or {})
            except Exception:
                args = ""
        piece = f"{fn.get('name', '')} {args}".strip()
        if piece:
            parts.append(piece)
    return "\n".join(p for p in parts if p)


def render_editable(messages: list[dict[str, Any]], protect: int = 2) -> str:
    """Render the editable region (turns >= ``protect``) as a headered string that
    the model may transform freely. Header-shaped lines inside a turn's text are
    escaped, so the only headers in the result are the ones written here."""
    blocks: list[str] = []
    # Number editable turns 1,2,3,... from the top of the editable region (NOT the raw
    # message index): the protected system+task prefix is hidden, so a 1-based count is
    # what the model naturally references. parse_back uses the number only to find the
    # message a block was rendered from.
    for n, i in enumerate(range(protect, len(messages)), start=1):
        m = messages[i]
        blocks.append(
            f"[[CTX_TURN {n} role={m.get('role', 'user')}]]\n{escape_headers(rendered_text(m))}"
        )
    return "\n\n".join(blocks)


def render_removed(originals: list[dict[str, Any]], unchanged: set[int]) -> str:
    """The blocks of ``originals`` that an edit removed or rewrote, as plain text.

    ``unchanged`` is the second value :func:`reconcile` returned. The text is written
    unescaped: it is kept for the model to search, and is never parsed back."""
    blocks: list[str] = []
    for k, m in enumerate(originals):
        if k in unchanged:
            continue
        text = rendered_text(m)
        if text.strip():
            blocks.append(f"[[CTX_TURN {k + 1} role={m.get('role', 'user')}]]\n{text}")
    return "\n\n".join(blocks)


def parse_back(
    edited: Any,
    protected: list[dict[str, Any]],
    originals: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Map an arbitrarily-edited context string back to a legal message list.

    ``protected`` is the untouchable prefix (system + initial task) re-pinned from
    the originals. Whatever role headers survive define the remaining turns; stray
    text before/between headers becomes a user note; ``assistant`` stays assistant
    and every other role folds to ``user``. The result is normalised (drop empty,
    merge consecutive same-role).

    ``originals`` are the messages the string was rendered from (the editable
    region, in order). With them, a block that is unchanged maps back to its
    original message; see :func:`reconcile`. The result carries no harness-private
    keys."""
    return for_model(reconcile(edited, protected, originals)[0])


def reconcile(
    edited: Any,
    protected: list[dict[str, Any]],
    originals: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], set[int]]:
    """:func:`parse_back`, plus which of ``originals`` the edit left untouched.

    A block belongs to ``originals[n - 1]`` when its header still reads
    ``[[CTX_TURN n role=<that message's role>]]``; the first such block wins, so a
    duplicated block is new text. It is unchanged when its text is also what was
    rendered. Then:

    * an unchanged ``user`` turn, or ``assistant`` turn without a tool call, is the
      original message;
    * an unchanged ``assistant`` tool call followed by the block of its own result
      is the original call, and the result stays a ``tool`` message (the original
      one, or its text as edited);
    * everything else is plain role+text, as without ``originals``.

    Returns ``(messages, unchanged)``, ``unchanged`` being indices into
    ``originals`` whose text is still in the context word for word."""
    text = edited if isinstance(edited, str) else str(edited)
    matches = list(_HEADER_RE.finditer(text))

    # (header role, text as it stands in the file, turn number)
    sections: list[tuple[str, str, int | None]] = []
    if not matches:
        body = text.strip()
        if body:
            sections.append(("user", body, None))
    else:
        lead = text[: matches[0].start()].strip()
        if lead:
            sections.append(("user", lead, None))
        for k, mt in enumerate(matches):
            start = mt.end()
            end = matches[k + 1].start() if k + 1 < len(matches) else len(text)
            body = text[start:end].strip()
            if body:
                sections.append((mt.group(2).lower(), body, int(mt.group(1))))

    origs = list(originals or [])
    claimed: set[int] = set()
    unchanged: set[int] = set()
    # (header role, text, index of the original it belongs to, text unchanged)
    resolved: list[tuple[str, str, int | None, bool]] = []
    for role, body, n in sections:
        k = None
        same = False
        if n is not None and 1 <= n <= len(origs) and (n - 1) not in claimed:
            if str(origs[n - 1].get("role", "user")).lower() == role:
                k = n - 1
                claimed.add(k)
                same = _lf(escape_headers(rendered_text(origs[k]))).strip() == _lf(body)
                if same:
                    unchanged.add(k)
        resolved.append((role, body, k, same))

    # (message, index of the original it is, when it is one)
    entries: list[tuple[dict[str, Any], int | None]] = [(dict(m), None) for m in protected]
    i = 0
    while i < len(resolved):
        role, body, k, same = resolved[i]
        if same and k is not None and role == "assistant" and origs[k].get("tool_calls"):
            result = _result_of(origs, k, resolved[i + 1] if i + 1 < len(resolved) else None)
            if result is not None:
                entries.append((dict(origs[k]), k))
                entries.append(result)
                i += 2
                continue
        elif same and k is not None and role in ("user", "assistant"):
            entries.append((dict(origs[k]), k))
            i += 1
            continue
        # Edited or unmatched text, and a call or result that lost its partner:
        # assistant stays assistant, everything else becomes a plain user turn.
        entries.append((
            {"role": "assistant" if role == "assistant" else "user",
             "content": unescape_headers(body), EDITED_KEY: True},
            None,
        ))
        i += 1
    return _normalize(entries, protect=len(protected)), unchanged


def _result_of(
    origs: list[dict[str, Any]], k: int, nxt: tuple[str, str, int | None, bool] | None
) -> tuple[dict[str, Any], int | None] | None:
    """The ``tool`` message for the single call of ``origs[k]``, if the next block is
    that call's own result; ``None`` when the pair cannot be kept as a pair."""
    calls = origs[k].get("tool_calls") or []
    if nxt is None or len(calls) != 1:
        return None
    role, body, nk, same = nxt
    if role != "tool" or nk != k + 1:
        return None
    result = origs[nk]
    if (result.get("tool_call_id") or "") != ((calls[0] or {}).get("id") or ""):
        return None
    if same:
        return dict(result), nk
    edited = dict(result)
    edited["content"] = unescape_headers(body)
    edited[EDITED_KEY] = True
    return edited, None


def _normalize(
    entries: list[tuple[dict[str, Any], int | None]], protect: int
) -> list[dict[str, Any]]:
    """Legal, template-faithful message list: drop emptied turns and merge
    consecutive same-role turns. The protected prefix is preserved verbatim, a tool
    call keeps its structure, and two untouched messages that were already
    neighbours stay two messages."""
    kept: list[tuple[dict[str, Any], int | None]] = []
    for i, (m, k) in enumerate(entries):
        c = content_text(m.get("content"))
        if i < protect or k is not None or m.get("tool_calls") or (c and c.strip()):
            kept.append((m, k))

    merged: list[tuple[dict[str, Any], int | None]] = []
    for i, (m, k) in enumerate(kept):
        if (
            merged
            and i >= protect
            and len(merged) > protect
            and m.get("role") in ("user", "assistant")
            and merged[-1][0].get("role") == m.get("role")
            and not merged[-1][0].get("tool_calls")
            and not (k is not None and merged[-1][1] is not None and k == merged[-1][1] + 1)
        ):
            prev = content_text(merged[-1][0].get("content"))
            cur = content_text(m.get("content"))
            if prev is not None and cur is not None:
                # The earlier turn goes in whole, reasoning included: it has no field
                # of its own in the merged message, and text the model did not remove
                # must not vanish. (It holds no tool call: the condition above.)
                prev = rendered_text(merged[-1][0])
                if m.get("tool_calls"):
                    # Text in front of a tool call joins that call's own turn, which
                    # keeps its own reasoning field.
                    joined = dict(m)
                else:
                    joined = {"role": m["role"]}
                    cur = rendered_text(m)
                joined["content"] = (prev + "\n\n" + cur).strip()
                if merged[-1][0].get(EDITED_KEY) or m.get(EDITED_KEY):
                    joined[EDITED_KEY] = True
                # It ends where ``m`` ended, so ``m``'s old neighbour is still next.
                merged[-1] = (joined, k)
                continue
        merged.append((m, k))
    return [m for m, _ in merged]
