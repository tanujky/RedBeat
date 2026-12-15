#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "[RedBeat Elite v2.0] Starting plug-and-play launcher..."
if [ -x ".venv/bin/python" ]; then
    exec ".venv/bin/python" main.py "$@"
elif command -v python3 >/dev/null 2>&1; then
    exec python3 main.py "$@"
else
    exec python main.py "$@"
fi
