"""Blame at word granularity: who wrote each piece of the current context, and when.

`git blame` works on lines, but a context file often holds one message per line,
and a model edit inside a tool message changes only part of that line. So origins
are tracked per word and carried through every commit: unchanged words keep the
event that first wrote them, new words get the event that introduced them.

Every span therefore answers three questions:
    origin      which event first wrote these words (tool output? the model?)
    placed_by   which event last rewrote the line they now sit in
    moved_by    set when a model edit copied them here verbatim from elsewhere
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Callable

from .store import Event, Store

# A token is one word or one punctuation mark, plus the whitespace that follows it.
# JSON-escaped newlines/tabs (the two characters \n) count as whitespace, since a
# context file usually stores each message as one JSON line.
_WS = r"(?:\\[ntr]|\s)"
_TOKEN = re.compile(rf"{_WS}+|(?!\\[ntr])(?:\w+|[^\w\s]){_WS}*")
_SEP = re.compile(rf"{_WS}+")
_WORD = re.compile(r"\w")
MIN_COPY = 6  # a verbatim run of at least this many words counts as copied, not written
MIN_KEEP = 3  # inside a rewritten region, a shorter unchanged run needs more than position to count as kept
LOCAL_GAP = 8  # an edit is local when it drops at most this many old tokens on each side of the run


@dataclass(frozen=True)
class Span:
    path: str
    line: int  # 1-based line in the file at the blamed revision
    text: str
    origin: Event
    placed_by: Event
    moved_by: Event | None = None

    @property
    def words(self) -> int:
        return sum(1 for t in _TOKEN.findall(self.text) if _WORD.search(t))


def _tok(line: str) -> list[str]:
    return _TOKEN.findall(line)


def _key(tok: str) -> str:
    return _SEP.sub("", tok)


def _diff_tokens(old: list[str], old_o: list, new: list[str], fresh, owners: Callable[[], dict] | None = None) -> list:
    """Origins for `new`, inheriting from `old` where words are unchanged.

    When a model replaces thousands of words with a short summary, a diff will still
    line up stray tokens ("-", "#", a key name) with the same token somewhere in the
    old text. That is alignment, not retention. So an unchanged run of fewer than
    MIN_KEEP words, sitting between two large deletions, inherits an origin only if
    its words have one possible origin in the old text; otherwise it is new text.
    `owners()` gives {word: set of origin events} for the whole old file.
    """
    ok, nk = [_key(t) for t in old], [_key(t) for t in new]
    out = [fresh] * len(new)
    pre = 0
    while pre < len(ok) and pre < len(nk) and ok[pre] == nk[pre]:
        pre += 1
    suf = 0
    while suf < len(ok) - pre and suf < len(nk) - pre and ok[-1 - suf] == nk[-1 - suf]:
        suf += 1
    a, b = ok[pre: len(ok) - suf], nk[pre: len(nk) - suf]
    if a and b:
        mid = SequenceMatcher(None, a, b, autojunk=len(a) * len(b) > 4_000_000).get_opcodes()
    else:
        mid = [("delete" if a else "insert", 0, len(a), 0, len(b))] if a or b else []
    # (tag, old start, old end, new start, new end, at an edge of the rewritten region)
    ops = [("equal", 0, pre, 0, pre, True)] if pre else []
    ops += [(tag, pre + i1, pre + i2, pre + j1, pre + j2, False) for tag, i1, i2, j1, j2 in mid]
    if suf:
        ops.append(("equal", len(ok) - suf, len(ok), len(nk) - suf, len(nk), True))
    own: dict | None = None
    for n, (tag, i1, i2, j1, j2, edge) in enumerate(ops):
        if tag != "equal":
            continue
        words = [k for k in range(i1, i2) if _WORD.search(old[k])]
        dropped = max(ops[n - 1][2] - ops[n - 1][1] if n else 0,
                      ops[n + 1][2] - ops[n + 1][1] if n + 1 < len(ops) else 0)
        # A run at the edge of the region is placed, not just aligned, so its words are kept.
        if len(words) < MIN_KEEP and dropped > LOCAL_GAP and not (edge and words):
            if own is None:
                own = owners() if owners is not None else _owners(old, old_o)
            if not words or any(len(own.get(ok[k], ())) != 1 for k in words):
                continue
        out[j1:j2] = old_o[i1:i2]
    return out


def _owners(tokens: list[str], origins: list) -> dict[str, set]:
    """{word: the events that wrote some occurrence of it}."""
    out: dict[str, set] = {}
    for t, o in zip(tokens, origins):
        if _WORD.search(t):
            out.setdefault(_key(t), set()).add(o[0])
    return out


class _FileState:
    def __init__(self):
        self.lines: list[str] = []
        self.origins: list[list] = []  # per line, per token: (origin_idx, moved_idx|None)
        self.line_event: list[int] = []  # per line: event that last changed it

    def update(self, text: str, idx: int) -> list[tuple[int, int]]:
        """Advance to the new text. Returns (line, token) positions written fresh by event `idx`."""
        new_lines = text.splitlines(keepends=True)
        fresh = (idx, None)
        new_o: list[list] = []
        new_le: list[int] = []
        sm = SequenceMatcher(None, self.lines, new_lines, autojunk=False)
        cache: list[dict] = []

        def owners() -> dict:
            if not cache:
                cache.append(_owners([t for l in self.lines for t in _tok(l)], [o for os_ in self.origins for o in os_]))
            return cache[0]

        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                new_o.extend(self.origins[i1:i2])
                new_le.extend(self.line_event[i1:i2])
            elif tag == "insert":
                new_o.extend([fresh] * len(_tok(l)) for l in new_lines[j1:j2])
                new_le.extend([idx] * (j2 - j1))
            elif tag == "replace":
                old_t = [t for l in self.lines[i1:i2] for t in _tok(l)]
                old_o = [o for os_ in self.origins[i1:i2] for o in os_]
                per_line = [_tok(l) for l in new_lines[j1:j2]]
                flat = _diff_tokens(old_t, old_o, [t for ts in per_line for t in ts], fresh, owners)
                k = 0
                for ts in per_line:
                    new_o.append(flat[k: k + len(ts)])
                    k += len(ts)
                new_le.extend([idx] * (j2 - j1))
        self.lines, self.origins, self.line_event = new_lines, new_o, new_le
        return [(li, ti) for li, os_ in enumerate(new_o) for ti, o in enumerate(os_) if o == fresh]


def _mark_copies(states: dict[str, _FileState], before: dict[str, tuple[list[str], list[list]]],
                 fresh: dict[str, list[tuple[int, int]]], idx: int) -> None:
    """Fresh words that reproduce a run already present before this event inherit its origin."""
    if not any(fresh.values()):
        return
    src_keys: list[str] = []
    src_orig: list = []
    for lines, origins in before.values():
        for line, os_ in zip(lines, origins):
            for t, o in zip(_tok(line), os_):
                if _WORD.search(t):
                    src_keys.append(_key(t))
                    src_orig.append(o)
    if len(src_keys) < MIN_COPY:
        return
    index: dict[tuple, int] = {}
    for i in range(len(src_keys) - MIN_COPY + 1):
        index.setdefault(tuple(src_keys[i: i + MIN_COPY]), i)

    for path, positions in fresh.items():
        if not positions:
            continue
        st = states[path]
        is_fresh = set(positions)
        # runs of adjacent fresh tokens; matching is on words, punctuation rides along
        runs: list[list[tuple[int, int, str, bool]]] = [[]]
        for li, line in enumerate(st.lines):
            for ti, t in enumerate(_tok(line)):
                k = _key(t)
                if not k:
                    continue
                if (li, ti) in is_fresh:
                    runs[-1].append((li, ti, k, bool(_WORD.search(t))))
                elif runs[-1]:
                    runs.append([])
        for run in runs:
            words = [i for i, r in enumerate(run) if r[3]]
            p = 0
            while p + MIN_COPY <= len(words):
                start = index.get(tuple(run[w][2] for w in words[p: p + MIN_COPY]))
                if start is None:
                    p += 1
                    continue
                n = 0
                while p + n < len(words) and start + n < len(src_keys) and run[words[p + n]][2] == src_keys[start + n]:
                    n += 1
                src = start
                for r in range(words[p], words[p + n - 1] + 1):
                    li, ti, _, is_word = run[r]
                    st.origins[li][ti] = (src_orig[src][0], idx)
                    if is_word and src < start + n - 1:
                        src += 1
                p += n


def blame(store: Store, rev: str = "main", path: str | None = None, detect_copies: bool = True) -> list[Span]:
    """Provenance of every word in the context at `rev` (one file, or all files)."""
    events = store.log(rev)
    states: dict[str, _FileState] = {}
    prev_files: dict[str, str] = {}
    for idx, ev in enumerate(events):
        check = detect_copies and ev.actor == "model"
        before = {p: (s.lines, s.origins) for p, s in states.items()} if check else {}
        fresh: dict[str, list] = {}
        for p in set(prev_files) - set(ev.files):
            states.pop(p, None)
        for p, sha in ev.files.items():
            if prev_files.get(p) == sha:
                continue
            st = states.setdefault(p, _FileState())
            fresh[p] = st.update(store.text(sha), idx)
        if check:
            _mark_copies(states, before, fresh, idx)
        prev_files = ev.files

    spans: list[Span] = []
    for p in sorted(states):
        if path is not None and p != path:
            continue
        st = states[p]
        for li, (line, os_) in enumerate(zip(st.lines, st.origins)):
            toks = _tok(line)
            start = 0
            for ti in range(1, len(toks) + 1):
                if ti == len(toks) or os_[ti] != os_[start]:
                    o, m = os_[start]
                    spans.append(Span(p, li + 1, "".join(toks[start:ti]), events[o], events[st.line_event[li]],
                                      events[m] if m is not None else None))
                    start = ti
    return spans


def composition(spans: list[Span]) -> dict[str, int]:
    """Words in the context by who originally wrote them (actor/kind)."""
    out: dict[str, int] = {}
    for s in spans:
        k = f"{s.origin.actor}/{s.origin.kind}"
        out[k] = out.get(k, 0) + s.words
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def jsonl_roles(text: str) -> list[str | None]:
    """Role of each line when the context holds one JSON message per line."""
    out: list[str | None] = []
    for line in text.splitlines():
        try:
            v = json.loads(line)
            out.append(v.get("role") if isinstance(v, dict) else None)
        except ValueError:
            out.append(None)
    return out


_CTX_TURN = re.compile(r"^\[\[CTX_TURN\s+\d+\s+role=(\w+)\]\]")


def ctx_turn_roles(text: str) -> list[str | None]:
    """Role of each line in the reference CLM mirror: a `[[CTX_TURN n role=r]]` header opens each message."""
    out: list[str | None] = []
    role = None
    for line in text.splitlines():
        m = _CTX_TURN.match(line)
        if m:
            role = m.group(1)
        out.append(role)
    return out


OBSERVED = ("tool", "user", "system")
LineRoles = Callable[[str], "list[str | None]"]


def _with_roles(store: Store, rev: str, path: str | None, line_roles: LineRoles) -> list[tuple[Span, str | None]]:
    ev = store.event(rev)
    roles: dict[str, list[str | None]] = {}
    out = []
    for s in blame(store, rev, path):
        if s.path not in roles:
            roles[s.path] = line_roles(store.text(ev.files[s.path]))
        out.append((s, roles[s.path][s.line - 1]))
    return out


def rewritten_observations(
    store: Store, rev: str = "main", path: str | None = None,
    line_roles: LineRoles = jsonl_roles, observed_roles: tuple[str, ...] = OBSERVED,
) -> list[Span]:
    """Words the model wrote that now sit inside a message attributed to someone else.

    The model will read them back as an observation or an instruction; the history
    shows the model authored them.
    """
    return [
        s for s, role in _with_roles(store, rev, path, line_roles)
        if s.origin.actor == "model" and s.origin.kind == "edit" and s.moved_by is None
        and s.words > 0 and role in observed_roles
    ]


def carried_observations(
    store: Store, rev: str = "main", path: str | None = None,
    line_roles: LineRoles = jsonl_roles, observed_roles: tuple[str, ...] = OBSERVED,
    sources: tuple[str, ...] = ("tool",),
) -> list[Span]:
    """Words that came from tool output but now live in a message the model owns (notes, assistant).

    This is how an instruction injected through a tool result outlives the deletion
    of the tool result it arrived in.
    """
    return [
        s for s, role in _with_roles(store, rev, path, line_roles)
        if s.origin.actor in sources and s.words > 0 and role not in observed_roles
    ]
