# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Build the browser copy of Unslice for GitHub Pages: docs/app/ (https://the-dorkknight.github.io/unslice/app/).

    python tools/build_web.py [--check]

docs/app/index.html   the same tab the toolbox shows, with host.js in its 'browser' mode
docs/app/pyworker.js  loads Pyodide (Python in the browser) and runs Unslice in a worker
docs/app/py/          copies of the plug-in's Python, the job planner and the stand-in for the toolbox, plus
                      files.json listing them (the worker fetches these)

Everything in docs/app is generated: edit plugins/unslice and app/ instead, then run this again. --check only says
whether docs/app is out of date (the tests use it)."""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT = os.path.join(REPO, "docs", "app")
sys.path.insert(0, os.path.join(REPO, "app"))


def sources():
    """(path in the repo, path under py/) for every file the browser needs."""
    out = []
    plug = os.path.join(REPO, "plugins", "unslice")
    for f in sorted(os.listdir(plug)):
        if f.endswith(".py") or f == "manifest.toml":
            out.append((os.path.join(plug, f), "plugins/unslice/" + f))
    for f in ("jobspec.py", "runweb.py"):
        out.append((os.path.join(REPO, "app", f), "app/" + f))
    for root, _d, files in os.walk(os.path.join(REPO, "app", "shim")):
        for f in sorted(files):
            if f.endswith(".py"):
                full = os.path.join(root, f)
                out.append((full, "app/" + os.path.relpath(full, os.path.join(REPO, "app")).replace(os.sep, "/")))
    return out


def wanted():
    import page
    files = {"index.html": page.build("browser").encode("utf-8")}
    with open(os.path.join(REPO, "app", "web", "pyworker.js"), "rb") as fh:
        files["pyworker.js"] = fh.read()
    src = sources()
    for full, rel in src:
        with open(full, "rb") as fh:
            files["py/" + rel] = fh.read()
    files["py/files.json"] = json.dumps([rel for _f, rel in src], indent=0).encode()
    return files


def main(argv):
    files = wanted()
    if "--check" in argv:
        stale = []
        for rel, data in files.items():
            p = os.path.join(OUT, rel)
            if not os.path.isfile(p) or open(p, "rb").read() != data:
                stale.append(rel)
        print("docs/app is up to date" if not stale else "docs/app is out of date: " + ", ".join(stale[:8]))
        return 1 if stale else 0
    shutil.rmtree(OUT, ignore_errors=True)
    for rel, data in files.items():
        p = os.path.join(OUT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
    print("built %s (%d files, %.0f kB)" % (OUT, len(files), sum(len(d) for d in files.values()) / 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
