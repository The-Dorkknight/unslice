# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""The G-code tab's hook, run by the toolbox before every Unslice job started from the page.

0.3.2: Unslice is one plug-in for every mode (3D printer, STL only, CNC router, laser, body list), so this decides the
saved file's name for each (the manifest's output is just "{stem}") and where the extra files go: beside the result,
in the project folder. The toolbox only copies the job's main file out of its work folder; anything else a job
writes must be given a path in the project folder here, or the person never sees it."""
import os


def prepare_job(app, ctx, params):
    from unslice import out_name, task_of
    stem = ctx.stem
    for tail in (".gcode", ".gco"):                  # part.gcode.3mf -> part
        if stem.lower().endswith(tail):
            stem = stem[: -len(tail)]
    params = dict(params or {})
    task = task_of(params)
    name = out_name(stem, task)
    ctx.stem = name                                  # output = "{stem}": the whole name, ending and all
    base = os.path.join(ctx.dest_dir, os.path.splitext(name)[0])
    params["extras_base"] = base
    if task == "print":
        params["stl_out"] = base + ".stl"
    return params
