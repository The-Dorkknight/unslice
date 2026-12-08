# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
machine — G-code from a laser or a CNC router: what kind of machine a file is for, and where the tool went.

    guess(lines)            -> {"kind": "print" | "laser" | "cnc" | "unknown", "why": [...]}
    parse(lines, mode)      -> Toolpath: every move as a straight segment (arcs cut into short chords), in mm,
                               absolute, with the laser power or spindle state at that moment
    tool_from_comments(tp)  -> what the file's comments say about the cutter (CAM programs often write it), or {}

Standard library and NumPy only. The 3D-printer reader (gcode.py) is separate on purpose: a printer file is about
extrusion (E) and layers; these files are about a beam or a cutter, and E means nothing to them.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_LASER_HINT = re.compile(r"lightburn|lasergrbl|laserweb|laser|engrav|xtool|lasermaker|beam", re.I)
_CNC_HINT = re.compile(r"spindle|end ?mill|endmill|fusion|vectric|aspire|vcarve|carbide|estlcam|freecad path|"
                       r"cut ?depth|stepdown|router|mill|t\d+\s*d\s*=", re.I)
_PRINT_HINT = re.compile(r"flavor|;layer|layer_change|; feature|;type:|cura|prusaslicer|orcaslicer|bambu|"
                         r"simplify3d|filament|nozzle|extru", re.I)


def _strip(line):
    """(code, comment) for one line: ';' comments and '( )' comments."""
    com = []
    if ";" in line:
        line, c = line.split(";", 1)
        com.append(c)
    if "(" in line:
        com.extend(re.findall(r"\(([^)]*)\)", line))
        line = re.sub(r"\([^)]*\)", " ", line)
    return line.upper(), " ".join(com).strip()


def guess(lines, limit=400_000):
    """Which machine a file is for, from the first `limit` lines. Cheap (one pass, no geometry).
    print: extrusion moves (E rising on G1 with X/Y) or slicer comments. laser: power (S) switched with M3/M4/M106 and
    burning moves that hardly change Z, or laser program names. cnc: a spindle, tool changes, cutting moves below Z0
    or at many depths, or CAM program names."""
    n = e_moves = xy_moves = z_changes = neg_z = tool_changes = m3 = m4 = m106 = 0
    s_vals = []
    hint = {"print": 0, "laser": 0, "cnc": 0}
    zs = set()
    z = None
    for k, raw in enumerate(lines):
        if k >= limit:
            break
        n += 1
        code, com = _strip(raw)
        if com and k < 3000:
            if _PRINT_HINT.search(com):
                hint["print"] += 1
            if _LASER_HINT.search(com):
                hint["laser"] += 1
            if _CNC_HINT.search(com):
                hint["cnc"] += 1
        if not code.strip():
            continue
        w = dict(_WORD.findall(code))
        g = w.get("G")
        m = w.get("M")
        if m is not None:
            mv = int(float(m))
            if mv == 3:
                m3 += 1
            elif mv == 4:
                m4 += 1
            elif mv == 6:
                tool_changes += 1
            elif mv in (106, 107):
                m106 += 1
        if "S" in w:
            try:
                s_vals.append(float(w["S"]))
            except ValueError:
                pass
        if "T" in w and m is None and g is None:
            tool_changes += 1
        if g is not None and float(g) in (0.0, 1.0, 2.0, 3.0):
            if "Z" in w:
                nz = float(w["Z"])
                if z is not None and abs(nz - z) > 1e-6:
                    z_changes += 1
                z = nz
                zs.add(round(nz, 2))
            if "X" in w or "Y" in w:
                xy_moves += 1
                if z is not None and z < -0.05 and float(g) != 0.0:
                    neg_z += 1
                if "E" in w and float(g) == 1.0:
                    e_moves += 1
    why = []
    s_max = max(s_vals) if s_vals else 0.0
    if e_moves > 50 or (hint["print"] >= 3 and e_moves > 0):
        why.append("%d extrusion moves (E)" % e_moves)
        if hint["print"]:
            why.append("slicer comments")
        return {"kind": "print", "why": why, "lines": n}
    cnc = laser = 0.0
    if neg_z > 10:
        cnc += 3
        why.append("%d cutting moves below Z0" % neg_z)
    if tool_changes:
        cnc += 2
        why.append("tool changes (M6/T)")
    if len(zs) > 6 and z_changes > 20:
        cnc += 1
    if s_max >= 3000:
        cnc += 2
        why.append("spindle speed S%.0f" % s_max)
    cnc += min(hint["cnc"], 3)
    if (m3 or m4 or m106) and 0 < s_max <= 1000:
        laser += 2
        why.append("power S0-%.0f switched with M3/M4/M106" % s_max)
    if m4:
        laser += 1
    if z_changes <= 4 and xy_moves > 20 and (m3 or m4 or m106):
        laser += 2
        why.append("burning moves at one height")
    laser += min(hint["laser"], 3)
    if hint["laser"]:
        why.append("laser program comments")
    if hint["cnc"]:
        why.append("CAM / cutter comments")
    if max(cnc, laser) < 2:
        return {"kind": "unknown", "why": why or ["nothing clear"], "lines": n}
    return {"kind": "cnc" if cnc > laser else "laser", "why": why, "lines": n}


KIND_NAME = {"print": "3D-printer", "laser": "laser", "cnc": "CNC router", "unknown": "unknown"}


def mismatch_warning(found, mode):
    """A sentence for the log when the file looks made for another machine than the mode chosen, else ''."""
    k = found.get("kind")
    if k in (mode, "unknown", None):
        return ""
    return ("WARNING: this file looks like %s G-code (%s), but %s mode was chosen. It will look wild: switch the mode "
            "on the tab to %s." % (KIND_NAME[k], ", ".join(found.get("why") or []), KIND_NAME[mode], KIND_NAME[k]))


@dataclass
class Toolpath:
    seg: np.ndarray            # (n, 6) x0 y0 z0 x1 y1 z1, mm
    power: np.ndarray          # (n,) laser power 0-1 (0 = off) or 1/0 for spindle on/off
    rapid: np.ndarray          # (n,) bool: G0
    feed: np.ndarray           # (n,) mm/min (0 = unknown)
    comments: list = field(default_factory=list)
    s_max: float = 0.0
    inch: bool = False
    stats: dict = field(default_factory=dict)


def parse(lines, mode="cnc", arc_tol=0.01, log=lambda s: None, heartbeat=lambda n: None, s_max=None):
    """Every move as straight segments. mode 'laser': power = S / S_max while M3/M4/M106 is on (G0 never burns);
    mode 'cnc': power = 1 while the spindle runs (or always, if the file never starts one)."""
    segs, pw, rp, fd, comments = [], [], [], [], []
    x = y = z = 0.0
    absolute, inch, on, s, f, gmode = True, False, False, 0.0, 0.0, 0
    s_all = []
    spindle_seen = False
    counts = {"arcs": 0, "moves": 0}
    for k, raw in enumerate(lines):
        if k and k % 200_000 == 0:
            heartbeat(k)
        code, com = _strip(raw)
        if com and len(comments) < 400:
            comments.append(com)
        if not code.strip():
            continue
        words = _WORD.findall(code)
        if not words:
            continue
        w = {}
        gs = []
        for a, v in words:
            if a == "G":
                gs.append(float(v))
            else:
                w[a] = float(v)
        m = w.get("M")
        if m is not None:
            mv = int(m)
            if mv in (3, 4):
                on = spindle_seen = True
            elif mv == 5:
                on = False
            elif mv == 106:
                on = True
                spindle_seen = True
                s = w.get("S", 255.0)
            elif mv == 107:
                on = False
        if "S" in w and m != 106:
            s = w["S"]
        if s > 0:
            s_all.append(s)
        if "F" in w:
            f = w["F"] * (25.4 if inch else 1.0)
        for g in gs:
            if g in (0, 1, 2, 3):
                gmode = int(g)
            elif g == 20:
                inch = True
            elif g == 21:
                inch = False
            elif g == 90:
                absolute = True
            elif g == 91:
                absolute = False
        if not any(a in w for a in "XYZ") and not (gmode in (2, 3) and ("I" in w or "J" in w)):
            continue
        if gs and not any(g in (0, 1, 2, 3) for g in gs) and any(g in (28, 92, 53, 10, 4) for g in gs):
            if 92 in gs:                        # G92 sets the position: no move
                sc = 25.4 if inch else 1.0
                x, y, z = (w.get("X", x / sc) * sc, w.get("Y", y / sc) * sc, w.get("Z", z / sc) * sc)
            continue
        sc = 25.4 if inch else 1.0
        if absolute:
            nx, ny, nz = w.get("X", x / sc) * sc, w.get("Y", y / sc) * sc, w.get("Z", z / sc) * sc
        else:
            nx, ny, nz = x + w.get("X", 0.0) * sc, y + w.get("Y", 0.0) * sc, z + w.get("Z", 0.0) * sc
        p = (s if on else 0.0) if mode == "laser" else (1.0 if on else 0.0)
        counts["moves"] += 1
        if gmode in (2, 3):
            counts["arcs"] += 1
            pts = _arc(x, y, z, nx, ny, nz, w, gmode == 2, sc, arc_tol)
            px, py, pz = x, y, z
            for qx, qy, qz in pts:
                segs.append((px, py, pz, qx, qy, qz))
                pw.append(p)
                rp.append(False)
                fd.append(f)
                px, py, pz = qx, qy, qz
        else:
            segs.append((x, y, z, nx, ny, nz))
            pw.append(0.0 if (gmode == 0 and mode == "laser") else p)
            rp.append(gmode == 0)
            fd.append(f)
        x, y, z = nx, ny, nz
    seg = np.array(segs, float).reshape(-1, 6)
    power = np.array(pw, float)
    smax = float(s_max or (max(s_all) if s_all else 0.0))
    if mode == "laser" and smax > 0:
        power = power / smax
    if mode == "cnc" and not spindle_seen:        # many hobby files never start a spindle (a trim router)
        power = np.ones(len(seg))
    tp = Toolpath(seg, power, np.array(rp, bool), np.array(fd, float), comments, smax, inch,
                  dict(counts, spindle=spindle_seen))
    return tp


def _arc(x0, y0, z0, x1, y1, z1, w, cw, sc, tol):
    """G2/G3 in the XY plane (I/J centre offsets, or R) as chords within `tol` of the true arc."""
    if "I" in w or "J" in w:
        cx, cy = x0 + w.get("I", 0.0) * sc, y0 + w.get("J", 0.0) * sc
    elif "R" in w:
        r = w["R"] * sc
        dx, dy = x1 - x0, y1 - y0
        d = math.hypot(dx, dy)
        if d < 1e-9 or abs(r) < d / 2:
            return [(x1, y1, z1)]
        h = math.sqrt(max(r * r - d * d / 4, 0.0))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        sgn = (1 if cw else -1) * (1 if r > 0 else -1)
        cx, cy = mx + sgn * h * dy / d, my - sgn * h * dx / d
    else:
        return [(x1, y1, z1)]
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    if cw:
        sweep = a0 - a1
        if sweep <= 1e-9:
            sweep += 2 * math.pi
        sweep = -sweep
    else:
        sweep = a1 - a0
        if sweep <= 1e-9:
            sweep += 2 * math.pi
    step = 2 * math.acos(max(-1.0, min(1.0, 1 - tol / max(r, 1e-6)))) if r > tol else math.pi / 4
    n = max(2, int(math.ceil(abs(sweep) / max(step, 1e-3))))
    out = []
    for i in range(1, n + 1):
        t = i / n
        a = a0 + sweep * t
        out.append((cx + r * math.cos(a), cy + r * math.sin(a), z0 + (z1 - z0) * t))
    out[-1] = (x1, y1, z1)
    return out


def tool_from_comments(tp):
    """{"d": mm, "shape": flat|ball|vbit, "angle": deg, "said": text} from CAM comments, as far as they say."""
    out = {}
    for c in tp.comments:
        cl = c.lower()
        d = None
        m = re.search(r"\bt\d+\s+d\s*=\s*([\d.]+)", cl) or re.search(r"tool/mill,\s*([\d.]+)", cl) or \
            re.search(r"(?:tool|cutter|end ?mill|endmill|bit)[^0-9]{0,30}?([\d.]+)\s*mm", cl) or \
            re.search(r"(?:tool )?diameter\s*[:=]?\s*([\d.]+)", cl)
        if m:
            try:
                d = float(m.group(1).rstrip("."))
            except ValueError:
                d = None
        if d and d > 0 and "d" not in out:
            if tp.inch and d < 1.0 and "mm" not in cl:
                d *= 25.4
            out["d"] = d
            out["said"] = c.strip()[:80]
        if "shape" not in out:
            if "ball" in cl:
                out["shape"] = "ball"
            elif re.search(r"v-?bit|v bit|vee|chamfer|engrav", cl):
                out["shape"] = "vbit"
                a = re.search(r"(\d{2,3})\s*(?:deg|°|degree)", cl)
                if a:
                    out["angle"] = float(a.group(1))
            elif re.search(r"flat|end ?mill|endmill|square", cl):
                out["shape"] = "flat"
    return out


def chains(tp, burn):
    """Join consecutive burning segments into polylines: [(points (k,2), mean power, mean feed)]."""
    out, cur, pws, fds = [], [], [], []
    last = None
    for i in np.flatnonzero(burn):
        x0, y0, _z0, x1, y1, _z1 = tp.seg[i]
        if last is None or i != last + 1 or abs(x0 - cur[-1][0]) > 1e-6 or abs(y0 - cur[-1][1]) > 1e-6:
            if len(cur) >= 2:
                out.append((np.array(cur), float(np.mean(pws)), float(np.mean(fds))))
            cur, pws, fds = [(x0, y0)], [], []
        cur.append((x1, y1))
        pws.append(tp.power[i])
        fds.append(tp.feed[i])
        last = i
    if len(cur) >= 2:
        out.append((np.array(cur), float(np.mean(pws)), float(np.mean(fds))))
    return out


class Report:
    """What a laser or CNC run made, for the toolbox's result box (anything with .summary())."""

    def __init__(self, mode):
        self.mode = mode
        self.lines = []
        self.notes = []
        self.ok = True
        self.step = None
        self.files = []

    def add(self, text):
        self.lines.append(text)

    def summary(self):
        out = list(self.lines)
        if self.files:
            out.append("Saved: " + ", ".join(self.files))
        out.extend("Note: " + n for n in self.notes)
        return "\n".join(out)
