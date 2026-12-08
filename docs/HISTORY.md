<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Build history

One entry per build, newest first, written by `tools/history_log.py`. Older builds stay here after they are trimmed from the git history; the full story of each is in the CHANGELOG.

## v0.3.4-wip
2026-12-08 14:20 · 17 files changed, 96 insertions(+), 24 deletions(-)

- `tests/test_app.py` +36 / -0
- `app/server.py` +21 / -4
- `docs/app/index.html` +8 / -4
- `app/web/host.js` +5 / -1
- `plugins/unslice/__init__.py` +2 / -2
- `docs/app/py/plugins/unslice/__init__.py` +2 / -2
- `app/start.py` +2 / -2
- `plugins/unslice/manifest.toml` +1 / -1
- `docs/index.html` +1 / -1
- `docs/app/py/plugins/unslice/manifest.toml` +1 / -1

## v0.3.3-wip
2026-12-08 13:04 · 69 files changed, 8111 insertions(+), 16 deletions(-)

- `docs/app/py/plugins/unslice/slabstep.py` +666 / -0
- `docs/app/py/plugins/unslice/gcode.py` +521 / -0
- `docs/app/py/plugins/unslice/rebuild.py` +452 / -0
- `docs/app/py/plugins/unslice/cnc.py` +400 / -0
- `docs/app/py/plugins/unslice/recognise.py` +380 / -0
- `docs/app/py/plugins/unslice/machine.py` +369 / -0
- `docs/app/py/plugins/unslice/slabs.py` +364 / -0
- `docs/app/index.html` +359 / -0
- `docs/app/py/plugins/unslice/__init__.py` +345 / -0
- `docs/app/py/plugins/unslice/raster.py` +308 / -0

## v0.3.2-wip
2026-12-08 12:17 · 36 files changed, 380 insertions(+), 601 deletions(-)

- `plugins/unslice_stl/manifest.toml` +0 / -155
- `plugins/unslice/manifest.toml` +100 / -4
- `plugins/unslice_cnc/manifest.toml` +0 / -88
- `tests/test_unslice.py` +63 / -23
- `plugins/unslice/__init__.py` +53 / -7
- `plugins/unslice_laser/manifest.toml` +0 / -53
- `plugins/unslice/cli.py` +44 / -7
- `plugins/unslice_bodies/manifest.toml` +0 / -49
- `plugins/unslice/ui/tab.js` +11 / -14
- `plugins/unslice/cli_cnc.py` +0 / -24

## v0.3.1-wip
2026-12-08 10:16 · 31 files changed, 686 insertions(+), 27 deletions(-)

- `plugins/unslice/plate.py` +258 / -0
- `tests/test_unslice.py` +67 / -1
- `plugins/unslice_bodies/manifest.toml` +49 / -0
- `plugins/unslice/ui/tab.js` +47 / -1
- `tests/test_browser.py` +37 / -0
- `plugins/unslice/rebuild.py` +17 / -4
- `plugins/unslice/cli_bodies.py` +17 / -0
- `plugins/unslice_stl/manifest.toml` +16 / -1
- `plugins/unslice/manifest.toml` +16 / -1
- `plugins/unslice_bodies/__init__.py` +8 / -0

## v0.3.0-wip
2026-12-08 04:38 · 39 files changed, 2273 insertions(+), 36 deletions(-)

- `plugins/unslice/cnc.py` +389 / -0
- `plugins/unslice/machine.py` +369 / -0
- `plugins/unslice/laser.py` +203 / -0
- `tests/test_unslice.py` +184 / -2
- `tools/fake_machine.py` +155 / -0
- `plugins/unslice/machstep.py` +142 / -0
- `plugins/unslice/cadout.py` +97 / -0
- `plugins/unslice_cnc/manifest.toml` +88 / -0
- `plugins/unslice/ui/tab.js` +56 / -3
- `plugins/unslice_laser/manifest.toml` +53 / -0

## v0.2.9-wip
2026-12-06 02:03 · 38 files changed, 2122 insertions(+), 81 deletions(-)

- `plugins/unslice/recognise.py` +380 / -0
- `plugins/unslice/threads.py` +257 / -0
- `tests/test_unslice.py` +185 / -0
- `plugins/unslice/slabstep.py` +147 / -10
- `plugins/unslice_stl/manifest.toml` +140 / -0
- `plugins/unslice/threadmark.py` +127 / -0
- `plugins/unslice/__init__.py` +113 / -6
- `plugins/unslice/slabs.py` +61 / -31
- `research/cutin.py` +58 / -0
- `tools/fake_slicer.py` +48 / -1

## v0.2.6-wip
2026-12-01 17:06 · 21 files changed, 937 insertions(+), 51 deletions(-)

- `plugins/unslice/slabstep.py` +264 / -29
- `plugins/unslice/engrave.py` +156 / -0
- `plugins/unslice/slabs.py` +112 / -5
- `tests/test_unslice.py` +72 / -0
- `plugins/unslice/__init__.py` +33 / -5
- `tools/pack_dropin.py` +37 / -0
- `plugins/unslice/manifest.toml` +15 / -1
- `plugins/unslice/cli.py` +4 / -1
- `plugins/unslice/ui/tab.html` +2 / -1
- `plugins/unslice/stepper.py` +2 / -1

## v0.2.0-wip
2026-11-29 16:38 · 22 files changed, 219 insertions(+), 29 deletions(-)

- `plugins/unslice/bodies.py` +91 / -0
- `tests/test_unslice.py` +25 / -0
- `plugins/unslice/__init__.py` +12 / -3
- `plugins/unslice/rebuild.py` +8 / -3
- `plugins/unslice/raster.py` +6 / -4
- `plugins/unslice/slabs.py` +5 / -5
- `plugins/unslice/manifest.toml` +8 / -1
- `plugins/unslice/slabstep.py` +4 / -2
- `plugins/unslice/stepper.py` +3 / -1
- `plugins/unslice/cli.py` +3 / -1

## v0.1.1-wip
2026-11-29 13:27 · 24 files changed, 753 insertions(+), 132 deletions(-)

- `plugins/unslice/gcode.py` +108 / -28
- `plugins/unslice/slabstep.py` +104 / -5
- `plugins/unslice/rebuild.py` +59 / -43
- `plugins/unslice/compensation.py` +96 / -0
- `tests/test_unslice.py` +82 / -1
- `plugins/unslice/__init__.py` +59 / -21
- `plugins/unslice/meshio.py` +46 / -0
- `tools/fake_slicer.py` +36 / -1
- `plugins/unslice/manifest.toml` +8 / -1
- `plugins/unslice/stepper.py` +6 / -2

## v0.1.0-wip
2026-11-29 12:20 · 58 files changed, 63875 insertions(+)

- `plugins/unslice/gcode.py` +435 / -0
- `plugins/unslice/rebuild.py` +377 / -0
- `tests/test_unslice.py` +355 / -0
- `tools/fake_slicer.py` +351 / -0
- `plugins/unslice/raster.py` +306 / -0
- `plugins/unslice/readers.py` +245 / -0
- `plugins/unslice/slabs.py` +224 / -0
- `plugins/unslice/slabstep.py` +193 / -0
- `tools/make_pdf.py` +158 / -0
- `plugins/unslice/mtet.py` +143 / -0

