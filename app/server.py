# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Unslice on its own: a small local web server for the same tab the toolbox shows (plugins/unslice/ui), on
127.0.0.1 only, with a session token. Standard library only.

    GET  /                       the page (page.py: the tab plus host.js)
    POST /api/upload?name=N      raw file body -> {"file": id, "name": N}
    POST /api/run                {"kind", "file", "params"} -> {"job": id}   (one job at a time; the rest wait)
    GET  /api/job/<id>?since=n   state, progress, new log lines, summary, error, files made
    GET  /api/download/<id>      the job's main file          GET /api/file/<id>/<name>  any file it made
    POST /api/cancel {"job"}     stop it (the whole process)   POST /api/reveal {"job"}   open its folder
    GET  /api/info               version, STEP engine, where files go

Jobs run one at a time in a process of their own (runjob.py), so a crash costs that job, not the app. The job is told
its file names exactly as the toolbox's page would tell it (unslice.web.prepare_job), so the names match."""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "plugins"))
sys.path.insert(0, HERE)
import jobspec  # noqa: E402


def output_root():
    env = os.environ.get("UNSLICE_OUTPUT")
    if env:
        return env
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "Unslice")


class App:
    def __init__(self, engine_name=""):
        self.token = secrets.token_hex(16)
        self.work = tempfile.mkdtemp(prefix="unslice-app-")
        self.out = output_root()
        self.files, self.jobs, self.queue = {}, {}, []
        self.lock = threading.Lock()
        self.engine = engine_name
        threading.Thread(target=self._runner, daemon=True).start()

    # ---- files and jobs
    def add_file(self, name, data):
        fid = secrets.token_hex(6)
        d = os.path.join(self.work, "in", fid)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, os.path.basename(name) or "file.gcode")
        with open(path, "wb") as fh:
            fh.write(data)
        self.files[fid] = path
        return fid

    def add_job(self, file_id, params):
        src = self.files.get(file_id)
        if not src:
            raise ValueError("that file is not here any more: choose it again")
        dest, out, p = jobspec.plan(src, self.out, params, engine=bool(self.engine))
        name = os.path.basename(src)
        jid = secrets.token_hex(6)
        job = {"id": jid, "state": "queued", "progress": 0.0, "log": [], "summary": "", "error": "",
               "src": src, "out": out, "dir": dest, "params": p,
               "started": None, "finished": None, "proc": None, "files": [], "name": name}
        with self.lock:
            self.jobs[jid] = job
            self.queue.append(jid)
        return jid

    def _runner(self):
        while True:
            jid = None
            with self.lock:
                if self.queue:
                    jid = self.queue.pop(0)
            if jid is None:
                time.sleep(0.2)
                continue
            self._run(self.jobs[jid])

    def _run(self, job):
        if job["state"] == "cancelled":
            return
        job["state"], job["started"] = "running", time.time()
        before = {f: os.path.getmtime(os.path.join(job["dir"], f)) for f in os.listdir(job["dir"])}
        spec = os.path.join(self.work, job["id"] + ".json")
        with open(spec, "w", encoding="utf-8") as fh:
            json.dump({"src": job["src"], "out": job["out"], "params": job["params"]}, fh)
        kw = {"start_new_session": True} if os.name != "nt" else {"creationflags": 0x00000200 | 0x08000000}
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        proc = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "runjob.py"), spec], stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env, **kw)
        job["proc"] = proc
        for line in proc.stdout:
            line = line.rstrip("\n")
            if line.startswith("@@"):
                try:
                    d = json.loads(line[2:])
                except ValueError:
                    job["log"].append(line)
                    continue
                if "l" in d:
                    job["log"].extend(str(d["l"]).splitlines() or [""])
                if "p" in d:
                    job["progress"] = max(job["progress"], min(1.0, float(d["p"])))
                if "s" in d:
                    job["summary"] = d["s"]
                if "out" in d:
                    job["out"] = d["out"]
                if "e" in d:
                    job["error"] = d["e"]
            elif line.strip():
                job["log"].append(line)
        proc.wait()
        job["finished"] = time.time()
        if job["state"] == "cancelled":
            return
        job["files"] = sorted(f for f in os.listdir(job["dir"])
                              if f not in before or os.path.getmtime(os.path.join(job["dir"], f)) > before[f])
        if job["error"] or proc.returncode != 0:
            job["state"] = "error"
            job["error"] = job["error"] or "the job stopped unexpectedly (exit code %s): perhaps out of memory" % \
                proc.returncode
        else:
            job["state"], job["progress"] = "done", 1.0

    def cancel(self, jid):
        job = self.jobs.get(jid)
        if not job:
            return
        prev = job["state"]
        job["state"] = "cancelled"
        proc = job.get("proc")
        if prev == "running" and proc and proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
                else:
                    import signal
                    os.killpg(proc.pid, signal.SIGTERM)
            except Exception:  # noqa
                proc.kill()

    def reveal(self, path):
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # noqa
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:  # noqa
            pass


def make_handler(app, page):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _ok(self, q):
            return self.headers.get("X-Token") == app.token or (q.get("t") or [""])[0] == app.token

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ("/", "/index.html"):
                return self._send(200, page.replace("__TOKEN__", app.token), "text/html; charset=utf-8")
            if not self._ok(q):
                return self._send(403, {"error": "no token"})
            parts = u.path.strip("/").split("/")
            if u.path == "/api/info":
                return self._send(200, {"engine": app.engine, "out": app.out})
            if len(parts) == 3 and parts[:2] == ["api", "job"]:
                job = app.jobs.get(parts[2])
                if not job:
                    return self._send(404, {"error": "no such job"})
                since = int((q.get("since") or ["0"])[0])
                lines = job["log"][since:] if since < len(job["log"]) else []
                alive = (time.time() - job["started"]) if job["started"] and not job["finished"] else None
                return self._send(200, {"state": job["state"], "progress": job["progress"], "log": lines,
                                        "next": len(job["log"]), "summary": job["summary"], "error": job["error"],
                                        "files": [{"name": f, "url": "/api/file/%s/%s?t=%s" % (job["id"], quote(f),
                                                                                                 app.token)}
                                                  for f in job["files"]],
                                        "folder": job["dir"], "running_s": alive})
            if len(parts) == 3 and parts[:2] == ["api", "download"]:
                job = app.jobs.get(parts[2])
                if not job or job["state"] != "done" or not os.path.isfile(job["out"]):
                    return self._send(404, {"error": "not ready"})
                with open(job["out"], "rb") as fh:
                    return self._send(200, fh.read(), "application/octet-stream")
            if len(parts) == 4 and parts[:2] == ["api", "file"]:
                job = app.jobs.get(parts[2])
                name = os.path.basename(unquote(parts[3]))
                if not job or name not in job["files"]:
                    return self._send(404, {"error": "no such file"})
                with open(os.path.join(job["dir"], name), "rb") as fh:
                    return self._send(200, fh.read(), "application/octet-stream",
                                      {"Content-Disposition": 'attachment; filename="%s"' % name.replace('"', "")})
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if not self._ok(q):
                return self._send(403, {"error": "no token"})
            try:
                if u.path == "/api/upload":
                    name = unquote((q.get("name") or ["file.gcode"])[0])
                    return self._send(200, {"file": app.add_file(name, self._body()), "name": name})
                body = json.loads(self._body() or b"{}")
                if u.path == "/api/run":
                    return self._send(200, {"job": app.add_job(body.get("file"), body.get("params") or {})})
                if u.path == "/api/cancel":
                    app.cancel(body.get("job"))
                    return self._send(200, {"ok": True})
                if u.path == "/api/quit":                  # the page's Quit, as the toolbox has
                    for jid, job in list(app.jobs.items()):
                        if job["state"] in ("queued", "running"):
                            app.cancel(jid)
                    self._send(200, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return None
                if u.path == "/api/reveal":
                    job = app.jobs.get(body.get("job"))
                    app.reveal(job["dir"] if job else app.out)
                    return self._send(200, {"ok": True})
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            return self._send(404, {"error": "not found"})
    return H


def serve(port=0, open_browser=True, engine_name=""):
    import page as pagemod
    app = App(engine_name)
    page = pagemod.build("local", engine=engine_name, out=app.out)
    # As the toolbox does it: a free port each start (port 0), so a second start never collides with a copy still
    # running; the page has a Quit; closing this window (or Ctrl+C) also stops it.
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app, page))
    httpd.daemon_threads = True
    url = "http://127.0.0.1:%d/" % httpd.server_address[1]
    print("Unslice is running at %s" % url, flush=True)
    print("Results are saved in: %s" % app.out, flush=True)
    print("Keep this window open while you use the app. Close it (or press Ctrl+C) to quit.", flush=True)
    if open_browser:
        import webbrowser
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
        print("(If no browser window appears, open the address above in your browser.)", flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for jid, job in list(app.jobs.items()):
            if job["state"] in ("queued", "running"):
                app.cancel(jid)
        httpd.server_close()
        shutil.rmtree(app.work, ignore_errors=True)
        print("Unslice stopped.", flush=True)
    return app, httpd
