# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
The G-code → STEP tab in the toolbox's real page, in a headless Chromium (Playwright): drop a sliced file,
press Unslice, wait for the result. Skipped when the toolbox or Playwright's Chromium is not there.

    python tests/test_browser.py --shots docs/images      # also saves the screenshots used in the README
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "tools"))
from test_unslice import TOOLBOX  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:                                    # pragma: no cover
    sync_playwright = None

SHOTS = None


@unittest.skipUnless(TOOLBOX and sync_playwright, "needs Twoo STEP CAD Toolbox and Playwright")
class Tab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["TOSTEP_PLUGIN_PATH"] = os.path.join(REPO, "plugins")
        from tostep.core import registry
        from tostep.frontends.web import server
        reg = registry.discover(fresh=True)
        cls.tmp = tempfile.mkdtemp(prefix="unslice-page-")
        cls.app = server.App(os.path.join(cls.tmp, "work"), os.path.join(cls.tmp, "Files"), reg)
        page = server.build_page(reg).replace(b"__OUT__", b'"/home/matthew/Twoo-STEP-CAD-Toolbox/Files"')
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.app, page))
        cls.httpd.daemon_threads = True
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d/" % cls.httpd.server_address[1]
        try:
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch(args=["--no-proxy-server", "--use-gl=swiftshader",
                                                       "--enable-unsafe-swiftshader"])
        except Exception as e:  # noqa
            cls.httpd.shutdown()
            raise unittest.SkipTest("Chromium is not available: %s" % e)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("TOSTEP_PLUGIN_PATH", None)

    def open(self):
        ctx = self.browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.add_init_script("try{localStorage.setItem('tostep-agreed','1')}catch(e){}")
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: self.errors.append("HTTP %d %s" % (r.status, r.url.split("?")[0])) if r.status >= 400 else None)
        page.goto(self.url)
        return page

    def test_unslice_from_its_tab(self):
        import fake_slicer as fs
        src = os.path.join(self.tmp, "bracket-with-hole.gcode")
        fs.write("box_hole", "bambu", src)
        page = self.open()
        page.wait_for_timeout(400)
        self.assertEqual(page.locator("#t-unslice").count(), 1, "no G-code → STEP tab")
        page.click("#t-unslice")
        self.assertTrue(page.locator("#p-unslice").is_visible())
        if SHOTS:
            page.screenshot(path=os.path.join(SHOTS, "tab-empty.png"), full_page=False)
        with page.expect_file_chooser() as fc:
            page.click("#d-unslice")
        fc.value.set_files(src)
        page.wait_for_selector("#b-unslice:not([disabled])")
        page.click("#b-unslice")
        page.wait_for_selector("#res-unslice b", timeout=300000)
        res = page.inner_text("#res-unslice")
        self.assertIn("layers route", res)
        page.wait_for_timeout(2500)                      # the 3D preview
        if SHOTS:
            page.screenshot(path=os.path.join(SHOTS, "tab-done.png"), full_page=True)
        out = [f for _r, _d, fs_ in os.walk(os.path.join(self.tmp, "Files")) for f in fs_]
        self.assertIn("bracket-with-hole_unsliced.step", out)
        self.assertIn("bracket-with-hole_unsliced.stl", out)
        self.assertEqual([e for e in self.errors if "WebGL" not in e and "GPU" not in e], [])

    def test_cnc_mode_switch_sniff_and_run(self):
        """0.3.0: the big mode switch warns, a dropped file is sniffed, and CNC mode runs (one plug-in since 0.3.2)."""
        import fake_machine as fm
        import fake_slicer as fs
        nc = os.path.join(self.tmp, "plate.nc")
        fm.cnc(nc)
        pr = os.path.join(self.tmp, "printed.gcode")
        fs.write("box_hole", "cura", pr)
        page = self.open()
        page.wait_for_timeout(400)
        page.click("#t-unslice")
        self.assertFalse(page.locator("#us-mode-warn").is_visible())
        with page.expect_file_chooser() as fc:              # a router file while the switch is on 3D printer
            page.click("#d-unslice")
        fc.value.set_files(nc)
        page.wait_for_selector("#us-guess:not(.hide)")
        self.assertIn("CNC router", page.inner_text("#us-guess"))
        page.click("#us-guess button")                       # "Switch to CNC router"
        self.assertTrue(page.locator("#us-mode-warn").is_visible())
        self.assertIn("look wild", page.inner_text("#us-mode-warn"))
        self.assertTrue(page.locator("#us-opt-cnc").is_visible())
        self.assertFalse(page.locator("#us-opt-print").is_visible())
        self.assertFalse(page.locator("#b-unslice-stl").is_visible())
        self.assertEqual(page.inner_text("#b-unslice"), "Unslice (CNC)")
        if SHOTS:
            page.screenshot(path=os.path.join(SHOTS, "tab-cnc.png"), full_page=False)
        with page.expect_file_chooser() as fc:              # a printer file while the switch is on CNC
            page.click("#d-unslice")
        fc.value.set_files(pr)
        page.wait_for_selector("#us-guess:not(.hide)")
        self.assertIn("3D printer", page.inner_text("#us-guess"))
        page.click("#us-mode button[data-m=laser]")
        self.assertTrue(page.locator("#us-opt-laser").is_visible())
        page.click("#us-mode button[data-m=cnc]")
        with page.expect_file_chooser() as fc:              # the router file again: the guess matches, no note
            page.click("#d-unslice")
        fc.value.set_files(nc)
        page.wait_for_timeout(800)
        self.assertFalse(page.locator("#us-guess").is_visible())
        page.wait_for_selector("#b-unslice:not([disabled])")
        page.click("#b-unslice")
        page.wait_for_selector("#res-unslice b", timeout=300000)
        res = page.inner_text("#res-unslice")
        self.assertIn("CNC (exact)", res)
        out = [f for _r, _d, fs_ in os.walk(os.path.join(self.tmp, "Files")) for f in fs_]
        self.assertIn("plate_cnc.step", out)
        self.assertIn("plate_cnc.stl", out)                  # 0.3.2: extras reach the project folder too
        self.assertEqual([e for e in self.errors if "WebGL" not in e and "GPU" not in e], [])


    def test_bodies_card_lists_and_leaves_out(self):
        """0.3.1: list a plate's bodies, untick two, rebuild: the log says they were left out."""
        import fake_slicer as fs
        path = os.path.join(self.tmp, "charms.gcode")
        fs.write("charms", "bambu", path, bambu_objects=True)
        page = self.open()
        page.wait_for_timeout(400)
        page.click("#t-unslice")
        self.assertTrue(page.locator("#ub-list").is_disabled())
        with page.expect_file_chooser() as fc:
            page.click("#d-unslice")
        fc.value.set_files(path)
        page.wait_for_selector("#ub-list:not([disabled])")
        page.click("#ub-list")
        page.wait_for_selector("#ub-g label:nth-child(6)", timeout=120000)
        self.assertIn("6 separate bodies", page.inner_text("#ub-s"))
        page.locator("#ub-g label:nth-child(2) input").uncheck()
        page.locator("#ub-g label:nth-child(5) input").uncheck()
        self.assertIn("4 of 6 kept", page.inner_text("#ub-c"))
        if SHOTS:
            page.locator("#us-bodies").screenshot(path=os.path.join(SHOTS, "bodies-card.png"))
        page.click("#us-brim")                               # a setting that changes the plate: the list is refused
        page.click("#b-unslice-stl")
        page.wait_for_timeout(300)
        self.assertIn("List them again", page.inner_text("#log-unslice"))
        page.click("#us-brim")
        page.click("#us-mode button[data-m=cnc]")            # bodies are for printer files only
        self.assertFalse(page.locator("#us-bodies").is_visible())
        page.click("#us-mode button[data-m=print]")
        self.assertIn("4 of 6 kept", page.inner_text("#ub-c"))  # the list survives a look at another mode
        page.click("#b-unslice-stl")
        page.wait_for_selector("#res-unslice b", timeout=300000)
        self.assertIn("Left out 2 of 6 bodies", page.inner_text("#log-unslice"))
        out = [f for _r, _d, fs_ in os.walk(os.path.join(self.tmp, "Files")) for f in fs_]
        self.assertIn("charms_unsliced.stl", out)
        self.assertIn("charms_bodies.json", out)
        self.assertEqual([e for e in self.errors if "WebGL" not in e and "GPU" not in e], [])


if __name__ == "__main__":
    if "--shots" in sys.argv:
        i = sys.argv.index("--shots")
        SHOTS = os.path.abspath(sys.argv[i + 1])
        os.makedirs(SHOTS, exist_ok=True)
        del sys.argv[i:i + 2]
    unittest.main()
