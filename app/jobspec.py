# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""How a job started from Unslice's own page is set up: the settings' defaults from the plug-in's manifest, the
project folder, and the file names, exactly as the toolbox's page sets them (unslice.web.prepare_job). Shared by the
standalone app (server.py) and the browser page (runweb.py), so the three hosts name files the same way."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
MANIFEST = os.path.join(REPO, "plugins", "unslice", "manifest.toml")
ENDINGS = (".3mf", ".ufp", ".bgcode", ".gcode", ".gco", ".gc", ".g", ".nc", ".ngc", ".tap", ".cnc", ".txt")


def manifest_defaults():
    """Every setting's default from the plug-in's manifest.toml, as the toolbox fills them in (tomllib on Python 3.11
    and newer; a plain reading of the [[params]] blocks before that)."""
    path = MANIFEST
    try:
        import tomllib
        with open(path, "rb") as fh:
            return {q["name"]: q.get("default") for q in tomllib.load(fh).get("params", [])}
    except ImportError:
        import ast
        import re
        out = {}
        with open(path, encoding="utf-8") as fh:
            for block in fh.read().split("[[params]]")[1:]:
                n = re.search(r'^name = "([^"]+)"', block, re.M)
                d = re.search(r"^default = (.+)$", block, re.M)
                if n and d:
                    v = d.group(1).split(" #")[0].strip()
                    out[n.group(1)] = {"true": True, "false": False}.get(v, None) if v in ("true", "false") \
                        else ast.literal_eval(v)
        return out


def plan(src, out_root, params, engine=True, manifest=None):
    """(project folder, main output path, full settings) for one job on file `src`."""
    from unslice import web
    global MANIFEST
    if manifest:
        MANIFEST = manifest
    name = os.path.basename(src)
    stem = name
    for tail in ENDINGS:
        if stem.lower().endswith(tail):
            stem = stem[: -len(tail)]
    project = stem
    for tail in (".gcode", ".gco"):
        if project.lower().endswith(tail):
            project = project[: -len(tail)]
    p = dict(manifest_defaults(), **{k: v for k, v in (params or {}).items() if v is not None})
    if not engine:                       # no STEP engine: printer jobs become STL only, and are named so
        p["no_step"] = True
    ctx = type("Ctx", (), {})()
    ctx.stem, ctx.dest_dir = stem, os.path.join(out_root, project or "part")
    p = web.prepare_job(None, ctx, p)
    os.makedirs(ctx.dest_dir, exist_ok=True)
    return ctx.dest_dir, os.path.join(ctx.dest_dir, ctx.stem), p
