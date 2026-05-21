#!/usr/bin/env bash
# init.sh — first-time project setup
#
# Run once after cloning:
#   bash scripts/init.sh
#
# Sets up:
#   1. Python virtualenv + dependencies (uv)
#   2. Frontend Node dependencies (npm)
#   3. .env file from .env.example if one doesn't exist yet

set -euo pipefail
# -e  exit immediately on error
# -u  treat unset variables as errors
# -o pipefail  if any command in a pipe fails, the whole pipe fails

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

echo "==> Installing Python dependencies (uv sync)..."
if ! command -v uv &>/dev/null; then
  echo "ERROR: uv not found. Install it from https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
uv sync

echo ""
echo "==> Installing frontend dependencies (npm install)..."
if ! command -v npm &>/dev/null; then
  echo "ERROR: npm not found. Install Node.js from https://nodejs.org" >&2
  exit 1
fi
(cd frontend && npm install)

echo ""
echo "==> Checking for .env..."
if [ ! -f .env ]; then
  cp .env.example .env

  # Prompt for the API key rather than leaving a placeholder in place.
  # -r prevents backslash escaping; -s hides the input (like reading a password).
  read -rsp "    Enter your Anthropic API key: " api_key
  echo ""

  if [ -z "$api_key" ]; then
    echo "    No key entered — edit .env manually before running the app."
  else
    # Use sed to replace the placeholder line in-place.
    sed -i "s|ANTHROPIC_API_KEY=.*|ANTHROPIC_API_KEY=${api_key}|" .env
    echo "    API key saved to .env."
  fi
else
  echo "    .env already exists — skipping."
fi

echo ""
echo "Done. To start the app:"
echo "  Terminal 1:  canyon-planner-api        (API on :8000)"
echo "  Terminal 2:  cd frontend && npm run dev (UI  on :5173)"
