# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
accuracy — the table in the README: every example part, rebuilt through the toolbox's command line, measured
against its true shape. Needs Twoo STEP CAD Toolbox (TWOO_STEP_DIR or toolbox-path.txt).

    python tools/accuracy.py            # prints a Markdown table
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "tests"))
import fake_slicer as fs  # noqa: E402
from test_unslice import TOOLBOX  # noqa: E402

CASES = [("box_hole", "cura", {}, "block 30x20x10 with an 8 mm hole"),
         ("box_hole", "bambu", {}, "same, hole written as G2/G3 arcs"),
         ("box_hole", "plain", {}, "same, G-code with no labels"),
         ("tee", "bambu", {"support": True}, "T with overhangs and support"),
         ("cone", "prusa", {}, "frustum, R12 to R6, 15 mm (slope)")]


def main():
    if not TOOLBOX:
        sys.exit("Twoo STEP CAD Toolbox not found")
    sys.path.insert(1, TOOLBOX)
    import trimesh
    from collections import Counter
    from tostep.plugins.mesh2step import classic as core
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    tmp = tempfile.mkdtemp(prefix="unslice-acc-")
    env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
    print("| Part | Slicer dialect | True volume | STL volume | STL size (mm) | STEP route | STEP faces | STEP volume | Time |")
    print("|---|---|---|---|---|---|---|---|---|")
    for name, flavor, kw, what in CASES:
        src = os.path.join(tmp, "%s_%s.gcode" % (name, flavor))
        fs.write(name, flavor, src, **kw)
        out = os.path.join(tmp, "%s_%s.step" % (name, flavor))
        t0 = time.time()
        r = subprocess.run([sys.executable, "-E", "-s", os.path.join(TOOLBOX, "run_tostep.py"), "unslice", src, out],
                           cwd=TOOLBOX, env=env, capture_output=True, text=True, timeout=1800)
        dt = time.time() - t0
        true = fs.true_volume(name)
        if r.returncode != 0:
            print("| %s | %s | %.0f | failed | | | | | %.0f s |" % (what, flavor, true, dt))
            continue
        m = trimesh.load(out[:-5] + ".stl")
        s = core.read_step(out)
        kinds = Counter(BRepAdaptor_Surface(core._cast("Face", x)).GetType().name.replace("GeomAbs_", "")
                        for x in core._explore(s, core.TopAbs_FACE))
        route = "layers" if "Piece 1/" in (r.stdout + r.stderr) else "surface"
        sv = core._volume(s)
        ext = m.bounds[1] - m.bounds[0]
        print("| %s | %s | %.1f mm³ | %.1f (%+.2f %%) | %.2f x %.2f x %.2f | %s | %d (%s) | %.1f (%+.2f %%) | %.0f s |" % (
            what, flavor, true, m.volume, 100 * (m.volume - true) / true, ext[0], ext[1], ext[2], route,
            sum(kinds.values()), ", ".join("%d %s" % (v, k.lower()) for k, v in kinds.most_common()),
            sv, 100 * (sv - true) / true, dt))


if __name__ == "__main__":
    main()
