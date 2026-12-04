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


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
