# Source this file:  . scripts/env.sh
# Puts the project's venv, ctxvc, the reference harness and ContextBench on the path.
# On a Mac with Colima it also points Docker at the Colima VM, using a project-local config
# (your ~/.docker is not used). Elsewhere Docker is left as the machine has it.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
export ROOT
export PATH="$ROOT/.venv/bin:$PATH"
export PYTHONPATH="$ROOT:$ROOT/third_party/context-language-models/clm:$ROOT/third_party/ContextBench"
if [ -d "$ROOT/.docker-config" ]; then
    export DOCKER_CONFIG="$ROOT/.docker-config"
fi
if [ -S "$HOME/.colima/default/docker.sock" ]; then
    export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
fi
export LITELLM_LOCAL_MODEL_COST_MAP=True   # litellm: use its bundled price table, no fetch at import
