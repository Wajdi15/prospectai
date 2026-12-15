#!/usr/bin/env bash
# ProspectAI setup for macOS and Linux: Python venv, dependencies, UI build, data folders.
# Usage: ./scripts/setup.sh [--dev]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
VENV="$BACKEND/.venv"
EXTRAS=""
[[ "${1:-}" == "--dev" ]] && EXTRAS="[dev]"

step() { printf '\n==> %s\n' "$1"; }
fail() { printf 'ERROR: %s\n' "$1" >&2; exit 1; }

step "Checking Python 3.11+"
PYTHON=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 &&
     "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    PYTHON="$candidate"; break
  fi
done
[[ -n "$PYTHON" ]] || fail "Python 3.11 or newer is required."

step "Checking Node.js 20+"
command -v node >/dev/null 2>&1 || fail "Node.js 20+ is required: https://nodejs.org/"
NODE_MAJOR="$(node --version | sed 's/^v//' | cut -d. -f1)"
(( NODE_MAJOR >= 20 )) || fail "Node.js 20+ is required (found $(node --version))."

step "Creating the Python virtual environment (backend/.venv)"
[[ -x "$VENV/bin/python" ]] || "$PYTHON" -m venv "$VENV"

step "Installing backend dependencies"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet -e "$BACKEND$EXTRAS"

step "Installing frontend dependencies and building the UI"
(cd "$FRONTEND" && npm ci --no-audit --no-fund && npm run build)

step "Creating private data folders (outside this repository)"
"$VENV/bin/prospectai" init
"$VENV/bin/prospectai" paths

printf '\nSetup complete. Start ProspectAI with: ./scripts/start.sh\n'
