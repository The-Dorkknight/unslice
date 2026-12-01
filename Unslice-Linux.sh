#!/bin/sh
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Double-click (choose "Run") to start Twoo STEP CAD Toolbox with the Unslice plug-in loaded from this folder.
# Nothing is copied into the toolbox: it is pointed at this folder's plugins/ with TOSTEP_PLUGIN_PATH.
# The Mac launcher runs this same script.
HERE="$(cd "$(dirname "$0")" && pwd)"
SAVED="$HERE/toolbox-path.txt"

is_toolbox() { [ -n "$1" ] && [ -f "$1/run_tostep.py" ] && [ -f "$1/launch/portable.sh" ]; }

TB=""
[ -f "$SAVED" ] && TB="$(head -n 1 "$SAVED")"
is_toolbox "$TB" || TB="${TWOO_STEP_DIR:-}"
if ! is_toolbox "$TB"; then
  TB=""
  for d in "$HERE"/../Twoo-STEP-CAD-Toolbox* "$HERE"/../twoo-step-cad-toolbox* "$HERE"/../"Twoo STEP CAD Toolbox"* \
           "$HOME"/Twoo-STEP-CAD-Toolbox* "$HOME"/twoo-step-cad-toolbox* "$HOME"/Desktop/Twoo-STEP-CAD-Toolbox* \
           "$HOME"/Desktop/twoo-step-cad-toolbox* "$HOME"/Downloads/Twoo-STEP-CAD-Toolbox* "$HOME"/Downloads/twoo-step-cad-toolbox*; do
    if is_toolbox "$d"; then TB="$(cd "$d" && pwd)"; fi
  done
fi
while ! is_toolbox "$TB"; do
  echo "Unslice is a plug-in for Twoo STEP CAD Toolbox, and the toolbox folder was not found."
  echo "Drag the Twoo STEP CAD Toolbox folder into this window (or type its path), then press Enter."
  printf "> "
  read -r TB || exit 1
  TB="$(printf '%s' "$TB" | sed -e "s/^[\"']//" -e "s/[\"']\$//" -e 's/[[:space:]]*$//')"
  is_toolbox "$TB" || echo "That folder has no run_tostep.py and launch/portable.sh in it. Try again (Ctrl+C to stop)."
done
printf '%s\n' "$TB" > "$SAVED"
echo "Twoo STEP CAD Toolbox: $TB"
echo "Unslice plug-in:       $HERE/plugins/unslice  (look for the 'G-code → STEP' tab)"
TOSTEP_PLUGIN_PATH="$HERE/plugins${TOSTEP_PLUGIN_PATH:+:$TOSTEP_PLUGIN_PATH}"
export TOSTEP_PLUGIN_PATH
exec bash "$TB/launch/portable.sh" "$@"
