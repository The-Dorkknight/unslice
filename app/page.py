# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Builds Unslice's own web page from the same tab the toolbox shows (plugins/unslice/ui/tab.html and tab.js), so the
tab is written once and runs in three places: inside Twoo STEP CAD Toolbox, in the standalone app (server.py) and in
the browser on github.io (tools/build_web.py). The host supplies the few page helpers the tab uses (host.js)."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
UI = os.path.join(REPO, "plugins", "unslice", "ui")


def _read(*p):
    with open(os.path.join(*p), encoding="utf-8") as fh:
        return fh.read()


def version():
    import re
    m = re.search(r'__version__ = "([^"]+)"', _read(REPO, "plugins", "unslice", "__init__.py"))
    return m.group(1) if m else "?"


def build(backend, engine="", out=""):
    """The whole page as one HTML string. backend: 'local' (the app) or 'browser' (github.io, Pyodide)."""
    tab = _read(UI, "tab.html").replace('<section id="p-unslice" class="hide">', '<section id="p-unslice">', 1)
    cfg = {"backend": backend, "version": version(), "engine": engine, "out": out}
    page = _read(HERE, "web", "shell.html")
    page = page.replace("<!--TAB-->", tab)
    page = page.replace("/*CSS*/", _read(HERE, "web", "host.css"))
    page = page.replace("/*CONFIG*/", "window.UNSLICE_HOST=" + json.dumps(cfg) + ";")
    page = page.replace("/*HOST*/", _read(HERE, "web", "host.js"))
    page = page.replace("/*TAB*/", _read(UI, "tab.js"))
    return page.replace("__VERSION__", cfg["version"])
