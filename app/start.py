# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Start Unslice on its own (the Unslice-App-* launchers run this with any Python 3.9 or newer).

1. Twoo STEP CAD Toolbox beside it, already set up once (its private Python in runtime/): Unslice restarts itself
   with the toolbox's Python, so it has the toolbox's STEP engine. Nothing in the toolbox is changed.
2. Otherwise: the libraries Unslice needs without a STEP (numpy, shapely, scipy, OpenCV, trimesh, pyfqmr; about
   100 MB) are installed once into app/runtime here, if this Python lacks them. Everything but the STEP works.

    python app/start.py [--port N] [--no-browser] [--no-twoo]     (default port: any free one, a new one each start)
"""
import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
NEED = ["numpy", "shapely", "scipy", "opencv-python-headless", "trimesh", "pyfqmr", "psutil"]
IMPORTS = ["numpy", "shapely", "scipy", "cv2"]


def say(s):
    print(s, flush=True)


def is_toolbox(d):
    return bool(d) and os.path.isfile(os.path.join(d, "run_tostep.py")) and os.path.isdir(os.path.join(d, "tostep"))


def find_twoo():
    """The toolbox folder: the one the plug-in launchers remembered, $TWOO_STEP_DIR, or a usual place nearby."""
    saved = os.path.join(REPO, "toolbox-path.txt")
    cands = []
    if os.path.isfile(saved):
        with open(saved, encoding="utf-8") as fh:
            cands.append(fh.readline().strip())
    cands.append(os.environ.get("TWOO_STEP_DIR", ""))
    home = os.path.expanduser("~")
    for base in (os.path.dirname(REPO), home, os.path.join(home, "Desktop"), os.path.join(home, "Downloads")):
        for pat in ("Twoo-STEP-CAD-Toolbox*", "twoo-step-cad-toolbox*", "Twoo STEP CAD Toolbox*"):
            cands.extend(sorted(glob.glob(os.path.join(base, pat)), reverse=True))
    for c in cands:
        if is_toolbox(c):
            return os.path.abspath(c)
    return ""


def twoo_python(tb):
    """The toolbox's own Python, if it has been set up (its first start downloads it into runtime/)."""
    pats = [os.path.join(tb, "runtime", "*", "python", "cpython-3.12*", "bin", "python3.12"),
            os.path.join(tb, "runtime", "*", "python", "cpython-3.12*", "python.exe")]
    for pat in pats:
        for p in sorted(glob.glob(pat)):
            try:
                r = subprocess.run([p, "-E", "-s", "-c", "import OCP, numpy, shapely"], capture_output=True, timeout=60)
                if r.returncode == 0:
                    return p
            except Exception:  # noqa
                continue
    return ""


def have_libs(py):
    r = subprocess.run([py, "-c", "import " + ", ".join(IMPORTS)], capture_output=True)
    return r.returncode == 0


def own_runtime():
    """A private Python environment in app/runtime with the light libraries (made once)."""
    rt = os.path.join(HERE, "runtime")
    py = os.path.join(rt, "Scripts", "python.exe") if os.name == "nt" else os.path.join(rt, "bin", "python3")
    if os.path.isfile(py) and have_libs(py):
        return py
    say("First start: installing what Unslice needs (about 100 MB, once) into %s" % rt)
    if not os.path.isfile(py):
        subprocess.check_call([sys.executable, "-m", "venv", rt])
    subprocess.check_call([py, "-m", "pip", "install", "--disable-pip-version-check", "-q", *NEED])
    return py


def main(argv):
    port, browser, use_twoo = 0, True, True              # 0: any free port, as the toolbox does
    a = list(argv)
    if "--no-browser" in a:
        browser = False
    if "--no-twoo" in a:
        use_twoo = False
    if "--port" in a:
        port = int(a[a.index("--port") + 1])
    if os.environ.get("UNSLICE_CHILD") != "1":          # pick the Python, then run again under it
        env = dict(os.environ, UNSLICE_CHILD="1")
        tb = find_twoo() if use_twoo else ""
        py = twoo_python(tb) if tb else ""
        if py:
            say("Twoo STEP CAD Toolbox found: %s (its STEP engine will be used)" % tb)
            env["UNSLICE_TWOO"] = tb
        else:
            if tb:
                say("Twoo STEP CAD Toolbox found at %s, but it has not been set up yet: start it once, then start "
                    "Unslice again for a STEP. Carrying on without a STEP." % tb)
            else:
                say("Twoo STEP CAD Toolbox not found: Unslice will make STLs, drawings and body lists (no STEP).")
            env.pop("UNSLICE_TWOO", None)
            py = sys.executable if have_libs(sys.executable) else own_runtime()
        return subprocess.call([py, "-u", os.path.abspath(__file__), *argv], env=env)
    sys.path.insert(0, HERE)
    sys.path.insert(0, os.path.join(REPO, "plugins"))
    engine = ""
    tb = os.environ.get("UNSLICE_TWOO", "")
    if tb:
        sys.path.insert(0, tb)
        try:
            import unslice
            if unslice.step_engine():
                from tostep import version
                engine = "Twoo STEP CAD Toolbox %s" % version.__version__
        except Exception as e:  # noqa
            say("The toolbox's STEP engine would not load (%s): carrying on without a STEP" % e)
    import server
    server.serve(port=port, open_browser=browser, engine_name=engine)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
