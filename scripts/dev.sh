#!/usr/bin/env bash
# dev.sh — launch the API and frontend dev server together
#
# Run from anywhere:
#   bash scripts/dev.sh
#
# Starts:
#   - canyon-planner-api  (FastAPI on :8000)
#   - vite dev server     (frontend on :5173, proxies /api/* to :8000)
#
# Both processes are streamed to this terminal with prefixed output so you can
# tell them apart. Ctrl-C stops both cleanly — the EXIT trap kills the whole
# process group so no orphaned uvicorn/vite linger on the ports.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Preflight: bail early with a clear message if a port is already taken,
# otherwise uvicorn/vite would fail with a less obvious "address in use".
for port in 8000 5173; do
  if lsof -i ":$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "ERROR: port $port is already in use. Stop the existing process first." >&2
    exit 1
  fi
done

# Track child PIDs so the trap can kill them on exit. Using a process group
# (set -m + kill -- -$$) would also work, but explicit PIDs are clearer.
pids=()

cleanup() {
  # Avoid running cleanup twice if both SIGINT and EXIT fire.
  trap - INT TERM EXIT
  echo ""
  echo "==> Shutting down..."
  for pid in "${pids[@]}"; do
    # Kill the whole subtree — uvicorn with --reload and vite both spawn workers
    # that won't die from a SIGTERM to the parent alone.
    kill -- -"$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

# Prefix each line of a stream with a colored tag so interleaved output stays
# legible. sed is line-buffered by default when stdout is a pipe to a terminal,
# but we force it with stdbuf to be safe under redirection.
prefix() {
  local tag="$1"
  local color="$2"
  stdbuf -oL -eL sed -u "s|^|\x1b[${color}m[${tag}]\x1b[0m |"
}

echo "==> Starting API on http://localhost:8000"
# setsid puts the child in its own process group so we can signal the whole
# tree (uvicorn + reload worker) at once.
setsid uv run canyon-planner-api 2>&1 | prefix "api" "36" &
pids+=($!)

echo "==> Starting frontend on http://localhost:5173"
setsid bash -c "cd frontend && npm run dev" 2>&1 | prefix "web" "35" &
pids+=($!)

echo "==> Ready. Press Ctrl-C to stop both."
echo ""

# Wait for either process to exit, then cleanup runs via the trap.
wait -n
