# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
fake_slicer — writes G-code the way real slicers lay it out, for shapes whose true size is known exactly.

This is a TEST tool, not a slicer: it knows a few shapes as formulas (a cross-section per height), and
writes walls, infill, a skirt and a support column in the dialect of Cura, PrusaSlicer, Bambu Studio or
with no labels at all. Because the shapes are known, the tests can check what Unslice rebuilds against
the truth (volume, size, the hole) instead of against another program's opinion.

    python tools/fake_slicer.py OUT_FOLDER          # writes the example files used by tests and docs

What it does NOT imitate: seam placement, Arachne's variable widths, travel optimisation, real support
patterns, ironing, temperature, fan, acceleration. Real slicer output is what the docs ask users to test.
"""
from __future__ import annotations

import io
import math
import os
import struct
import sys
import zipfile
import zlib

from shapely.geometry import Polygon, Point, box, LineString, MultiLineString
from shapely import affinity

FIL_D = 1.75
FIL_A = math.pi * (FIL_D / 2) ** 2


# ------------------------------------------------------------------------------- shapes --
def shape_box_hole(z):
    """30 x 20 x 10 mm block with an 8 mm round hole through it, centred at (110, 110) on the bed."""
    if z > 10.0 + 1e-9:
        return None
    return box(95, 100, 125, 120).difference(Point(110, 110).buffer(4.0, 128))


def shape_cone(z):
    """A frustum: radius 12 at the bed, 6 at the top, 15 mm tall (a sloping wall)."""
    if z > 15.0 + 1e-9:
        return None
    r = 12.0 - 6.0 * z / 15.0
    return Point(110, 110).buffer(r, 256)


def shape_tee(z):
    """A T: a 10 x 10 stem 6 mm tall, then a 30 x 10 bar 4 mm thick on top (overhangs on both sides)."""
    if z > 10.0 + 1e-9:
        return None
    if z <= 6.0 + 1e-9:
        return box(105, 105, 115, 115)
    return box(95, 105, 125, 115)


def _thread_ring(cx, cy, z, major, minor, pitch, z0=0.0, hand=1, n=360):
    """A thread cut at height z: its profile wrapped once round the axis (ISO-like: flat crest 1/8, flat root 1/4).
    Right hand (hand=1): the crest turns anticlockwise, seen from above, as z goes up."""
    pts = []
    for k in range(n):
        th = 2 * math.pi * k / n
        s = ((th - hand * 2 * math.pi * (z - z0) / pitch) / (2 * math.pi)) % 1.0
        v = 1 - abs(2 * s - 1)
        f = min(1.0, max(0.0, (v - 0.125) / 0.75))
        r = minor / 2 + (major - minor) / 2 * f
        pts.append((cx + r * math.cos(th), cy + r * math.sin(th)))
    return Polygon(pts)


def shape_bolt(z):
    """An M8 x 1.25 right-hand threaded rod, 12 mm long, standing on a 16 x 16 x 2 mm square base."""
    if z > 14.0 + 1e-9:
        return None
    if z <= 2.0 + 1e-9:
        return box(102, 102, 118, 118)
    return _thread_ring(110, 110, z, 8.0, 8.0 - 1.2268 * 1.25, 1.25)


def shape_nut_block(z):
    """A 24 x 24 x 12 mm block with an M10 x 1.5 right-hand threaded hole through it."""
    if z > 12.0 + 1e-9:
        return None
    return box(98, 98, 122, 122).difference(_thread_ring(110, 110, z, 10.0, 10.0 - 1.0825 * 1.5, 1.5))


def shape_blob(z):
    """An organic test part: a bumpy blob about 60 mm across and 56 mm tall (a sphere with lobes that twist with
    height), the kind of shape a figurine or sculpt gives: every layer a different smooth outline."""
    zc = z - 28.0
    if abs(zc) >= 28.0:
        return None
    base = math.sqrt(28.0 ** 2 - zc ** 2)
    pts = []
    for k in range(240):
        th = 2 * math.pi * k / 240
        r = base * (1 + 0.12 * math.sin(5 * th + z / 9.0) + 0.05 * math.sin(11 * th - z / 4.0))
        pts.append((110 + r * math.cos(th), 110 + r * math.sin(th)))
    return Polygon(pts).buffer(0)


def shape_charms(z):
    """A plate of small organic pieces (like a jewellery set): five lumpy pendants about 14 mm across and 12 mm tall
    and a ring, spread over the bed; every layer a different smooth outline for each."""
    from shapely.ops import unary_union
    out = []
    for k, (cx, cy) in enumerate(((80, 80), (110, 80), (140, 80), (80, 120), (110, 120))):
        zc = z - 6.0
        if abs(zc) >= 6.0:
            continue
        base = 7.0 * math.sqrt(1 - (zc / 6.0) ** 2)
        pts = []
        for j in range(120):
            th = 2 * math.pi * j / 120
            r = base * (1 + 0.15 * math.sin((3 + k) * th + z / 2.0) + 0.06 * math.sin(9 * th - z))
            pts.append((cx + r * math.cos(th), cy + r * math.sin(th)))
        out.append(Polygon(pts).buffer(0))
    if z < 4.0:                                   # a ring 4 mm tall, its band swelling in the middle
        t = 1.2 + 0.6 * math.sin(math.pi * z / 4.0)
        out.append(Point(140, 120).buffer(9.0 + t, 96).difference(Point(140, 120).buffer(9.0 - t, 96)))
    return unary_union(out) if out else None


SHAPES = {"box_hole": (shape_box_hole, 10.0), "cone": (shape_cone, 15.0), "tee": (shape_tee, 10.0),
          "bolt": (shape_bolt, 14.0), "nut_block": (shape_nut_block, 12.0),
          "blob": (shape_blob, 56.0), "charms": (shape_charms, 12.0)}


def true_volume(name, h=0.2, first=0.2):
    fn, top = SHAPES[name]
    z, vol = 0.0, 0.0
    n = 0
    while True:
        zt = first if n == 0 else z + h
        if zt > top + 1e-9:
            break
        g = fn(zt - (first if n == 0 else h) / 2)
        if g is not None:
            vol += g.area * (zt - z)
        z = zt
        n += 1
    return vol


# --------------------------------------------------------------------------- the slicing --
def _loops(geom):
    polys = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    out = []
    for p in polys:
        if p.is_empty or p.geom_type != "Polygon":
            continue
        out.append(list(p.exterior.coords))
        for r in p.interiors:
            out.append(list(r.coords))
    return out


def layer_paths(geom, w, walls=2, infill=0.2, angle=45.0, layer=0):
    """[(category, points)] for one layer: outer wall, inner walls, rectilinear infill."""
    res = []
    outer = geom.buffer(-w / 2, join_style=2)
    for lp in _loops(outer):
        res.append(("outer", lp))
    for k in range(1, walls):
        g = geom.buffer(-w / 2 - k * w, join_style=2)
        for lp in _loops(g):
            res.append(("inner", lp))
    core = geom.buffer(-walls * w, join_style=2)
    if not core.is_empty:
        spacing = w / max(infill, 1e-3)
        a = angle if layer % 2 == 0 else -angle
        minx, miny, maxx, maxy = core.bounds
        c = ((minx + maxx) / 2, (miny + maxy) / 2)
        r = math.hypot(maxx - minx, maxy - miny)
        lines = []
        t = -r
        while t <= r:
            lines.append(LineString([(c[0] - r, c[1] + t), (c[0] + r, c[1] + t)]))
            t += spacing
        mls = affinity.rotate(MultiLineString(lines), a, origin=c)
        cut = mls.intersection(core)
        segs = [cut] if cut.geom_type == "LineString" else list(getattr(cut, "geoms", []))
        for i, s in enumerate(segs):
            if s.geom_type == "LineString" and s.length > 0.1:
                pts = list(s.coords)
                res.append(("infill", pts[::-1] if i % 2 else pts))
    return res


LABELS = {
    "cura": {"outer": "WALL-OUTER", "inner": "WALL-INNER", "infill": "FILL", "skirt": "SKIRT", "support": "SUPPORT"},
    "prusa": {"outer": "External perimeter", "inner": "Perimeter", "infill": "Internal infill", "skirt": "Skirt/Brim",
              "support": "Support material"},
    "bambu": {"outer": "Outer wall", "inner": "Inner wall", "infill": "Sparse infill", "skirt": "Skirt",
              "support": "Support"},
    "plain": {},
}


def _is_circle(pts):
    import numpy as np
    a = np.array(pts[:-1])
    if len(a) < 24:
        return None
    c = a.mean(0)
    r = np.hypot(*(a - c).T)
    if r.std() < 1e-3 * r.mean():
        return c, r.mean()
    return None


def _compensate(geom, comp, first):
    """What a slicer does when told to compensate: grow/shrink the outline before it makes walls.
    comp keys (the real setting names): xy_size_compensation, xy_contour_compensation, xy_hole_compensation
    (positive = bigger holes), elefant_foot_compensation (first layer shrunk by this much)."""
    if not comp:
        return geom
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    out = []
    for p in polys:
        size = comp.get("xy_size_compensation", 0.0) - (comp.get("elefant_foot_compensation", 0.0) if first else 0.0)
        ext = Polygon(p.exterior).buffer(size + comp.get("xy_contour_compensation", 0.0), join_style=2, mitre_limit=3)
        holes = [Polygon(r).buffer(-size + comp.get("xy_hole_compensation", 0.0), join_style=2, mitre_limit=3)
                 for r in p.interiors]
        g = ext
        for hh in holes:
            g = g.difference(hh)
        out.append(g)
    from shapely.ops import unary_union
    return unary_union(out)


def write(name, flavor, path, h=0.2, w=0.42, support=False, skirt=True, arcs=None, comp=None, klipper_objects=False,
          bambu_objects=False):
    fn, top = SHAPES[name]
    arcs = (flavor == "bambu") if arcs is None else arcs
    lab = LABELS[flavor]
    rel = flavor in ("prusa", "bambu")
    out = io.StringIO()
    W = out.write
    if flavor == "cura":
        W(";FLAVOR:Marlin\n;Generated with Cura_SteamEngine 5.7.0 (fake_slicer test file)\n")
    elif flavor == "prusa":
        W("; generated by PrusaSlicer 2.8.1 (fake_slicer test file)\n")
    elif flavor == "bambu":
        W("; BambuStudio 01.09.00.70 (fake_slicer test file)\n")
    W("G21\nG90\n%s\nG92 E0\n" % ("M83" if rel else "M82"))
    if klipper_objects:
        g0 = fn(0.1)
        b = g0.bounds
        W("EXCLUDE_OBJECT_DEFINE NAME=part CENTER=%.3f,%.3f POLYGON=[[%.3f,%.3f],[%.3f,%.3f],[%.3f,%.3f],[%.3f,%.3f]]\n"
          % ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, b[0], b[1], b[2], b[1], b[2], b[3], b[0], b[3]))
    # a purge line, as start G-code does it (never labelled as the part)
    if flavor != "plain":
        W(";TYPE:Custom\n" if flavor != "bambu" else "; FEATURE: Custom\n")
    W("G1 Z0.3 F3000\nG1 X5 Y5\n")
    e = 0.0
    seg_e = (w - 0.3) * 0.3 + math.pi * 0.15 ** 2
    if rel:
        W("G1 X5 Y80 E%.5f\n" % (seg_e * 75 / FIL_A))
    else:
        e += seg_e * 75 / FIL_A
        W("G1 X5 Y80 E%.5f\n" % e)
    z, n = 0.0, 0
    while True:
        zt = h if n == 0 else z + h
        if zt > top + 1e-9:
            break
        geom = fn(zt - h / 2)
        if geom is None:
            break
        geom = _compensate(geom, comp, n == 0)
        if flavor == "cura":
            W(";LAYER:%d\n" % n)
        elif flavor == "prusa":
            W(";LAYER_CHANGE\n;Z:%.3f\n;HEIGHT:%.3f\n" % (zt, h))
        elif flavor == "bambu":
            W("; CHANGE_LAYER\n; Z_HEIGHT: %.3f\n; LAYER_HEIGHT: %.3f\n" % (zt, h))
        W("G0 Z%.3f\n" % zt)
        paths = layer_paths(geom, w, layer=n)
        if skirt and n == 0:
            sk = geom.buffer(4.0)
            paths = [("skirt", lp) for lp in _loops(sk)] + paths
        if support and name == "tee" and 6.0 < zt <= 10.0 + 1e-9 and False:
            pass
        if support and name == "tee" and zt <= 6.0 + 1e-9:
            # support columns under both arms of the T (cheap stand-in for real support)
            for bx in (box(96, 106, 103, 114), box(117, 106, 124, 114)):
                for lp in _loops(bx.buffer(-w / 2)):
                    paths.append(("support", lp))
        inobj = False
        cur = None
        area = (w - h) * h + math.pi * (h / 2) ** 2
        if bambu_objects:                          # Bambu Studio: "; start printing object, unique label id: N"
            comps = list(getattr(geom, "geoms", [geom]))
            centres = [(110.0 + 30 * ((i % 3) - 1), 80.0 + 40 * (i // 3)) for i in range(6)]

            def which(pts):
                x, y = pts[0]
                return min(range(len(centres)), key=lambda i: (centres[i][0] - x) ** 2 + (centres[i][1] - y) ** 2)
            keyed = sorted(((which(pts) if cat != "skirt" else -1, cat, pts) for cat, pts in paths),
                           key=lambda t: t[0])
            paths = []
            for oid, cat, pts in keyed:
                paths.append(("@obj", oid))
                paths.append((cat, pts))
            del comps
        cur_obj = None
        for cat, pts in paths:
            if cat == "@obj":
                if pts != cur_obj:
                    if cur_obj is not None and cur_obj >= 0:
                        W("; stop printing object, unique label id: %d\n" % (100 + cur_obj))
                    if pts >= 0:
                        W("; start printing object, unique label id: %d\n" % (100 + pts))
                    cur_obj = pts
                    cur = None
                continue
            if klipper_objects and not inobj and cat != "skirt":
                W("EXCLUDE_OBJECT_START NAME=part\n")      # the skirt is drawn outside every object
                inobj = True
            if lab and cat != cur:
                if flavor == "bambu":
                    W("; FEATURE: %s\n; LINE_WIDTH: %.3f\n" % (lab[cat], w))
                else:
                    W(";TYPE:%s\n" % lab[cat])
                    if flavor == "prusa":
                        W(";WIDTH:%.3f\n" % w)
                cur = cat
            W("G0 X%.3f Y%.3f\n" % pts[0])
            circ = _is_circle(pts) if arcs else None
            if circ is not None:
                (cx, cy), r = circ
                x0, y0 = pts[0]
                # two half circles; the direction follows the loop's own direction
                ccw = Polygon(pts).exterior.is_ccw
                xm, ym = 2 * cx - x0, 2 * cy - y0
                for (xa, ya), (xb, yb) in (((x0, y0), (xm, ym)), ((xm, ym), (x0, y0))):
                    de = area * math.pi * r / FIL_A
                    if rel:
                        ev = de
                    else:
                        e += de
                        ev = e
                    W("%s X%.3f Y%.3f I%.4f J%.4f E%.5f\n" % ("G3" if ccw else "G2", xb, yb, cx - xa, cy - ya, ev))
                continue
            for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
                d = math.hypot(xb - xa, yb - ya)
                de = area * d / FIL_A
                if rel:
                    W("G1 X%.3f Y%.3f E%.5f\n" % (xb, yb, de))
                else:
                    e += de
                    W("G1 X%.3f Y%.3f E%.5f\n" % (xb, yb, e))
            if rel:
                W("G1 E-0.8\n")
            else:
                e -= 0.8
                W("G1 E%.5f\n" % e)
                e += 0.8
                W("G1 E%.5f\n" % e)
        if klipper_objects and inobj:
            W("EXCLUDE_OBJECT_END NAME=part\n")
        z = zt
        n += 1
    if flavor == "prusa":
        W("; filament_diameter = %.2f\n" % FIL_D)
    for k, v in (comp or {}).items():
        W("; %s = %g\n" % (k, v))
    W("M107\nM84\n")
    data = out.getvalue()
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(data)
    return data


def to_3mf(gcode_text, path, plate=1):
    """A Bambu/Orca style sliced 3MF: the G-code is Metadata/plate_N.gcode."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("Metadata/plate_%d.gcode" % plate, gcode_text)


def to_ufp(gcode_text, path):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("3D/model.gcode", gcode_text)


# ------------------------------------------------- binary G-code writer (test files only) --
def _hs_encode(data, wb=12, lb=4):
    """A valid heatshrink stream: greedy back-references inside the window, literals otherwise."""
    bits = []
    win, maxc = 1 << wb, 1 << lb
    i, n = 0, len(data)
    while i < n:
        best_len, best_off = 0, 0
        lo = max(0, i - win)
        j = data.rfind(data[i:i + 2], lo, i) if i + 2 <= n else -1
        while j != -1 and j >= lo:
            ln = 0
            while ln < maxc and i + ln < n and data[j + ln] == data[i + ln]:
                ln += 1
            if ln > best_len:
                best_len, best_off = ln, i - j
            if best_len == maxc:
                break
            j = data.rfind(data[i:i + 2], lo, j)
        if best_len >= 2:
            bits.append("0" + format(best_off - 1, "0%db" % wb) + format(best_len - 1, "0%db" % lb))
            i += best_len
        else:
            bits.append("1" + format(data[i], "08b"))
            i += 1
    s = "".join(bits)
    s += "0" * (-len(s) % 8)
    return bytes(int(s[k:k + 8], 2) for k in range(0, len(s), 8))


_MP = "0123456789. \nGX"


def _mp_encode(text):
    """MeatPack with packing on (spaces kept): two table characters per byte, 0xF + a full byte otherwise."""
    out = bytearray(b"\xff\xff\xfb")
    data = text.encode("ascii", "replace")
    i = 0
    while i < len(data):
        a = data[i:i + 1].decode()
        b = data[i + 1:i + 2].decode() if i + 1 < len(data) else " "
        ca = _MP.find(a) if a else -1
        cb = _MP.find(b)
        lo = ca if ca >= 0 else 15
        hi = cb if cb >= 0 else 15
        out.append((hi << 4) | lo)
        if lo == 15:
            out.append(ord(a))
        if hi == 15:
            out.append(ord(b))
        i += 2
    return bytes(out)


def to_bgcode(gcode_text, path, compression=1, meatpack=False):
    blocks = []
    meta = b"Producer=fake_slicer\n"
    blocks.append((0, 0, meta, b"\x00\x00"))
    raw = _mp_encode(gcode_text) if meatpack else gcode_text.encode()
    enc = b"\x01\x00" if meatpack else b"\x00\x00"
    chunk = 65536
    for k in range(0, len(raw), chunk):
        blocks.append((1, compression, raw[k:k + chunk], enc))
    with open(path, "wb") as fh:
        fh.write(b"GCDE" + struct.pack("<IH", 1, 1))
        for btype, comp, data, param in blocks:
            if comp == 0:
                payload = data
                head = struct.pack("<HHI", btype, comp, len(data))
            else:
                payload = zlib.compress(data) if comp == 1 else _hs_encode(data, 11 if comp == 2 else 12, 4)
                head = struct.pack("<HHII", btype, comp, len(data), len(payload))
            crc = zlib.crc32(head + param + payload) & 0xFFFFFFFF
            fh.write(head + param + payload + struct.pack("<I", crc))


def make_examples(folder):
    os.makedirs(folder, exist_ok=True)
    made = []
    for name, flavor, kw in (("box_hole", "cura", {}), ("box_hole", "plain", {}), ("cone", "prusa", {}),
                             ("tee", "bambu", {"support": True}), ("box_hole", "bambu", {})):
        p = os.path.join(folder, "%s_%s.gcode" % (name, flavor))
        write(name, flavor, p, **kw)
        made.append(p)
    return made


if __name__ == "__main__":
    for p in make_examples(sys.argv[1] if len(sys.argv) > 1 else "examples"):
        print(p, os.path.getsize(p))
