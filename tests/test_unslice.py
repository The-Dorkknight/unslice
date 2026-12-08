# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
Tests for the Unslice plug-in. Run from the repository folder:

    python -m unittest discover -s tests -v

The parts are written by tools/fake_slicer.py from shapes whose true size is known, so results are checked
against the truth. Tests that need Twoo STEP CAD Toolbox (the STEP routes, the manifest check, the toolbox
command line) look for it like the launchers do (toolbox-path.txt, TWOO_STEP_DIR, a sibling folder) and are
skipped, saying so, when it is not there.
"""
from __future__ import annotations

import glob
import io
import math
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "plugins"))
sys.path.insert(0, os.path.join(REPO, "tools"))

import fake_slicer as fs  # noqa: E402
from unslice import gcode as G  # noqa: E402
from unslice import compensation, readers, rebuild, slabs  # noqa: E402


def read(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "errors": "replace"})) as fh:
        return fh.read()


def find_toolbox():
    cands = []
    saved = os.path.join(REPO, "toolbox-path.txt")
    if os.path.isfile(saved):
        cands.append(read(saved).splitlines()[0].strip() if read(saved).strip() else "")
    if os.environ.get("TWOO_STEP_DIR"):
        cands.append(os.environ["TWOO_STEP_DIR"])
    cands += glob.glob(os.path.join(REPO, "..", "[Tt]woo*[Tt][Oo][Oo][Ll][Bb][Oo][Xx]*"))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "run_tostep.py")):
            return os.path.abspath(c)
    return None


TOOLBOX = find_toolbox()
if TOOLBOX and TOOLBOX not in sys.path:
    sys.path.insert(1, TOOLBOX)
NEEDS_TOOLBOX = unittest.skipUnless(TOOLBOX, "Twoo STEP CAD Toolbox not found (set TWOO_STEP_DIR)")

TMP = tempfile.mkdtemp(prefix="unslice-tests-")
quiet = lambda s: None  # noqa: E731


def gfile(name, flavor, **kw):
    p = os.path.join(TMP, "%s_%s%s.gcode" % (name, flavor, "_sup" if kw.get("support") else ""))
    if not os.path.exists(p):
        fs.write(name, flavor, p, **kw)
    return p


def lines_of(text):
    return iter(text.splitlines())


class Parsing(unittest.TestCase):
    def test_labels_of_every_slicer(self):
        cases = {"WALL-OUTER": G.OUTER, "External perimeter": G.OUTER, "Outer wall": G.OUTER, "outer perimeter": G.OUTER,
                 "WALL-INNER": G.WALL, "Perimeter": G.WALL, "Inner wall": G.WALL, "Overhang wall": G.WALL,
                 "FILL": G.INFILL, "Internal infill": G.INFILL, "Sparse infill": G.INFILL, "SKIN": G.INFILL,
                 "Top surface": G.INFILL, "Bridge infill": G.INFILL, "Gap fill": G.INFILL, "Ironing": G.INFILL,
                 "SUPPORT": G.SUPPORT, "Support material interface": G.SUPPORT, "Support transition": G.SUPPORT,
                 "SKIRT": G.SKIRT, "Skirt/Brim": G.SKIRT, "Brim": G.SKIRT, "PRIME-TOWER": G.TOWER,
                 "Wipe tower": G.TOWER, "Prime tower": G.TOWER, "Custom": G.IGNORE, "": G.UNKNOWN}
        for label, want in cases.items():
            self.assertEqual(G.classify(label), want, label)

    def test_absolute_and_relative_extrusion_give_the_same_paths(self):
        a = G.parse(lines_of("M82\nG92 E0\nG1 X0 Y0\nG1 X10 Y0 E1\nG1 X10 Y10 E2\n"))
        b = G.parse(lines_of("M83\nG1 X0 Y0\nG1 X10 Y0 E1\nG1 X10 Y10 E1\n"))
        c = G.parse(lines_of("G91\nG1 X10 Y0 E1\nG1 X0 Y10 E1\n"))          # G91 makes E relative too
        for p in (a, b, c):
            self.assertEqual(len(p.layers[0].paths), 1)
            self.assertAlmostEqual(p.layers[0].paths[0].e, 2.0)
            self.assertAlmostEqual(p.layers[0].paths[0].length, 20.0)

    def test_no_spaces_and_inches(self):
        p = G.parse(lines_of("G20\nG1X0Y0\nG1X1Y0E.04\n"))                  # MeatPack's no-space style, inches
        self.assertAlmostEqual(p.layers[0].paths[0].length, 25.4, places=4)

    def test_retraction_and_travel_end_a_path(self):
        p = G.parse(lines_of("M83\nG1 X0 Y0\nG1 X10 Y0 E1\nG1 E-0.8\nG0 X20 Y0\nG1 E0.8\nG1 X30 Y0 E1\n"))
        self.assertEqual(len(p.layers[0].paths), 2)

    def test_arcs(self):
        # a full circle of radius 5 as two G3 halves, centre (10, 10)
        p = G.parse(lines_of("M83\nG0 X15 Y10\nG3 X5 Y10 I-5 J0 E1\nG3 X15 Y10 I5 J0 E1\n"))
        pts = p.layers[0].paths[0].points()
        r = ((pts - [10, 10]) ** 2).sum(1) ** 0.5
        self.assertLess(abs(r.max() - 5), 1e-3)
        self.assertLess(abs(r.min() - 5), 1e-3)
        self.assertAlmostEqual(p.layers[0].paths[0].length, 2 * math.pi * 5, delta=0.05)
        q = G.parse(lines_of("M83\nG0 X15 Y10\nG2 X10 Y5 R5 E1\n"))           # R form, clockwise quarter
        self.assertAlmostEqual(q.layers[0].paths[0].length, math.pi * 5 / 2, delta=0.05)

    def test_scarf_seams_do_not_merge_layers(self):
        # an Orca/Prusa scarf seam: the outer wall starts at the layer below and climbs to this layer
        text = ["M83", ";LAYER_CHANGE", "G0 Z0.2", ";TYPE:External perimeter", "G0 X0 Y0", "G1 X10 Y0 E1",
                "G1 X10 Y10 E1", "G1 X0 Y10 E1", "G1 X0 Y0 E1"]
        for n in range(2, 6):
            z, zb = 0.2 * n, 0.2 * (n - 1)
            text += [";LAYER_CHANGE", "G0 Z%.2f" % z, ";TYPE:External perimeter", "G0 X0 Y0"]
            text += ["G1 Z%.3f X%.2f Y0 E0.1" % (zb + (z - zb) * k / 10, k) for k in range(1, 11)]
            text += ["G1 X10 Y10 E1", "G1 X0 Y10 E1", "G1 X0 Y0 E1"]
        p = G.parse(iter(text))
        self.assertEqual([round(L.z, 2) for L in p.layers], [0.2, 0.4, 0.6, 0.8, 1.0])
        self.assertTrue(all(abs(L.h - 0.2) < 1e-6 for L in p.layers))

    def test_objects_and_slicer_names(self):
        p = G.parse(lines_of(";Generated with Cura_SteamEngine 5.7\n;MESH:bracket.stl\n;TYPE:WALL-OUTER\nM83\n"
                             "G1 X0 Y0 Z0.2\nG1 X5 Y0 E1\n;MESH:NONMESH\nEXCLUDE_OBJECT_START NAME=knob_1\n"
                             "G1 X9 Y0 E1\nEXCLUDE_OBJECT_END NAME=knob_1\n"))
        self.assertEqual(p.slicer, "Cura")
        self.assertEqual(p.objects, ["bracket.stl", "knob_1"])

    def test_klipper_object_list_and_settings_are_read(self):
        p = G.parse(lines_of("EXCLUDE_OBJECT_DEFINE NAME=cube_1 CENTER=110.5,90 POLYGON=[[100,80],[121,80],[121,100],"
                             "[100,100]]\n; xy_size_compensation = 0.1\n; elefant_foot_compensation = 0.2\nM83\n"))
        self.assertEqual(p.objects, ["cube_1"])
        self.assertEqual(p.object_defs["cube_1"]["center"], (110.5, 90.0))
        self.assertEqual(len(p.object_defs["cube_1"]["polygon"]), 4)
        self.assertEqual(p.settings, {"xy_size_compensation": 0.1, "elefant_foot_compensation": 0.2})

    def test_cura_setting_blob(self):
        blob = ";SETTING_3 {\"global_quality\": \"[general]\\nversion = 4\\n[values]\\nxy_offset = -0.1\\n"
        blob += "hole_xy_offset = 0.15\\n\"}"
        p = G.parse(lines_of(blob + "\nM83\n"))
        self.assertEqual((p.settings["cura_xy_offset"], p.settings["cura_hole_xy_offset"]), (-0.1, 0.15))
        fn, _t = compensation.offsets(p.settings)
        outer, hole = fn(False)
        self.assertAlmostEqual(outer, -0.1)
        self.assertAlmostEqual(hole, 0.25)               # holes: -(-0.1) + 0.15

    def test_compensation_is_undone(self):
        true_area = 600 - math.pi * 16
        for flavor, comp in (("prusa", {"xy_size_compensation": 0.1, "elefant_foot_compensation": 0.2}),
                             ("bambu", {"xy_contour_compensation": -0.08, "xy_hole_compensation": 0.12})):
            p = os.path.join(TMP, "comp_%s.gcode" % flavor)
            fs.write("box_hole", flavor, p, comp=comp)
            prep = rebuild.prepare(p, {}, log=quiet)
            fn, text = compensation.offsets(prep.rep.settings)
            self.assertTrue(text)
            raw = slabs.plan(prep.layers, log=quiet)[0]["geom"].area
            fixed = slabs.plan(prep.layers, log=quiet, comp=fn)[0]["geom"].area
            self.assertGreater(abs(raw - true_area), 6.0)             # the file really was off
            self.assertAlmostEqual(fixed, true_area, delta=1.0)

    def test_purge_line_outside_the_object_list_is_dropped(self):
        p = os.path.join(TMP, "klipper.gcode")
        fs.write("box_hole", "plain", p, klipper_objects=True)
        prep = rebuild.prepare(p, {}, log=quiet)
        xs = [x for L in prep.layers for q in L.paths for x in q.points()[:, 0]]
        self.assertGreater(min(xs), 93.0)                              # nothing from the purge line at X5
        self.assertEqual(prep.rep.objects, ["part"])

    def test_widths_from_filament_used(self):
        p = G.parse(lines_of(read(gfile("box_hole", "cura"))))
        from unslice import raster
        L = raster.select(p, {})
        ws = [q.w for lay in L for q in lay.paths]
        self.assertAlmostEqual(sorted(ws)[len(ws) // 2], 0.42, delta=0.005)


class Readers(unittest.TestCase):
    def setUp(self):
        self.text = read(gfile("tee", "bambu"))

    def _same(self, path, **kw):
        lines, _ = readers.open_lines(path, **kw)
        self.assertEqual(list(lines), self.text.splitlines())

    def test_sliced_3mf_and_ufp(self):
        p = os.path.join(TMP, "tee.gcode.3mf")
        fs.to_3mf(self.text, p, plate=2)
        self._same(p)
        self._same(p, plate=2)
        with self.assertRaises(readers.ReadError):
            readers.open_lines(p, plate=5)
        u = os.path.join(TMP, "tee.ufp")
        fs.to_ufp(self.text, u)
        self._same(u)

    def test_model_3mf_is_refused_in_words(self):
        p = os.path.join(TMP, "model.3mf")
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("3D/3dmodel.model", "<model/>")
        with self.assertRaises(readers.ReadError) as e:
            readers.open_lines(p)
        self.assertIn("not a sliced one", str(e.exception))

    def test_binary_gcode_all_compressions(self):
        for comp in (0, 1, 2, 3):
            for mp in (False, True):
                p = os.path.join(TMP, "tee_%d_%d.bgcode" % (comp, mp))
                fs.to_bgcode(self.text, p, compression=comp, meatpack=mp)
                lines, _ = readers.open_lines(p)
                got = list(lines)
                if mp:                                  # MeatPack pads an odd line with a space; G-code ignores it
                    got = [x.rstrip() for x in got]
                    want = [x.rstrip() for x in self.text.splitlines()]
                else:
                    want = self.text.splitlines()
                self.assertEqual(got[:len(want)], want, (comp, mp))

    def test_not_gcode(self):
        p = os.path.join(TMP, "x.gcode")
        with open(p, "wb") as fh:
            fh.write(b"\x00\x01binary")
        with self.assertRaises(readers.ReadError):
            readers.open_lines(p)


class Rebuild(unittest.TestCase):
    def run_one(self, name, flavor, **kw):
        opts = kw.pop("opts", {"faces": 100000})
        src = gfile(name, flavor, **kw)
        out = os.path.join(TMP, os.path.basename(src)[:-6] + ".stl")
        rep = rebuild.rebuild(src, out, opts, log=quiet)
        import trimesh
        m = trimesh.load(out)
        return rep, m

    def check(self, rep, m, name, size, vol_tol=0.012):
        true = fs.true_volume(name)
        self.assertTrue(rep.watertight, "mesh not closed")
        self.assertTrue(m.is_watertight, "the saved STL is not closed when read back")
        self.assertEqual(len(m.split()), 1)
        self.assertLess(abs(rep.volume_mm3 - true) / true, vol_tol, "volume %.1f, true %.1f" % (rep.volume_mm3, true))
        for got, want in zip(rep.size_mm, size):
            self.assertAlmostEqual(got, want, delta=0.12)

    def test_box_with_hole_every_dialect(self):
        for flavor in ("cura", "prusa", "bambu"):
            rep, m = self.run_one("box_hole", flavor)
            self.check(rep, m, "box_hole", (30, 20, 10))
            self.assertFalse(m.contains([[0, 0, 5]])[0], "the hole was filled (%s)" % flavor)
            self.assertTrue(m.contains([[10, 0, 5]])[0])
            self.assertEqual(rep.method, "walls")

    def test_unlabelled_gcode_is_guessed_and_says_so(self):
        rep, m = self.run_one("box_hole", "plain")
        self.check(rep, m, "box_hole", (30, 20, 10), vol_tol=0.02)
        self.assertEqual(rep.method, "everything")
        self.assertTrue(any("guessed" in n for n in rep.notes))
        self.assertTrue(any("skirt" in n for n in rep.notes), rep.notes)

    def test_slope(self):
        rep, m = self.run_one("cone", "prusa")
        self.check(rep, m, "cone", (24, 24, 15))

    def test_support_is_left_out_unless_asked(self):
        rep, m = self.run_one("tee", "bambu", support=True)
        self.check(rep, m, "tee", (30, 10, 10))
        rep2, _m2 = self.run_one("tee", "bambu", support=True, opts={"faces": 0, "include_support": True})
        self.assertGreater(rep2.volume_mm3, rep.volume_mm3 + 100)     # support lines are drawn as lines, not filled

    def test_recenter_off_keeps_bed_position(self):
        rep, m = self.run_one("tee", "bambu", opts={"recenter": False, "faces": 0})
        self.assertAlmostEqual(m.bounds[0][0], 95.0, delta=0.1)
        self.assertAlmostEqual(m.bounds[0][2], 0.0, delta=0.02)

    def test_empty_file(self):
        p = os.path.join(TMP, "empty.gcode")
        with open(p, "w") as fh:
            fh.write("G28\nM104 S200\n")
        with self.assertRaises(ValueError):
            rebuild.rebuild(p, p + ".stl", {}, log=quiet)


class LayersPlan(unittest.TestCase):
    def plan(self, name, flavor, **kw):
        rep = rebuild.rebuild(gfile(name, flavor, **kw), os.path.join(TMP, "p.stl"), {"faces": 0}, log=quiet)
        return slabs.plan(rep.layers_used, log=quiet)

    def test_prismatic_parts_are_few_slabs(self):
        self.assertEqual([p["kind"] for p in self.plan("box_hole", "cura")], ["extrude"])
        self.assertEqual([p["kind"] for p in self.plan("tee", "bambu", support=True)], ["extrude", "extrude"])

    def test_a_stepped_loft_keeps_the_volume(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import slabstep
        piece = {"kind": "loft", "sections": [{"z": 0.0, "wkt": "POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0))"},
                                              {"z": 1.0, "wkt": "POLYGON ((0 0, 2 0, 2 2, 0 2, 0 0))"},
                                              {"z": 2.0, "wkt": "POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))"}]}
        rungs = slabstep.sections_as_slabs(piece)
        self.assertEqual(len(rungs), 3)
        self.assertAlmostEqual(rungs[0]["z0"], 0.0)
        self.assertAlmostEqual(rungs[-1]["z0"] + rungs[-1]["h"], 2.0)
        from shapely import wkt as W
        made = sum(W.loads(r["wkt"]).area * r["h"] for r in rungs)
        self.assertAlmostEqual(made, slabstep.expected_volume(piece), places=6)

    def test_a_stepped_loft_stacks_every_layer_when_known(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import slabstep
        sq = "POLYGON ((0 0, 4 0, 4 4, 0 4, 0 0))"
        notch = "POLYGON ((0 0, 4 0, 4 1.5, 3 1.5, 3 2.5, 4 2.5, 4 4, 0 4, 0 0))"   # engraving between the sections
        lay = [{"kind": "extrude", "z0": 0.2 * k, "h": 0.2, "wkt": w} for k, w in enumerate([sq, sq, notch, notch, sq])]
        piece = {"kind": "loft", "sections": [{"z": 0.0, "wkt": sq}, {"z": 1.0, "wkt": sq}], "layers": lay}
        rungs = slabstep.sections_as_slabs(piece)
        self.assertEqual([round(r["h"], 6) for r in rungs], [0.4, 0.4, 0.2])   # same neighbours merged, notch kept
        self.assertAlmostEqual(slabstep.expected_volume(piece), 16 * 0.6 + 15 * 0.4)

    def test_fill_engraving_fills_shallow_notches_only(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import slabs
        from shapely import wkt as W
        shallow = W.loads("POLYGON ((0 0, 10 0, 10 2, 6 2, 6 1.5, 5 1.5, 5 2, 0 2, 0 0))")      # 0.5 mm deep notch
        f, added, deepest = slabs.fill_engraving(shallow, 1.2)
        self.assertEqual(len(f.exterior.coords) - 1, 4)                                     # back to a clean rectangle
        self.assertAlmostEqual(f.area, 20.0, places=2)
        self.assertAlmostEqual(added, 0.5, places=2)
        deep = W.loads("POLYGON ((0 0, 10 0, 10 4, 6 4, 6 1, 5 1, 5 4, 0 4, 0 0))")            # a 3 mm slot: part of the shape
        f2, added2, _ = slabs.fill_engraving(deep, 1.2)
        self.assertAlmostEqual(f2.area, deep.area, places=2)
        self.assertEqual(added2, 0.0)

    def _bar_layers(self, n=40, h=0.2, drift=0.15, notch_from=15, notch_to=25, jump_at=None):
        """A 10 x 2 mm bar leaning over (its outline drifts `drift` mm in Y per layer), with a 1 mm wide, 0.6 mm deep
        notch in one face for some layers, and optionally a 2 mm step sideways at one layer."""
        from collections import namedtuple
        from shapely.geometry import box
        Lyr = namedtuple("Lyr", "z h")
        layers, geoms = [], []
        for i in range(n):
            y = i * drift + (2.0 if jump_at is not None and i >= jump_at else 0.0)
            g = box(0, y, 10, y + 2)
            if notch_from <= i < notch_to:
                g = g.difference(box(4.5, y - 0.1, 5.5, y + 0.6))     # cut into the low face, 0.6 mm deep
            layers.append(Lyr(round((i + 1) * h, 6), h))
            geoms.append(g)
        return layers, geoms

    def test_recognise_fits_a_leaning_bar_and_keeps_its_engraving(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import recognise
        layers, geoms = self._bar_layers()
        logs = []
        printed_calls = []
        pieces = recognise.plan(layers, geoms, 0.05, 0.02, 1.2, logs.append,
                                lambda ls, gs, b: printed_calls.append(b) or [{"kind": "extrude"}])
        fitted = [p for p in pieces if p.get("fit")]
        self.assertEqual(len(fitted), 1, logs)
        p = fitted[0]
        self.assertEqual(p["fit"], "corners")
        self.assertEqual(len(p["sections"][0][1]), 4)                      # four corners, one smooth face per side
        self.assertEqual(len(p["features"]), 1)                            # the notch, cut back in afterwards
        f = p["features"][0]
        self.assertAlmostEqual(f["depth"], 0.6, delta=0.1)
        self.assertEqual(len(f["slices"]), 10)
        self.assertIn("bands", f["ways"][0])                               # tangent-plane bands first, as printed after
        self.assertIn("steps", f["ways"][-1])
        self.assertTrue(any("0.30 mm or shallower" in s for s in logs))

    def test_recognise_splits_at_a_real_step(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import recognise
        layers, geoms = self._bar_layers(n=40, notch_from=99, notch_to=99, jump_at=20)
        pieces = recognise.plan(layers, geoms, 0.05, 0.02, 1.2, lambda s: None,
                                lambda ls, gs, b: [{"kind": "extrude", "base": b}])
        fitted = [p for p in pieces if p.get("fit")]
        self.assertEqual(len(fitted), 2)                                   # below and above the step, never across it
        tops = [p["sections"][-1][0] for p in fitted]
        self.assertTrue(any(abs(t - 4.0) < 0.21 for t in tops), tops)    # the lower run ends at the step (layer 20)

    def test_recognise_builds_a_smooth_bar_with_its_notch(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import recognise, slabs, stepper
        layers, geoms = self._bar_layers()
        pieces = recognise.plan(layers, geoms, 0.05, 0.02, 1.2, lambda s: None,
                                lambda ls, gs, b: slabs._pieces(ls, gs, 0.05, 0.02, slabs._topology, b))
        out = os.path.join(TMP, "recognise_bar.step")
        logs = []
        ok, msg = stepper.convert_layers(slabs.to_json(pieces), None, out, tol=0.02, max_dev=0.6, log=logs.append,
                                         extra={"loft_dev": 0.4})
        self.assertTrue(ok, msg + "\n" + "\n".join(logs[-15:]))
        f = stepper.LAST_FACTS
        self.assertTrue(f["valid"])
        self.assertEqual((f["cut"], f["cuts"]), (1, 1))                    # the notch is back
        self.assertLess(f["faces"], 120)                                   # as printed: 40 layers x 4 sides and more
        self.assertLess(f["max_dev"], 0.6)

    def _thread_stack(self, hand=1, starts=1, pitch=1.25, major=8.0, n=50, h=0.2, shape="thread"):
        from collections import namedtuple
        from shapely.geometry import Point, Polygon
        Lyr = namedtuple("Lyr", "z h")
        minor = major - 1.2268 * pitch
        layers, geoms = [], []
        for i in range(n):
            z = (i + 0.5) * h
            if shape == "thread":
                pts = []
                for k in range(360):
                    th = 2 * math.pi * k / 360
                    s = ((starts * th - hand * 2 * math.pi * z / pitch) / (2 * math.pi)) % 1.0
                    v = 1 - abs(2 * s - 1)
                    r = minor / 2 + (major - minor) / 2 * min(1.0, max(0.0, (v - 0.125) / 0.75))
                    pts.append((50 + r * math.cos(th), 50 + r * math.sin(th)))
                g = Polygon(pts)
            elif shape == "hex":
                g = Polygon([(50 + 6 * math.cos(math.radians(60 * k)), 50 + 6 * math.sin(math.radians(60 * k)))
                             for k in range(6)])
            else:
                g = Point(50, 50).buffer(4, 128)
            layers.append(Lyr(round((i + 1) * h, 6), h))
            geoms.append(g)
        return layers, geoms

    def test_threads_found_with_size_pitch_and_hand(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import threads
        for hand, name in ((1, "right"), (-1, "left")):
            found = threads.detect(*self._thread_stack(hand=hand))
            self.assertEqual(len(found), 1, name)
            t = found[0]
            self.assertEqual(t["hand"], name)
            self.assertEqual(t["kind"], "external")
            self.assertAlmostEqual(t["pitch"], 1.25, delta=0.02)
            self.assertAlmostEqual(t["major"], 8.0, delta=0.1)
            self.assertAlmostEqual(t["minor"], 8.0 - 1.2268 * 1.25, delta=0.1)
            self.assertEqual(t["standard"]["name"], "M8")
            self.assertEqual(t["starts"], 1)
        two = threads.detect(*self._thread_stack(starts=2, pitch=1.5, major=12.0))[0]
        self.assertEqual(two["starts"], 2)
        self.assertAlmostEqual(two["pitch"], 1.5, delta=0.03)                # pitch, not lead
        self.assertAlmostEqual(two["lead"], 3.0, delta=0.06)

    def test_threads_not_found_on_hexes_holes_or_engraving(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import threads
        self.assertEqual(threads.detect(*self._thread_stack(shape="hex")), [])     # deep enough, never turns
        self.assertEqual(threads.detect(*self._thread_stack(shape="circle")), [])  # turns, but nothing to see
        layers, geoms = self._bar_layers()                                          # the engraved, leaning bar
        self.assertEqual(threads.detect(layers, geoms), [])

    def test_threads_become_plain_cylinders_on_request(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import threads
        layers, geoms = self._thread_stack()
        found = threads.detect(layers, geoms)
        out = threads.as_cylinders(geoms, found)
        for i in found[0]["layers"]:
            g = out[i]
            r = math.sqrt(g.area / math.pi)
            self.assertAlmostEqual(r, found[0]["major"] / 2, delta=0.01)          # outside thread: major diameter

    @NEEDS_TOOLBOX
    def test_threads_marked_in_the_step(self):
        out = os.path.join(TMP, "bolt_marked.step")
        r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "unslice", gfile("bolt", "cura"),
                            out, "--step", "layers", "--threads", "mark"], capture_output=True, text=True,
                           env=dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins")), timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("close to M8 x 1.25 external thread, right-hand", r.stdout + r.stderr)
        text = read(out, "rb").decode("latin-1")
        self.assertIn("(Unslice): M8 x 1.25 RH external", text)                      # the part, named
        self.assertRegex(text.replace("\n", ""), r"PRODUCT\(\s*'Thread 1: M8 x 1\.25 RH external, major")
        self.assertIn("FILE_DESCRIPTION(('Rebuilt by Unslice", text)
        self.assertGreaterEqual(text.count("CIRCLE("), 4)
        self.assertTrue(os.path.exists(os.path.join(TMP, "bolt_marked_threads.txt")))

    def test_heartbeat_times_each_step_on_its_own(self):
        sys.path.insert(0, os.path.join(REPO, "plugins"))
        from unslice import rebuild
        out = []
        hb = rebuild.Heartbeat(out.append, every=0.0)
        hb.t0 -= 600                                                       # ten minutes already spent on an earlier step
        hb("layer", 1, 244)
        self.assertIn("estimating", out[-1])                               # no wild guess from one layer
        hb.start -= 10
        hb("layer", 122, 244)
        self.assertRegex(out[-1], r"about (9|10|11) s left")               # from this step's own pace

    def test_a_cone_is_one_loft_through_two_sections(self):
        pl = self.plan("cone", "prusa")
        self.assertEqual([p["kind"] for p in pl], ["loft"])
        self.assertEqual(len(pl[0]["sections"]), 2)

    def test_exact_outline_of_the_hole(self):
        pl = self.plan("box_hole", "bambu")
        g = pl[0]["geom"]
        self.assertAlmostEqual(g.area, 600 - math.pi * 16, delta=1.0)
        self.assertEqual(len(g.interiors), 1)


@NEEDS_TOOLBOX
class InTheToolbox(unittest.TestCase):
    env = None

    @classmethod
    def setUpClass(cls):
        cls.env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))

    def cli(self, *args, timeout=600):
        return subprocess.run([sys.executable, "-E", "-s", os.path.join(TOOLBOX, "run_tostep.py"), *args],
                              cwd=TOOLBOX, env=self.env, capture_output=True, text=True, timeout=timeout)

    def test_manifest_is_valid_and_listed(self):
        from tostep.core import manifest
        m = manifest.load(os.path.join(REPO, "plugins", "unslice", "manifest.toml"), package="unslice")
        self.assertEqual(m.kind, "unslice")
        r = self.cli("plugins")
        self.assertIn("unslice", r.stdout)
        self.assertNotIn("unslice:", r.stdout.split("Problems")[-1] if "Problems" in r.stdout else "")

    def step_faces(self, path):
        from collections import Counter
        from tostep.plugins.mesh2step import classic as core
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        s = core.read_step(path)
        kinds = Counter(BRepAdaptor_Surface(core._cast("Face", x)).GetType().name.replace("GeomAbs_", "")
                        for x in core._explore(s, core.TopAbs_FACE))
        return kinds, core._volume(s)

    def test_layers_route_box_with_hole(self):
        out = os.path.join(TMP, "box.step")
        r = self.cli("unslice", gfile("box_hole", "bambu"), out)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        kinds, vol = self.step_faces(out)
        self.assertEqual(kinds.get("Cylinder"), 1, kinds)            # the hole is a true cylinder
        self.assertLessEqual(sum(kinds.values()), 20)
        self.assertAlmostEqual(vol, fs.true_volume("box_hole"), delta=0.003 * fs.true_volume("box_hole"))
        self.assertTrue(os.path.isfile(out[:-5] + ".stl"))

    def test_the_stl_comes_from_the_step_when_the_layers_route_works(self):
        import trimesh
        out = os.path.join(TMP, "boxstl.step")
        r = self.cli("unslice", gfile("box_hole", "prusa"), out)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        self.assertIn("STL was made from the STEP", r.stdout)
        self.assertNotIn("Surface:", r.stdout)                           # the heavy mesh step never ran
        m = trimesh.load(out[:-5] + ".stl")
        self.assertTrue(m.is_watertight)
        self.assertLess(len(m.faces), 3000)
        for got, want in zip(sorted(m.extents), (10, 20, 30)):
            self.assertAlmostEqual(got, want, delta=0.01)
        self.assertAlmostEqual(m.volume, fs.true_volume("box_hole"), delta=0.002 * fs.true_volume("box_hole"))

    def test_a_compensated_file_comes_back_at_design_size(self):
        import trimesh
        p = os.path.join(TMP, "comp_prusa.gcode")
        fs.write("box_hole", "prusa", p, comp={"xy_size_compensation": 0.1, "elefant_foot_compensation": 0.2})
        out = os.path.join(TMP, "comp.step")
        r = self.cli("unslice", p, out)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        m = trimesh.load(out[:-5] + ".stl")
        for got, want in zip(sorted(m.extents), (10, 20, 30)):
            self.assertAlmostEqual(got, want, delta=0.02)
        r2 = self.cli("unslice", p, os.path.join(TMP, "comp2.step"), "--keep-compensation")
        m2 = trimesh.load(os.path.join(TMP, "comp2.stl"))
        self.assertGreater(m2.extents[2] + m2.extents[1] + m2.extents[0], 60.15)    # left at the printed size

    def test_support_and_adhesion_come_out_as_bodies_of_their_own(self):
        import trimesh
        src = gfile("tee", "bambu", support=True)
        out = os.path.join(TMP, "bodies.step")
        r = self.cli("unslice", src, out)                                   # without the option: adhesion only
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        self.assertTrue(os.path.exists(out[:-5] + "_adhesion.step"))
        self.assertTrue(os.path.exists(out[:-5] + "_adhesion.stl"))
        self.assertFalse(os.path.exists(out[:-5] + "_support.stl"))
        self.assertIn("not exported", r.stdout)
        out2 = os.path.join(TMP, "bodies2.step")
        r = self.cli("unslice", src, out2, "--support-body")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        part = trimesh.load(out2[:-5] + ".stl")
        adh = trimesh.load(out2[:-5] + "_adhesion.stl")
        sup = trimesh.load(out2[:-5] + "_support.stl")
        self.assertAlmostEqual(part.volume, 1800.0, delta=2.0)               # the part is not changed by them
        for m in (adh, sup):
            self.assertTrue(m.is_watertight)
        self.assertAlmostEqual(adh.extents[2], 0.2, delta=0.02)               # a one-layer brim/skirt
        self.assertLess(sup.bounds[1][2], 6.5)                                # support lives under the overhang
        self.assertGreater(sup.volume, 100.0)
        self.assertLessEqual(sup.volume, 1500.0)
        self.assertGreaterEqual(sup.bounds[0][0], part.bounds[0][0] - 1.0)    # moved the same way as the part

    def test_layers_route_tee_and_cone(self):
        for name, flavor, kw, maxf in (("tee", "bambu", {"support": True}, 12), ("cone", "prusa", {}, 4)):
            out = os.path.join(TMP, name + ".step")
            r = self.cli("unslice", gfile(name, flavor, **kw), out)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:])
            kinds, vol = self.step_faces(out)
            self.assertLessEqual(sum(kinds.values()), maxf, kinds)
            self.assertAlmostEqual(vol, fs.true_volume(name), delta=0.003 * fs.true_volume(name))

    def test_sliced_3mf_through_the_toolbox(self):
        p = os.path.join(TMP, "tee2.gcode.3mf")
        fs.to_3mf(read(gfile("tee", "bambu")), p)
        r = self.cli("unslice", p, os.path.join(TMP, "tee2.step"))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])

    def test_a_silent_converter_is_stopped(self):
        from unslice import stepper
        os.environ["UNSLICE_TEST_STEP_HANG"] = "1"
        try:
            t0 = time.time()
            ok, why = stepper._run_worker("x.stl", os.path.join(TMP, "never.step"), {}, quiet, quiet, 3)
            self.assertFalse(ok)
            self.assertIn("said nothing", why)
            self.assertLess(time.time() - t0, 20)
        finally:
            os.environ.pop("UNSLICE_TEST_STEP_HANG", None)


class Repository(unittest.TestCase):
    def test_licence_header_on_every_source_file(self):
        bad = []
        for pat in ("plugins/**/*.py", "tools/*.py", "tests/*.py", "*.sh", "*.command", "*.bat", "plugins/**/*.toml"):
            for f in glob.glob(os.path.join(REPO, pat), recursive=True):
                head = read(f)[:600]
                if "Required Notice: Copyright Matthew Armstrong" not in head or "PolyForm Noncommercial" not in head:
                    bad.append(os.path.relpath(f, REPO))
        self.assertEqual(bad, [])

    def test_launchers(self):
        for n in ("Unslice-Linux.sh", "Unslice-Mac.command"):
            p = os.path.join(REPO, n)
            self.assertTrue(os.stat(p).st_mode & stat.S_IXUSR, n + " is not executable")
            self.assertNotIn(b"\r\n", read(p, "rb"))
        self.assertIn(b"\r\n", read(os.path.join(REPO, "Unslice-Windows.bat"), "rb"))

    def test_versions_agree(self):
        from unslice import __version__
        man = read(os.path.join(REPO, "plugins", "unslice", "manifest.toml"))
        self.assertIn('version = "%s"' % __version__, man)
        self.assertIn(__version__, read(os.path.join(REPO, "CHANGELOG.md")))
        import json
        pj = json.loads(read(os.path.join(REPO, "plugins", "unslice", "plugin.json")))
        self.assertEqual(pj["version"], __version__)
        # 0.3.2: one plug-in; the helper plug-ins of 0.2.9-0.3.1 are gone
        for gone in ("unslice_stl", "unslice_laser", "unslice_cnc", "unslice_bodies"):
            self.assertFalse(os.path.exists(os.path.join(REPO, "plugins", gone)), gone)

    @NEEDS_TOOLBOX
    def test_stl_only_skips_the_step(self):
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
        r = subprocess.run([sys.executable, "-c", "from tostep.core import registry as r; reg = r.discover(fresh=True); "
                            "print(sorted(reg.plugins)); print(reg.errors)"], capture_output=True, text=True,
                           env=dict(env, PYTHONPATH=TOOLBOX), timeout=120)
        self.assertIn("'unslice'", r.stdout, r.stderr)
        self.assertIn("[]", r.stdout.splitlines()[-1])                 # no registry errors
        for extra, name in ((["--stl-only"], "stl_flag"), ([], "stl_ext")):   # the flag, or an .stl output name
            out = os.path.join(TMP, name + ".stl")
            t = time.time()
            r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "unslice",
                                gfile("box_hole", "cura"), out, *extra], capture_output=True, text=True, env=env,
                               timeout=600)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
            self.assertIn("STL only: no STEP will be made", r.stdout + r.stderr)
            self.assertFalse(os.path.exists(os.path.join(TMP, name + ".step")))
            import trimesh
            m = trimesh.load(out)
            self.assertTrue(m.is_watertight)
            self.assertAlmostEqual(m.volume, 5497.4, delta=5497.4 * 0.02)
            self.assertLess(time.time() - t, 120)

    def test_dropin_manifest_and_pack(self):
        import json, re, zipfile
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import pack_dropin
        folder = os.path.join(REPO, "plugins", "unslice")
        m = json.loads(read(os.path.join(folder, "plugin.json")))
        for k in ("id", "name", "version", "entry", "hosts"):
            self.assertTrue(m.get(k), k)
        self.assertTrue(re.match(r"^[a-z0-9][a-z0-9_-]{1,47}$", m["id"]))
        self.assertTrue(re.match(r"^\d+\.\d+\.\d+(-[a-z0-9]+)?$", m["version"]))
        self.assertTrue(m["entry"].endswith(".py") and os.path.isfile(os.path.join(folder, m["entry"])))
        for lo_hi in m["hosts"].values():
            self.assertEqual(len(lo_hi), 2)
            self.assertTrue(all(isinstance(x, int) for x in lo_hi))
        os.makedirs(os.path.join(folder, "__pycache__"), exist_ok=True)
        out = pack_dropin.pack(os.path.join(TMP, "dropin.zip"))
        with zipfile.ZipFile(out) as z:
            names = z.namelist()
            self.assertTrue(all(n.startswith("unslice/") for n in names))
            self.assertIn("unslice/plugin.json", names)
            self.assertIn("unslice/manifest.toml", names)
            self.assertFalse([n for n in names if "__pycache__" in n or n.endswith(".pyc")])
            z.extractall(os.path.join(TMP, "dropin"))
        if not TOOLBOX:
            return
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(TMP, "dropin"))
        r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "plugins"], env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertIn("unslice", r.stdout + r.stderr)


def mfile(kind):
    """A laser or CNC test file from tools/fake_machine.py (known answers in its *_true())."""
    sys.path.insert(0, os.path.join(REPO, "tools"))
    import fake_machine
    path = os.path.join(TMP, "m_%s.%s" % (kind, "gcode" if kind == "laser" else "nc"))
    if not os.path.exists(path):
        getattr(fake_machine, kind)(path)
    return path


class Machines(unittest.TestCase):
    """0.3.0: laser and CNC router G-code."""

    def test_guess_tells_printer_laser_and_cnc_apart(self):
        from unslice import machine
        for path, kind in ((gfile("box_hole", "cura"), "print"), (gfile("tee", "bambu"), "print"),
                           (mfile("laser"), "laser"), (mfile("cnc"), "cnc"), (mfile("vcarve"), "cnc")):
            with open(path, encoding="utf-8") as fh:
                g = machine.guess(fh)
            self.assertEqual(g["kind"], kind, (path, g))
        self.assertIn("switch the mode", machine.mismatch_warning({"kind": "print", "why": ["E"]}, "cnc"))
        self.assertEqual(machine.mismatch_warning({"kind": "cnc", "why": []}, "cnc"), "")
        self.assertEqual(machine.mismatch_warning({"kind": "unknown", "why": []}, "laser"), "")

    def test_toolpath_arcs_inches_and_relative_moves(self):
        from unslice import machine
        tp = machine.parse(lines_of("G21 G90\nM3 S1000\nG0 X10 Y0\nG1 Z-1\nG2 X10 Y0 I-10 J0 F500\n"
                                     "G91\nG1 X5\nG90\nG20\nG1 X1 Y1\n"), "cnc")
        s = tp.seg
        arc = s[2:-2]
        r = np.hypot(arc[:, 3], arc[:, 4])
        self.assertTrue(np.allclose(r, 10.0, atol=1e-6))                 # the circle round the origin, R10
        self.assertLess(10.0 - np.hypot(*(arc[:, 3:5] + arc[:, 0:2]).T / 2).min(), 0.011)   # chords within 0.01 mm
        self.assertTrue(np.allclose(s[-2, 3:5], (15.0, 0.0)))            # G91: 5 mm on from X10
        self.assertTrue(np.allclose(s[-1, 3:5], (25.4, 25.4)))           # G20: inches
        said = machine.tool_from_comments(machine.parse(lines_of("(T1 D=6.35 CR=0. - ball end mill)\nG1 X1\n"), "cnc"))
        self.assertEqual((said["d"], said["shape"]), (6.35, "ball"))

    def test_laser_part_kerf_holes_and_raster_engraving(self):
        from unslice import laser, machine
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_machine
        with open(mfile("laser"), encoding="utf-8") as fh:
            tp = machine.parse(fh, "laser")
        for kerf in (0.0, 0.15, 0.3):
            cuts, lines, spacing = laser.classify(tp, kerf)
            part, engr, _ = laser.geometry(cuts, lines, kerf, spacing)
            t = fake_machine.laser_true(kerf)
            self.assertEqual(len(cuts), 3)                               # two passes counted once each
            self.assertAlmostEqual(spacing, 0.1, places=3)
            self.assertAlmostEqual(part.area, t["part_area"], delta=0.5)   # kerf taken off both sides of every cut
            self.assertEqual(sum(len(g.interiors) for g in getattr(part, "geoms", [part])), 2)
            self.assertAlmostEqual(engr.area, (20 + kerf) * (8 + kerf), delta=4.0)   # rows closed into an area

    @NEEDS_TOOLBOX
    def test_laser_end_to_end_dxf_svg_step(self):
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
        out = os.path.join(TMP, "laser_out.step")
        r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "unslice", mfile("laser"), out, "--mode", "laser",
                            "--kerf", "0.15", "--thickness", "3", "--engrave-depth", "0.2"],
                           capture_output=True, text=True, env=env, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        base = out[:-5]
        for ext in (".dxf", ".svg", ".stl"):
            self.assertTrue(os.path.getsize(base + ext) > 100, ext)
        dxf = read(base + ".dxf")
        for layer in ("PART", "ENGRAVE", "CUT_PATH"):
            self.assertIn(layer, dxf)
        import trimesh
        m = trimesh.load(base + ".stl")
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_machine
        want = fake_machine.laser_true(0.15)["part_area"] * 3 - (20.15 * 8.15 + 2.0) * 0.2
        self.assertTrue(m.is_watertight)
        self.assertAlmostEqual(m.volume, want, delta=want * 0.002)
        self.assertTrue(np.allclose(m.extents, (59.85, 39.85, 3.0), atol=0.01))

    @NEEDS_TOOLBOX
    def test_cnc_exact_route_keeps_the_part_and_drops_the_frame(self):
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
        out = os.path.join(TMP, "cnc_out.step")
        r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "unslice", mfile("cnc"), out, "--mode", "cnc"],
                           capture_output=True, text=True, env=env, timeout=600)
        log = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, log[-3000:])
        self.assertIn("from the file's comments", log)                   # T1 D=6. read from the Fusion-style comment
        self.assertIn("2.5D job", log)
        self.assertIn("(the frame) dropped", log)
        import trimesh
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_machine
        t = fake_machine.cnc_true()
        m = trimesh.load(out[:-5] + ".stl")
        self.assertTrue(m.is_watertight)
        self.assertTrue(np.allclose(m.extents, t["size"], atol=0.01))
        self.assertAlmostEqual(m.volume, t["volume"], delta=t["volume"] * 0.001)
        from tostep.plugins.mesh2step import classic as core
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        back = core.read_step(out)
        kinds = [BRepAdaptor_Surface(core._cast("Face", f)).GetType().name for f in core._explore(back, core.TopAbs_FACE)]
        self.assertTrue(any("Cylinder" in k for k in kinds), kinds)    # the round pocket and the hole are true arcs

    @NEEDS_TOOLBOX
    def test_cnc_height_map_route_for_a_v_bit(self):
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
        out = os.path.join(TMP, "v_out.step")
        r = subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), "unslice", mfile("vcarve"), out, "--mode", "cnc",
                            "--stock-thickness", "5", "--keep", "all"], capture_output=True, text=True, env=env,
                           timeout=600)
        log = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, log[-3000:])
        self.assertIn("Height map route (vbit", log)
        import trimesh
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_machine
        m = trimesh.load(out[:-5] + ".stl")
        self.assertTrue(m.is_watertight)
        removed = m.extents[0] * m.extents[1] * 5 - m.volume
        self.assertAlmostEqual(removed, fake_machine.vcarve_true()["removed"], delta=1.5)
        from tostep.plugins.mesh2step import classic as core
        sv = core._volume(core.read_step(out))
        self.assertGreaterEqual(sv, m.volume - 0.5)                      # terraces never cut deeper than the tool
        self.assertLess(sv - m.volume, 5.0)

    def test_tool_shapes(self):
        from unslice import cnc
        r = np.array([0.0, 1.0, 3.0, 3.5])
        self.assertTrue(np.allclose(cnc.tool_profile("flat", 3.0, 90, r)[:3], 0.0))
        self.assertTrue(np.isinf(cnc.tool_profile("flat", 3.0, 90, r)[3]))
        self.assertAlmostEqual(cnc.tool_profile("ball", 3.0, 90, r)[2], 3.0)
        self.assertAlmostEqual(cnc.tool_profile("vbit", 3.0, 90, r)[1], 1.0)
        self.assertAlmostEqual(cnc.tool_profile("vbit", 3.0, 60, r)[1], 1 / math.tan(math.radians(30)))

    def test_height_mesh_is_closed_and_the_right_way_out(self):
        from unslice import cnc, meshio
        H = np.zeros((20, 30), np.float32)
        H[5:10, 5:20] = -2.0
        v, f = cnc.height_mesh(H, 0.0, 0.0, 0.5, -5.0)
        self.assertTrue(meshio.closed_check(v, f))
        vol = meshio.signed_volume(v, f)
        self.assertGreater(vol, 0)
        self.assertAlmostEqual(vol, 14.5 * 9.5 * 5 - 2.0 * (5 * 15 * 0.25), delta=10.0)


class PrinterFixes(unittest.TestCase):
    """0.3.0, from a real Bambu Studio plate (a jewellery set) that took over an hour."""

    def test_bambu_object_labels_are_read(self):
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_slicer
        path = os.path.join(TMP, "charms.gcode")
        fake_slicer.write("charms", "bambu", path, bambu_objects=True)
        from unslice import gcode as G
        with open(path, encoding="utf-8") as fh:
            p = G.parse(fh)
        self.assertEqual(len(p.objects), 6, p.objects)
        self.assertTrue(all(o.startswith("label ") for o in p.objects))

    def test_thinning_says_why_and_tries_a_bigger_target(self):
        from unslice import rebuild
        import trimesh
        a = trimesh.creation.icosphere(subdivisions=5, radius=10.0)
        b = trimesh.creation.icosphere(subdivisions=5, radius=4.0)
        b.apply_translation((30, 0, 0))
        v = np.vstack([a.vertices, b.vertices])
        f = np.vstack([a.faces, b.faces + len(a.vertices)])
        logs = []
        tv, tf = rebuild._thin(v, f, 2000, True, logs.append)
        from unslice import meshio
        self.assertTrue(meshio.closed_check(tv, tf))
        self.assertLess(len(tf), len(f))
        self.assertTrue(any("Thinned to" in s for s in logs), logs)


class PlateBodies(unittest.TestCase):
    """0.3.1: choose bodies before rebuilding (the toolbox's 0.12.4 recipe, for sliced plates)."""

    def _layers(self, labels):
        sys.path.insert(0, os.path.join(REPO, "tools"))
        import fake_slicer
        path = os.path.join(TMP, "plate_%s.gcode" % labels)
        if not os.path.exists(path):
            fake_slicer.write("charms", "bambu", path, bambu_objects=labels)
        from unslice import rebuild
        return rebuild.read_layers(path, {"plate": 0})[1], path

    def test_labels_and_footprints_find_the_same_bodies_in_the_same_order(self):
        from unslice import plate
        a, how_a = plate.find(self._layers(True)[0])
        b, how_b = plate.find(self._layers(False)[0])
        self.assertEqual((how_a, how_b), ("objects", "footprints"))
        self.assertEqual(len(a), 6)
        self.assertEqual(len(b), 6)
        for x, y in zip(a, b):                                       # numbered by box corner: same body, same number
            self.assertTrue(np.allclose(x.lo, y.lo, atol=0.01) and np.allclose(x.hi, y.hi, atol=0.01))
        self.assertTrue(all(x.lo[0] <= y.lo[0] + 1e-6 for x, y in zip(a, a[1:])))   # left to right
        info = plate.describe(self._layers(True)[0])
        self.assertEqual(info["count"], 6)
        self.assertTrue(all(r["tris"] and r["plastic"] > 0 for r in info["bodies"]))

    def test_leaving_out_and_the_refusals(self):
        from unslice import plate
        layers, _ = self._layers(True)
        before = sum(len(L.paths) for L in layers)
        bodies, _how = plate.find(layers)
        gone = len(bodies[1].paths) + len(bodies[3].paths)
        logs = []
        kept = plate.apply(layers, "2, 4", 6, logs.append)
        self.assertEqual(sum(len(L.paths) for L in kept), before - gone)
        self.assertIn("Left out 2 of 6 bodies", logs[0])
        for bad, expect, words in (("1,2,3,4,5,6", 6, "nothing to rebuild"), ("7", 6, "does not exist"),
                                   ("2", 5, "out of date"), ("x", 6, "not a body number")):
            layers, _ = self._layers(True)
            with self.assertRaises(ValueError) as cm:
                plate.apply(layers, bad, expect)
            self.assertIn(words, str(cm.exception))
        layers, _ = self._layers(True)
        self.assertIs(plate.apply(layers, "", 6), layers)            # nothing unticked: nothing changes

    @NEEDS_TOOLBOX
    def test_command_line_lists_then_leaves_out(self):
        _layers, path = self._layers(True)
        env = dict(os.environ, TOSTEP_PLUGIN_PATH=os.path.join(REPO, "plugins"))
        run = lambda *a: subprocess.run([sys.executable, os.path.join(TOOLBOX, "run_tostep.py"), *a],
                                        capture_output=True, text=True, env=env, timeout=600)
        js = os.path.join(TMP, "plate_list.json")
        r = run("unslice", path, js, "--bodies")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("6 bodies (the slicer's objects)", r.stdout)
        import json
        with open(js, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["count"], 6)
        out = os.path.join(TMP, "plate_kept.stl")
        r = run("unslice", path, out, "--leave-out", "2", "--leave-out", "6")
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("Left out 2 of 6 bodies", r.stdout)
        import trimesh
        self.assertEqual(len(trimesh.load(out).split(only_watertight=False)), 4)


class OnePlugin(unittest.TestCase):
    """0.3.2: every mode is the one Unslice plug-in, and the web hook puts every file in the project folder."""

    def test_names_for_every_mode(self):
        import unslice
        cases = [({}, "part_unsliced.step"), ({"stl_only": True}, "part_unsliced.stl"),
                 ({"machine": "cnc"}, "part_cnc.step"), ({"machine": "laser"}, "part_laser.step"),
                 ({"task": "list_bodies"}, "part_bodies.json"), ({"machine": "cnc", "stl_only": True}, "part_cnc.step")]
        for params, want in cases:
            self.assertEqual(unslice.out_name("part", unslice.task_of(params)), want, params)
        self.assertEqual(unslice.task_of({}, "x.stl"), "stl")

    def test_web_hook_sends_extras_to_the_project_folder(self):
        from unslice import web

        class Ctx:
            stem, dest_dir = "plate.gcode", os.path.join(TMP, "Files", "plate")
        for params, name, stl in (({}, "plate_unsliced.step", True), ({"machine": "laser"}, "plate_laser.step", False),
                                  ({"machine": "cnc"}, "plate_cnc.step", False),
                                  ({"stl_only": True}, "plate_unsliced.stl", False),
                                  ({"task": "list_bodies"}, "plate_bodies.json", False)):
            c = Ctx()
            p = web.prepare_job(None, c, params)
            self.assertEqual(c.stem, name)
            self.assertEqual(p["extras_base"], os.path.join(Ctx.dest_dir, os.path.splitext(name)[0]))
            self.assertEqual("stl_out" in p, stl)

    @NEEDS_TOOLBOX
    def test_laser_extras_land_beside_the_result_not_in_the_work_folder(self):
        """The toolbox copies only the job's main file out of its work folder (the 0.3.0-0.3.1 bug)."""
        from tostep.core.job import Job
        import unslice
        work, dest = os.path.join(TMP, "work"), os.path.join(TMP, "Files", "cut")
        os.makedirs(work, exist_ok=True)
        os.makedirs(dest, exist_ok=True)

        class Ctx:
            stem, dest_dir = "cut", dest
        p = unslice.web.prepare_job(None, Ctx(), {"machine": "laser", "kerf": 0.15, "thickness": 3.0,
                                                   "engrave_depth": 0.2, "cuts": "auto"})
        job = Job(plugin="unslice", kind="unslice", src=mfile("laser"), out=os.path.join(work, "abc123.step"),
                  params=p, scale=1.0, log=lambda s: None, progress=lambda f: None)
        unslice.run(job)
        self.assertTrue(os.path.getsize(os.path.join(work, "abc123.step")) > 1000)     # the result, for the toolbox
        for ext in (".dxf", ".svg", ".stl"):
            self.assertTrue(os.path.exists(os.path.join(dest, "cut_laser" + ext)), ext)
            self.assertFalse(os.path.exists(os.path.join(work, "abc123" + ext)), ext)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
