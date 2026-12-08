# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
stepper — the rebuilt STL to a STEP solid, by the toolbox's own converter (the mesh2step plug-in).

The converter runs in a worker process of its own (`python -m tostep.core.worker spec.json`, the
toolbox's documented worker protocol), not inside this job:
  * OpenCASCADE can hold Python's lock for minutes, so only a separate process can watch it;
  * if it goes quiet for too long, or crashes, it is stopped and the part is converted again as an
    exact faceted solid (which needs none of the steps that can stick), instead of the job hanging;
  * its progress and log lines are passed on, so the page shows it is alive.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time

LAST_FACTS = {}            # the numbers the last successful conversion reported (for the diagnostic code)
QUIET_LIMIT = float(os.environ.get("UNSLICE_STEP_QUIET_S", "900"))    # seconds without a word -> stop it


def toolbox_root():
    import tostep
    return os.path.dirname(os.path.dirname(os.path.abspath(tostep.__file__)))


def convert(stl, step_out, mode="surface", engine="classic", log=lambda s: None, progress=lambda f: None,
            quiet_limit=None):
    """Convert; returns the converter's summary line. Falls back to 'faceted' once if 'surface' fails."""
    quiet_limit = QUIET_LIMIT if quiet_limit is None else quiet_limit
    tries = [mode] + (["faceted"] if mode != "faceted" else [])
    last = ""
    for k, m in enumerate(tries):
        if k:
            log("Converting again as an exact faceted solid (%s)" % last)
        ok, last = _run_worker(stl, step_out, {"mode": m, "engine": engine, "units": "mm"}, log, progress, quiet_limit)
        if ok:
            return ("faceted solid (after: %s)" % last.split(";")[0]) if k else last
    raise RuntimeError("the STEP could not be made: " + last + ". The STL is saved; try the STL → STEP tab on it.")


def convert_layers(slabs_json, mesh_stl, step_out, tol=0.02, max_dev=0.3, log=lambda s: None,
                   progress=lambda f: None, quiet_limit=None, stl_out=None, straight=False, extra=None):
    """The layers route (slabs.py / slabstep.py) in a worker process. Returns (ok, summary or reason).
    With `mesh_stl` the STEP is checked against that mesh; with `mesh_stl=None` it is checked against the layers
    themselves, and `stl_out` (if given) is written from the STEP's own tessellation (LAST_FACTS["stl_ok"])."""
    quiet_limit = QUIET_LIMIT if quiet_limit is None else quiet_limit
    spec = {"slabs": slabs_json, "out": step_out, "mesh": mesh_stl, "tol": tol, "max_dev": max_dev}
    if straight:
        spec["straight"] = True
    spec.update(extra or {})                      # engraving: "cuts", "check_layers", "ruled_first"
    if stl_out and not mesh_stl:
        spec["stl_out"] = stl_out
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    boot = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); from unslice import slabstep; "
            "sys.exit(slabstep.main(sys.argv[1]))" % (toolbox_root(), here))
    return _run_process(lambda spec_path: [sys.executable, "-E", "-s", "-u", "-c", boot, spec_path], spec, step_out,
                        log, progress, quiet_limit)


def convert_machined(spec, log=lambda s: None, progress=lambda f: None, quiet_limit=None):
    """A flat part or a block of stock with extrude-cuts (machstep.py) in a worker process: (ok, summary or reason);
    the worker's facts are in LAST_FACTS."""
    quiet_limit = QUIET_LIMIT if quiet_limit is None else quiet_limit
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    boot = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); from unslice import machstep; "
            "sys.exit(machstep.main(sys.argv[1]))" % (toolbox_root(), here))
    return _run_process(lambda spec_path: [sys.executable, "-E", "-s", "-u", "-c", boot, spec_path], spec,
                        spec["out"], log, progress, quiet_limit)


def _run_worker(stl, out, params, log, progress, quiet_limit):
    spec = {"plugin": "mesh2step", "src": stl, "out": out, "params": params}
    return _run_process(lambda spec_path: [sys.executable, "-E", "-s", "-u", "-m", "tostep.core.worker", spec_path],
                        spec, out, log, progress, quiet_limit)


def _run_process(make_cmd, spec_obj, out, log, progress, quiet_limit):
    work = tempfile.mkdtemp(prefix="unslice-step-")
    spec = os.path.join(work, "job.json")
    with open(spec, "w", encoding="utf-8") as fh:
        json.dump(spec_obj, fh)
    env = dict(os.environ)
    env["TOSTEP_PARENT_PID"] = str(os.getpid())          # the toolbox's worker dies with us
    if os.environ.get("UNSLICE_TEST_STEP_HANG"):        # test hook: make the converter go silent
        cmd = [sys.executable, "-c", "import time; print('@@{\"l\": \"pretending to hang\"}', flush=True); time.sleep(600)"]
    else:
        cmd = make_cmd(spec)
    flags = 0x08000000 if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, cwd=toolbox_root(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", bufsize=1, env=env, creationflags=flags)
    state = {"last": time.time(), "summary": "", "error": "", "killed": False, "facts": {}}

    def watch():
        while proc.poll() is None:
            time.sleep(1.0)
            if time.time() - state["last"] > quiet_limit:
                state["killed"] = True
                proc.kill()
                return
    threading.Thread(target=watch, daemon=True).start()
    t0 = time.time()
    try:
        for line in proc.stdout:
            state["last"] = time.time()
            line = line.rstrip("\n")
            if not line.startswith("@@"):
                if line.strip():
                    log("  " + line)
                continue
            try:
                m = json.loads(line[2:])
            except ValueError:
                continue
            if "p" in m:
                progress(float(m["p"]))
            elif "l" in m:
                log("  " + str(m["l"]))
            elif "s" in m:
                state["summary"] = str(m["s"])
            elif "e" in m:
                state["error"] = str(m["e"])
            elif "d" in m and isinstance(m["d"], dict):
                state["facts"] = m["d"]
        rc = proc.wait()
    finally:
        try:
            os.remove(spec)
            os.rmdir(work)
        except OSError:
            pass
    if state["killed"]:
        return False, "the converter said nothing for %d min and was stopped" % (quiet_limit // 60 or 1)
    if rc != 0 or state["error"] or not os.path.exists(out):
        return False, state["error"] or "the converter stopped (exit code %s) after %d s" % (rc, time.time() - t0)
    LAST_FACTS.clear()
    LAST_FACTS.update(state["facts"])
    return True, state["summary"] or "done"


def mark_threads(step_out, found, shift, part_name, log=lambda s: None, quiet_limit=None):
    """Name the part and add one named construction body per thread (threadmark.py) to a finished STEP, in a
    worker process. Keeps LAST_FACTS (they describe the part). Returns (ok, message)."""
    from . import threads as _t
    quiet_limit = QUIET_LIMIT if quiet_limit is None else quiet_limit
    spec = {"out": step_out, "part_name": part_name, "threads": [
        {"name": "Thread %d: %s, major %.2f, minor %.2f, pitch %.3f, Z%.2f-%.2f, axis X%.2f Y%.2f" % (
            t["index"], _t.short_name(t), t["major"], t["minor"], t["pitch"], t["z0"] + shift[2], t["z1"] + shift[2],
            t["centre"][0] + shift[0], t["centre"][1] + shift[1]),
         "centre": [t["centre"][0] + shift[0], t["centre"][1] + shift[1]],
         "z0": t["z0"] + shift[2], "z1": t["z1"] + shift[2], "major": t["major"], "minor": t["minor"]} for t in found]}
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    boot = ("import sys; sys.path.insert(0, %r); sys.path.insert(0, %r); from unslice import threadmark; "
            "sys.exit(threadmark.main(sys.argv[1]))" % (toolbox_root(), here))
    keep = dict(LAST_FACTS)
    try:
        return _run_process(lambda spec_path: [sys.executable, "-E", "-s", "-u", "-c", boot, spec_path], spec, step_out,
                            log, lambda f: None, quiet_limit)
    finally:
        LAST_FACTS.clear()
        LAST_FACTS.update(keep)
