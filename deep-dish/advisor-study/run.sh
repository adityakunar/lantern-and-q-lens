#!/usr/bin/env bash
# Newsroom study runner. Needs uv. Commands that call the API need ANTHROPIC_API_KEY.
#   ./run.sh collect | ./run.sh all | ./run.sh repeat 2 5 6 | ./run.sh page | ./run.sh score [labels.json]
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out
case "${1:-}" in
  all|repeat) : "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY first}" ;;
esac
uv run --with anthropic python3 newsroom.py "$@" 2>&1 | tee -a out/run.log
