# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Unslice — a Twoo STEP CAD Toolbox plug-in that turns a sliced file (G-code, Bambu/Orca .gcode.3mf, Cura .ufp,
Prusa .bgcode) back into the part: a closed STL mesh, and a STEP solid.

    run(job)        the plug-in contract's entry point (docs/PLUGIN_CONTRACT.md in the toolbox)

The STL is saved beside the STEP (`stl_out`, set by the web page and the command line). The STEP is made by
the layers route when the part is built of flat steps (slabs.py: few faces, true planes and arcs), otherwise
by the toolbox's own surface fitter on the rebuilt mesh (stepper.py), each in a process of its own.
"""
from __future__ import annotations

import os
import time

__version__ = "0.3.4-wip"
__build_date__ = "2026-12-08 13:40"


def _opts(p):
    return {k: p.get(k) for k in ("method", "include_support", "include_brim", "resolution", "fill_holes", "object",
                                  "plate", "recenter", "faces", "filament", "objects", "skip_bodies", "skip_bodies_of")}


def _shift(plan, prep, opts):
    """Where the part was moved to: footprint centre to X0 Y0, bottom to Z0 (what the mesh route does too)."""
    if not opts.get("recenter", True):
        return (0.0, 0.0, 0.0)
    xs0, ys0, xs1, ys1 = [], [], [], []
    for pc in plan:
        gs = ([pc["geom"]] if pc["kind"] == "extrude" else [g for _z, _h, g in pc["printed"]] if pc.get("fit")
              else [g for _z, g in pc["sections"]])
        for g in gs:
            b = g.bounds
            xs0.append(b[0]); ys0.append(b[1]); xs1.append(b[2]); ys1.append(b[3])
    L0 = prep.layers[0]
    return (-(min(xs0) + max(xs1)) / 2, -(min(ys0) + max(ys1)) / 2, -(L0.z - L0.h))


# ---- 0.3.2: one plug-in for every mode. What a job does decides its file names, in one place, for the web page
# (web.prepare_job) and the command line alike. Extra files (STL, drawings, threads list, support and brim bodies)
# go beside the result in the project folder: `extras_base` from the page, else beside the output on the command line.
# (Before 0.3.2 they were written beside the toolbox's temporary file, so from the tab they never reached the folder.)
OUTPUTS = {"print": ("_unsliced", ".step"), "stl": ("_unsliced", ".stl"), "cnc": ("_cnc", ".step"),
           "laser": ("_laser", ".step"), "bodies": ("_bodies", ".json")}
KNOWN_EXT = (".step", ".stp", ".stl", ".json")


def step_engine():
    """True when a STEP can be made here: the Twoo STEP CAD Toolbox's converter and OpenCASCADE both import. The
    standalone app and the browser page (0.3.3) run Unslice without them and pass no_step."""
    try:
        import OCP  # noqa: F401
        from tostep.plugins.mesh2step import classic  # noqa: F401
        return True
    except Exception:  # noqa
        return False


def task_of(p, out=""):
    """print | stl | cnc | laser | bodies, from the job's settings (and an .stl output name)."""
    p = p or {}
    if str(p.get("task") or "") == "list_bodies":
        return "bodies"
    m = str(p.get("machine") or "print").lower()
    if m in ("cnc", "laser"):
        return m
    if p.get("stl_only") or p.get("no_step") or str(out).lower().endswith(".stl"):
        return "stl"
    return "print"


def out_name(stem, task):
    suf, ext = OUTPUTS[task]
    return stem + suf + ext


def resolve_out(job):
    """The command line without an output name gives the input's stem: add this mode's ending."""
    if not job.out.lower().endswith(KNOWN_EXT):
        job.out = job.out + "".join(OUTPUTS[task_of(job.params, job.out)])
    return job.out


def extras_base(job):
    return (job.params or {}).get("extras_base") or os.path.splitext(job.out)[0]


def _report_threads(job, rep, found, thr_mode, layers_route):
    """Write what was found beside the part, and into the STEP itself (named sketch circles and axis per thread)."""
    from . import stepper, threads
    sh = rep.shift or (0.0, 0.0, 0.0)
    base = extras_base(job)
    lines = ["Threads found by Unslice %s in %s" % (__version__, os.path.basename(job.src)),
             "(coordinates as in the STEP and STL; diameters are what was printed, averaged over the threaded "
             "stretch: printed threads usually come out a little small, so the nearest standard size is given too)", ""]
    for t in found:
        lines.append("Thread %d: %s" % (t["index"], threads.describe(t, sh)))
    txt = base + "_threads.txt"
    try:
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        rep.notes.append("%d thread(s) found; listed in %s" % (len(found), os.path.basename(txt)))
    except OSError as e:
        job.log("Could not write %s: %s" % (txt, e))
    if thr_mode == "cylinder" and layers_route:
        rep.notes.append("Threaded stretches were replaced by plain cylinders in the STEP (outside threads at the major "
                         "diameter, holes at the minor diameter) so a CAD thread tool can be put on them; the STL keeps "
                         "the printed threads.")
    ok, msg = stepper.mark_threads(job.out, found, sh, "%s (Unslice): %s" % (
        os.path.splitext(os.path.basename(job.src))[0], "; ".join(threads.short_name(t) for t in found)), log=job.log)
    if ok:
        rep.notes.append("Each thread is marked in the STEP as a named construction body: major and minor circles at "
                         "both ends and the axis line.")
    else:
        job.log("Threads were not marked in the STEP (%s); the part is unchanged" % msg)


def _run_stl_only(job, p, prep, rep, stl_out, thr_mode):
    """G-code -> STL and nothing else: the mesh route, the extra bodies as STLs, threads listed (not marked)."""
    from . import bodies, rebuild, slabs
    job.log("STL only: no STEP will be made (pick a STEP route for that); this is the fast route for organic parts")
    rep = rebuild.build_mesh(prep, stl_out, log=job.log, progress=lambda f: job.progress(0.3 + 0.6 * f))
    if not rep.watertight:
        job.log("WARNING: the rebuilt mesh is not closed")
    base = extras_base(job)
    try:
        extra = bodies.build(prep, base, rep.shift, job.log, support=bool(p.get("export_support")), step=False)
    except Exception as e:                       # the extra bodies must never spoil the part
        job.log("Extra bodies skipped: %s" % e)
        extra = []
    for name, what, stl_p, _ in extra:
        rep.notes.append("Extra body '%s' (%s) saved beside the part: %s" % (name, what, os.path.basename(stl_p)))
    if thr_mode != "off":
        from . import threads
        gs = [slabs.layer_geometry(L, grid=None if rep.method == "walls" else prep.grid) for L in prep.layers]
        found = threads.detect(prep.layers, gs, log=job.log)
        if found:
            sh = rep.shift or (0.0, 0.0, 0.0)
            txt = base + "_threads.txt"
            try:
                with open(txt, "w", encoding="utf-8") as fh:
                    fh.write("Threads found by Unslice %s in %s (coordinates as in the STL)\n\n" % (
                        __version__, os.path.basename(job.src)))
                    fh.write("\n".join("Thread %d: %s" % (t["index"], threads.describe(t, sh)) for t in found) + "\n")
                rep.notes.append("%d thread(s) found; listed in %s" % (len(found), os.path.basename(txt)))
            except OSError as e:
                job.log("Could not write %s: %s" % (txt, e))
    rep.route = "stl"
    rep.stl = stl_out
    job.log("The STL is saved as %s (%d triangles, %s, %.1f s in all)" % (
        stl_out, rep.triangles, "closed" if rep.watertight else "NOT closed", time.time() - prep.t0))
    job.progress(1.0)
    return rep


def run(job):
    from tostep.core.job import UserError
    from . import bodies, compensation, readers, rebuild, slabs, stepper
    p = job.params
    task = task_of(p, job.out)
    resolve_out(job)
    if task == "bodies":                          # 0.3.2: the modes that used to be plug-ins of their own
        from . import plate
        return plate.run_list(job)
    if task in ("cnc", "laser"):
        from . import cnc, laser
        return (cnc if task == "cnc" else laser).run(job)
    job.log("Unslice %s (built %s) — WORK IN PROGRESS" % (__version__, __build_date__))
    if p.get("no_step") and not p.get("stl_only"):
        job.log("No STEP engine here (the Twoo STEP CAD Toolbox is not installed beside this copy), so this makes "
                "the STL only. Run Unslice inside the toolbox, or put the toolbox beside it, for a STEP.")
    stl_only = task == "stl"
    # STL only (0.2.9): the result is the STL itself; no layers attempt, no STEP fitting, which is where nearly all
    # the time goes on an organic part (a 63 mm blob: 6 s for the mesh against tens of minutes for a STEP)
    stl_out = job.out if stl_only else (p.get("stl_out") or extras_base(job) + ".stl")
    opts = _opts(p)
    warn = ""
    if not job.src.lower().endswith((".3mf", ".ufp", ".bgcode")):      # 0.3.0: a laser or CNC file in printer mode?
        try:
            from . import machine
            lines, _w = readers.open_lines(job.src, 0)
            warn = machine.mismatch_warning(machine.guess(lines, limit=50_000), "print")
            if warn:
                job.log(warn)
        except Exception:  # noqa  (only a hint; the real reading follows)
            warn = ""
    try:
        prep = rebuild.prepare(job.src, opts, log=job.log, progress=lambda f: job.progress(0.3 * f))
    except readers.ReadError as e:
        raise UserError(str(e))
    except ValueError as e:
        raise UserError("Nothing could be rebuilt: %s.%s" % (e, " " + warn if warn else ""))
    rep = prep.rep
    mode = p.get("step") or "auto"
    step_p = lambda f: job.progress(0.6 + 0.4 * f)  # noqa: E731
    thr_mode = p.get("threads") or "mark"
    found = None                                    # threads.py: filled in while the layers are planned

    def thread_hook(ls, gs):
        nonlocal found
        from . import threads
        found = threads.detect(ls, gs, log=job.log) if thr_mode != "off" else []
        if found and thr_mode == "cylinder":
            return threads.as_cylinders(gs, found, log=job.log)
        return gs
    done = False
    stl_done = False
    if stl_only:
        return _run_stl_only(job, p, prep, rep, stl_out, thr_mode)
    if mode in ("auto", "layers"):
        walls = rep.method == "walls"
        if not walls:
            job.log("Layers route: the G-code has no labels, so each layer's outline is traced from the drawn area")
        comp, comp_text = compensation.offsets(rep.settings) if p.get("undo_compensation", True) else (None, "")
        if comp:
            job.log("The file records size compensation (%s): undone, so the part comes back at the size it was "
                    "designed" % comp_text)
        plan = slabs.plan(prep.layers, tol=float(p.get("slab_tol") or 0.05),
                          max_slabs=int(p.get("max_slabs") or 60), log=job.log,
                          grid=None if walls else prep.grid, comp=comp,
                          loft_tol=float(os.environ.get("UNSLICE_LOFT_TOL") or (0.004 if p.get("engraving") in ("fill", "cut") else 0.02)),
                          fill=float(p.get("engraving_depth") or 1.2) if p.get("engraving") in ("fill", "cut", "recognise") else None,
                          recognise=0.3 if p.get("engraving") == "recognise" else None,
                          adjust=thread_hook)
        if plan:
            shift = _shift(plan, prep, opts)
            extra = {}
            if p.get("engraving") in ("fill", "cut"):
                extra["ruled_first"] = True
            if p.get("engraving") == "cut":
                from . import engrave
                from shapely import affinity
                cuts, _level = engrave.trace(prep.layers, comp, float(p.get("engraving_depth") or 1.2), shift,
                                             log=job.log)
                extra["cuts"] = cuts
                extra["check_layers"] = []           # the filled layers, to judge the carved part against
                for i, L in enumerate(prep.layers):
                    g = slabs.layer_geometry(L, grid=None if walls else prep.grid)
                    if g is None:
                        continue
                    if comp:
                        g = compensation.undo(g, *comp(i == 0))
                    g = slabs.fill_engraving(g, float(p.get("engraving_depth") or 1.2))[0]   # the smooth shape;
                    extra["check_layers"].append({"kind": "extrude", "z0": float(L.z - L.h) + shift[2],
                                                  "h": float(L.h),
                                                  "wkt": affinity.translate(g, shift[0], shift[1]).wkt})
            hmax = max(L.h for L in prep.layers)
            if mode == "auto":
                extra["stack_budget_s"] = 240     # organic parts: don't spend ages stacking slices; mesh route instead
            if p.get("engraving") == "recognise":
                # a feature cut across a sloped face differs from the slicer's mid-layer sample by up to a layer in
                # height, which on a nearly level edge reads as a large sideways distance: three layer heights there;
                # lofts are still held to two
                extra["loft_dev"] = max(0.4, 2.0 * hmax)
            ok, msg = stepper.convert_layers(slabs.to_json(plan, shift), None, job.out, tol=0.02,
                                             max_dev=max(0.6 if p.get("engraving") == "recognise" else 0.4,
                                                         (3.0 if p.get("engraving") == "recognise" else 2.0) * hmax),
                                             log=job.log, progress=step_p, stl_out=stl_out, extra=extra)
            if ok:
                done = True
                rep.step_summary = msg
                rep.shift = shift
                if comp:
                    rep.notes.append("Slicer size compensation (%s) was undone." % comp_text)
                if p.get("engraving") == "fill":
                    rep.notes.append("Engraving and small notches were filled in the STEP (smooth surfaces); the STL "
                                     "keeps them as printed.")
                if p.get("engraving") == "cut":
                    rep.notes.append("Engraving was cut back into the smooth STEP as one tangent extrude-cut per numeral "
                                     "(flat floor, one depth each); engraving on level faces stays filled.")
                f = stepper.LAST_FACTS
                if f.get("stl_ok"):
                    stl_done = True
                    rep.stl, rep.triangles, rep.watertight = stl_out, int(f["stl_tris"]), True
                    rep.volume_mm3, rep.size_mm = float(f["stl_volume"]), tuple(f["stl_size"])
                    rep.layers, rep.grid_mm, rep.seconds = len(prep.layers), 0.0, time.time() - prep.t0
                    job.log("The STL was made from the STEP: %d triangles, exact sizes, no heavy mesh step needed"
                            % rep.triangles)
            else:
                job.log("Layers route did not work (%s); using the surface route" % msg)
                if "organic" in msg:
                    job.log("TIP: this looks like an organic part (figure, sculpt). A STEP of it can take a long time "
                            "on this computer; 'STL only (fast)' gives the STL in seconds.")
                if comp:
                    rep.notes.append("The file records size compensation (%s); the mesh route cannot undo it." % comp_text)
    if not stl_done:
        rep = rebuild.build_mesh(prep, stl_out, log=job.log, progress=lambda f: job.progress(0.3 + 0.3 * f))
        if not rep.watertight:
            job.log("WARNING: the rebuilt mesh is not closed; the STEP may fail or be faceted")
    if not done:
        surf = "faceted" if mode == "faceted" else "surface"
        if surf == "surface":                    # 0.3.0: say so before the long part starts, not an hour into it
            big = (rep.triangles or 0) > 150_000
            job.log("NOTE: the STL is already saved (%s). The STEP now goes through the toolbox's surface fitter%s. "
                    "You can cancel at any time and keep the STL; 'STL only (fast)' skips this step next time."
                    % (stl_out, ", which on an organic part this size can take an hour or more on a laptop (longer "
                       "on battery)" if big else ""))
            objs = [o for o in (rep.objects or []) if o]
            if len(objs) > 1:
                job.log("TIP: this plate holds %d objects (%s%s). For a STEP, rebuild them one at a time with 'Only "
                        "objects named' set to one of those names: each is quicker and cleaner, and a piece the "
                        "fitter cannot do costs that piece, not the whole plate."
                        % (len(objs), ", ".join(objs[:6]), " ..." if len(objs) > 6 else ""))
        try:
            rep.step_summary = stepper.convert(stl_out, job.out, mode=surf, engine=p.get("engine") or "classic",
                                               log=job.log, progress=step_p)
        except RuntimeError as e:
            raise UserError(str(e))
    base = extras_base(job)
    try:
        extra = bodies.build(prep, base, rep.shift, job.log, support=bool(p.get("export_support")))
    except Exception as e:                       # the extra bodies must never spoil the part
        job.log("Extra bodies skipped: %s" % e)
        extra = []
    for name, what, stl_p, step_p_ in extra:
        rep.notes.append("Extra body '%s' (%s) saved beside the part: %s%s" % (
            name, what, os.path.basename(stl_p), " and " + os.path.basename(step_p_) if step_p_ else ""))
    if found is None and thr_mode != "off":       # the layers were not planned (surface route chosen): look now
        from . import threads
        gs = []
        for k, L in enumerate(prep.layers):
            g = slabs.layer_geometry(L, grid=None if rep.method == "walls" else prep.grid)
            gs.append(g)
        found = threads.detect(prep.layers, gs, log=job.log)
    if found:
        _report_threads(job, rep, found, thr_mode, done)
    rep.step = job.out
    rep.layers_used = []
    rep.grid = None
    f = dict(stepper.LAST_FACTS)                    # for the toolbox's diagnostic panel and code
    rep.route = "layers" if f.get("route") == "layers" else (mode if mode in ("surface", "faceted") else "surface")
    rep.is_solid, rep.is_valid = bool(f.get("solid", True)), bool(f.get("valid", True))
    for mine, theirs in (("n_faces", "faces"), ("n_planes", "planes"), ("n_primitives", "round"), ("n_nurbs", "nurbs"),
                         ("n_faceted_regions", "faceted"), ("max_dev", "max_dev"), ("mean_dev", "mean_dev")):
        setattr(rep, mine, f.get(theirs))
    rep.n_input_tris = rep.triangles
    rep.mesh_volume = rep.volume_mm3 or None
    if f.get("dvol") is not None and rep.mesh_volume:
        rep.step_volume = rep.mesh_volume * (1 + f["dvol"] / 100.0)
    job.log("The STL is saved as %s" % stl_out)
    job.progress(1.0)
    return rep
