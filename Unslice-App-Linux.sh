#!/bin/sh
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Double-click (choose "Run") to start Unslice ON ITS OWN, in your web browser. (Unslice-Linux.sh starts it inside
# Twoo STEP CAD Toolbox instead.) With the toolbox folder next to this one, its STEP engine is used; without it,
# Unslice makes STLs, laser drawings and body lists. The Mac launcher runs this same script.
HERE="$(cd "$(dirname "$0")" && pwd)"
for PY in python3 python3.13 python3.12 python3.11 python3.10 python3.9 python; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "import sys; sys.exit(sys.version_info < (3, 9))" 2>/dev/null; then
    exec "$PY" "$HERE/app/start.py" "$@"
  fi
done
echo "Unslice needs Python 3.9 or newer, and none was found."
echo "Linux: install it with your package manager (for example: sudo apt install python3 python3-venv)."
echo "Mac: install it from https://www.python.org/downloads/ and double-click this again."
printf "Press Enter to close. "; read -r _
exit 1
