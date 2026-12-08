# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
rebuild — sliced file in, closed triangle mesh out. The plug-in's run() and the tests both come here.

    report = rebuild(src, stl_out, opts, log=print, progress=lambda f: None)

Steps: read the G-code (readers, gcode) -> pick the part's own lines, layer by layer (raster.select) ->
for every layer, the area it covered on a fine grid (raster.layer_mask) -> a surface through the stack of
layers (mtet), two layers at a time -> weld, optionally thin out the triangles (pyfqmr), check it is
closed, save the STL.

Each layer is a slab from the top of the layer below to its own top. The surface runs between layer
centres, so a sloping wall comes back as a slope, not as the printed staircase; flat tops and bottoms
come back flat at the heights they were printed at.
"""
from __future__ import annotations

import io
import math
import os
import time
from dataclasses import dataclass, field

import numpy as np

from . import gcode as G
from . import mtet
from . import raster
from . import readers
from .meshio import closed_check, signed_volume, write_stl  # noqa: F401  (also used from here)


@dataclass
class Report:
    ok: bool = True
    stl: str = ""
    step: str = ""
    slicer: str = ""
    layers: int = 0
    triangles: int = 0
    watertight: bool = False
    volume_mm3: float = 0.0
    size_mm: tuple = (0.0, 0.0, 0.0)
    grid_mm: float = 0.0
    method: str = ""
    objects: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    seconds: float = 0.0
    step_summary: str = ""
    layers_used: list = field(default_factory=list, repr=False)
    shift: tuple = (0.0, 0.0, 0.0)
    grid: object = field(default=None, repr=False)
    settings: dict = field(default_factory=dict, repr=False)
    object_defs: dict = field(default_factory=dict, repr=False)

    def summary(self):
        s = ("Rebuilt %d layers from %s: %d triangles, %s, %.1f x %.1f x %.1f mm, %.1f cm³"
             % (self.layers, self.slicer, self.triangles, "closed" if self.watertight else "NOT closed",
                self.size_mm[0], self.size_mm[1], self.size_mm[2], self.volume_mm3 / 1000.0))
        if self.step_summary:
            s += ". STEP: " + self.step_summary
        if self.notes:
            s += ". " + " ".join(self.notes)
        return s


# The surface is where a cell is LEVEL covered. A cell's coverage is a multiple of 1/16 (4 x 4 sub-pixels), so a
# level of exactly one half would put many vertices exactly on grid points, where two vertices of different
# edges coincide and the saved STL (which only knows positions) pinches. 1/64 below one half never lands
# on a sample, and moves the surface outward by at most 1/64 of a cell (0.003 mm on a 0.21 mm grid).
LEVEL = 0.5 - 1.0 / 64
BYTES_PER_TRI = 600


class Heartbeat:
    """A line every few seconds while a long step runs: where it is, how long so far, how long to go, memory."""

    def __init__(self, log, every=4.0):
        self.log, self.every = log, every
        self.t0 = time.time()
        self.last = 0.0
        self.step, self.start, self.prev = None, self.t0, 0

    def __call__(self, what, done, total):
        now = time.time()
        if what != self.step or done < self.prev:   # a new step: time it from here, not from the start of the job
            self.step, self.start = what, now
        self.prev = done
        if now - self.last < self.every and done < total:
            return
        self.last = now
        spent = now - self.t0
        mine = now - self.start
        left = mine / done * (total - done) if done and done >= 0.02 * total else None
        mem = ""
        try:
            import psutil
            mem = ", %d MB" % (psutil.Process().memory_info().rss // 2 ** 20)
        except Exception:  # noqa
            pass
        self.log("Still working: %s %d/%d, %s so far, %s%s" % (what, done, total, _t(spent),
                                                                "about %s left" % _t(left) if left is not None
                                                                else "estimating", mem))


def _t(s):
    return "%d s" % s if s < 90 else "%d min" % round(s / 60)


def _memory_budget():
    """Bytes we may use: half of what is free now, and never more than 1.2 GB (the 2 GB target of an old laptop,
    with room for Python and the libraries)."""
    if os.environ.get("UNSLICE_MEMORY_MB"):          # the browser page (0.3.3): WebAssembly has less room
        return float(os.environ["UNSLICE_MEMORY_MB"]) * 2 ** 20
    try:
        import psutil
        return min(0.5 * psutil.virtual_memory().available, 1.2 * 2 ** 30)
    except Exception:  # noqa
        return 1.2 * 2 ** 30


class Prep:
    """Everything known after reading the file and before any surface is made: the layers of the part, the grid
    the mesh route would use, the method, and the report so far. Cheap (seconds); the mesh and the STEP both start here."""

    def __init__(self, **kw):
        self.__dict__.update(kw)


def read_layers(src, opts, log=lambda s: None, progress=lambda f: None, rep=None, hb=None):
    """Read a sliced file and pick the moves the rebuild uses (support, skirt, other objects left out as the options
    say): (parsed, layers). Shared by prepare() and the body list (plate.py), so both see the same plate."""
    rep = rep if rep is not None else Report()
    lines, where = readers.open_lines(src, int(opts.get("plate") or 0), log)
    size = os.path.getsize(src)
    log("Reading %s (%s, %.1f MB)" % (os.path.basename(src), where, size / 2 ** 20))
    hb = hb or Heartbeat(log)
    est_lines = max(1, size // 22)                  # a G-code line is about 22 bytes on average
    parsed = G.parse(lines, filament_d=float(opts.get("filament") or 1.75), log=log,
                     heartbeat=lambda n: (hb("reading lines", min(n, est_lines), est_lines),
                                          progress(0.25 * min(1.0, n / est_lines))))
    rep.slicer = parsed.slicer
    st = parsed.stats
    log("Sliced by %s; %d lines, %d extrusion runs, %d heights%s%s" % (
        parsed.slicer, st["lines"], st["paths"], st["layers"],
        "; spiral (vase) mode" if st["spiral"] else "",
        "; moves are labelled (walls, infill, support ...)" if parsed.types_present
        else "; moves carry NO labels, so the part's inside is guessed"))
    if parsed.objects:
        log("Objects on the plate: " + ", ".join(parsed.objects))
        rep.objects = list(parsed.objects)
    if not parsed.layers:
        raise ValueError("no extrusion moves were found in this file")
    layers = raster.select(parsed, opts, log)
    if not layers:
        raise ValueError("no extrusion of the part itself was found (only support, skirt or start code?)")
    layers = _inside_objects(layers, parsed.object_defs, log)
    return parsed, layers


def prepare(src, opts, log=lambda s: None, progress=lambda f: None):
    t0 = time.time()
    rep = Report()
    hb = Heartbeat(log)
    parsed, layers = read_layers(src, opts, log, progress, rep, hb)
    if opts.get("skip_bodies"):                     # 0.3.1: bodies unticked on the tab, before anything is rebuilt
        from . import plate
        layers = plate.apply(layers, opts["skip_bodies"], opts.get("skip_bodies_of") or None, log)
        rep.notes.append("Bodies left out before rebuilding: %s" % opts["skip_bodies"])
    method = opts.get("method") or "auto"
    if method == "auto":
        method = "walls" if parsed.types_present else "everything"
    rep.method = method
    if method == "everything" and parsed.types_present is False:
        rep.notes.append("The file had no move labels: the part's inside was guessed (holes under %.0f mm² filled)."
                         % float(opts.get("fill_holes") or 50))
    budget = _memory_budget()
    # Peak memory per triangle of the full surface, measured on a 120 x 80 x 40 mm block (see docs/RESEARCH.md §7):
    # BYTES_PER_TRI below. The grid is chosen so the surface stays inside the budget.
    max_tris = int(max(300_000, min(3_000_000, budget / BYTES_PER_TRI)))
    log("Memory budget %d MB: up to %.1f million triangles before thinning" % (budget // 2 ** 20, max_tris / 1e6))
    grid = raster.choose_grid(layers, float(opts.get("resolution") or 0), max_tris=max_tris, log=log)
    rep.grid_mm = grid.px
    rep.grid = grid
    rep.settings = dict(parsed.settings)
    rep.object_defs = dict(parsed.object_defs)
    rep.layers = len(layers)
    return Prep(t0=t0, rep=rep, parsed=parsed, layers=layers, method=method, grid=grid, opts=opts, hb=hb)


def _inside_objects(layers, defs, log):
    """Klipper's object list gives each part's outline before any move: lines drawn outside every outline (and
    belonging to no object) are purge and prime lines, not the part. Nothing changes without such a list."""
    polys = []
    for d in defs.values():
        if len(d.get("polygon") or []) >= 3:
            from shapely.geometry import Polygon
            polys.append(Polygon(d["polygon"]).buffer(2.0))
    if not polys:
        return layers
    from shapely.geometry import box
    from shapely.ops import unary_union
    area = unary_union(polys)
    out, dropped = [], 0
    for L in layers:
        keep = []
        for p in L.paths:
            if p.obj:
                keep.append(p)
                continue
            if area.contains(box(min(p.xy[0::2]), min(p.xy[1::2]), max(p.xy[0::2]), max(p.xy[1::2]))):
                keep.append(p)
            else:
                dropped += 1
        if keep:
            out.append(G.Layer(L.z, L.h, keep) if len(keep) != len(L.paths) else L)
    if dropped:
        log("The object list of the file says where the parts are: %d line(s) outside every part were left out" % dropped)
    return out or layers


def rebuild(src, stl_out, opts, log=lambda s: None, progress=lambda f: None):
    return build_mesh(prepare(src, opts, log, progress), stl_out, log, progress)


def build_mesh(prep, stl_out, log=lambda s: None, progress=lambda f: None):
    t0, rep, parsed, layers, method, grid, opts, hb = (prep.t0, prep.rep, prep.parsed, prep.layers, prep.method,
                                                       prep.grid, prep.opts, prep.hb)
    # one surface per labelled object, so objects printed one at a time (each with its own layers) stay whole
    groups = _groups(layers, parsed, opts)
    verts_all, faces_all, open_layers, guessed, dropped = [], [], 0, 0, 0
    total = sum(len(g) for _, g in groups)
    done = 0
    for name, gl in groups:
        if name:
            log("Object %s: %d layers" % (name, len(gl)))
        surf = mtet.Surface(grid.xs(), grid.ys())
        outside = np.full((grid.ny, grid.nx), 0.5, np.float32)
        state = {"k": 0, "z": None, "f": outside, "top": None, "skipped": False}

        def emit(L, cov):
            if not (cov > LEVEL).any():              # nothing left in this layer (it was only a purge line ...)
                state["skipped"] = True
                return
            h = L.h if state["top"] is None or not state["skipped"] else max(0.02, L.z - state["top"])
            z = L.z - h / 2
            if state["z"] is None:
                state["z"] = z - h                   # the slice below the bed: outside everywhere
            f = LEVEL - cov
            surf.slab(state["k"], state["z"], state["f"], z, f)
            state.update(k=state["k"] + 1, z=z, f=f, top=L.z, skipped=False, h=h)

        windowed = method == "everything" and not opts.get("keep_islands")   # support/skirt bodies keep islands
        window = []                                  # 'everything' mode looks two layers up and down
        for i, L in enumerate(gl):
            mask, ox, oy, note = raster.layer_mask(L, grid, method, float(opts.get("fill_holes") or 50))
            open_layers += note == "open"
            guessed += note == "guessed"
            cov = raster.coverage(mask, grid, ox, oy)
            del mask
            if windowed:
                window.append((L, cov))
                if len(window) >= 3:
                    j = len(window) - 3                  # finish the layer two below this one
                    Lj, cj = window[j]
                    nb = [c for q, (_, c) in enumerate(window) if q != j and abs(q - j) <= 2]
                    cj, gone = raster.drop_isolated(cj, nb)
                    dropped += gone
                    emit(Lj, cj)
                    if j >= 2:
                        window.pop(0)
            else:
                emit(L, cov)
            done += 1
            hb("layer", done, total)
            progress(0.25 + 0.5 * done / total)
        if windowed:                                 # the last layers of the window
            start = max(0, len(window) - 2) if len(gl) >= 3 else 0
            for j in range(start, len(window)):
                Lj, cj = window[j]
                nb = [c for q, (_, c) in enumerate(window) if q != j and abs(q - j) <= 2]
                if nb:
                    cj, gone = raster.drop_isolated(cj, nb)
                    dropped += gone
                emit(Lj, cj)
        if state["z"] is None:
            continue
        surf.slab(state["k"], state["z"], state["f"], state["z"] + state["h"], outside)
        v, f_ = surf.mesh()
        log("Surface: %d triangles before thinning" % len(f_))
        base = sum(len(x) for x in verts_all)
        verts_all.append(v)
        faces_all.append(f_ + base)
    if dropped:
        rep.notes.append("%d island(s) that no layer above or below touched were dropped as skirt or purge lines." % dropped)
    if open_layers:
        rep.notes.append("%d layer(s) had no closed outer wall and may be hollow there." % open_layers)
    verts = np.concatenate(verts_all)
    faces = np.concatenate(faces_all)
    if not len(faces):
        raise ValueError("the rebuilt surface is empty (are the lines too thin for the grid? try a finer resolution)")
    progress(0.8)
    target = int(opts.get("faces") or 0)
    full_closed = closed_check(verts, faces)
    if target and len(faces) > target:
        log("Thinning %d triangles to about %d: this step is silent until it ends (about %d s here, a few times "
            "that on an old laptop)" % (len(faces), target, 2 + len(faces) / 60_000))
        verts, faces = _thin(verts, faces, target, full_closed, log)
    rep.layers_used = layers                  # kept for the layers STEP route (not part of the summary)
    rep.shift = (0.0, 0.0, 0.0)
    if opts.get("shift") is not None:         # a body next to the part: moved exactly as the part was
        shift = np.array(opts["shift"], float)
        verts = verts + shift
        rep.shift = tuple(float(x) for x in shift)
    elif opts.get("recenter", True):
        lo, hi = verts.min(0), verts.max(0)
        shift = np.array([-(lo[0] + hi[0]) / 2, -(lo[1] + hi[1]) / 2, -(layers[0].z - layers[0].h)])
        verts = verts + shift
        rep.shift = tuple(float(x) for x in shift)
        log("Moved the part to the origin (centre of its footprint at X0 Y0, bottom at Z0); "
            "on the bed its centre was at X%.2f Y%.2f" % (-shift[0], -shift[1]))
    rep.layers = total
    rep.triangles = int(len(faces))
    rep.watertight = closed_check(verts, faces)
    rep.volume_mm3 = abs(signed_volume(verts, faces)) if rep.watertight else 0.0
    rep.size_mm = tuple(float(x) for x in (verts.max(0) - verts.min(0)))
    os.makedirs(os.path.dirname(os.path.abspath(stl_out)) or ".", exist_ok=True)
    write_stl(stl_out, verts, faces)
    rep.stl = stl_out
    rep.seconds = time.time() - t0
    log("Saved the mesh: %s (%d triangles, %s)" % (stl_out, rep.triangles,
                                                   "closed" if rep.watertight else "NOT closed: check it"))
    progress(0.85)
    return rep


def _groups(layers, parsed, opts):
    names = {p.obj for L in layers for p in L.paths}
    if "" in names and len(names) > 2:              # a few lines outside every object (a wipe, a prime line)
        n_un = sum(1 for L in layers for p in L.paths if not p.obj)
        n_all = sum(len(L.paths) for L in layers)
        if n_un < 0.05 * n_all:
            for L in layers:
                L.paths = [p for p in L.paths if p.obj]
            names.discard("")
    if (opts.get("objects", "separate") != "together" and len(names) > 1 and "" not in names):
        out = []
        for nm in sorted(names):
            gl = []
            for L in layers:
                ps = [p for p in L.paths if p.obj == nm]
                if ps:
                    gl.append(G.Layer(L.z, L.h, ps))
            prev = None
            for L in gl:                       # this object's own layer heights
                lh = [p.label_h for p in L.paths if p.label_h > 0]
                if prev is not None:
                    h = L.z - prev
                    L.h = min(max(min(h, max(lh) if lh else h), 0.02), 2.0)
                prev = L.z
            out.append((nm, gl))
        return out
    return [("", layers)]


def _no_duplicates(f):
    """Both copies of any face pyfqmr left twice (a collapsed sliver): they cancel out."""
    srt = np.sort(f, axis=1)
    _u, inv, cnt = np.unique(srt, axis=0, return_inverse=True, return_counts=True)
    return f[cnt[inv.ravel()] == 1]


def _weld32(v, f):
    """Join vertices that an STL would join (the same position in single precision), then drop the faces that
    collapse and any face left twice. pyfqmr sometimes moves two vertices onto one spot."""
    v32 = v.astype(np.float32)
    u, inv = np.unique(v32, axis=0, return_inverse=True)
    f2 = inv.ravel()[f]
    ok = (f2[:, 0] != f2[:, 1]) & (f2[:, 1] != f2[:, 2]) & (f2[:, 0] != f2[:, 2])
    return u.astype(np.float64), _no_duplicates(f2[ok])


def _open_edges(v, f):
    """'N open edges, M edges shared by more than two triangles' of a mesh, for the log."""
    try:
        e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
        _u, c = np.unique(e, axis=0, return_counts=True)
        return "%d open edge(s), %d edge(s) shared by more than two triangles" % (int((c == 1).sum()),
                                                                               int((c > 2).sum()))
    except MemoryError:
        return "not closed"


def _thin(v, f, target, was_closed, log):
    """Fewer triangles, same shape (pyfqmr, quadric error): first a pass that only removes triangles from flat
    and evenly curved areas, then, if still above `target`, a plain reduction. The smallest result that is still
    closed as an STL is kept; otherwise the full mesh is. (Vertices are never merged by position before thinning:
    that is what pinched the surface in the first tries.)"""
    try:
        import pyfqmr
    except ImportError:
        log("pyfqmr is missing: the mesh is kept at full density")
        return v, f
    n0 = len(f)
    cv, cf = np.asarray(v, np.float64), np.asarray(f, np.int32)
    tries = []

    def reduce(av, af, lossless, goal=0):
        s = pyfqmr.Simplify()
        s.setMesh(av, af)
        if lossless:
            s.simplify_mesh_lossless(epsilon=1e-4, verbose=0)
        else:
            s.simplify_mesh(target_count=int(goal), aggressiveness=5, preserve_border=True, verbose=0)
        rv, rf, _n = s.getMesh()
        del s
        rf = _no_duplicates(np.asarray(rf, np.int64)).astype(np.int32)
        return _weld32(np.asarray(rv, np.float64), np.asarray(rf, np.int64))
    lv, lf = reduce(cv, cf, True)
    tries.append((lv, lf))
    # 0.3.0: a plain reduction to the target that opens the surface used to fall straight back to the lossless pass
    # (seen on a whole Bambu plate of jewellery: 1,883,400 -> 1,023,720 when 100,000 was asked). Now the target is
    # doubled until a reduction stays closed (at most four tries), and the log says why each one was refused.
    goal = int(target)
    for _k in range(4):
        if len(lf) <= goal:
            break
        tv, tf = reduce(lv.astype(np.float64), lf.astype(np.int32), False, goal)
        if not was_closed or closed_check(tv, tf):
            tries.append((tv, tf))
            break
        log("  reducing to %d triangles opened the surface (%s); trying %d" % (goal, _open_edges(tv, tf), goal * 2))
        goal *= 2
    for tv, tf in reversed(tries):                    # the smallest first
        if was_closed and not closed_check(tv, tf):
            continue
        moved = ""
        if n0 <= 1_500_000:                           # how far did the surface move? (skipped on huge meshes: memory)
            try:
                import trimesh
                full = trimesh.Trimesh(v, f, process=False)
                thin = trimesh.Trimesh(tv, tf, process=False)
                pts, _ = trimesh.sample.sample_surface(full, 4000, seed=1)
                _, d, _ = trimesh.proximity.closest_point(thin, pts)
                moved = " (the surface moved %.3f mm at most)" % float(d.max())
            except Exception:  # noqa
                pass
        log("Thinned to %d triangles (from %d)%s" % (len(tf), n0, moved))
        return tv, tf
    log("Thinning would have opened the surface, so the full-density mesh is kept (%d triangles)" % n0)
    return v, f
