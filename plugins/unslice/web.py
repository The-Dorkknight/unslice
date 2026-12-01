# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The G-code → STEP tab's hook: the STL goes into the same project folder as the STEP."""
import os


def prepare_job(app, ctx, params):
    stem = ctx.stem
    for tail in (".gcode", ".gco"):                  # part.gcode.3mf -> part
        if stem.lower().endswith(tail):
            stem = stem[: -len(tail)]
    ctx.stem = stem
    params = dict(params or {})
    params["stl_out"] = os.path.join(ctx.dest_dir, stem + "_unsliced.stl")
    return params
