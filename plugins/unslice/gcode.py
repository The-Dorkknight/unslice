# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
gcode — read the moves of a sliced file back into extrusion paths, sorted by layer and by what they are.

    paths = parse(lines, log=..., heartbeat=...)
    paths.layers            -> [Layer(z, h, paths=[Path(...)])] bottom to top
    paths.types_present     -> True when the slicer labelled its moves (outer wall, infill, support ...)

A Path is one unbroken run of extruding moves: its points (x, y), the layer height it was printed at,
its line width (from the slicer's comment, or worked out from how much filament it used), what it is
(see CATEGORIES) and which object it belongs to.

What is understood
  * G0/G1 moves; G2/G3 arcs (I/J centre form and R form; arc fitting in Orca, Bambu, ArcWelder);
  * G90/G91 absolute/relative, M82/M83 extruder mode, G92 resets, G20/G21 inches/mm, M200 volumetric;
  * G-code with or without spaces ("G1X10Y5E.3", as MeatPack's no-space mode writes it);
  * the labels of Cura (;TYPE:, ;LAYER:, ;MESH:), PrusaSlicer and OrcaSlicer (;TYPE:, ;WIDTH:, ;HEIGHT:,
    ;LAYER_CHANGE, ; printing object), Bambu Studio (; FEATURE:, ; LINE_WIDTH:, ; LAYER_HEIGHT:,
    ; CHANGE_LAYER), Simplify3D ("; feature outer perimeter"), Klipper EXCLUDE_OBJECT_START and M486.

What it does not do: it does not simulate the printer (acceleration, pressure advance, ooze). Firmware
retraction (G10/G11) moves no filament as far as this reader is concerned, which is right for shape.
"""
from __future__ import annotations

import math
import re
from array import array
from dataclasses import dataclass, field

# what a run of extrusion is, in our own words
OUTER, WALL, INFILL, SUPPORT, SKIRT, TOWER, IGNORE, UNKNOWN = (
    "outer", "wall", "infill", "support", "skirt", "tower", "ignore", "unknown")
MODEL = (OUTER, WALL, INFILL)


def classify(label):
    """A slicer's label (any slicer) -> one of our categories."""
    t = (label or "").strip().lower().replace("_", " ").replace("-", " ")
    if not t:
        return UNKNOWN
    if "support" in t or "raft" in t:
        return SUPPORT
    if "skirt" in t or "brim" in t or "purge" in t or "prime line" in t:
        return SKIRT
    if "tower" in t or "wipe" in t or "prime" in t or "flush" in t:
        return TOWER
    if t in ("custom", "none", "travel", "retract", "unretract", "move", "noise") or "custom" in t:
        return IGNORE
    if ("outer" in t or "external" in t) and ("wall" in t or "perimeter" in t or "shell" in t):
        return OUTER
    if t in ("wall outer",):
        return OUTER
    if "wall" in t or "perimeter" in t or "shell" in t or "overhang" in t:
        return WALL
    if any(k in t for k in ("fill", "skin", "top", "bottom", "bridge", "gap", "solid", "ironing", "surface",
                            "dense", "sparse", "infill")):
        return INFILL
    return UNKNOWN


@dataclass
class Path:
    xy: array                    # x0 y0 x1 y1 ... (float32)
    z: float
    cat: str
    obj: str
    width: float                 # from a comment; 0 = work it out from the filament used
    e: float                     # filament used, mm of filament (or mm³ in volumetric mode)
    length: float
    label_h: float = 0.0         # layer height from a comment, 0 if none
    marker: int = 0              # how many layer-change comments came before it (0: none yet)

    def points(self):
        import numpy as np
        return np.frombuffer(self.xy, dtype=np.float32).reshape(-1, 2).astype(np.float64)

    @property
    def closed_gap(self):
        n = len(self.xy)
        if n < 6:
            return float("inf")
        return math.hypot(self.xy[0] - self.xy[n - 2], self.xy[1] - self.xy[n - 1])


@dataclass
class Layer:
    z: float
    h: float
    paths: list = field(default_factory=list)


@dataclass
class Parsed:
    layers: list
    types_present: bool
    objects: list
    slicer: str
    filament_d: float
    stats: dict
    settings: dict = field(default_factory=dict)       # slicer settings written into the file (see SETTING_KEYS)
    object_defs: dict = field(default_factory=dict)    # Klipper EXCLUDE_OBJECT_DEFINE: name -> {"center", "polygon"}


# Settings read back from the comments a slicer writes at the end of its file ("; key = value"); Cura's
# ";SETTING_3 {...}" blob is read separately (compensation.py).
SETTING_KEYS = ("xy_size_compensation", "elefant_foot_compensation", "elephant_foot_compensation",
                "xy_hole_compensation", "xy_contour_compensation")

_WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)?")


def _words(code):
    """{letter: number} of one G-code line (upper case, comment removed). Most slicers put spaces between words,
    so that is tried first (1.6 times faster on a 290,000-line file); MeatPack's no-space G-code takes the regex."""
    if " " in code:
        out = {}
        try:
            for w in code.split():
                k = w[0]
                if k not in out:
                    out[k] = float(w[1:]) if len(w) > 1 else None
            return out
        except ValueError:
            pass
    out = {}
    for m in _WORD.finditer(code):
        k = m.group(1).upper()
        if k in out:                     # 'G1 X1 G1' etc: keep the first
            continue
        v = m.group(2)
        out[k] = float(v) if v not in (None, "") else None
    return out


_SLICERS = (("prusaslicer", "PrusaSlicer"), ("superslicer", "SuperSlicer"), ("orcaslicer", "OrcaSlicer"),
            ("bambustudio", "Bambu Studio"), ("bambu studio", "Bambu Studio"), ("cura", "Cura"),
            ("simplify3d", "Simplify3D"), ("ideamaker", "ideaMaker"), ("kisslicer", "KISSlicer"),
            ("slic3r", "Slic3r"), ("crealityprint", "Creality Print"), ("flashprint", "FlashPrint"))


def parse(lines, filament_d=1.75, log=lambda s: None, heartbeat=lambda n: None, arc_mm=0.2):
    """Read G-code lines into layers of extrusion paths. `heartbeat(lines_read)` is called now and then."""
    absolute, e_abs, inch, volumetric = True, True, False, False
    x = y = z = 0.0
    e = 0.0
    label, cat, obj = "", UNKNOWN, ""
    width_c, height_c = 0.0, 0.0
    slicer = ""
    fil_d = 0.0
    objects = []
    paths = []
    cur = None                        # the path being drawn
    typed = untyped = 0
    n = 0
    spiral_moves = moves = 0
    marker = 0                         # layer-change comments seen (for spiral/vase prints)
    settings = {}
    cura_blob = []
    object_defs = {}
    marker_z = {}

    def end():
        nonlocal cur
        if cur is not None and len(cur.xy) >= 4 and cur.length > 1e-6:
            paths.append(cur)
        cur = None

    for raw in lines:
        n += 1
        if (n & 0x3FFFF) == 0:
            heartbeat(n)
        s = raw.strip()
        if not s:
            continue
        comment = ""
        if ";" in s:
            s, _, comment = s.partition(";")
            s = s.strip()
            c = comment.strip()
            cl = c.lower()
            if c:
                if "=" in c and cl.split("=", 1)[0].strip() in SETTING_KEYS:
                    try:
                        settings[cl.split("=", 1)[0].strip()] = float(c.split("=", 1)[1].strip().rstrip("%"))
                    except ValueError:
                        pass
                elif cl.startswith("setting_") and " " in c:         # Cura: the changed settings, in pieces
                    cura_blob.append(c.split(" ", 1)[1])
                elif cl.startswith("type:") or cl.startswith("feature:"):
                    end()
                    label = c.split(":", 1)[1].strip()
                    cat = classify(label)
                elif cl.startswith("feature "):                     # Simplify3D
                    end()
                    label = c[8:].strip()
                    cat = classify(label)
                elif cl.startswith("width:") or cl.startswith("line_width:"):
                    try:
                        width_c = float(c.split(":", 1)[1])
                    except ValueError:
                        pass
                elif cl.startswith("height:") or cl.startswith("layer_height:"):
                    try:
                        height_c = float(c.split(":", 1)[1])
                    except ValueError:
                        pass
                elif cl.startswith(("layer:", "layer_change", "change_layer")) or re.match(r"^layer \d+", cl):
                    end()
                    marker += 1
                elif cl.startswith("mesh:"):                        # Cura's object name
                    end()
                    obj = c[5:].strip()
                    if obj.upper() == "NONMESH":
                        obj = ""
                    elif obj not in objects:
                        objects.append(obj)
                elif cl.startswith("start printing object"):        # Bambu Studio: "..., unique label id: 15"
                    end()
                    m_id = re.search(r"label id\s*:\s*(\d+)", cl)
                    obj = ("label %s" % m_id.group(1)) if m_id else c.split(",", 1)[-1].strip()
                    if obj and obj not in objects:
                        objects.append(obj)
                elif cl.startswith("printing object"):              # Prusa / Orca / Bambu
                    end()
                    obj = c[15:].strip().strip(":").strip()
                    if obj and obj not in objects:
                        objects.append(obj)
                elif cl.startswith("stop printing object"):
                    end()
                    obj = ""
                elif ("filament_diameter" in cl or "filament diameter" in cl) and not fil_d:
                    m = re.search(r"([\d.]+)", c.split("=", 1)[-1].split(":", 1)[-1])
                    if m:
                        try:
                            fil_d = float(m.group(1))
                        except ValueError:
                            pass
                elif not slicer and n < 400:
                    for key, nice in _SLICERS:
                        if key in cl.replace(" ", "") or key in cl:
                            slicer = nice
                            break
            if not s:
                continue
        su = s.upper()
        if su.startswith("EXCLUDE_OBJECT_DEFINE"):
            _define(s, object_defs)
            continue
        if su.startswith("EXCLUDE_OBJECT_START"):
            end()
            m = re.search(r"NAME=(\S+)", s, re.I)
            obj = m.group(1).strip("'\"") if m else ""
            if obj and obj not in objects:
                objects.append(obj)
            continue
        if su.startswith("EXCLUDE_OBJECT_END"):
            end()
            obj = ""
            continue
        if su[0] not in "GMT":
            continue
        w = _words(su)
        g = w.get("G")
        if g is not None:
            gi = int(g)
            if gi in (0, 1, 2, 3):
                k = 25.4 if inch else 1.0
                nx_ = w.get("X"); ny_ = w.get("Y"); nz_ = w.get("Z"); ne_ = w.get("E")
                if absolute:
                    tx = nx_ * k if nx_ is not None else x
                    ty = ny_ * k if ny_ is not None else y
                    tz = nz_ * k if nz_ is not None else z
                else:
                    tx = x + (nx_ or 0.0) * k
                    ty = y + (ny_ or 0.0) * k
                    tz = z + (nz_ or 0.0) * k
                de = 0.0
                if ne_ is not None:
                    ev = ne_ * (k if not volumetric else k ** 3)
                    if _rel_e(absolute, e_abs):
                        de = ev
                        e += ev
                    else:
                        de = ev - e
                        e = ev
                dist = math.hypot(tx - x, ty - y)
                if de > 1e-7 and dist > 1e-6:
                    moves += 1
                    if abs(tz - z) > 1e-6:
                        spiral_moves += 1
                    pts = [(tx, ty)]
                    if gi in (2, 3):
                        pts = _arc(x, y, tx, ty, w, gi == 2, k, arc_mm)
                        dist = _poly_len(x, y, pts)
                    if (cur is None or cur.cat != cat or cur.obj != obj
                            or (width_c and abs(cur.width - width_c) > 1e-6)
                            or abs(cur.xy[-2] - x) > 1e-4 or abs(cur.xy[-1] - y) > 1e-4):
                        end()
                        cur = Path(array("f", (x, y)), tz, cat, obj, width_c, 0.0, 0.0, height_c, marker)
                        if cat == UNKNOWN:
                            untyped += 1
                        else:
                            typed += 1
                    for px, py in pts:
                        cur.xy.append(px)
                        cur.xy.append(py)
                    cur.e += de
                    cur.length += dist
                    cur.z = max(cur.z, tz)                      # a scarf seam climbs inside a path; its top is the layer
                    cur.zlen = getattr(cur, "zlen", {})
                    cur.zlen[round(tz, 3)] = cur.zlen.get(round(tz, 3), 0.0) + dist
                    marker_z[marker] = max(marker_z.get(marker, tz), tz)
                    cur.label_h = height_c
                else:
                    if cur is not None and (dist > 1e-6 or abs(tz - z) > 1e-6):
                        end()
                x, y, z = tx, ty, tz
            elif gi == 90:
                absolute = True
            elif gi == 91:
                absolute = False
            elif gi == 92:
                if "E" in w and w["E"] is not None:
                    e = w["E"]
                k = 25.4 if inch else 1.0
                if w.get("X") is not None:
                    x = w["X"] * k
                if w.get("Y") is not None:
                    y = w["Y"] * k
                if w.get("Z") is not None:
                    z = w["Z"] * k
                if not w.keys() - {"G"}:
                    e = 0.0
            elif gi == 20:
                inch = True
            elif gi == 21:
                inch = False
            continue
        mcode = w.get("M")
        if mcode is not None:
            mi = int(mcode)
            if mi == 82:
                e_abs = True
            elif mi == 83:
                e_abs = False
            elif mi == 200:
                d = w.get("D")
                volumetric = bool(d) and d > 0
                if d:
                    fil_d = fil_d or d
            elif mi == 486:
                a = re.search(r"A(.+)$", s[4:].strip())
                if a and not s[4:].strip().upper().startswith("S"):
                    nm = a.group(1).strip()
                    if nm not in objects:
                        objects.append(nm)
    end()
    heartbeat(n)
    fil_d = fil_d or filament_d
    types_present = typed > max(3, untyped)
    spiral = moves > 50 and spiral_moves > 0.3 * moves
    layers = _layers(paths, spiral, marker_z, marker)
    stats = {"lines": n, "paths": len(paths), "typed": typed, "untyped": untyped,
             "spiral": spiral, "layers": len(layers), "volumetric": volumetric}
    if not slicer:
        slicer = "an unknown slicer"
    if cura_blob:
        from . import compensation
        settings.update(compensation.from_cura("".join(cura_blob)))
    for nm in object_defs:
        if nm not in objects:
            objects.append(nm)
    return Parsed(layers, types_present, objects, slicer, fil_d, stats, settings, object_defs)


def _define(line, out):
    """Klipper's EXCLUDE_OBJECT_DEFINE NAME=x CENTER=10,20 POLYGON=[[0,0],[1,0],...] -> out[name]."""
    m = re.search(r"NAME=(\S+)", line, re.I)
    if not m:
        return
    name = m.group(1).strip("'\"")
    d = {"center": None, "polygon": []}
    c = re.search(r"CENTER=([-\d.]+)\s*,\s*([-\d.]+)", line, re.I)
    if c:
        d["center"] = (float(c.group(1)), float(c.group(2)))
    p = re.search(r"POLYGON=(\[.*\])", line, re.I)
    if p:
        try:
            import json
            d["polygon"] = [(float(a), float(b)) for a, b in json.loads(p.group(1))]
        except (ValueError, TypeError):
            pass
    out[name] = d


def _rel_e(absolute, e_abs):
    """Relative extrusion when G91 is on (Marlin and Klipper make E follow G91) or M83 is set."""
    return (not absolute) or (not e_abs)


def _poly_len(x, y, pts):
    t = 0.0
    for px, py in pts:
        t += math.hypot(px - x, py - y)
        x, y = px, py
    return t


def _arc(x0, y0, x1, y1, w, clockwise, k, step):
    """Points along a G2 (clockwise) / G3 arc, ending at (x1, y1)."""
    i, j, r = w.get("I"), w.get("J"), w.get("R")
    if i is None and j is None and r:
        r = r * k
        dx, dy = x1 - x0, y1 - y0
        d = math.hypot(dx, dy)
        if d < 1e-9 or abs(r) < d / 2:
            return [(x1, y1)]
        hgt = math.sqrt(max(0.0, r * r - d * d / 4))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        sgn = (-1 if clockwise else 1) * (1 if r > 0 else -1)
        cx, cy = mx - sgn * hgt * dy / d, my + sgn * hgt * dx / d
    else:
        cx, cy = x0 + (i or 0.0) * k, y0 + (j or 0.0) * k
    rad = math.hypot(x0 - cx, y0 - cy)
    if rad < 1e-9:
        return [(x1, y1)]
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if clockwise:
        sweep = a0 - a1
        if sweep <= 1e-9:
            sweep += 2 * math.pi
        sweep = -sweep
    else:
        sweep = a1 - a0
        if sweep <= 1e-9:
            sweep += 2 * math.pi
    nseg = max(1, int(abs(sweep) * rad / max(step, 1e-3)), int(abs(sweep) / (math.pi / 18)))
    pts = [(cx + rad * math.cos(a0 + sweep * t / nseg), cy + rad * math.sin(a0 + sweep * t / nseg))
           for t in range(1, nseg)]
    pts.append((x1, y1))
    return pts


def _major_z(paths):
    """The height most of a group's line was printed at (weighted by length). A scarf seam's ramp, a z-hop that
    extrudes, or a spiral climb are short or spread out; the layer itself is where most of the line is."""
    acc = {}
    for p in paths:
        for zk, ln in getattr(p, "zlen", {round(p.z, 3): p.length}).items():
            acc[zk] = acc.get(zk, 0.0) + ln
    return max(acc.items(), key=lambda kv: (kv[1], kv[0]))[0] if acc else 0.0


def _layers(paths, spiral, marker_z, markers=0):
    """Group paths into layers.

    With the slicer's layer-change comments (every slicer we know writes them): one layer per comment block, at
    the height most of its line was printed at, then blocks at the same height are joined (objects printed one
    at a time each restart from the bed). This is what keeps scarf seams, which climb from the layer below to
    this one inside the outer wall, from smearing layers together, and it handles vase mode.
    Without comments: paths are grouped by the height they end at; heights holding only a little line (ramps,
    hops) join the next main height above them."""
    groups = {}
    if markers >= 2 and sum(1 for p in paths if p.marker > 0) > 0.9 * len(paths):
        blocks = {}
        for p in paths:
            blocks.setdefault(p.marker, []).append(p)
        for _m, ps in blocks.items():
            zk = round(_major_z(ps), 3)
            groups.setdefault(zk, []).extend(ps)
    else:
        by = {}
        for p in paths:
            by.setdefault(round(p.z, 3), []).append(p)
        lens = {zk: sum(q.length for q in ps) for zk, ps in by.items()}
        big = sorted(lens.values())[len(lens) // 2] if lens else 0.0
        majors = sorted(zk for zk, ln in lens.items() if ln >= 0.2 * big)
        import bisect
        for zk, ps in by.items():
            if zk in majors or not majors:
                groups.setdefault(zk, []).extend(ps)
            else:
                i = bisect.bisect_left(majors, zk)
                groups.setdefault(majors[min(i, len(majors) - 1)], []).extend(ps)
    zs = sorted(groups)
    merged = []
    for zv in zs:                         # rounding noise only (a few microns), never a whole layer
        if merged and zv - merged[-1][0] < 0.005:
            merged[-1][1].extend(groups[zv])
        else:
            merged.append([zv, list(groups[zv])])
    layers = []
    prev = None
    for zv, ps in merged:
        lh = [p.label_h for p in ps if p.label_h > 0]
        if prev is None:
            h = zv if 0.0 < zv <= 1.0 else (lh[0] if lh else 0.2)
        else:
            h = zv - prev
        if lh and (prev is None or h > 1.5 * max(lh)):
            h = max(lh)                     # a gap in z (sequential printing, supports only below) is not a tall layer
        h = min(max(h, 0.02), 2.0)
        layers.append(Layer(zv, h, ps))
        prev = zv
    return layers


def estimate_width(p, h, fil_area, volumetric=False):
    """Line width from filament used: the cross-section of a flattened bead is a rectangle with round
    ends (the model PrusaSlicer documents): A = (w - h) h + pi (h / 2)^2."""
    if p.width > 0:
        return p.width
    if p.length <= 1e-9 or h <= 0:
        return 0.4
    vol = p.e if volumetric else p.e * fil_area
    a = vol / p.length
    w = a / h + h * (1 - math.pi / 4)
    return min(max(w, 0.1), 3.0)
