# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""One Unslice job inside the browser (github.io): pyworker.js calls run() under Pyodide. The same code runs under
ordinary Python for the tests. There is no STEP engine in the browser, so every job runs with no_step: STL, laser
drawings, the carved CNC STL and body lists."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def run(src, params_json, out_root, log=print, progress=lambda f: None):
    """Run one job on file `src`; returns JSON: {"ok", "main", "files": [names], "dir", "summary" | "error"}."""
    os.environ.setdefault("UNSLICE_MEMORY_MB", "900")     # WebAssembly has about 2-4 GB at most
    import jobspec
    from tostep.core.job import Job
    import unslice
    t0 = time.time()
    try:
        dest, out, p = jobspec.plan(src, out_root, json.loads(params_json or "{}"), engine=False)
        before = {f: os.path.getmtime(os.path.join(dest, f)) for f in os.listdir(dest)}
        job = Job(plugin="unslice", kind="unslice", src=src, out=out, params=p, log=log, progress=progress)
        rep = unslice.run(job)
        files = sorted(f for f in os.listdir(dest)
                       if f not in before or os.path.getmtime(os.path.join(dest, f)) > before[f])
        return json.dumps({"ok": True, "main": os.path.basename(job.out), "files": files, "dir": dest,
                           "summary": rep.summary() if hasattr(rep, "summary") else "",
                           "seconds": round(time.time() - t0, 1)})
    except Exception as e:  # noqa
        if type(e).__name__ != "UserError":
            import traceback
            log(traceback.format_exc().strip())
        return json.dumps({"ok": False, "error": str(e) or type(e).__name__})


if __name__ == "__main__":                 # python app/runweb.py file.gcode '{"machine":"laser"}' out_folder
    sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "plugins"), os.path.join(HERE, "shim")]
    print(run(sys.argv[1], sys.argv[2], sys.argv[3]))
