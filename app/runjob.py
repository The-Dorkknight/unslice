# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""One Unslice job in a process of its own, for the standalone app (server.py starts it; a crash or a cancel costs
this job, not the app). Reads spec.json {src, out, params}; prints "@@" JSON lines: {"l": log line}, {"p": 0-1},
{"s": summary}, {"e": error sentence}, and finally {"done": true}.

The plug-in is the same folder Twoo STEP CAD Toolbox loads (../plugins/unslice). With the toolbox (UNSLICE_TWOO set
by start.py) its real Job and STEP engine are used; without it, the stand-in in shim/ and no STEP."""
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


def emit(**kw):
    sys.stdout.write("@@" + json.dumps(kw) + "\n")
    sys.stdout.flush()


def setup_path():
    sys.path.insert(0, os.path.join(REPO, "plugins"))
    twoo = os.environ.get("UNSLICE_TWOO", "")
    if twoo and os.path.isfile(os.path.join(twoo, "run_tostep.py")):
        sys.path.insert(0, twoo)
    else:
        sys.path.insert(0, os.path.join(HERE, "shim"))


def main(spec_path):
    with open(spec_path, encoding="utf-8") as fh:
        spec = json.load(fh)
    setup_path()
    try:
        from tostep.core.job import Job, UserError
        import unslice
        params = dict(spec.get("params") or {})
        if not unslice.step_engine():
            params["no_step"] = True
        job = Job(plugin="unslice", kind="unslice", src=spec["src"], out=spec["out"], params=params,
                  log=lambda s: emit(l=str(s)), progress=lambda f: emit(p=float(f)))
        rep = unslice.run(job)
        emit(s=rep.summary() if hasattr(rep, "summary") else "", out=job.out)
        emit(done=True)
        return 0
    except Exception as e:  # noqa
        name = type(e).__name__
        if name != "UserError":
            emit(l=traceback.format_exc().strip())
        emit(e=str(e) or name)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
