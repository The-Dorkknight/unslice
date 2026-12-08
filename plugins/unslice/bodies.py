# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
bodies — the lines that are not the part, kept as bodies of their own instead of being thrown away.

A labelled file says which lines are skirt, brim, purge, support, raft, wipe tower. The part is built from the
walls and infill as always; here the rest is built too, each kind separately, so it can be deleted (or kept) in
the CAD program or the slicer, and nothing has to be decided in the toolbox:

    adhesion  skirt, brim and purge lines   flat rings, so a STEP (extruded faces) and an STL, always
    support   support and raft              sparse lines: an STL from the mesh route, only when asked for
    other     wipe/prime tower and lines    an STL from the mesh route, only when asked for
              whose label was not recognised

Every body is moved exactly as the part was, so they line up in the CAD program. They are never joined to the part.
"""
from __future__ import annotations

import os
import time

from . import gcode as G
from . import raster, rebuild, slabs, stepper

GROUPS = (
    ("adhesion", {G.SKIRT}, "skirt, brim and purge lines"),
    ("support", {G.SUPPORT}, "support and raft"),
    ("other", {G.TOWER, G.UNKNOWN}, "wipe/prime tower and lines the file did not name"),
)
FINE = 0.1            # mm per cell for adhesion lines (a brim line is about 0.4 mm wide)


def _quiet(_s):
    pass


def build(prep, base, shift, log, progress=lambda f: None, support=False, step=True):
    """Make the other bodies beside `base` (the part's path without its extension).
    Returns [(name, what, stl path, step path or "")]. Files are only written for bodies that exist."""
    if not prep.parsed.types_present:
        return []                                   # unlabelled: nothing says which lines are support
    out = []
    for n, (name, cats, what) in enumerate(GROUPS):
        layers = raster.select(prep.parsed, prep.opts, _quiet, cats=cats)
        if not layers:
            continue
        mm = sum(p.length for L in layers for p in L.paths)
        if mm < 5.0:
            continue
        if name != "adhesion" and not support:
            log("Found %s (%.0f mm of line, %d layers): not exported; tick 'also export support' to get it as its own "
                "body" % (what, mm, len(layers)))
            continue
        try:
            got = _body(prep, name, what, layers, base, shift, log, lambda f, n=n: progress((n + f) / len(GROUPS)),
                        step=step)
        except (ValueError, RuntimeError, MemoryError) as e:
            log("The %s body could not be made (%s); it is left out" % (name, e))
            continue
        if got:
            out.append(got)
    return out


def _body(prep, name, what, layers, base, shift, log, progress, step=True):
    stl = "%s_%s.stl" % (base, name)
    step_path = "%s_%s.step" % (base, name)
    opts = dict(prep.opts)
    opts.update(fill_holes=0.0, keep_islands=True, shift=list(shift), faces=int(prep.opts.get("faces") or 100000))
    res = FINE if name == "adhesion" else float(prep.opts.get("resolution") or 0)
    budget = rebuild._memory_budget()
    max_tris = int(max(300_000, min(3_000_000, budget / rebuild.BYTES_PER_TRI)))
    grid = raster.choose_grid(layers, res, max_tris=max_tris, log=_quiet)
    log("Building the %s body (%s): %d layers" % (name, what, len(layers)))
    if name == "adhesion" and step:
        plan = slabs.plan(layers, tol=0.1, max_slabs=30, log=_quiet, grid=grid, fill_holes=0.0, keep_islands=True)
        if plan:
            for straight in (False, True):          # lines and arcs first; plain straight segments if that is off
                ok, msg = stepper.convert_layers(slabs.to_json(plan, shift), None, step_path, tol=0.02, max_dev=0.3,
                                                 log=log, progress=progress, stl_out=stl, straight=straight)
                if ok and stepper.LAST_FACTS.get("stl_ok"):
                    log("The %s body: %s (STEP and STL)" % (name, msg))
                    return (name, what, stl, step_path)
            log("The %s body did not make a clean STEP (%s); using the mesh route for it" % (
                name, msg if not ok else "its tessellation was not closed"))
    sub = rebuild.Prep(t0=time.time(), rep=rebuild.Report(), parsed=prep.parsed, layers=layers, method="everything",
                       grid=grid, opts=opts, hb=prep.hb)
    rep = rebuild.build_mesh(sub, stl, log=_quiet, progress=progress)
    if not rep.watertight:
        log("The %s body's mesh is not closed (sparse lines); it is saved as it is" % name)
    log("The %s body: %d triangles, %.0f mm³ (STL only)" % (name, rep.triangles, rep.volume_mm3))
    return (name, what, stl, "")
