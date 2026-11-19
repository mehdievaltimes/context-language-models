#!/bin/bash
# One-time setup on a fresh machine (Linux or macOS with Docker). Run from a clone of this repository:
#
#   scripts/setup_server.sh
#
# It makes .venv from requirements.txt and clones the two upstream projects at the commits the
# pilots used, into third_party/ (not in this repository). Run it again to repair a missing piece.
# The model server (vLLM, for an NVIDIA GPU) is separate: see scripts/serve_vllm.sh.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

CLM_URL=https://github.com/facebookresearch/context-language-models.git
CLM_COMMIT=483198229ab7b90c0eed4651306ab3b3505aaf50
BENCH_URL=https://github.com/RulinShao/ContextBench.git
BENCH_COMMIT=fb533c18c78a82d3f1b2047a9c1700735cf829ae

pin() {  # pin <url> <dir> <commit>: clone if missing, then check out exactly that commit
    if [ ! -d "$2/.git" ]; then git clone --quiet "$1" "$2"; fi
    if [ -n "$(git -C "$2" status --porcelain)" ]; then
        echo "$2 has local changes; leaving it alone" >&2; return
    fi
    git -C "$2" checkout --quiet --detach "$3"
    echo "$2 at $(git -C "$2" rev-parse --short HEAD)"
}

mkdir -p third_party
pin "$CLM_URL" third_party/context-language-models "$CLM_COMMIT"
pin "$BENCH_URL" third_party/ContextBench "$BENCH_COMMIT"

PY="${PYTHON:-python3}"
have="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
[ "$have" = "3.13" ] || echo "note: the pilots used Python 3.13; this is $have" >&2
if [ ! -x .venv/bin/python ]; then "$PY" -m venv .venv; fi
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
echo "venv ready: $(.venv/bin/python --version), harbor $(.venv/bin/pip show harbor | sed -n 's/^Version: //p')"

if docker info >/dev/null 2>&1; then echo "docker: ok"; else echo "docker is not running or not reachable by this user" >&2; fi
echo "next: . scripts/env.sh && python -m unittest discover -s tests -t ."
