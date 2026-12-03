# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Estimate of a run's prefill under Suffix Cache Reuse (SCR), from its saved contexts.

SCR (``suffix_cache_reuse/`` in this repository) is a patch to the model server, so a
run served without it cannot report what it would have saved. The saved contexts are
enough to estimate it: this module replays the prompts of a run, in order, through a
model of the server's cache and applies SCR's planning rules to each one.

For every LM call the prompt is laid out as the lines the chat template would produce
(:func:`prompt_lines`), and each line is given its share of the prompt size the server
reported for that call. Then:

* **prefix hit**: the leading lines that an earlier prompt of the run also began with.
  This is what a server without SCR reuses.
* **relocated**: the prompt is compared with the previous call's prompt. Runs of lines
  that survive after the first difference are candidates. As in SCR's defaults
  (``vllm_scr/config.py``), a span must be at least 64 tokens, the 6 longest are taken,
  the last 16 tokens of each are prefilled again, and nothing is relocated unless the
  two prompts share a prefix of at least 1024 tokens.
* **forwarded**: the rest of the prompt. Only this is computed.

So ``prompt = prefix hit + relocated + forwarded`` for every call, which is the
accounting of ``suffix_cache_reuse/*/analysis/scr_report.py``.

What makes this an estimate and not a measurement:

* It works on lines, not tokens. A line that changed anywhere counts as new, and SCR's
  16-token block alignment is not modelled.
* Each line's size is its share of the call's prompt, weighted by a token count from
  ``o200k_base`` when ``tiktoken`` is installed and by characters otherwise.
* The chat template is approximated. The one part that matters for caching is modelled:
  reasoning is sent only for the assistant turns after the last user message, so a new
  user message removes the reasoning of the turns before it (checked against the
  server's prompt sizes on the 2 December ContextBench runs).
* A reply is charged when it is generated and again when it first appears in a prompt,
  as in :mod:`.snapshot_flops`. A server whose template reproduces the reply token for
  token would reuse it.
* SCR's limit on the tokens held per conversation (30000) and its eviction under memory
  pressure are not modelled.
* SCR changes what the model computes (relocated states were computed under the earlier
  context), so the same run under SCR could take different steps. The estimate prices
  the steps this run took.
"""

from __future__ import annotations

import json
from difflib import SequenceMatcher
from typing import Any, Callable, Iterable

from .kv_cache_flops import _encoder, _tok_len

# SCR's defaults (suffix_cache_reuse/vllm/vllm_scr/config.py).
MAX_SPANS = 6                  # KVREUSE_MAX_BLOCKS: surviving spans relocated per request
MIN_SPAN_TOKENS = 64           # KVREUSE_V6_MIN_TAIL: shortest span considered
SPAN_TAIL_TOKENS = 16          # KVREUSE_V6_MIN_EXTEND: end of each span, prefilled again
MIN_SHARED_PREFIX_TOKENS = 1024  # KVREUSE_MATCH_MIN_TOKENS: to match the previous prompt


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "" if content is None else json.dumps(content, sort_keys=True, default=str)


def prompt_lines(messages: list[dict[str, Any]], *, drop_earlier_reasoning: bool = True
                 ) -> list[str]:
    """The prompt as lines, laid out the way a Qwen-style chat template renders it.

    With ``drop_earlier_reasoning`` an assistant turn keeps its reasoning only if it
    comes after the last user message, which is what those templates do."""
    last_user = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=-1)
    lines: list[str] = []
    for i, m in enumerate(messages):
        role = str(m.get("role") or "user")
        content = _text(m.get("content"))
        if role == "tool":
            lines.append("<|im_start|>user")
            lines.append("<tool_response>")
            lines.extend(content.split("\n"))
            lines.append("</tool_response><|im_end|>")
            continue
        lines.append(f"<|im_start|>{role}")
        if role == "assistant":
            reasoning = m.get("reasoning_content")
            if isinstance(reasoning, str) and reasoning and (
                    not drop_earlier_reasoning or i > last_user):
                lines.append("<think>")
                lines.extend(reasoning.split("\n"))
                lines.append("</think>")
        if content:
            lines.extend(content.split("\n"))
        for call in m.get("tool_calls") or []:
            fn = call.get("function") if isinstance(call, dict) else None
            lines.append("<tool_call>")
            lines.append(json.dumps(fn if fn is not None else call, sort_keys=True, default=str))
            lines.append("</tool_call>")
        lines.append("<|im_end|>")
    return lines


def replay(
    calls: Iterable[tuple[list[dict[str, Any]], float]],
    *,
    max_spans: int = MAX_SPANS,
    min_span_tokens: float = MIN_SPAN_TOKENS,
    span_tail_tokens: float = SPAN_TAIL_TOKENS,
    min_shared_prefix_tokens: float = MIN_SHARED_PREFIX_TOKENS,
    drop_earlier_reasoning: bool = True,
    count: Callable[[str], int] | None = None,
) -> dict[str, Any]:
    """Token and attention-pair accounting of a run with a prefix cache and with SCR.

    ``calls`` is ``(messages, prompt tokens)`` per LM call, in order. Returns sums over
    the calls: prompt, prefix-hit, relocated and forwarded tokens, the attention pairs
    of the tokens computed with a prefix cache only and with SCR, and how many calls
    changed earlier text and how many relocated something."""
    count = count or _tok_len
    weights: dict[str, int] = {}

    def weight(line: str) -> int:
        w = weights.get(line)
        if w is None:
            w = weights[line] = max(1, count(line))
        return w

    seen: set[int] = set()          # every prefix of every earlier prompt, as a hash chain
    previous: list[str] | None = None
    out = {"n_calls": 0, "n_calls_changed": 0, "n_calls_relocated": 0, "n_spans_relocated": 0,
           "prompt_tokens": 0.0, "prefix_hit_tokens": 0.0, "relocated_tokens": 0.0,
           "prefix_cache_attn_pairs": 0.0, "scr_attn_pairs": 0.0}
    for messages, prompt in calls:
        prompt = float(prompt)
        lines = prompt_lines(messages, drop_earlier_reasoning=drop_earlier_reasoning)
        raw = [weight(line) for line in lines]
        scale = prompt / sum(raw) if raw else 0.0
        # before[i]: tokens of the prompt that come before line i.
        before = [0.0]
        for w in raw:
            before.append(before[-1] + w * scale)

        chain, hashes = 0, []
        for line in lines:
            chain = hash((chain, line))
            hashes.append(chain)
        n_hit = 0
        for h in hashes:
            if h not in seen:
                break
            n_hit += 1
        seen.update(hashes)
        hit = before[n_hit]

        spans: list[tuple[float, float, float]] = []     # (length, start, end) in tokens
        if previous is not None:
            lead = 0
            limit = min(len(previous), len(lines))
            while lead < limit and previous[lead] == lines[lead]:
                lead += 1
            changed = lead < len(previous)
            out["n_calls_changed"] += int(changed)
            if changed and lead < len(lines) and before[lead] >= min_shared_prefix_tokens:
                matcher = SequenceMatcher(None, previous[lead:], lines[lead:], autojunk=False)
                for _, j, n in matcher.get_matching_blocks():
                    start, end = max(lead + j, n_hit), lead + j + n
                    if end > start and before[end] - before[start] >= max(
                            min_span_tokens, span_tail_tokens):
                        spans.append((before[end] - before[start], before[start], before[end]))
                spans = sorted(spans, reverse=True)[:max(0, int(max_spans))]

        # Walk the prompt after the prefix hit: everything is computed except the
        # relocated part of each span (the span without its tail).
        cursor, relocated, pairs = hit, 0.0, 0.0
        for length, start, end in sorted(spans, key=lambda s: s[1]):
            pairs += (start * start - cursor * cursor) / 2.0
            cursor = end - span_tail_tokens
            relocated += length - span_tail_tokens
        pairs += (prompt * prompt - cursor * cursor) / 2.0

        out["n_calls"] += 1
        out["n_calls_relocated"] += int(bool(spans))
        out["n_spans_relocated"] += len(spans)
        out["prompt_tokens"] += prompt
        out["prefix_hit_tokens"] += hit
        out["relocated_tokens"] += relocated
        out["prefix_cache_attn_pairs"] += (prompt * prompt - hit * hit) / 2.0
        out["scr_attn_pairs"] += pairs
        previous = lines
    out["prefix_cache_prefill_tokens"] = out["prompt_tokens"] - out["prefix_hit_tokens"]
    out["scr_prefill_tokens"] = out["prefix_cache_prefill_tokens"] - out["relocated_tokens"]
    out["line_weights"] = ("custom" if count is not _tok_len
                           else "tiktoken_o200k" if _encoder() is not None else "chars")
    out["settings"] = {"max_spans": int(max_spans), "min_span_tokens": min_span_tokens,
                       "span_tail_tokens": span_tail_tokens,
                       "min_shared_prefix_tokens": min_shared_prefix_tokens,
                       "drop_earlier_reasoning": bool(drop_earlier_reasoning)}
    return out
