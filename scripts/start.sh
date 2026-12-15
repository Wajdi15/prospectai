#!/usr/bin/env bash
# Start ProspectAI on http://127.0.0.1:8765 (extra arguments go to `prospectai serve`).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLI="$ROOT/backend/.venv/bin/prospectai"
if [[ ! -x "$CLI" ]]; then
  echo "ProspectAI is not set up yet. Run ./scripts/setup.sh first." >&2
  exit 1
fi
[[ -f "$ROOT/frontend/dist/index.html" ]] || echo "The UI is not built. Run ./scripts/setup.sh again."
exec "$CLI" serve "$@"
