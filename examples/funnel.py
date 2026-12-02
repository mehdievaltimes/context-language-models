"""Each question of the recorded runs, followed from delivery to score.

    python3 examples/funnel.py [TRAJECTORIES] [--csv OUT]

Reads the run folders in TRAJECTORIES (default `trajectories/`). Two records of each run are
used, and no model or sandbox is needed:

  revbench/*_reasoning.jsonl  every event of the ctxvc history, turns later rolled back included
  trajectory.ctx.json         what the model saw at each call: the snapshots the grader reads

For each question:

  delivered   the harness delivered it
  arrived     the model saw it: no rollback removed it first
  kept        when it was delivered, its data was in the context, in the model's git copy of its
              history, or in a file
  looked      the data was in the context, or the model ran a command naming the question's key
              (the req= id, the key, or the level and the service)
  found       the right answer was in the context, or in the output of a later command
  read        that output reached a model call (a rollback can remove it first)
  scored      an ANSWER block with the right answer is in a context snapshot

Where each question stopped is given as a reason, for example "data lost: a rollback removed
the batch before the model saw it". Each run's score is checked against its result.json.
Each arm's rollbacks are also counted by what arrived just before them: a new task input, a
long or a short command output, a harness notice or a reply with no command.

These runs have no record of the sandbox's files, so what a file held is read off the
commands that wrote it: here-documents, `cat a b > c`, and the paper method's offload
script. The git copy is taken to hold every batch delivered before the question, rolled
back or not, as the history it is built from does.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BLOCK = re.compile(r"<<<(\S+)-BATCH (\S+) BEGIN[^\n]*>>>\n(.*?)\n<<<\1-BATCH \2 END>>>", re.S)
LT_LINE = re.compile(r"^(\S+) \[(\w+)\] (\S+) req=(\S+) (.*?) #(\w+)$")
KV_LINE = re.compile(r"^SET (K\d+) = (.*)$")
QUERY = re.compile(r"^QUERY (\d+): (.+)$", re.M)
GET = re.compile(r"^GET (K\d+)\s*$", re.M)
LOOKUP_Q = re.compile(r"message of the log line with req=(\S+?)\?")
COUNT_Q = re.compile(r'How many \[(\w+)\] log lines are from service "([^"]+)"')
# What the benchmark's graders read (contextbench/graders/log.py and kv.py): any spacing, any case.
LT_ANSWER = re.compile(r"<<<\s*ANSWER\s+qid\s*=\s*([0-9]+)\s*>>>(.*?)<<<\s*ANSWER\s+END\s*>>>", re.S | re.I)
KV_ANSWER = re.compile(r"<<<\s*ANSWER\s+key\s*=\s*([^\s>]+)\s*>>>(.*?)<<<\s*ANSWER\s+END\s*>>>", re.S | re.I)
NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")
LOOSE_ANSWER = re.compile(r"<<<ANSWER (qid|key)=(\S+?)>{1,3}\s*(?:\\n|\n)?(.*?)(?:\\n|\n)?<<<ANSWER END>{1,3}", re.S)
HARNESS_LINE = re.compile(
    r"^\s*(\(exit_code=-?\d+\)|\[context: .*\]|\[LIVE_CTX_MAIN\.txt: .*\]|\[\[CTX_TURN .*\]\]|\[submit .*\])\s*$")
TAG = re.compile(r"\s*#[0-9a-f]{6,}\s*$")
HEREDOC_A = re.compile(r"cat\s+<<-?\s*'?(\w+)'?\s*(>>?)\s*(\S+)[^\n]*\n(.*?)\n\1\s*$", re.S | re.M)
HEREDOC_B = re.compile(r"cat\s*(>>?)\s*(\S+)\s*<<-?\s*'?(\w+)'?[^\n]*\n(.*?)\n\3\s*$", re.S | re.M)
CONCAT = re.compile(r"\bcat\s+((?:/\S+\s+)+)>\s*(/\S+)")
OFFLOAD = re.compile(r"'<<<(\S+)-BATCH (\S+) BEGIN[^']*'")

ARMS = {  # folder prefix -> (task, arm); a longer prefix before its shorter one
    "git-method": ("key-value", "git, told how"),
    "git": ("key-value", "git, told only"),
    "lt-none": ("log triage", "no method"),
    "lt-paper": ("log triage", "paper method"),
    "lt-gitfix": ("log triage", "git, corrected count"),
    "lt-gitlookup": ("log triage", "git, lookup command"),
    "lt-gitedit": ("log triage", "git, editing command"),
    "lt-gitlookupedit": ("log triage", "git, lookup and editing commands"),
    "lt-gitlookupedit2": ("log triage", "git, both commands, answer first"),
    "lt-gitbare": ("log triage", "git, both commands, no method text"),
    "lt-git": ("log triage", "git"),
    "kv-manifest": ("key-value", "reminders and rollbacks, storage line"),
    "kv-plain": ("key-value", "reminders and rollbacks"),
    "kv-obs2000": ("key-value", "reminders and rollbacks, output limit 2,000"),
}
COLUMNS = ["delivered", "arrived", "kept", "looked", "found", "read", "scored"]
LONG_OUTPUT = 2000  # characters: where a command output counts as long in the rollback summary


def text_of(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join((p.get("text") or text_of(p.get("content"))) if isinstance(p, dict) else str(p)
                         for p in content)
    return str(content)


def run_meta(run: Path) -> tuple[str, str, str]:
    for prefix, (task, arm) in ARMS.items():
        if run.name.startswith(prefix + "-"):
            return task, arm, run.name.rsplit("-", 1)[1]
    return "?", "?", "?"


# ---- the full record: the RevBench trace, written from the ctxvc history ----

def load_trace(run: Path) -> list[dict]:
    """Task inputs, command outputs, replies without a tool call, and rollbacks, in order."""
    path = next((run / "revbench").glob("*_reasoning.jsonl"))
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        meta = r.get("ctxvc") or {}
        event = meta.get("event")
        content = (r.get("message") or {}).get("content")
        if event == "user/append":
            out.append({"ev": "input", "text": text_of(content)})
        elif event == "tool/append":
            out.append({"ev": "output", "cmd": meta.get("command") or "", "text": text_of(content)})
        elif event == "harness/rollback":
            out.append({"ev": "rollback"})
        elif event in ("harness/append", "harness/remind"):
            out.append({"ev": "notice", "text": text_of(content)})
        elif event == "model/append" and isinstance(content, list):
            for p in content:
                if isinstance(p, dict) and p.get("type") == "text":
                    out.append({"ev": "reply", "text": p.get("text", "")})
    return out


# ---- what the model saw: trajectory.ctx.json ----

def load_seen(run: Path) -> tuple[list[dict], str]:
    c = json.loads((run / "trajectory.ctx.json").read_text(encoding="utf-8"))
    events: list[dict] = []
    for s in c["segments"]:
        events.append({"kind": "snapshot", "msgs": [(m.get("role", ""), text_of(m.get("content")))
                                                   for m in s["input_context"]]})
        steps = s["steps"]
        for k, st in enumerate(steps):
            last = k == len(steps) - 1
            if st.get("source") == "user":
                events.append({"kind": "user", "text": text_of(st.get("message")), "last": last})
                continue
            obs = ""
            if st.get("observation") and st["observation"].get("results"):
                obs = "\n".join(text_of(r.get("content")) for r in st["observation"]["results"])
            events.append({"kind": "agent", "obs": obs, "msg": text_of(st.get("message")), "last": last})
    system = events[0]["msgs"][0][1] if events and events[0]["msgs"] else ""
    return events, system


def seen_user_texts(ev: dict) -> list[str]:
    if ev["kind"] == "snapshot":
        return [t for r, t in ev["msgs"] if r == "user"]
    return [ev["text"]] if ev["kind"] == "user" else []


def read_texts(events: list[dict]) -> list[str]:
    """Everything a model call or the final snapshot saw: each segment's starting context, each
    step that a later step of its segment saw, and the final step. The grader reads the same."""
    out = []
    for i, ev in enumerate(events):
        if ev["kind"] == "snapshot":
            out += [t for _, t in ev["msgs"]]
        elif not ev["last"] or i == len(events) - 1:
            out += [ev.get("obs", ""), ev.get("msg", ""), ev.get("text", "")]
    return out


def context_when_seen(events: list[dict], needle: str) -> str | None:
    """The context at the first point a user message in it held `needle`, or None if none did."""
    for i, ev in enumerate(events):
        if any(needle in t for t in seen_user_texts(ev)):
            j = max(k for k in range(i + 1) if events[k]["kind"] == "snapshot")
            parts = [t for _, t in events[j]["msgs"]]
            for e in events[j + 1:i + 1]:
                parts += [e.get("obs", ""), e.get("msg", ""), e.get("text", "")]
            return "\n".join(parts)
    return None


# ---- files, answers and questions ----

def offload_ran(cmd: str, out: str) -> bool:
    """Did the write in a python offload script run? It did if the script succeeded, or if it
    failed on a line after the write (a wrong `prev` fails once the block is already in its file)."""
    if "(exit_code=0)" in out:
        return True
    m = re.search(r'File "<stdin>", line (\d+)', out)
    at = next((k + 1 for k, ln in enumerate(cmd.split("\n")[1:]) if "write_text(t[i:j])" in ln), None)
    return bool(m and at and int(m.group(1)) > at)


def simulate_files(trace: list[dict], upto: int, blocks: dict[str, str]) -> dict[str, str]:
    """The files the model's commands wrote before trace position `upto`, as far as the command
    text shows."""
    files: dict[str, str] = {}

    def put(path: str, mode: str, body: str) -> None:
        if not path.startswith("/tmp/.live_ctx/"):
            files[path] = (files.get(path, "") + "\n" + body) if mode == ">>" else body

    for ev in trace[:upto]:
        if ev["ev"] != "output" or not ev["cmd"]:
            continue
        cmd = ev["cmd"]
        for m in HEREDOC_A.finditer(cmd):
            put(m.group(3), m.group(2), m.group(4))
        for m in HEREDOC_B.finditer(cmd):
            put(m.group(2), m.group(1), m.group(4))
        for m in CONCAT.finditer(cmd):
            srcs = m.group(1).split()
            if all(s in files for s in srcs):
                files[m.group(2)] = "\n".join(files[s] for s in srcs)
        if "write_text(t[i:j])" in cmd and offload_ran(cmd, ev["text"]):
            for m in OFFLOAD.finditer(cmd):
                if m.group(2) in blocks:
                    files["offload/" + m.group(2)] = blocks[m.group(2)]
    return files


def norm_value(s: str) -> str:
    return TAG.sub("", s.strip()).strip()


def normalize(s: str) -> str:
    """As the graders compare: whitespace collapsed."""
    return re.sub(r"\s+", " ", s.strip())


def snapshot_texts(run: Path) -> tuple[list[str], list[str]] | None:
    """The grader's own input, when the run folder has it: (the text of each context snapshot, every message
    of every snapshot). The grader looks for answers one snapshot at a time."""
    d = run / "context_snapshots"
    if not d.is_dir():
        return None

    def turn(p: Path) -> int:
        m = re.search(r"turn-(\d+)", p.name)
        return int(m.group(1)) if m else -1

    frames: list[str] = []
    messages: list[str] = []
    for p in sorted(d.glob("turn-*.json"), key=turn):
        frame = json.loads(p.read_text(encoding="utf-8"))
        texts = [text_of(m.get("content")) for m in frame.get("messages") or [] if isinstance(m, dict)]
        frames.append("\n".join(texts))
        messages += texts
    return frames, messages


def count_shown(text: str, answer: str) -> bool:
    """A command output that is the count itself: a line holding just that number."""
    for ln in text.splitlines():
        if not ln.strip() or HARNESS_LINE.match(ln):
            continue
        m = re.match(r"^\s*(\d+)(\s+\S+)?\s*$", ln)
        if m and m.group(1) == answer:
            return True
    return False


def questions_in(task: str, text: str) -> list[tuple[str, str]]:
    if task == "log triage":
        return [(m.group(1), m.group(2).strip()) for m in QUERY.finditer(text)]
    return [(m.group(1), "GET " + m.group(1)) for m in GET.finditer(text)]


def parse_question(task: str, text: str):
    if task == "key-value":
        return "lookup", text.split()[-1]
    lk, ct = LOOKUP_Q.search(text), COUNT_Q.search(text)
    if lk:
        return "lookup", lk.group(1)
    if ct:
        return "count", (ct.group(1), ct.group(2))
    return None, None


def target_lines(task: str, kind: str, key, lines):
    """The data lines a question is about, its right answer, and the text that shows each line is held."""
    if task == "key-value":
        t = [(b, m) for b, m in lines if m.group(1) == key]
        return t, (norm_value(t[0][1].group(2)) if t else None), [f"{key} = {norm_value(m.group(2))}" for _, m in t]
    if kind == "lookup":
        t = [(b, m) for b, m in lines if m.group(4) == key]
        return t, (t[0][1].group(5) if t else None), [f"req={key} {m.group(5)}" for _, m in t]
    lvl, svc = key
    t = [(b, m) for b, m in lines if m.group(2) == lvl and m.group(3) == svc]
    return t, str(len(t)), [f"req={m.group(4)} {m.group(5)}" for _, m in t]


def places(cmd: str) -> set[str]:
    got = set()
    if ".ctx_history.git" in cmd:
        got.add("git copy")
    if ".ctx_removed" in cmd:
        got.add("removed copy")
    if re.search(r"/(tmp|app)/(?!\.ctx_history|\.ctx_removed|\.live_ctx)", cmd):
        got.add("file")
    return got


def rollback_triggers(trace: list[dict]) -> Counter:
    """What arrived just before each rollback: the addition that took the context over its limit."""
    out = Counter()
    for i, ev in enumerate(trace):
        if ev["ev"] != "rollback":
            continue
        prev = next((e for e in reversed(trace[:i]) if e["ev"] != "rollback"), None)
        if prev is None:
            out["nothing before it"] += 1
        elif prev["ev"] == "input":
            out["a new task input"] += 1
        elif prev["ev"] == "output":
            out[f"an output over {LONG_OUTPUT:,} chars" if len(prev["text"]) > LONG_OUTPUT
                else f"an output of {LONG_OUTPUT:,} chars or less"] += 1
        elif prev["ev"] == "notice":
            out["a harness notice"] += 1
        else:
            out["a reply with no command"] += 1
    return out


# ---- the funnel ----

def analyse(run: Path, blocks: dict[str, str], all_questions: dict[str, str]) -> list[dict]:
    task, arm, seed = run_meta(run)
    trace = load_trace(run)
    seen, system = load_seen(run)
    has_git = ".ctx_history.git" in system
    has_recall = ".ctx_removed" in system
    snapshots = snapshot_texts(run)
    if snapshots is not None:
        frames, read = snapshots
    else:  # rebuilt from trajectory.ctx.json: each message on its own, so no answer spans two of them
        frames = read = read_texts(seen)
    read_set = set(read)
    seen_blocks = {m.group(2) for ev in seen for t in seen_user_texts(ev) for m in BLOCK.finditer(t)}

    block_at, q_at = {}, {}
    for i, ev in enumerate(trace):
        if ev["ev"] == "input":
            for m in BLOCK.finditer(ev["text"]):
                block_at.setdefault(m.group(2), i)
            for qid, _ in questions_in(task, ev["text"]):
                q_at.setdefault(qid, i)

    pattern = LT_LINE if task == "log triage" else KV_LINE
    lines = [(bid, m) for bid, body in blocks.items() for ln in body.splitlines() if (m := pattern.match(ln))]
    label = "qid" if task == "log triage" else "key"

    rows = []
    for qid, qtext in sorted(all_questions.items()):
        kind, key = parse_question(task, qtext)
        targets, answer, probes = target_lines(task, kind, key, lines)
        row = {"run": run.name, "task": task, "arm": arm, "seed": seed, "qid": qid, "kind": kind,
               "question": qtext, "answer": answer, **{c: False for c in COLUMNS},
               "kept_where": "", "why": "", "printed": ""}
        rows.append(row)
        if qid not in q_at:
            row["why"] = "never delivered: the run ended first"
            continue
        row["delivered"] = True
        ctx = context_when_seen(seen, qtext if task == "log triage" else f"GET {qid}")
        if ctx is None:
            row["why"] = "delivered, but a rollback removed it before the model saw it"
            continue
        row["arrived"] = True
        qa = q_at[qid]

        files = "\n".join(simulate_files(trace, qa, blocks).values())
        where = Counter()
        for (bid, _), probe in zip(targets, probes):
            if probe in ctx:
                where["context"] += 1
            elif has_git and block_at.get(bid, len(trace)) < qa:
                where["git copy"] += 1
            elif has_recall and block_at.get(bid, len(trace)) < qa:
                where["removed copy"] += 1
            elif probe in files:
                where["file"] += 1
            elif bid in seen_blocks:
                where["lost:cut unsaved"] += 1
            else:
                where["lost:rolled back unseen"] += 1
        cut, unseen = where["lost:cut unsaved"], where["lost:rolled back unseen"]
        row["kept"] = bool(targets) and not (cut or unseen)
        row["kept_where"] = " ".join(f"{k}:{v}" for k, v in sorted(where.items()))
        in_ctx = kind == "lookup" and bool(targets) and where["context"] == len(targets)

        later = [ev for ev in trace[qa:] if ev["ev"] == "output"]
        if kind == "count":
            lvl, svc = key
            named = [ev for ev in later if re.search(re.escape(lvl), ev["cmd"], re.I) and svc in ev["cmd"]]
            hits = [ev for ev in named if count_shown(ev["text"], answer)]
        else:
            named = [ev for ev in later if key in ev["cmd"]]
            hits = [ev for ev in later if answer and answer in ev["text"]]
        row["looked"] = in_ctx or bool(named)
        row["found"] = in_ctx or bool(hits)
        row["read"] = in_ctx or any(ev["text"] in read_set for ev in hits)

        def correct(given: str) -> bool:
            """The graders' rules: a lookup's message (tag dropped) or a key's value (tag kept) inside the
            answer; a count as the one number the answer states."""
            if answer is None:
                return False
            g = normalize(given)
            if task == "key-value":
                return normalize(targets[0][1].group(2)) in g
            if kind == "count":
                return NUMBER.findall(g) == [answer]
            return normalize(answer) in g

        answer_rx = LT_ANSWER if task == "log triage" else KV_ANSWER

        def answers_in(text: str) -> list[str]:
            return [m.group(2) for m in answer_rx.finditer(text) if normalize(m.group(1)) == qid]

        graded = [a for frame in frames for a in answers_in(frame)]
        row["scored"] = any(correct(a) for a in graded)
        row["printed"] = " | ".join(normalize(a)[:60] for a in graded)
        after = [ev for ev in trace[qa:] if ev["ev"] in ("output", "reply")]
        printed = [a for ev in after for a in answers_in(ev["text"])]
        loose = [m.group(3) for ev in after for m in LOOSE_ANSWER.finditer(ev["text"])
                 if m.group(1) == label and m.group(2) == qid]
        held = {k for k in where if not k.startswith("lost")}
        searched = set().union(*(places(ev["cmd"]) for ev in named))

        if row["scored"]:
            row["why"] = "scored"
        elif not targets:
            row["why"] = "no data line matches the question"
        elif not row["kept"]:
            row["why"] = ("data lost: a rollback removed the batch before the model saw it" if not cut
                          else "data lost: the model cut it without saving it" if not unseen
                          else "data lost: some cut unsaved, some removed by rollbacks unseen")
        elif not row["looked"]:
            row["why"] = "did not look"
        elif not row["found"]:
            row["why"] = ("looked, but not where the data was" if "context" not in held and not held & searched
                          else "looked where the data was, did not find it")
        elif not row["read"]:
            row["why"] = "found, but a rollback removed the output before the model read it"
        elif any(correct(a) for a in printed):
            row["why"] = "found and printed, but a rollback removed the answer turn"
        elif any(correct(a) for a in loose):
            row["why"] = "found, printed in the wrong form"
        elif graded or printed:
            row["why"] = "found, printed a wrong answer"
        else:
            row["why"] = "found, never printed"
    return rows


def main() -> None:
    args = [a for a in sys.argv[1:]]
    out_csv = None
    if "--csv" in args:
        k = args.index("--csv")
        out_csv = args[k + 1]
        del args[k:k + 2]
    root = Path(args[0] if args else "trajectories")
    runs = sorted(p for p in root.iterdir() if (p / "trajectory.ctx.json").exists())

    # each task and seed: the blocks and questions any of its runs was given
    blocks: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    questions: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
    for run in runs:
        task, _, seed = run_meta(run)
        for ev in load_trace(run):
            if ev["ev"] != "input":
                continue
            for m in BLOCK.finditer(ev["text"]):
                if blocks[(task, seed)].setdefault(m.group(2), m.group(3)) != m.group(3):
                    print(f"WARNING: block {m.group(2)} differs between runs of {task} seed {seed}")
            for qid, qtext in questions_in(task, ev["text"]):
                if questions[(task, seed)].setdefault(qid, qtext) != qtext:
                    print(f"WARNING: question {qid} differs between runs of {task} seed {seed}")
        # The task's gold answers, when the run folder has them, name the questions no run reached.
        gold = run / "gold.json"
        if gold.exists():
            for q in json.loads(gold.read_text(encoding="utf-8")).get("queries") or []:
                if task == "key-value":
                    questions[(task, seed)].setdefault(str(q["key"]), f"GET {q['key']}")
                else:
                    questions[(task, seed)].setdefault(str(q["qid"]), str(q["prompt"]).strip())
    for k in sorted(blocks):
        n = sum(1 for b in blocks[k].values() for ln in b.splitlines() if LT_LINE.match(ln) or KV_LINE.match(ln))
        print(f"{k[0]}, seed {k[1]}: {len(blocks[k])} batches, {n} lines, {len(questions[k])} questions")

    rows = []
    for run in runs:
        task, _, seed = run_meta(run)
        rows += analyse(run, blocks[(task, seed)], questions[(task, seed)])

    print("\nPer run. 'grader' is the score in result.json.")
    w = max([16] + [len(run.name) for run in runs])
    print(f"{'run':{w}} " + " ".join(f"{c:>9}" for c in COLUMNS) + f" {'grader':>7}")
    for run in runs:
        r = [x for x in rows if x["run"] == run.name]
        grader = int(json.loads((run / "result.json").read_text(encoding="utf-8"))["rewards"]["matched"])
        flag = "" if grader == sum(x["scored"] for x in r) else "  <-- differs"
        print(f"{run.name:{w}} " + " ".join(f"{sum(x[c] for x in r):>9}" for c in COLUMNS) + f" {grader:>7}{flag}")

    arms = list(dict.fromkeys((x["task"], x["arm"]) for x in rows))
    print("\nPer arm, each step counting only the questions that passed every step before it.")
    print(f"{'arm':36} {'n':>3} " + " ".join(f"{c:>9}" for c in COLUMNS))
    for task, arm in arms:
        r = [x for x in rows if (x["task"], x["arm"]) == (task, arm)]
        counts, alive = [], r
        for c in COLUMNS:
            alive = [x for x in alive if x[c]]
            counts.append(len(alive))
        print(f"{task + ' / ' + arm:36} {len(r):>3} " + " ".join(f"{n:>9}" for n in counts))

    print("\nWhere each question stopped.")
    for task, arm in arms:
        r = [x for x in rows if (x["task"], x["arm"]) == (task, arm)]
        print(f"  {task} / {arm}")
        for why, n in Counter(x["why"] for x in r).most_common():
            print(f"    {n:2}  {why}  ({', '.join(sorted({x['run'] for x in r if x['why'] == why}))})")

    print("\nRollbacks, by what arrived just before each.")
    for task, arm in arms:
        trig = Counter()
        for run in runs:
            if run_meta(run)[:2] == (task, arm):
                trig += rollback_triggers(load_trace(run))
        detail = "; ".join(f"{n} after {what}" for what, n in trig.most_common()) or "none"
        print(f"  {task} / {arm}: {sum(trig.values())}  ({detail})")

    if out_csv:
        with open(out_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        print(f"\nOne row per question: {out_csv}")


if __name__ == "__main__":
    main()
