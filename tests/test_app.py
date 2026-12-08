# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""0.3.3: Unslice on its own. The standalone app (app/: a local server for the same tab) and the browser copy for
GitHub Pages (docs/app: the same tab, Python run by Pyodide in a worker). Pyodide itself is not downloaded here; its
Python side is run under ordinary Python with the same stand-in for the toolbox, and the page with a stand-in worker."""
from __future__ import annotations

import functools
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "app"))
sys.path.insert(0, os.path.join(REPO, "tools"))
from test_unslice import NEEDS_TOOLBOX, TMP, TOOLBOX, gfile, mfile  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # noqa
    sync_playwright = None


def isolated(code):
    """Run Python with no site packages added by us and no toolbox on the path: only what the snippet adds."""
    return subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=600)


class Files(unittest.TestCase):
    def test_launchers_and_ignore(self):
        for f in ("Unslice-App-Linux.sh", "Unslice-App-Mac.command"):
            self.assertTrue(os.access(os.path.join(REPO, f), os.X_OK), f)
        with open(os.path.join(REPO, "Unslice-App-Windows.bat"), "rb") as fh:
            self.assertIn(b"\r\n", fh.read())
        with open(os.path.join(REPO, ".gitignore"), encoding="utf-8") as fh:
            self.assertIn("app/runtime/", fh.read())

    def test_pages_build_from_the_shared_tab(self):
        import page
        tab = open(os.path.join(REPO, "plugins", "unslice", "ui", "tab.js"), encoding="utf-8").read()
        for backend in ("local", "browser"):
            html = page.build(backend)
            self.assertIn('<section id="p-unslice">', html)                  # shown, not hidden as in the toolbox
            self.assertIn(tab.strip()[:200], html)                           # the plug-in's own tab, unchanged
            self.assertIn('"backend": "%s"' % backend, html)
            self.assertNotIn("/*TAB*/", html)

    def test_browser_copy_is_up_to_date(self):
        r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "build_web.py"), "--check"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + " (run python tools/build_web.py)")

    def test_manifest_defaults_without_tomllib_too(self):
        import jobspec
        d = jobspec.manifest_defaults()
        self.assertEqual((d["faces"], d["machine"], d["kerf"], d["include_support"]), (100000, "print", 0.15, False))
        r = isolated("import sys, json; sys.modules['tomllib'] = None; sys.path.insert(0, %r); import jobspec; "
                     "print(json.dumps(jobspec.manifest_defaults()))" % os.path.join(REPO, "app"))   # Python 3.9/3.10
        self.assertEqual(json.loads(r.stdout), d, r.stderr)


class BrowserPython(unittest.TestCase):
    """docs/app/py run as the worker runs it, but under ordinary Python with no toolbox anywhere on the path."""

    def test_every_mode_without_a_step_engine(self):
        out = os.path.join(TMP, "web_out")
        py = os.path.join(REPO, "docs", "app", "py")
        code = r'''
import json, sys
sys.path[:0] = [%r, %r, %r]
import runweb, unslice
print(json.dumps({"engine": unslice.step_engine()}))
for src, params in ((%r, {}), (%r, {"machine": "laser"}), (%r, {"machine": "cnc"}), (%r, {"task": "list_bodies"})):
    print(runweb.run(src, json.dumps(params), %r, log=lambda s: None))
''' % (os.path.join(py, "app"), os.path.join(py, "plugins"), os.path.join(py, "app", "shim"),
            gfile("box_hole", "cura"), mfile("laser"), mfile("cnc"), gfile("box_hole", "cura"), out)
        r = isolated(code)
        lines = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
        self.assertEqual(len(lines), 5, r.stdout[-2000:] + r.stderr[-3000:])
        self.assertFalse(lines[0]["engine"])
        stl, las, cnc, bod = lines[1:]
        self.assertTrue(all(x["ok"] for x in lines[1:]), lines)
        self.assertIn("box_hole_cura_unsliced.stl", stl["files"])
        self.assertEqual(sorted(f[-4:] for f in las["files"]), [".dxf", ".svg"])
        self.assertIn("m_cnc_cnc.stl", cnc["files"])
        self.assertEqual(bod["main"], "box_hole_cura_bodies.json")
        self.assertFalse(any(f.endswith(".step") for x in lines[1:] for f in x["files"]))


class LocalApp(unittest.TestCase):
    """The standalone app's server, driven over HTTP as the page drives it."""

    def _run(self, engine_dir):
        import server
        os.environ["UNSLICE_OUTPUT"] = os.path.join(TMP, "app_out_" + ("twoo" if engine_dir else "none"))
        if engine_dir:
            os.environ["UNSLICE_TWOO"] = engine_dir
        else:
            os.environ.pop("UNSLICE_TWOO", None)
        app = server.App("Twoo STEP CAD Toolbox (test)" if engine_dir else "")
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(app, "<html>__TOKEN__</html>"))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        import urllib.request

        def call(path, body=None, raw=None, token=app.token):
            data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
            req = urllib.request.Request(base + path, data=data, headers={"X-Token": token})
            try:
                with urllib.request.urlopen(req) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()
        results = {}
        try:
            self.assertEqual(call("/api/info", token="wrong")[0], 403)
            for key, src, params in (("print", gfile("box_hole", "cura"), {}), ("cnc", mfile("cnc"), {"machine": "cnc"}),
                                     ("laser", mfile("laser"), {"machine": "laser"})):
                with open(src, "rb") as fh:
                    st, b = call("/api/upload?name=" + os.path.basename(src), raw=fh.read())
                fid = json.loads(b)["file"]
                jid = json.loads(call("/api/run", {"kind": "unslice", "file": fid, "params": params})[1])["job"]
                t0 = time.time()
                while True:
                    j = json.loads(call("/api/job/%s" % jid)[1])
                    if j["state"] in ("done", "error") or time.time() - t0 > 400:
                        break
                    time.sleep(0.3)
                self.assertEqual(j["state"], "done", j.get("error", "") + "\n".join(j["log"][-30:]))
                names = [f["name"] for f in j["files"]]
                st, body = call(j["files"][0]["url"].split("?")[0] + "?t=" + app.token)
                self.assertEqual(st, 200)
                self.assertTrue(len(body) > 50)
                results[key] = names
        finally:
            httpd.shutdown()
            os.environ.pop("UNSLICE_TWOO", None)
        return results

    def test_without_the_toolbox(self):
        r = self._run("")
        self.assertEqual(r["print"], ["box_hole_cura_unsliced.stl", "box_hole_cura_unsliced_adhesion.stl"])
        self.assertEqual(r["cnc"], ["m_cnc_cnc.stl"])
        self.assertEqual(sorted(r["laser"]), ["m_laser_laser.dxf", "m_laser_laser.svg"])

    @NEEDS_TOOLBOX
    def test_with_the_toolbox_as_the_step_engine(self):
        r = self._run(TOOLBOX)
        self.assertIn("box_hole_cura_unsliced.step", r["print"])
        self.assertIn("m_cnc_cnc.step", r["cnc"])
        self.assertIn("m_laser_laser.step", r["laser"])


class Instances(unittest.TestCase):
    """0.3.4, as the toolbox does it: any free port each start (two starts never collide), and Quit stops the app."""

    def test_two_starts_and_quit(self):
        import re
        import urllib.request
        env = dict(os.environ, UNSLICE_OUTPUT=os.path.join(TMP, "inst"))
        procs = [subprocess.Popen([sys.executable, os.path.join(REPO, "app", "start.py"), "--no-browser", "--no-twoo"],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
                 for _ in range(2)]
        urls = []
        try:
            for p in procs:
                t0 = time.time()
                while time.time() - t0 < 120:
                    line = p.stdout.readline()
                    m = re.search(r"running at (http://127\.0\.0\.1:\d+/)", line)
                    if m:
                        urls.append(m.group(1))
                        break
            self.assertEqual(len(urls), 2)
            self.assertNotEqual(urls[0], urls[1])
            html = urllib.request.urlopen(urls[0]).read().decode()
            tok = re.search(r'const TOKEN="([0-9a-f]+)"', html).group(1)
            req = urllib.request.Request(urls[0] + "api/quit", data=b"{}", headers={"X-Token": tok})
            self.assertTrue(json.loads(urllib.request.urlopen(req).read())["ok"])
            self.assertEqual(procs[0].wait(timeout=30), 0)
            self.assertIn("Unslice stopped.", procs[0].stdout.read())
            self.assertIsNone(procs[1].poll())                         # the other one carries on
        finally:
            for p in procs:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=30)


@unittest.skipUnless(sync_playwright, "playwright not installed")
class BrowserPage(unittest.TestCase):
    """docs/app/index.html in Chromium with a stand-in for the Pyodide worker: the page's own wiring."""

    def test_page_lists_bodies_and_runs_a_job(self):
        py = os.path.join(REPO, "docs", "app", "py")
        r = isolated(r'''
import sys, json
sys.path[:0] = [%r, %r, %r]
import runweb
print(runweb.run(%r, json.dumps({"task": "list_bodies"}), %r, log=lambda s: None))''' % (
            os.path.join(py, "app"), os.path.join(py, "plugins"), os.path.join(py, "app", "shim"),
            self._charms(),
            os.path.join(TMP, "web_list")))
        res = json.loads(r.stdout.strip().splitlines()[-1])
        bodies = open(os.path.join(res["dir"], res["main"]), encoding="utf-8").read()
        mock = ("self.onmessage=e=>{const d=e.data,p=d.params||{};self.postMessage({id:d.id,type:'start'});"
                "const enc=new TextEncoder();let main,files;if(p.task==='list_bodies'){main='x_bodies.json';"
                "files=[{name:main,data:enc.encode(%s).buffer}]}else{main='x_unsliced.stl';"
                "files=[{name:main,data:enc.encode('solid x').buffer}]}"
                "setTimeout(()=>self.postMessage({id:d.id,type:'done',summary:'no_step='+p.no_step+' skip='+"
                "(p.skip_bodies||''),main,files}),200)}") % json.dumps(bodies)
        root = os.path.join(REPO, "docs", "app")
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=root))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                b = pw.chromium.launch(args=["--no-proxy-server"])
                pg = b.new_page()
                errs = []
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.route("**/pyworker.js", lambda rt: rt.fulfill(body=mock, content_type="application/javascript"))
                pg.goto("http://127.0.0.1:%d/index.html" % srv.server_address[1])
                self.assertIn("No STEP here", pg.inner_text("#host-chips"))
                with pg.expect_file_chooser() as fc:
                    pg.click("#d-unslice")
                fc.value.set_files(self._charms())
                pg.wait_for_selector("#b-unslice:not([disabled])")
                pg.click("#ub-list")
                pg.wait_for_selector("#ub-g label:nth-child(6)", timeout=30000)
                pg.locator("#ub-g label:nth-child(3) input").uncheck()
                pg.click("#b-unslice")
                pg.wait_for_selector("#res-unslice b", timeout=30000)
                txt = pg.inner_text("#res-unslice")
                self.assertIn("no_step=true skip=3", txt)
                self.assertTrue(pg.locator("#res-unslice a").first.get_attribute("href").startswith("blob:"))
                self.assertEqual(errs, [])
                b.close()
        finally:
            srv.shutdown()

    def _charms(self):
        path = os.path.join(TMP, "charms_app.gcode")
        if not os.path.exists(path):
            import fake_slicer
            fake_slicer.write("charms", "bambu", path, bambu_objects=True)
        return path


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


if __name__ == "__main__":
    unittest.main()
