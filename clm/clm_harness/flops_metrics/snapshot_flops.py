# Copyright (c) Meta Platforms, Inc. and affiliates.
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

"""Inference FLOPs of one run, from what the harness saves for every run.

:mod:`.kv_cache_flops` works on an exported ATIF-CTX trajectory. This module needs
only the run's log directory, the standard library, and no tokenizer, so the number
can be written at the end of every run and recomputed later for runs that never
asked for it:

* ``context_snapshots/turn-*.json`` of kind ``agent`` are the exact message lists of
  the LM calls, in order (one per call);
* each carries the server's ``usage`` for that call (prompt, cached and completion
  tokens) once the harness has the reply. Runs recorded before that was saved fall
  back to the per-step metrics in ``trajectory.ctx.json``, then to the token counts
  the snapshot itself recorded.

The formula and the constants are :mod:`.kv_cache_flops`'s. Per call ``t`` with a
prompt of ``P_t`` tokens of which ``M_t`` were already in the prefix cache::

    prefill          = sum_t (P_t - M_t)            # cache-aware;  sum_t P_t is "naive"
    FLOPs_linear     = 2 * N_body * (prefill + generated tokens)
    FLOPs_attention  = 4 * n_layers * hidden * (sum_t (P_t^2 - M_t^2) / 2 + decode pairs)

``M_t`` is the server's own ``cached_tokens`` when every call reports it (vLLM:
``--enable-prompt-tokens-details``). Otherwise it is estimated by replaying the
message lists through a prefix cache at message granularity: the leading messages
that an earlier call also began with count as cached, each weighted by its share of
the characters of that call's prompt. An edit of an early turn therefore re-prefills
everything after it, as it does on the server.

``suffix_cache_reuse`` in the result is a separate estimate: what the same calls would
have cost on a server with Suffix Cache Reuse, next to a prefix cache replayed the same
way. See :mod:`.suffix_reuse` for how it is made and what it leaves out.

    python -m clm_harness.flops_metrics.snapshot_flops --model-key 9b RUN_OR_TRIAL_DIR ...
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from .kv_cache_flops import (
    PrefillResult,
    _msg_text,
    attention_flops_from_prefill,
    resolve_attn_geometry,
    resolve_n_body,
)
from . import suffix_reuse

SNAPSHOT_DIRNAME = "context_snapshots"
FLOPS_FILENAME = "flops.json"


def call_usage(response: Any) -> dict[str, int | None]:
    """Prompt, cached and completion tokens of one LM reply, as the server reported
    them. ``cached_tokens`` is ``None`` when the server did not say (which is not the
    same as zero)."""
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")

    def get(obj: Any, name: str) -> Any:
        if obj is None:
            return None
        return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)

    def as_int(value: Any) -> int | None:
        try:
            return None if value is None else int(value)
        except (TypeError, ValueError):
            return None

    cached = get(get(usage, "prompt_tokens_details"), "cached_tokens")
    if cached is None:
        cached = get(usage, "cache_read_input_tokens")
    return {
        "prompt_tokens": as_int(get(usage, "prompt_tokens")),
        "cached_tokens": as_int(cached),
        "completion_tokens": as_int(get(usage, "completion_tokens")),
    }


def _turn_number(path: Path) -> int:
    m = re.search(r"turn-(\d+)", path.name)
    return int(m.group(1)) if m else -1


def load_calls(logs_dir: Path | str) -> list[dict[str, Any]]:
    """One record per LM call, in order: its ``messages``, its ``usage`` (or ``None``)
    and the token count the snapshot recorded for it."""
    folder = Path(logs_dir) / SNAPSHOT_DIRNAME
    snaps = []
    for path in sorted(folder.glob("turn-*.json"), key=_turn_number):
        try:
            snaps.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    tagged = any(s.get("kind") for s in snaps)
    calls = []
    for snap in snaps:
        # Tagged runs: only "agent" snapshots are LM calls ("turn" and "final" are not).
        # Untagged (older) runs: every snapshot but the final one.
        if (snap.get("kind") != "agent") if tagged else bool(snap.get("final")):
            continue
        calls.append({
            "messages": snap.get("messages") or [],
            "usage": snap.get("usage") if isinstance(snap.get("usage"), dict) else None,
            "recorded_tokens": snap.get("sent_tokens") or snap.get("tokens"),
        })
    return calls


def _usage_from_trajectory(logs_dir: Path, n_calls: int) -> list[dict[str, Any]] | None:
    """Per-call usage from an exported trajectory, when it has one entry per call."""
    path = logs_dir / "trajectory.ctx.json"
    if not path.is_file():
        return None
    try:
        traj = json.loads(path.read_text(encoding="utf-8"))
        steps = [st for seg in traj.get("segments") or [] for st in seg.get("steps") or []
                 if st.get("source") == "agent"]
    except (OSError, ValueError, AttributeError):
        return None
    if len(steps) != n_calls:
        return None
    out = []
    for st in steps:
        m = st.get("metrics") or {}
        out.append({"prompt_tokens": m.get("prompt_tokens"),
                    "cached_tokens": m.get("cached_tokens"),
                    "completion_tokens": m.get("completion_tokens")})
    return out


def _suffix_reuse_estimate(calls: list[dict[str, Any]], prompts: list[float], generation: float,
                           n_body: float | None, geometry: tuple[int, int] | None
                           ) -> dict[str, Any]:
    """The ``suffix_cache_reuse`` block of a run's FLOPs record: prefill and FLOPs with a
    prefix cache and with Suffix Cache Reuse, both from the line-level replay of
    :mod:`.suffix_reuse`, so the two are comparable with each other."""
    try:
        r = suffix_reuse.replay(zip((c["messages"] for c in calls), prompts))
    except Exception as exc:  # the estimate must not cost a run its FLOPs record
        return {"error": f"{type(exc).__name__}: {exc}"}
    out: dict[str, Any] = {
        "what": "estimate from a line-level replay of the saved contexts "
                "(flops_metrics/suffix_reuse.py); not measured on a server",
        "settings": r["settings"],
        "line_weights": r["line_weights"],
        "n_calls_changed": r["n_calls_changed"],
        "n_calls_relocated": r["n_calls_relocated"],
        "n_spans_relocated": r["n_spans_relocated"],
        "prefix_hit_tokens": round(r["prefix_hit_tokens"]),
        "relocated_tokens": round(r["relocated_tokens"]),
        "prefix_cache_prefill_tokens": round(r["prefix_cache_prefill_tokens"]),
        "scr_prefill_tokens": round(r["scr_prefill_tokens"]),
        "prefix_cache_flops": None, "scr_flops": None, "scr_vs_prefix_cache": None,
    }
    if n_body:
        def flops(prefill: float, pairs: float) -> float:
            total = 2.0 * n_body * (prefill + generation)
            if geometry:
                pf = PrefillResult(n_turns=r["n_calls"], naive_prefill_tokens=r["prompt_tokens"],
                                   cache_aware_attn_pairs=pairs)
                total += attention_flops_from_prefill(
                    pf, generation, geometry[0], geometry[1])["cache_aware_attn_flops"]
            return total

        out["prefix_cache_flops"] = flops(r["prefix_cache_prefill_tokens"],
                                          r["prefix_cache_attn_pairs"])
        out["scr_flops"] = flops(r["scr_prefill_tokens"], r["scr_attn_pairs"])
        if out["prefix_cache_flops"]:
            out["scr_vs_prefix_cache"] = round(out["scr_flops"] / out["prefix_cache_flops"], 4)
    return out


def compute_run_flops(
    logs_dir: Path | str,
    *,
    model_key: str | None = None,
    n_body: float | None = None,
    n_layers: int | None = None,
    hidden_size: int | None = None,
) -> dict[str, Any]:
    """Token and FLOPs accounting for the run logged in ``logs_dir``. JSON-ready.

    Without a model size (``model_key`` or ``n_body``) the token counts are still
    returned and the FLOPs fields are ``None``."""
    logs_dir = Path(logs_dir)
    calls = load_calls(logs_dir)
    usage_source = "snapshot_usage"
    if calls and not all(c["usage"] and c["usage"].get("prompt_tokens") for c in calls):
        from_traj = _usage_from_trajectory(logs_dir, len(calls))
        if from_traj and all(u.get("prompt_tokens") for u in from_traj):
            for call, usage in zip(calls, from_traj):
                call["usage"] = usage
            usage_source = "trajectory_step_metrics"
        else:
            usage_source = "recorded_token_counts"

    exact_cache = bool(calls) and all(
        c["usage"] and c["usage"].get("cached_tokens") is not None for c in calls)

    pf = PrefillResult()
    prompts: list[float] = []
    seen: dict[Any, Any] = {}        # prefix cache as a trie over message texts
    previous_len = 0                 # messages in the previous call's prompt
    previous_prompt = 0.0
    for call in calls:
        texts = [_msg_text(m) for m in call["messages"]]
        chars = [max(len(t), 1) for t in texts]
        prompt = float((call["usage"] or {}).get("prompt_tokens") or call["recorded_tokens"]
                       or sum(chars) / 4.0)
        prompts.append(prompt)
        # How many leading messages an earlier call also began with.
        node, n_matched = seen, 0
        for text in texts:
            nxt = node.get(text)
            if nxt is None:
                break
            node, n_matched = nxt, n_matched + 1
        node = seen
        for text in texts:
            node = node.setdefault(text, {})
        if exact_cache:
            cached = min(float(call["usage"]["cached_tokens"]), prompt)
            reprefill = cached < previous_prompt
        else:
            # Each message weighs its share of the characters of this call's prompt.
            cached = prompt * sum(chars[:n_matched]) / sum(chars) if chars else 0.0
            reprefill = n_matched < previous_len
        pf.n_turns += 1
        pf.n_reprefill_turns += int(reprefill)
        pf.naive_prefill_tokens += prompt
        pf.cache_aware_prefill_tokens += prompt - cached
        pf.naive_attn_pairs += prompt * prompt / 2.0
        pf.cache_aware_attn_pairs += (prompt * prompt - cached * cached) / 2.0
        previous_len, previous_prompt = len(texts), prompt
    prefill_source = ("server_usage_cached" if exact_cache
                      else f"{usage_source}+message_prefix_replay")

    per_call = [(c["usage"] or {}).get("completion_tokens") for c in calls]
    if calls and all(v is not None for v in per_call):
        generation, generation_source = float(sum(per_call)), usage_source
    else:
        generation, generation_source = 0.0, "missing"
        try:
            total = json.loads((logs_dir / "usage.json").read_text(encoding="utf-8"))
            generation = float(total.get("completion_tokens") or 0)
            generation_source = "usage_total"
        except (OSError, ValueError):
            pass

    naive = float(pf.naive_prefill_tokens)
    cached_aware = float(pf.cache_aware_prefill_tokens)
    n_body = resolve_n_body(model_key, n_body)
    geometry = resolve_attn_geometry(model_key, n_layers, hidden_size)
    out: dict[str, Any] = {
        "formula": "2*N_body*(prefill_tokens+completion_tokens) + 4*n_layers*hidden*attn_pairs",
        "prefill_source": prefill_source,
        "generation_source": generation_source,
        "n_llm_calls": len(calls),
        "n_reprefill_turns": pf.n_reprefill_turns,
        "completion_tokens": round(generation),
        "naive_prefill_tokens": round(naive),
        "cache_aware_prefill_tokens": round(cached_aware),
        "cache_saved_frac": round((naive - cached_aware) / naive, 4) if naive else 0.0,
        "peak_prompt_tokens": round(max(prompts)) if prompts else 0,
        "n_body_params": n_body,
        "attn_geometry": ({"n_layers": geometry[0], "hidden_size": geometry[1]}
                          if geometry else None),
        "includes_attention": False,
        "naive_flops_linear": None, "cache_aware_flops_linear": None,
        "naive_attn_flops": None, "cache_aware_attn_flops": None,
        "naive_flops": None, "cache_aware_flops": None,
    }
    if n_body:
        out["naive_flops_linear"] = 2.0 * n_body * (naive + generation)
        out["cache_aware_flops_linear"] = 2.0 * n_body * (cached_aware + generation)
        attn_naive = attn_cached = 0.0
        if geometry:
            attn = attention_flops_from_prefill(pf, generation, geometry[0], geometry[1])
            attn_naive, attn_cached = attn["naive_attn_flops"], attn["cache_aware_attn_flops"]
            out["includes_attention"] = True
            out["naive_attn_flops"], out["cache_aware_attn_flops"] = attn_naive, attn_cached
        out["naive_flops"] = out["naive_flops_linear"] + attn_naive
        out["cache_aware_flops"] = out["cache_aware_flops_linear"] + attn_cached
    out["suffix_cache_reuse"] = _suffix_reuse_estimate(calls, prompts, generation, n_body, geometry)
    return out


def write_run_flops(logs_dir: Path | str, **kwargs: Any) -> dict[str, Any]:
    """:func:`compute_run_flops`, saved as ``<logs_dir>/flops.json``."""
    result = compute_run_flops(logs_dir, **kwargs)
    (Path(logs_dir) / FLOPS_FILENAME).write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


# ------------------------------------------------------------------------- CLI
def _log_dirs(path: Path) -> list[tuple[str, Path]]:
    """``(name, log dir)`` for a log dir, a trial dir (``agent/``), or a folder of trials."""
    if (path / SNAPSHOT_DIRNAME).is_dir():
        return [(path.parent.name if path.name == "agent" else path.name, path)]
    if (path / "agent" / SNAPSHOT_DIRNAME).is_dir():
        return [(path.name, path / "agent")]
    return [(p.name, p / "agent") for p in sorted(path.iterdir())
            if (p / "agent" / SNAPSHOT_DIRNAME).is_dir()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Inference FLOPs of finished runs, from their saved context snapshots.")
    ap.add_argument("paths", nargs="+", type=Path,
                    help="a run's log directory, a trial directory, or a folder of trials")
    ap.add_argument("--model-key", help="model size key (9b or 27b)")
    ap.add_argument("--n-body", type=float, help="non-embedding parameter count, instead of a key")
    ap.add_argument("--write", action="store_true", help="also save flops.json in each log directory")
    ap.add_argument("--json", action="store_true", help="print one JSON object per run instead of a table")
    args = ap.parse_args(argv)

    def peta(value: float | None) -> str:
        return "-" if value is None else f"{value / 1e15:.2f}"

    for root in args.paths:
        runs = _log_dirs(root)
        if not runs:
            print(f"{root}: no context snapshots found", file=sys.stderr)
            continue
        totals = {"calls": 0, "naive_tok": 0, "ca_tok": 0, "gen": 0, "naive": 0.0, "ca": 0.0,
                  "prefix": 0.0, "scr": 0.0}
        if not args.json:
            print(f"== {root}  ({len(runs)} runs; FLOPs in units of 1e15)")
            print(f"{'run':36} {'calls':>6} {'prompt tok':>11} {'prefilled':>10} {'cached':>7} "
                  f"{'generated':>10} {'FLOPs':>9} {'no cache':>9} {'prefix*':>9} {'SCR*':>9}")
        for name, logs in runs:
            fn = write_run_flops if args.write else compute_run_flops
            r = fn(logs, model_key=args.model_key, n_body=args.n_body)
            if args.json:
                print(json.dumps({"run": name, **r}))
                continue
            totals["calls"] += r["n_llm_calls"]
            totals["naive_tok"] += r["naive_prefill_tokens"]
            totals["ca_tok"] += r["cache_aware_prefill_tokens"]
            totals["gen"] += r["completion_tokens"]
            totals["naive"] += r["naive_flops"] or 0.0
            totals["ca"] += r["cache_aware_flops"] or 0.0
            est = r["suffix_cache_reuse"]
            totals["prefix"] += est.get("prefix_cache_flops") or 0.0
            totals["scr"] += est.get("scr_flops") or 0.0
            print(f"{name:36} {r['n_llm_calls']:>6} {r['naive_prefill_tokens']:>11} "
                  f"{r['cache_aware_prefill_tokens']:>10} {r['cache_saved_frac']:>7.0%} "
                  f"{r['completion_tokens']:>10} {peta(r['cache_aware_flops']):>9} "
                  f"{peta(r['naive_flops']):>9} {peta(est.get('prefix_cache_flops')):>9} "
                  f"{peta(est.get('scr_flops')):>9}")
        if not args.json:
            saved = 1 - totals["ca_tok"] / totals["naive_tok"] if totals["naive_tok"] else 0.0
            print(f"{'TOTAL':36} {totals['calls']:>6} {totals['naive_tok']:>11} "
                  f"{totals['ca_tok']:>10} {saved:>7.0%} {totals['gen']:>10} "
                  f"{peta(totals['ca'] or None):>9} {peta(totals['naive'] or None):>9} "
                  f"{peta(totals['prefix'] or None):>9} {peta(totals['scr'] or None):>9}")
            print("* estimates from a line-level replay of the saved contexts: with a prefix "
                  "cache, and with Suffix Cache Reuse (see flops_metrics/suffix_reuse.py)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
