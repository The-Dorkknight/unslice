# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Pack plugins/unslice as a drop-in zip: `unslice-dropin-<version>.zip`.

The layout is the one the drop-in skill uses (the zip's top folder is the plug-in id, plugin.json beside the code,
no __pycache__, .pyc, .git or dot-folders). It also carries manifest.toml, which is what Twoo STEP CAD Toolbox
reads (contract 1). To use it: unzip it into any folder and point TOSTEP_PLUGIN_PATH at that folder.

    python tools/pack_dropin.py [OUT.zip]
"""
import json
import os
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = os.path.join(os.path.dirname(HERE), "plugins", "unslice")


def pack(out=None):
    with open(os.path.join(FOLDER, "plugin.json"), encoding="utf-8") as f:
        man = json.load(f)
    out = out or os.path.join(os.path.dirname(HERE), "%s-dropin-%s.zip" % (man["id"], man["version"]))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for root, dirs, files in os.walk(FOLDER):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo")) or name.startswith("."):
                    continue
                full = os.path.join(root, name)
                z.write(full, os.path.join(man["id"], os.path.relpath(full, FOLDER)).replace(os.sep, "/"))
    return out


if __name__ == "__main__":
    print(pack(sys.argv[1] if len(sys.argv) > 1 else None))
