#!/usr/bin/env bash
# Newsroom study runner. Needs uv. `study` also needs an Anthropic API key: ANTHROPIC_API_KEY,
# or on macOS a Keychain item (service "anthropic", account $USER), like Lantern.
#   ./run.sh collect   freeze the last 7 days of items (no API key)
#   ./run.sh study     run the 8 cells and the judge (about $7), then open the labelling page
#   ./run.sh label     open the blind labelling page (one static HTML file, works offline)
#   ./run.sh score     turn your saved labels into results (default ~/Downloads/newsroom-labels.json)
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out
cmd="${1:-check}"; [ $# -gt 0 ] && shift
case "$cmd" in
  study) cmd=all ;;
  label) cmd=page ;;
esac
case "$cmd" in
  all|repeat)
    if [ -z "${ANTHROPIC_API_KEY:-}" ] && [ -x /usr/bin/security ]; then
      ANTHROPIC_API_KEY="$(/usr/bin/security find-generic-password -s anthropic -a "$USER" -w 2>/dev/null || true)"
      export ANTHROPIC_API_KEY
    fi
    : "${ANTHROPIC_API_KEY:?set ANTHROPIC_API_KEY or add a Keychain item (service anthropic)}" ;;
esac
uv run --with anthropic python3 newsroom.py "$cmd" "$@" 2>&1 | tee -a out/run.log
case "$cmd" in
  all|page) open out/label.html 2>/dev/null || xdg-open out/label.html 2>/dev/null || echo "Open out/label.html in a browser." ;;
esac
