# Source this file:  . scripts/env.sh
# Puts the project's venv, ctxvc, the reference harness and ContextBench on the path,
# and points Docker at the Colima VM with a project-local config (your ~/.docker is not used).

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
export ROOT
export PATH="$ROOT/.venv/bin:$PATH"
export PYTHONPATH="$ROOT:$ROOT/third_party/context-language-models/clm:$ROOT/third_party/ContextBench"
export DOCKER_CONFIG="$ROOT/.docker-config"
export DOCKER_HOST="unix://$HOME/.colima/default/docker.sock"
export LITELLM_LOCAL_MODEL_COST_MAP=True   # litellm: use its bundled price table, no fetch at import
