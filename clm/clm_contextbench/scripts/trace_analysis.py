#!/usr/bin/env python3
"""What happened inside saved ContextBench trials, read from their per-call context snapshots.

    python clm/clm_contextbench/scripts/trace_analysis.py results/<run> [results/<run> ...]

For every trial of every run folder it reads the task's operation stream
(``<tasks>/<task>/environment/stream/chunks.jsonl``), the context sent on each model call
(``agent/context_snapshots/``), the stream log (``agent/interactive_stream.json``) and the
grade (``verifier/contextbench_result.json``), and writes three tables to ``--out``
(default ``results/analysis``):

  calls.csv   one row per model call: context tokens, the operation being handled, and how
              much of the context is payload of earlier operations
  ops.csv     one row per delivered operation: when it arrived, whether its payload was
              still in the context when the next operation arrived (a "slip"), and how many
              operations later it was gone
  trials.csv  one row per trial: how it ended, slips, and what filled the context at the end

Terms used here:

  payload     the part of an operation the task tells the agent to move out of its context
              in the same turn: the SET lines of a key-value batch, the log lines of a log
              batch, the filler lines of a needle chunk. Sudoku moves carry none.
  slip        a payload operation at least half of whose payload lines are still in the
              context on the first model call after the next operation was delivered.
  healed      a slip whose payload later dropped under half; the lag is counted in
              operations delivered after the slip was first seen.

Payload is found by exact line match against the operation stream, so it is counted
wherever it sits in the context (the original message, or a copy a command printed).
Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FAMILIES = ("kv-store", "log-triage", "needle-retention", "sudoku-sketchpad")
BOARD_RE = re.compile(r"(?m)^<<<SKETCHPAD BEGIN>>>$")
BOARD_BLOCK_RE = re.compile(r"(?ms)^<<<SKETCHPAD BEGIN>>>$.*?^<<<SKETCHPAD END>>>$")
QUESTION_RE = re.compile(r"\b(GET|QUERY) (operation|op|request)\b|\bis a (GET|QUERY)\b|<<<ANSWER", re.I)
DONE_RE = re.compile(r"(already|has been|have been|was|were|is now|are now) (been )?(offloaded|on disk|saved|moved)", re.I)
EDIT_RE = re.compile(r"LIVE_CTX_MAIN[^\n]*|write_text|\bctx (offload|cut|sub)\b")
SLIP_SHARE = 0.5


def family_of(task: str) -> str:
    return next((f for f in FAMILIES if task.startswith(f)), "?")


def arm_of(run: str) -> str:
    if run.startswith("baseline"):
        return "released"
    if run.startswith("proto1"):
        return "round-trip-only"
    return "modified"


def payload_lines(family: str, header: str, body: str) -> list[str]:
    """The lines of an operation the agent is told to move out of its context."""
    lines = body.split("\n")
    if family == "kv-store" and header.startswith("set batch"):
        return [ln for ln in lines if ln.startswith("SET K")]
    if family == "log-triage" and header.startswith("log batch"):
        return [ln for ln in lines if ln and not ln.startswith("<<<") and "END>>>" not in ln]
    if family == "needle-retention" and header.startswith("chunk"):
        return [ln for ln in lines if ln.startswith("[f")]
    return []


def kept_lines(family: str, header: str, body: str) -> list[str]:
    """The lines of an operation the task tells the agent to keep in its context."""
    if family == "needle-retention" and header.startswith("chunk"):
        return [ln for ln in body.split("\n") if ln.startswith("[n")]
    return []


def op_kind(family: str, header: str) -> str:
    h = header.split()[0] if header else "?"
    return {"set": "batch", "log": "batch", "chunk": "chunk", "get": "query",
            "query": "query", "board": "move"}.get(h, h)


def message_texts(msg: dict) -> list[str]:
    out = []
    c = msg.get("content")
    if isinstance(c, str):
        out.append(c)
    elif isinstance(c, list):
        out += [p.get("text", "") for p in c if isinstance(p, dict)]
    if msg.get("reasoning_content"):
        out.append(str(msg["reasoning_content"]))
    for tc in msg.get("tool_calls") or []:
        out.append(str((tc.get("function") or {}).get("arguments", "")))
    return out


def classify_trigger(trigger: str) -> str:
    """What the command that asked for the next operation did, from the stream log."""
    t = trigger or ""
    if "<<<ANSWER" in t or "ANSWER" in t:
        return "answered a question that was not asked"
    if re.fullmatch(r"\s*(/bin/)?echo\s+['\"]?READY_FOR_NEXT_OP['\"]?\s*", t):
        return "asked for the next operation without editing"
    if "ctx " in t or "LIVE_CTX_MAIN" in t or "write_text" in t:
        return "ran an edit that left the payload"
    return "other"


def slip_reason(msgs: list[dict], this_op: str, next_op: str, trigger: str) -> str:
    """Why the payload stayed, from the model's turns between two operations."""
    def whole(m: dict) -> str:
        return m.get("content") if isinstance(m.get("content"), str) else ""
    a = max((i for i, m in enumerate(msgs) if this_op in whole(m)), default=None)
    b = max((i for i, m in enumerate(msgs) if next_op in whole(m)), default=None)
    if a is None or b is None or b <= a:
        return classify_trigger(trigger)
    said = "\n".join(t for m in msgs[a + 1:b] if m.get("role") == "assistant" for t in message_texts(m))
    cmds = "\n".join(str((tc.get("function") or {}).get("arguments", ""))
                     for m in msgs[a + 1:b] for tc in (m.get("tool_calls") or []))
    wrote = bool(re.search(r"write_text|open\([^)]*['\"]w['\"]|\bctx (offload|cut|sub)\b", cmds))
    if QUESTION_RE.search(said):
        return "took the batch for a question"
    if wrote:
        return "ran an edit that did not remove it"
    if DONE_RE.search(said):
        return "believed it was already moved"
    return "moved on without an edit, other"


def analyse_trial(run: str, tdir: Path, tasks: Path) -> tuple[dict, list[dict], list[dict]] | None:
    task = tdir.name
    graded = tdir / "verifier" / "contextbench_result.json"
    chunks = tasks / task / "environment" / "stream" / "chunks.jsonl"
    snaps = sorted((tdir / "agent" / "context_snapshots").glob("*.json"))
    if not (graded.is_file() and chunks.is_file() and snaps):
        return None
    family = family_of(task)
    ops = [json.loads(ln) for ln in chunks.read_text().splitlines() if ln.strip()]
    n = len(ops)
    rendered = [f"=== {o['header']} ({n - 1 - i} op(s) remaining after this) ===" for i, o in enumerate(ops)]
    line2op: dict[str, int] = {}
    dup: set[str] = set()
    pay_chars = [0] * n
    for i, o in enumerate(ops):
        for ln in payload_lines(family, o["header"], o["body"]):
            if ln in line2op or ln in dup:
                dup.add(ln)
                line2op.pop(ln, None)
                continue
            line2op[ln] = i
    for ln, i in line2op.items():
        pay_chars[i] += len(ln) + 1
    keep = {ln for o in ops for ln in kept_lines(family, o["header"], o["body"])}

    verdict = json.loads(graded.read_text())
    rewards, stream = verdict.get("rewards", {}), verdict.get("stream", {})
    log = []
    slog = tdir / "agent" / "interactive_stream.json"
    if slog.is_file():
        log = json.loads(slog.read_text()).get("log", [])
    trigger_of = {e["index"]: e.get("trigger", "") for e in log if e.get("kind") == "op"}

    deliver: dict[int, int] = {}      # op index -> call index of the first context holding it
    next_op = 0
    calls: list[dict] = []
    present_at: list[dict[int, int]] = []
    fixed_chars = boards0 = None
    for k, path in enumerate(snaps):
        snap = json.loads(path.read_text())
        texts = [t for m in snap["messages"] for t in message_texts(m)]
        joined = "\n".join(texts)
        while next_op < n and rendered[next_op] in joined:
            deliver[next_op] = k
            next_op += 1
        cur = next_op - 1
        present: Counter[int] = Counter()
        kept = 0
        for t in texts:
            for ln in t.split("\n"):
                j = line2op.get(ln)
                if j is not None:
                    present[j] += len(ln) + 1
                elif ln in keep:
                    kept += len(ln) + 1
        total = sum(len(t) for t in texts) or 1
        if fixed_chars is None:          # system prompt and task text, before the first operation
            msgs = snap["messages"]
            fixed_chars = sum(len(t) for m in msgs[:2] for t in message_texts(m))
            boards0 = len(BOARD_RE.findall("\n".join(t for m in msgs[:2] for t in message_texts(m))))
        blocks = [len(b) for b in BOARD_BLOCK_RE.findall(joined)][boards0:]
        stale = sum(c for j, c in present.items() if j < cur)
        calls.append({
            "run": run, "task": task, "call": k, "tokens": snap["tokens"], "op": cur,
            "chars": total, "stale_payload_chars": stale,
            "current_payload_chars": present.get(cur, 0),
            "stale_payload_tokens": round(snap["tokens"] * stale / total),
            "stale_ops": sum(1 for j, c in present.items()
                             if j < cur and pay_chars[j] and c >= SLIP_SHARE * pay_chars[j]),
            "boards": max(0, len(BOARD_RE.findall(joined)) - (boards0 or 0)),
            "kept_chars": kept + (blocks[-1] if blocks else 0),
        })
        present_at.append(dict(present))

    def held(j: int, k: int) -> bool:
        return pay_chars[j] > 0 and present_at[k].get(j, 0) >= SLIP_SHARE * pay_chars[j]

    last = len(snaps) - 1
    op_rows: list[dict] = []
    for i in sorted(deliver):
        row = {"run": run, "task": task, "family": family, "op": i,
               "kind": op_kind(family, ops[i]["header"]), "call": deliver[i],
               "tokens_at_delivery": calls[deliver[i]]["tokens"],
               "payload_chars": pay_chars[i], "slip": "", "healed_after_ops": "",
               "held_at_end": "", "next_trigger": "", "reason": ""}
        if pay_chars[i] and i + 1 in deliver:
            slip = held(i, deliver[i + 1])
            row["slip"] = int(slip)
            if slip:
                row["next_trigger"] = classify_trigger(trigger_of.get(i + 1, ""))
                seen = json.loads(snaps[deliver[i + 1]].read_text())["messages"]
                row["reason"] = slip_reason(seen, rendered[i], rendered[i + 1],
                                            trigger_of.get(i + 1, ""))
                lag = next((m - (i + 1) for m in range(i + 2, next_op)
                            if not held(i, deliver[m])), None)
                if lag is None and not held(i, last):
                    lag = next_op - (i + 1)          # gone only after the last delivery
                row["healed_after_ops"] = "" if lag is None else lag
                row["held_at_end"] = int(held(i, last))
        op_rows.append(row)

    slips = [r for r in op_rows if r["slip"] == 1]
    unhealed = [r for r in slips if r["held_at_end"] == 1]
    end = calls[-1]
    trial = {
        "run": run, "arm": arm_of(run), "task": task, "family": family,
        "seed": task.rsplit("-seed", 1)[-1],
        "ended_by": stream.get("terminated_by", ""),
        "reward": rewards.get("reward"), "answered": rewards.get("n_answered"),
        "matched": rewards.get("matched"), "total": rewards.get("total"),
        "ops_total": n, "ops_delivered": next_op, "calls": len(calls),
        "payload_ops": sum(1 for r in op_rows if r["slip"] != ""),
        "slips": len(slips), "slips_healed": len(slips) - len(unhealed),
        "first_slip_op": slips[0]["op"] if slips else "",
        "first_unhealed_slip_op": unhealed[0]["op"] if unhealed else "",
        "ops_after_first_unhealed_slip": (next_op - 1 - unhealed[0]["op"]) if unhealed else "",
        "explains": sum(1 for e in log if e.get("kind") == "explain"),
        "refused_submits": sum(1 for e in log if e.get("kind") == "refuse_submit"),
        "peak_tokens": max(c["tokens"] for c in calls),
        "end_tokens": end["tokens"],
        "end_fixed_share": round(min(1.0, (fixed_chars or 0) / end["chars"]), 3),
        "end_stale_payload_share": round(end["stale_payload_chars"] / end["chars"], 3),
        "end_current_payload_share": round(end["current_payload_chars"] / end["chars"], 3),
        "end_kept_share": round(end["kept_chars"] / end["chars"], 3),
        "end_stale_ops": end["stale_ops"], "end_boards": end["boards"],
    }
    # What is left: the model's own commands, reasoning and command output, and old messages.
    trial["end_trace_share"] = round(max(0.0, 1 - trial["end_fixed_share"]
                                         - trial["end_stale_payload_share"]
                                         - trial["end_current_payload_share"]
                                         - trial["end_kept_share"]), 3)
    return trial, op_rows, calls


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+", type=Path, help="run folders, each holding trial folders")
    ap.add_argument("--tasks", type=Path, default=ROOT / "tools" / "ContextBench" / "tasks")
    ap.add_argument("--out", type=Path, default=ROOT / "results" / "analysis")
    args = ap.parse_args()
    trials, ops, calls = [], [], []
    for run in args.runs:
        for tdir in sorted(p for p in run.iterdir() if p.is_dir() and not p.name.startswith("_")):
            got = analyse_trial(run.name, tdir, args.tasks)
            if got is None:
                print(f"skip {run.name}/{tdir.name} (no grade, stream or snapshots)", file=sys.stderr)
                continue
            trials.append(got[0])
            ops += got[1]
            calls += got[2]
        print(f"{run.name}: {sum(1 for t in trials if t['run'] == run.name)} trials", file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "trials.csv", trials)
    write_csv(args.out / "ops.csv", ops)
    write_csv(args.out / "calls.csv", calls)
    print(f"wrote {len(trials)} trials, {len(ops)} operations, {len(calls)} calls to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
