#!/bin/bash
# Build the task image for the git-history arm (ctxvc_git=true): the benchmark's python:3.12-slim plus git.
#
#   scripts/make_git_image.sh [tag]        default ctxvc-git:3.12-slim
#
# Then package tasks that use it, and run every arm you compare on those tasks, so the image is not a
# difference between arms:
#   OUT=runs/pilot-git IMAGE=ctxvc-git:3.12-slim scripts/make_pilot_tasks.sh
#   TASKS=runs/pilot-git/tasks scripts/run_pilot.sh 44 openai/qwen3.5-9b git-44 --agent-kwarg ctxvc_git=true
# Harbor uses a task's docker_image as a prebuilt image, so the local tag is found without a registry.
set -euo pipefail
. "$(dirname "$0")/env.sh"
tag=${1:-ctxvc-git:3.12-slim}
docker build -t "$tag" - <<'EOF'
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* && git --version
EOF
docker run --rm "$tag" git --version
echo "built $tag"
