"""Export a recorded CLM trial in the RevBench trajectory format.

RevBench keeps each run as two files under `data/` (REV-bench/revbench-trajectories):

    {safe_binary}_{tier}_{run_id}.json              metadata
    {safe_binary}_{tier}_{run_id}_reasoning.jsonl   trace, in an agent's own stream format

with run_id = {agent}_{YYYYMMDD}_{HHMMSS}_r{round} and safe_binary = binary with "/" -> "-".
Every metadata file there has: agent, binary, last_message, problem_type, reasoning_used,
result {correct, additional_info}, steps_used, tier, tokens, tools, wall_time.

The trace is written in Claude Code's stream-json shape, which RevBench's viewer and
`scripts/parse_claude_trace.py` read: one assistant event per content block (thinking,
text, tool_use) sharing one message id, one user event per tool_result, a closing
`result` event. CLM events that format has no word for become system events: an applied
context edit or a rollback is a `compact_boundary` (the viewer shows "Context compacted"),
a refused edit is `ctxvc_edit_rejected`. Task operations and harness notices are user
text messages. Every event carries a `ctxvc` field naming the commit it came from.

    python3 -m ctxvc.revbench runs/trials/<trial> out/ [--tier T] [--label L] [--binary B]
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .clm import MESSAGES, _content, command_of, thought_of
from .store import Event, Store

REQUIRED = ("agent", "binary", "last_message", "problem_type", "reasoning_used", "result", "steps_used", "tier",
            "tokens", "tools", "wall_time")


def _messages(store: Store, e: Event) -> list[dict]:
    return json.loads(store.read(e.sha, MESSAGES) or "[]")


def _tag(e: Event, **extra: Any) -> dict:
    return {"commit": e.sha[:12], "step": e.step, "event": f"{e.actor}/{e.kind}", **extra}


def _user_text(text: str, e: Event) -> dict:
    return {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}, "ctxvc": _tag(e)}


def trace(store: Store, branch: str = "main", *, model: str = "unknown", session: str = "ctxvc") -> list[dict]:
    """The branch's events as Claude-Code-style stream-json events (without the closing `result`)."""
    log = store.log(branch)
    out: list[dict] = []
    pending: list[dict] = []  # what an edit did, shown after the assistant message of its turn
    calls: dict[int, str] = {}  # step -> tool_use id of that turn's command
    for e in log:
        cause = e.cause or {}
        if e.actor == "system" and e.kind == "init":
            msgs = _messages(store, e)
            out.append({"type": "system", "subtype": "init", "cwd": "/app", "session_id": session, "tools": ["Bash"],
                        "model": model, "ctxvc": _tag(e, system_prompt=_content(msgs[0]) if msgs else "")})
        elif e.actor in ("user", "harness") and e.kind in ("append", "remind"):
            out.append(_user_text(_content(_messages(store, e)[-1]), e))
        elif e.actor == "model" and e.kind == "edit":
            pending.append({"type": "system", "subtype": "ctxvc_edit", "ctxvc": _tag(e)})
        elif e.kind in ("apply", "reject"):
            if e.kind == "apply":
                pending.append({"type": "system", "subtype": "compact_boundary",
                                "compact_metadata": {"trigger": "model_edit"},
                                "ctxvc": _tag(e, note=cause.get("note"), check=cause.get("check"))})
            else:
                pending.append({"type": "system", "subtype": "ctxvc_edit_rejected",
                                "ctxvc": _tag(e, note=cause.get("note"), check=cause.get("check"))})
        elif e.actor == "model" and e.kind == "append":
            msg = _messages(store, e)[-1]
            mid = f"msg_ctxvc_{e.step:04d}"
            blocks: list[dict] = []
            thought = thought_of(msg)
            if thought:
                blocks.append({"type": "thinking", "thinking": thought})
            if (msg.get("content") or "").strip():
                blocks.append({"type": "text", "text": msg["content"]})
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {"raw": fn.get("arguments")}
                calls[e.step] = call.get("id") or f"toolu_ctxvc_{e.step:04d}"
                blocks.append({"type": "tool_use", "id": calls[e.step], "name": "Bash", "input": args})
            if not blocks and command_of(msg):
                calls[e.step] = f"toolu_ctxvc_{e.step:04d}"
                blocks.append({"type": "tool_use", "id": calls[e.step], "name": "Bash",
                               "input": {"command": command_of(msg)}})
            for b in blocks:
                out.append({"type": "assistant", "message": {"model": model, "id": mid, "type": "message",
                                                             "role": "assistant", "content": [b]}, "ctxvc": _tag(e)})
            out.extend(pending)
            pending = []
        elif e.actor == "tool" and e.kind == "append":
            out.extend(pending)
            pending = []
            out.append({"type": "user", "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": calls.get(e.step, f"toolu_ctxvc_{e.step:04d}"),
                 "content": _content(_messages(store, e)[-1])}]},
                "ctxvc": _tag(e, command=cause.get("command"), hint=cause.get("hint"))})
        elif e.kind == "rollback":
            out.append({"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "rollback"},
                        "ctxvc": _tag(e, turns_before=cause.get("turns_before"), turns_after=cause.get("turns_after"))})
        elif e.actor == "model" and e.kind == "exec":
            continue  # the same turn's model/append and tool/append carry it
        else:  # update, resume, intervene, restore: kept, under their own name
            out.append({"type": "system", "subtype": f"ctxvc_{e.kind}", "ctxvc": _tag(e, cause=cause)})
    out.extend(pending)
    return out


def export(trial: str | Path, out_dir: str | Path, *, tier: str = "na", label: str | None = None,
           binary: str | None = None, branch: str = "main") -> tuple[Path, Path]:
    """Write the metadata and trace files of a Harbor trial recorded by ctxvc. Returns their paths."""
    trial = Path(trial)
    config = json.loads((trial / "config.json").read_text())
    result = json.loads((trial / "result.json").read_text())
    usage = json.loads((trial / "agent" / "usage.json").read_text())
    kwargs = (config.get("agent") or {}).get("kwargs") or {}
    model_name = (config.get("agent") or {}).get("model_name") or "unknown"
    task = Path((config.get("task") or {}).get("path") or trial.name).name
    binary = binary or f"contextbench/{task}"
    flags = [k.replace("ctxvc_", "") for k in ("ctxvc_recall", "ctxvc_disk", "ctxvc_check", "ctxvc_hint")
             if str(kwargs.get(k, "")).lower() not in ("", "false", "0", "none", "off")]
    label = label or "-".join(["clm", model_name.split("/")[-1].replace(".", "").replace("_", "-"), *flags])
    for name, value in (("tier", tier), ("label", label)):
        if "_" in value:
            raise ValueError(f"{name} {value!r} may not contain '_': RevBench splits file names on it")

    store = Store(trial / "ctxvc" / "history.git")
    try:
        events = trace(store, branch, model=model_name, session=trial.name)
        log = store.log(branch)
        head, verified = log[-1].sha, store.verify() == []
        hints = sum(len((e.cause or {}).get("hint") or []) for e in log)
    finally:
        store.close()

    started = datetime.fromisoformat(result["agent_execution"]["started_at"].replace("Z", "+00:00"))
    finished = datetime.fromisoformat(result["agent_execution"]["finished_at"].replace("Z", "+00:00"))
    wall = round((finished - started).total_seconds(), 1)
    rewards = ((result.get("verifier_result") or {}).get("rewards")) or {}
    tool_uses = [b for ev in events if ev["type"] == "assistant" for b in ev["message"]["content"] if b["type"] == "tool_use"]
    thinking = [b for ev in events if ev["type"] == "assistant" for b in ev["message"]["content"] if b["type"] == "thinking"]
    texts = [b.get("text") or b.get("thinking") for ev in events if ev["type"] == "assistant"
             for b in ev["message"]["content"] if b["type"] in ("text", "thinking")]
    events.append({"type": "result", "subtype": "success", "is_error": False, "duration_ms": int(wall * 1000),
                   "num_turns": usage.get("n_lm_calls"), "total_cost_usd": usage.get("cost_usd") or 0.0,
                   "result": texts[-1] if texts else "",
                   # Claude's usage counts cache reads apart from input; the model server's prompt count includes them.
                   "usage": {"input_tokens": (usage.get("prompt_tokens") or 0) - (usage.get("cached_tokens") or 0),
                             "output_tokens": usage.get("completion_tokens"),
                             "cache_read_input_tokens": usage.get("cached_tokens") or 0},
                   "ctxvc": {"head": head[:12], "branch": branch}})

    run_id = f"{label}_{started.strftime('%Y%m%d_%H%M%S')}_r1"
    stem = f"{binary.replace('/', '-')}_{tier}_{run_id}"
    meta = {
        "binary": binary, "tier": tier, "agent": "clm", "agent_label": label, "model": model_name,
        "effort": None, "tools": ["bash"], "problem_type": "contextbench",
        "max_steps": kwargs.get("lm_call_cap"), "rounds": 1, "round_num": 1, "early_stop": False,
        "steps_used": len(tool_uses), "reasoning_used": len(thinking), "hints": hints, "wall_time": wall,
        "last_message": texts[-1] if texts else "",
        "tokens": {"input_tokens": usage.get("prompt_tokens"), "cached_input_tokens": usage.get("cached_tokens") or 0,
                   "output_tokens": usage.get("completion_tokens"),
                   "reasoning_output_tokens": usage.get("reasoning_tokens") or 0,
                   "total_tokens": usage.get("total_tokens")},
        "cost_usd": usage.get("cost_usd") or 0.0,
        "result": {"correct": rewards.get("reward") == 1.0,
                   "additional_info": {"score": rewards.get("reward"), "max": 1.0, "matched": rewards.get("matched"),
                                       "total": rewards.get("total"), "n_answered": rewards.get("n_answered"),
                                       "grader": "ContextBench process grader: ANSWER blocks in the context snapshots"}},
        "result_file": f"data/{stem}.json", "reasoning_file": f"data/{stem}_reasoning.jsonl",
        "ctxvc": {"head": head, "branch": branch, "verified": verified, "events": len(log),
                  "harness": "facebookresearch/context-language-models@4831982",
                  "context_budget_tokens": kwargs.get("context_budget_tokens"),
                  "kwargs": {k: v for k, v in kwargs.items() if k != "api_base"}},
    }
    missing = [k for k in REQUIRED if k not in meta]
    assert not missing, missing
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    meta_path, trace_path = out / f"{stem}.json", out / f"{stem}_reasoning.jsonl"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    trace_path.write_text("".join(json.dumps(ev, ensure_ascii=False) + "\n" for ev in events), encoding="utf-8")
    return meta_path, trace_path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("trial")
    ap.add_argument("out_dir")
    ap.add_argument("--tier", default="na")
    ap.add_argument("--label")
    ap.add_argument("--binary")
    ap.add_argument("--branch", default="main")
    a = ap.parse_args()
    for p in export(a.trial, a.out_dir, tier=a.tier, label=a.label, binary=a.binary, branch=a.branch):
        print(p)


if __name__ == "__main__":
    main()
