<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Changelog

All notable changes. Versions follow [semantic versioning](https://semver.org); `-wip` means work in progress.

## 0.3.4-wip — 2026-12-08
- **Fixed: the app would not start a second time.** Closing the browser tab does not stop the app's server, and it
  used a fixed port (8765), so the next start found the port taken and stopped with "Address already in use" (unseen
  when started without a terminal window). Now it does what Twoo STEP CAD Toolbox does: any free port on every start
  (port 0), so two starts never collide and each opens its own tab; a **Quit** button on the page stops the app and any
  job; and the window says "Keep this window open while you use the app. Close it (or press Ctrl+C) to quit."
- Test: two starts get two different addresses, Quit stops the first ("Unslice stopped.") and the second carries on.
  77 tests, all passing.

## 0.3.3-wip — 2026-12-08
- **Unslice on its own, as well as a plug-in.** The same tab (`plugins/unslice/ui`, unchanged) now runs in three
  places: inside Twoo STEP CAD Toolbox as before; in a **standalone app**; and **in the browser** on GitHub Pages.
  `app/page.py` builds the page from the plug-in's tab plus `app/web/host.js`, which gives the tab the few page helpers
  the toolbox's page normally gives it (drop zone, start and watch a job, the body pictures), with two back ends.
- **The app** (`Unslice-App-Linux.sh`, `-Windows.bat`, `-Mac.command` -> `app/start.py`): a standard-library server on
  127.0.0.1 with a session token (`app/server.py`); jobs one at a time, each in a process of its own (`app/runjob.py`),
  cancellable; files saved in `Documents/Unslice/<part>/` with an Open the folder button. If the Twoo STEP CAD Toolbox
  folder is found beside it (or where the plug-in launchers remembered it) and has been set up, the app restarts under
  the toolbox's own Python and uses its STEP engine; nothing in the toolbox is changed or copied. Otherwise the first
  start installs numpy, shapely, scipy, OpenCV, trimesh, pyfqmr and psutil (about 100 MB) into `app/runtime`.
- **The browser page** (`docs/app/`, built by `tools/build_web.py`): Pyodide 0.26.4 in a Web Worker
  (`app/web/pyworker.js`) runs the plug-in's Python on the dropped file in memory; nothing is uploaded; results are
  downloads. No STEP (no OpenCASCADE in the browser).
- **Without a STEP engine** (the browser, or the app without the toolbox) each mode does what it can: printer jobs
  become STL only (named `_unsliced.stl`), laser jobs give the DXF and SVG, CNC jobs give the carved height-map STL;
  body lists are unchanged. `unslice.step_engine()` says which; the host passes `no_step`.
- Job set-up is shared by the app and the browser (`app/jobspec.py`): the settings' defaults from the manifest
  (`tomllib`, or a plain reading on Python 3.9 and 3.10, tested to give the same answer) and the file names from the
  plug-in's own `web.prepare_job`, so all three hosts name files the same way. A small stand-in for the toolbox's Job
  and UserError (`app/shim/`, no toolbox code) is used only when the toolbox is not there.
- `UNSLICE_MEMORY_MB` sets the memory budget (the browser uses 900 MB).
- Tests: 76, all passing (new: launchers; both pages built from the shared tab; the browser copy up to date; manifest defaults with
  and without `tomllib`; the browser copy's Python run in every mode under ordinary Python with no toolbox on the
  path; the app's server over HTTP without the toolbox (STL, DXF/SVG, carved STL) and with it (STEP in every mode);
  the browser page in Chromium with a stand-in worker: list bodies, untick one, run, a download link). **Not tested:**
  Pyodide itself in a real browser (its CDN is blocked here), the app's first-start install of libraries, Windows and
  Mac launchers.

## 0.3.2-wip — 2026-12-08
- **One plug-in.** STL only (0.2.9), CNC router and laser (0.3.0) and the body list (0.3.1) were separate helper
  plug-ins, because the toolbox names a job's saved file from the manifest. They are now all inside Unslice: one
  folder, one drop-in zip, one kind, one command. The manifest's output is just `{stem}`; `web.prepare_job` (the page)
  and `__init__.OUTPUTS` (the command line) give the whole name per mode: `_unsliced.step`, `_unsliced.stl`,
  `_cnc.step`, `_laser.step`, `_bodies.json`. New settings `machine` (print / cnc / laser), `stl_only` and `task`
  (rebuild / list_bodies); the laser and CNC settings moved into Unslice's manifest unchanged.
- **Fixed: files that never reached your folder from the tab.** The toolbox runs a job into a work folder and copies
  only its main file to the project folder; only the plug-in that owns the tab gets the hook that knows the project
  folder. So from the tab: the laser DXF and SVG and the CNC STL (0.3.0-0.3.1), and the threads list and the separate
  support and brim bodies (since they were added) were written beside the work file and never saved where you could see
  them. The command line was not affected. Every extra file now goes beside the result in the project folder
  (`extras_base`). Found while checking whether the merge was possible.
- Command line: `tostep unslice FILE` with `--mode cnc|laser`, `--stl-only` (or an `.stl` output name), `--bodies`
  (list only; the toolbox already uses `--list-bodies`) and `--leave-out N`. `unslice-stl`, `unslice-cnc`,
  `unslice-laser` and `unslice-bodies` are gone. Without an output name the mode's ending is added and the real name
  printed ("written as ...").
- The page tells the toolbox not to open the 3D viewer for STL-only jobs (there is no STEP to show); the 0.3.1 code that
  registered the helper plug-ins with the page is gone with them.
- **Updating from 0.2.9-0.3.1:** delete the old `unslice_stl`, `unslice_cnc`, `unslice_laser` and `unslice_bodies`
  folders, or the toolbox lists them as well.
- Tests: 68 against Twoo STEP CAD Toolbox 0.12.4-wip, all passing (new: names for every mode; the web hook's names and
  extras folder; a laser job run as the page runs it writes its DXF, SVG and STL to the project folder and nothing extra
  to the work folder; the browser checks the CNC STL, the STL-only result and the body list arrive in Files).

## 0.3.1-wip — 2026-12-08
- **New: choose bodies before rebuilding**, the Twoo STEP CAD Toolbox 0.12.4 recipe ("do it where cheap, pre
  conversion") applied to sliced plates. A **Bodies** card on the tab (printer mode): *List the bodies…* reads the moves
  only (no grid, no surface, no STEP) and shows each body as a small picture of its outer walls with its size, about how
  much plastic it holds and its layer count; untick the ones to leave out, then Unslice or STL only. Their moves are
  dropped before the rebuild starts, so every route simply has less to do.
- What a body is: an **object the slicer named** (Bambu, Prusa, Orca, Cura, Klipper EXCLUDE_OBJECT) when every part
  of the plate is labelled (under 5 % of moves outside any object); otherwise a **separate footprint on the bed** (every
  move drawn on a 0.5 mm grid from above, pieces that touch are one body). Numbered as the toolbox does: by box
  corner, left to right, front to back, bottom to top. On the generated charms plate both ways find the same six
  bodies with the same numbers; listing takes 0.8 s.
- Safety as in the toolbox: nothing is unticked until you do it; a list for another file is cleared when a new file
  arrives; changing support, brim, the object name or the plate after listing is refused on the page ("List them
  again"); the job carries the count that was listed, so a stale list is refused on the computer too; unticking
  everything, or a number that does not exist, is refused with a sentence.
- How: a new sibling plug-in `unslice_bodies` (kind and command `unslice-bodies`, output `{stem}_bodies.json`) makes the
  list as a quick job, because a plug-in cannot add its own server routes and the toolbox's own `/api/bodies` and input
  filter read mesh and CAD files only (a G-code file is refused). The rebuild takes `skip_bodies` (e.g. `2,5`) and
  `skip_bodies_of`; the toolbox's `exclude` parameter is not used, so its filter is never asked to read G-code.
  `rebuild.read_layers()` is split out of `prepare()` so listing and rebuilding read the plate the same way.
- Command line: `tostep unslice-bodies plate.gcode` prints the numbered list; `tostep unslice plate.gcode --leave-out 2
  --leave-out 5` (also `unslice-stl`). The toolbox's own `--list-bodies` / `--skip-body` read mesh and CAD files only
  and stop with an error on G-code, so Unslice's flag has its own name.
- **Fixed (since 0.2.9):** an STL-only job opened the toolbox's 3D viewer, which tried to read the STL as a STEP and
  showed an error. The sibling plug-ins have no tab of their own, so the page did not know them; Unslice's script now
  tells it which tab they belong to and that STL-only and body-list jobs have no STEP to preview.
- Tests: 65 against Twoo STEP CAD Toolbox 0.12.4-wip, all passing (new: labels and footprints agree in number and order;
  leaving out and four refusals; command line list then leave out (4 bodies left in the STL); the browser lists six
  bodies, unticks two, is refused after a setting change, then rebuilds with two left out, with no script or HTTP
  errors). Not tried: a real plate (your Raven set is the obvious first), a 3MF with several plates, a plate of over
  400 bodies.

## 0.3.0-wip — 2026-12-08
- **New: CNC router and laser modes.** The G-code → STEP tab now opens with a big three-way switch: **3D printer**,
  **CNC router**, **Laser**. Switching shows a plain warning of what changes ("a 3D-printer file will look wild in this
  mode"), swaps in that mode's settings and relabels the button. A dropped file is sniffed in the browser (first 1.5 MB)
  and, if it looks made for another machine, a note offers **Switch to ...**. Each mode is its own sibling plug-in like
  STL only: `unslice_cnc` (`unslice-cnc`, output `{stem}_cnc.step`) and `unslice_laser` (`unslice-laser`, output
  `{stem}_laser.step`); each also checks the file itself and writes the same warning into the log.
- **Machine guess** (`machine.guess`, one pass, no geometry): extrusion moves or slicer comments = printer; power
  S0-1000 switched with M3/M4/M106, burning at one height, laser-program comments = laser; cutting below Z0, tool changes,
  spindle speeds of thousands, CAM comments = CNC. Printer mode now runs it on the first 50,000 lines too, and says so
  when a laser or router file was dropped in printer mode.
- **Laser** (`laser.py`): burning moves are joined into paths; closed paths burned with at least half the energy (power x
  passes / feed) of the strongest are cuts, the rest is engraving. Part = inside of the cuts (even-odd, so holes and
  islands work) less half the **kerf** on each side of every cut. Engraving = the lines grown by half the kerf; raster
  rows (found by their common angle and spacing) are closed into areas. Out: `..._laser.dxf` (R12, layers PART, ENGRAVE,
  CUT_PATH, SCORE), `..._laser.svg`, and a STEP of the sheet part at your **thickness** with the engraving cut
  **engrave_depth** into the top (new worker `machstep.py`: outlines fitted with lines and arcs, one boolean cut).
- **CNC** (`cnc.py`): the cutter is a setting (diameter, flat / ball / V-bit and angle), filled in from CAM comments
  where they name the tool (Fusion `T1 D=6.`, Carbide `TOOL/MILL,6.35`, "6 mm end mill"), with a warning either way that
  the G-code does not record it. Stock top auto = Z0 when cuts go below it; thickness auto = the deepest cut; margin 2 mm.
  - **Exact route** (flat cutter, fixed depths, under 15 % of the cutting on a slope): at each depth the toolpath grown
    by the tool radius is an extrude-cut from that depth up through the top. Round toolpaths give true cylinders.
    Pieces cut free of the stock are kept and the frame dropped (`keep = part`).
  - **Height-map route** (ball nose, V-bit, 3D moves): the stock as a grid of heights (at most 4 million cells),
    carved with the tool's shape at every half cell along the path. The STL is that surface (closed, thinned); the STEP
    is terraced from it and never cuts deeper than the tool did.
- **From the Raven Jewelry Set log** (Bambu Studio, whole plate, 0.2.8, over an hour):
  - Bambu Studio's object markers (`; start printing object, unique label id: N`) are now read, so a plate comes back as
    one body per object (`label N`) instead of one merged mesh; a few lines outside every object (under 5 %) no longer
    stop the split.
  - Before the surface fitter starts, the log now says the STL is already saved, that the fitter can take an hour or
    more on an organic part on a laptop, and that cancelling keeps the STL. On a plate with several objects it suggests
    rebuilding one object at a time.
  - Thinning: when the plain reduction to the target opened the surface, the mesh fell straight back to the lossless
    pass (1,883,400 -> 1,023,720 when 100,000 was asked). Now the target is doubled until a reduction stays closed (at
    most four tries), and the log says how each refused one was open. **Not reproduced here** (the generated plates thin
    fine), so the next log of that file will show which it was.
- `tools/fake_machine.py` (laser plate, CNC plate, V-groove, with true answers); `fake_slicer.py` gains `charms` (a plate
  of small organic pieces) and Bambu object markers.
- Results (2-core cloud machine): laser plate, part area 2260.0 mm2 against 2259.87 true, STEP volume within 0.01 %,
  sizes 59.85 x 39.85 (60 x 40 less the 0.15 mm kerf), 2 s. CNC plate: exact route, 6 depths, frame dropped, part
  60.00 x 40.00 x 6.00 mm, volume 12,904.9 mm3 against 12,903.3 true (+0.012 %), round pocket and hole as cylinders, 2 s.
  V-groove: height-map route, 41.04 mm3 removed against 41.05 true; terraced STEP 40.6 (never deeper). A 110 mm
  ball-nose dome (40,600 moves): carved in 3.4 s, STL closed (100,000 triangles), STEP as 20 terraced slabs in 69 s in
  all; the terraces keep 11.6 % more material than the carved STL (0.25 mm steps, never deeper). First try, rejected:
  39 overlapping extrude-cuts through the spline fitter ran out of memory after 197 s; the height-map STEP is now
  stacked straight-edged slabs that never overlap, joined like printed layers.
- Tests: 61, all passing (new: guess for printer, laser and CNC files; arcs, inches and relative moves; tool from
  comments; laser part and engraving at three kerfs; laser and CNC end to end; V-bit height map; tool shapes; height-map
  mesh closed and outward; Bambu labels; thinning; the browser test drives the switch, the sniff note and a CNC run).
  **Not tried:** any real laser or CNC file, LightBurn's own dialect variations, inch CAM output, tabs, 4th axis,
  helical or drilled-cycle codes (G81-G83 are not read), a 7th-gen i3, Windows or Mac.

## 0.2.9-wip — 2026-12-06
- **New: STL only (fast).** Asked for after an unknown, probably organic, G-code from an eBay printer took 70 minutes.
  A sibling plug-in `plugins/unslice_stl` (kind and command `unslice-stl`, output `{stem}_unsliced.stl`) runs the same
  job with `stl_only` set: layers read, slicer compensation undone, closed mesh by the mesh route (thinned to the
  `faces` setting), adhesion as an STL, threads listed in `_threads.txt`; **no STEP is attempted.** The G-code → STEP
  tab gains a second button, **STL only (fast)**, beside Unslice. Naming the output `.stl` on the `unslice` command
  does the same. (`__init__._run_stl_only`; `bodies.build(step=False)` skips the adhesion STEP.) Its manifest has no
  `[web]` section: the toolbox requires a tab for that, and the button lives on Unslice's tab.
- **Auto mode gives up early on organic parts.** Before, the layers attempt spent about 2 minutes on failed lofts,
  then stacked every layer of the failed run (280 slices, 56,095 faces on the test blob) for many minutes before the
  surface fitter even started. Now, in auto mode only (`slabstep`, `stack_budget_s` = 240 s):
  - a stack that would make more than 12,000 faces stops at once;
  - for more than 40 slices, the first 20 are joined and timed, and the whole is projected (n log n, x1.5);
    over the budget, it stops;
  - the log then says the part looks organic and points to **STL only (fast)**.
  Layers mode (forced) is unchanged.
- First try, rejected: a fixed cap of 60 stacked layers. It broke the real overhang arm, whose 163-layer stack joins
  in about 7 s; that part then fell through to a 10-minute surface fit. The time projection alone also failed on the
  blob (building the slices is quick; joining them is what is slow, and the projection undershot), hence the face limit.
- Thread log lines now say their axis is in printer-bed coordinates; `_threads.txt` gives it as in the STEP/STL.
- `fake_slicer.py` gains `blob` (an organic 60 mm part). Timings on the 2-core cloud machine: blob, STL only 17 s
  (100,000 triangles, closed) against more than 8 minutes in auto before; overhang arm in auto still takes the layers
  route (89 s, "joined the first 20 of 163 slices in 0.2 s: about 7 s for the lot").
- `pack_dropin.py` and the release workflow also pack `unslice_stl-dropin-<version>.zip` (needs `unslice` beside it).
- Tests: 50, all passing (new: STL only as its own plug-in and as a `.stl` output name, no STEP made, mesh closed,
  volume within 2 %). Not tried: the eBay file itself, a real organic print, a 7th-gen i3, Windows or Mac.

## 0.2.8-wip — 2026-12-03
- **New: thread detection (`threads` option: mark, cylinder, off; default mark).** New module `threads.py`: every
  round-ish loop of every layer (outsides and holes, after the slicer's size tweaks are undone) is followed up through
  the layers; about the run's common centre each becomes a radius-by-angle curve, and each layer is lined up with the one
  below by rotation alone (circular cross-correlation). A thread turns by the same angle every layer, so it must pass all
  of: profile at least 0.2 mm deep; at least 1.5 pitches tall; turning at least 1 degree per layer (a hex never turns);
  cumulative angle within 0.2 mm (at the crest radius) of a straight line; turned onto the layer below, a match to
  0.08 mm rms. Reported: axis, major and minor diameters (98th and 2nd percentile radius, median over the layers), pitch
  from the turning rate, lead, number of starts (strongest low harmonic round the loop), hand, and the nearest ISO metric
  or unified size (pitch within 8 %, diameter within 7 % or 0.45 mm). Upright threads only.
- **Marked in the STEP** (new worker `threadmark.py`, run after the part is written and checked): the part is named
  "<file> (Unslice): M8 x 1.25 RH external ..."; each thread gets a separate named construction body (major and minor
  circles at both ends, the axis line, orange where colours are read) named with its size, pitch, diameters, height range
  and axis; the same lines go into the STEP header (FILE_DESCRIPTION) and a `..._threads.txt` beside the part. If the
  part read back is not the same solid (count, box, volume to 0.1 %), the unmarked file is kept.
- **`cylinder` mode** replaces each threaded loop with a circle on its axis before the part is planned (outside threads
  at the major diameter, holes at the minor), so the threaded stretch is one true cylinder face for a CAD thread tool.
  The STL keeps the printed thread.
- `slabs.plan(adjust=...)` hook (detection and replacement happen on the outlines the plan already makes);
  `stepper.mark_threads`; `fake_slicer.py` gains `bolt` (M8 x 1.25 on a base) and `nut_block` (M10 x 1.5 hole).
- Results on the generated parts: both threads found in about 0.04 s with the right size, pitch and hand; cylinder mode
  gives 8 and 7 faces with true cylinders of 8.000 and 8.366 mm. No false thread on the overhang test, a hex or a plain hole.
- Credit: the question that led here ("how does the step rule tell a thread flank from engraving, and how much angular
  drift still counts as a thread?") was asked by Wei Bin in the comments on the DEV post.
- Fix: the 0.2.6-wip entry below gave fill mode as 1,170 faces and 13 MB; the shipped fill makes 1,002 faces and 13.1 MB
  (1,170 was from an earlier run with looser loft sampling).
- Tests: 49, all passing (new: threads found with size, pitch, hand, left-hand and two-start; not found on a hex, a plain
  hole or the engraved bar; cylinders on request; the bolt marked end to end in a real STEP). Not tried on a real printed
  thread, other slicers, a 7th-gen i3, Windows or Mac; marker bodies not yet opened in FreeCAD or Fusion.

## 0.2.7-wip — 2026-12-01
- **New engraving option `recognise` (step recognition)**, asked for after 0.2.6 still came out stepped. A printed
  layer is the part cut through the middle of that layer, so the steps are only the way each sample is drawn. New
  module `recognise.py`: each layer's smooth outline (carrier) is followed corner by corner up through the layers and
  fitted against mid-layer height with a smoothing spline; a jump the spline cannot follow is a real step and splits
  the run; what the printed layer lacks more than 0.15 mm below the fitted surface (and deeper than 0.3 mm) is a
  feature, grown back to the surface and grouped over neighbouring layers. Each fitted run is built as one smooth loft
  through fitted sections 1 mm apart (`slabstep._fitted_loft`, 6 faces for the arm); each feature is cut back in as
  tangent-plane bands 1.5 mm tall (one flat sketch per band, extruded along the face normal) or, if that misses the
  printed layers, as the printed layers (one prism per layer). Layers that cannot be fitted are built as in `keep`.
- On the overhang test: the arm as three smooth runs (worst printed layer 0.11-0.12 mm off the fit), all 16 numerals
  cut back in (12 as tangent bands, 4 as printed layers), one valid solid, 3,793 faces, 0.54 mm worst against the
  printed layers, STEP 16.9 MB, about 2 min in all (keep: 70 s; fill: 40 s and partly stepped, numerals gone).
- Tolerances in `recognise` mode: three layer heights (0.6 mm) against the printed layers instead of two, because a cut
  across a sloped face differs from the slicer's mid-layer sample by up to one layer in height, which on a nearly level
  edge (the top of a "0") reads as a large sideways distance; lofts are still held to two.
- Fixes found on the way: the final tidy-up (merging faces that share a surface) can leave the solid invalid after cuts
  across smooth faces, so the less tidied versions are now tried in turn (`slabstep.main`); a feature cut is checked
  0.6 mm above and below its own layers (a cut across a slope reaches past them); the "still working" line no longer
  guesses "436 min left" from one layer of a step that started after minutes of other work (`rebuild.Heartbeat`).
- Tests: 45, all passing (new: leaning bar fitted with its notch found; a real step splits the run; the bar built end
  to end with its notch cut back in; heartbeat estimates per step). Measured on one real file (Cura) only; not on a
  7th-gen i3, other slicers, Windows or Mac.

## 0.2.6-wip — 2026-12-01
- **New `engraving` option: `keep` or `fill`** (UI drop-down, `--engraving`, manifest). `keep` (default) is 0.2.5: the
  layers as printed, numerals crisp, STEP large (21.5 MB, ~70 s on the overhang test). `fill` is the pre-trace /
  peak-height-averaging idea (like Texture = peaks in Twoo STEP): each layer is replaced by a smooth carrier (the
  smallest enclosing rectangle, or a sharpened hull) with notches up to `engraving_depth` (1.2 mm) filled, built as a
  few lofts, then the engraving is dropped. On the overhang test: ~40 s, 13 MB, 1,170 faces, smooth arm.
  (`slabs.py`: `fill_engraving`, `_carrier`, `_corners`; depth is measured from a notch's own opening so a 3 mm slot
  is left alone. `__init__.py`: fill uses a tighter loft sampling, 0.004 instead of 0.02, or the lofts are rejected.)
- **Experimental, hidden: `--engraving cut`.** Traces each numeral and cuts it back in as an extrude-cut on a tangent
  plane (`engrave.py`, `slabstep.carve`). Per-piece cuts take 0.2-1.8 s (a whole-part cut took 3.5-8 min), but the
  per-cut verification rejects most numerals (0.4-0.9 mm off); unfinished, see docs/RESEARCH.md.
- Tests: 41, all passing (new: shallow notches are filled, deep slots are not). Not tested: other slicers' engraving,
  a real 7th-gen i3, Windows/Mac launchers, GitHub workflows.

## 0.2.5-wip — 2026-12-01
- **Fixes 0.2.4's "smooth" arm, which was wrong.** Reported with a screenshot: on the overhang test the arm came out as
  a grey tangle with spikes, the engraved numerals smeared into ripples. Cause: a loft is built through a sample of the
  layers (at most 24 of the arm's 163), and it was only checked at those same samples, where it fits by construction.
  The numerals live in the layers in between. Now (`slabs.py`, `slabstep.py`):
  - a loft piece carries **every layer** it spans, and the loft is cut at each of them and compared with that layer's
    outline (`_loft_fits`, `section_check`);
  - a loft that does not match is replaced by **every layer stacked** (neighbours with the same outline merged), not
    by its samples - 0.2.3's stepped arm had blocky numerals for the same reason;
  - stacked layers are fused in pairs, then pairs of pairs (`_tree_fuse`), instead of one at a time onto a growing
    solid: 64 s instead of 136 s for 235 layers on this file, same result;
  - a loft's expected volume is the layers' own (area x height) when they are known, not the trapezoid rule.
- On that file: one valid solid, 235 pieces, 5,721 faces (98 % flat), 0.001 mm mean and 0.097 mm worst from the
  printed outlines, volume within 0.01 %, about 65 s for the STEP plus about 30 s for the STL (still rebuilt from the
  layers: the STEP's own mesh has T-junctions between stacked faces). The STEP is 21.5 MB.
- Tried and set aside (docs/RESEARCH.md): a smooth "carrier" (the smallest rectangle around each layer, lofted: 13
  pieces, 185 faces, 21 s) with the numerals cut back in. The carrier is clean, but cutting 167 numeral slices out of
  it took over 3.5 minutes even multi-threaded, too slow for a 7th-gen i3.
- Tested for real: that file end to end through the toolbox CLI, plus 40 tests. Not tested: other slicers, other
  engraved or embossed parts, timing on a real i3.

## 0.2.4-wip — 2026-11-30
- **Curved arms come out smooth, not as steps.** Reported on the "overhang test" arm: 0.2.3 built its long curved
  sweep as 24 stacked slabs. Two causes, both in `slabstep.py`: the check that decides whether a loft follows its
  outlines cut 0.65 mm in from the loft's ends and measured the slope instead of the fit (it rejected a loft that is
  within 0.15 mm), and a loft was tried only one way. Now each loft is tried **smooth, then ruled, then stacked**, and
  the first that fits (0.4 mm, two layer heights) and joins is kept. A join onto a loft must keep the volume (both
  ways) **and mesh closed** (`_closed`), otherwise the loft is undone and its next way is tried.
- Also fixed: the straight-segment fallback for a layer skipped the shape-fix pass, which left some outlines with
  holes (the numerals' counters) inside-out: a solid with the wrong volume (8.56 against 8.04 mm3) and an open mesh.
  This was introduced in 0.2.3-wip by the corner-rounding check.
- On that file: layers route in about 2 minutes (was about 24), 34 pieces, 1034 faces, 0.012 mm mean and 0.347 mm
  worst from the printed outlines, volume 1.0 % under the layers. **Costs, honestly:** the STEP is 16.6 MB (smooth
  skins through traced outlines are heavy B-splines; the stepped build was 7-9 MB), the STL comes from the mesh route
  (the STEP still has 13 open mesh edges near Z47-48, so it is not used), and the retries add time that will be
  longer on a slow computer.
- Not done: recognising that the arm is an arc sweep (the outlines are rotated copies of one another about an axis)
  and building it as one revolve, which would be a handful of faces. Noted in docs/RESEARCH.md.

## 0.2.3-wip — 2026-11-30
- **The layers route now works on parts with embossed text and overhangs** (`slabstep.py`). Found on a real Cura
  print ("yyyEN4_overhang test", 244 layers, numerals 10-60 embossed on a curved arm): the route used to give up and
  the job took about 24 minutes through the surface route; it now finishes in about 45 seconds, as one valid solid of
  2044 faces, 0.004 mm mean and 0.251 mm worst from the printed outlines, volume 0.35 % under plan.
- What was wrong: a smooth skin lofted through traced outlines can wander. Measured on that file, lofts came out
  between 42 % under and 3 % over their own planned volume, and one bad one made the next join swallow the whole part
  (1,783 mm3 of solid became 60). Three checks fix it, all cheap:
  - a loft is built ruled instead of smooth, with the wires matched up (`CheckCompatibility`), and is then **cut at its
    own sections and compared with the outlines it was built through**; a loft that does not follow them is rejected;
  - **every join is checked by volume** (too much is as bad as too little), and if a slab will not join, the loft below
    it is undone and built again as stacked slabs (`sections_as_slabs`: each section gets the height from halfway below
    it to halfway above, so the stack holds the volume the loft was meant to have);
  - a slab whose arc/spline-fitted outline is more than 0.3 % off the traced area is rebuilt with straight segments,
    which is what embossed text needs (arcs round off its sharp corners by up to 0.33 mm).
- Rejected on that file, and why: a fuzzy fuse (valid, but the bottom 40 mm vanished), glue modes (invalid, or 44
  separate solids), cleaning the shape after every join (crashes Python), overlapping the slabs by 0.001-0.05 mm (loses
  material), and stacking every loft (a cone would come out as a cylinder, which the cone test catches).
- Tested for real: that file end to end through the toolbox CLI, plus the 39 tests. Not tested: other slicers' files
  with embossed text, and the STL is still rebuilt from the layers there (the STEP's own mesh had 18 open edges, so it
  is not used), which is 36 s of the 45.

## 0.2.2-wip — 2026-11-30
- **Layers route fails fast.** The worker now counts the solids after every slab join and stops at the first bad one
  (`slabstep.main`), instead of fusing all slabs and finding out at the end (about 2 minutes saved before the surface
  route starts). Found on a Cura test print with raised numerals ("yyyEN4_overhang test"): joining slab 5 (a loft
  followed by a slab of two islands) splits the part in two with a plain fuse. Tried and rejected on that file: a fuzzy
  fuse (valid but lost the bottom 40 mm), glue mode (invalid or unjoined), and overlapping the slabs by 0.02-0.05 mm
  (worse). So that part still goes through the surface route, and the toolbox's STL→STEP fit (about 20 minutes on a
  4-thread machine) leaves the recessed triangle inside the "4" as facets.
- Tested for real: that one file only (G-code from Cura). Not solved: the layers route for parts like this.

## 0.2.1-wip — 2026-11-30
- **Drop-in packaging** (packaging only, no change to what Unslice does): `plugins/unslice/plugin.json` (id `unslice`,
  hosts `twoo-step-cad-toolbox` API 1, entry `__init__.py`, needs numpy/cv2/shapely/trimesh/tostep) and
  `tools/pack_dropin.py`, which writes `unslice-dropin-<version>.zip` (top folder `unslice`, no `__pycache__`, `.pyc`,
  `.git` or dot-folders; carries `manifest.toml` as well). The release workflow attaches it and lists it in
  `SHA256SUMS.txt`. Unslice still runs through the toolbox's contract 1 (`manifest.toml`, `TOSTEP_PLUGIN_PATH`); the
  current toolbox has no loader that reads `plugin.json` (its decision D4), so the file is forward-compatible
  packaging for a toolbox that gains a drop-in installer.
- Tested for real: `plugin.json` checked by the drop-in rules (id, version, entry, hosts shape), pack round-trip, and the
  unpacked zip loaded by the real toolbox through `TOSTEP_PLUGIN_PATH`. Not tested: any drop-in loader (none exists in
  the toolbox), release workflow run.

## 0.2.0-wip — 2026-11-29
- **Support and adhesion as bodies of their own** (new `bodies.py`): skirt, brim and purge lines come out as
  `name_unsliced_adhesion.step` + `.stl` (flat rings: extruded faces, arcs where they fit, straight segments if not);
  with "also export support" (`--support-body`) support and raft come out as `..._support.stl` and the wipe tower and
  lines the file did not name as `..._other.stl`, from the mesh route with islands kept. All are moved exactly as the
  part was and never joined to it, so they can be deleted in CAD or the slicer. Labelled files only. Changed:
  `__init__` (calls `bodies.build`), `raster.select` (`cats`), `rebuild.build_mesh` (`shift`, `keep_islands`),
  `slabs.plan` (`fill_holes`, `keep_islands`), `slabstep` and `stepper` (`straight`), manifest, CLI, web tab.
- Tested for real: generated files (T with support) only; the support rule for *unlabelled* files (air gap plus low
  density) is not built, because it needs real files to tune.

## 0.1.1-wip — 2026-11-29

- **Fixed:** scarf seams (OrcaSlicer, PrusaSlicer) smeared every layer into one, so a part came back one layer tall.
  Layers now come from the slicer's layer-change comments (test added).
- G-code reading 1.6–2x faster (space-split fast path).
- Research round 2 written up in docs/RESEARCH.md §11.
- **STL from the STEP.** When the layers route works, the STEP is made first and the STL is the STEP's own
  tessellation (box: 268 triangles, 0.01 s, exactly 30 x 20 x 10 mm; was 49,500 triangles, +0.6 % volume, seconds and up
  to 2 GB). The heavy mesh step now runs only when the layers route cannot. The STEP is checked by cutting it at every
  slab (and loft section) and comparing with the printed outline (worst distance), plus its volume against the plan.
  Changed modules: `__init__` (STEP first), `rebuild` (split into `prepare` and `build_mesh`), `slabstep`, `stepper`,
  new `meshio`.
- **Slicer size compensation undone** (new `compensation.py`, option "undo_compensation", `--keep-compensation`):
  PrusaSlicer `xy_size_compensation` and `elefant_foot_compensation`; Orca/Bambu `xy_contour_compensation`,
  `xy_hole_compensation`; Cura `xy_offset`, `hole_xy_offset`, `xy_offset_layer_0` from the `;SETTING_3` blob. A
  compensated test part comes back at its true size. Layers route only (the mesh fallback says so in its notes).
- **Klipper object list** (`EXCLUDE_OBJECT_DEFINE NAME= CENTER= POLYGON=`) read: object names before any move, and
  lines outside every object (purge, prime) left out.
- Tested for real: generated files only (fake_slicer), through the real toolbox command line and web tab. Not tested:
  real slicer files, real .bgcode, Windows and Mac launchers, a real 7th-gen i3.

## 0.1.0-wip — 2026-11-29

First build. A plug-in for Twoo STEP CAD Toolbox (contract 1), kept in its own repository.

**Added**
- Readers: plain G-code, Bambu/Orca `.gcode.3mf` (any plate), Cura `.ufp`, PrusaSlicer `.bgcode` (deflate,
  heatshrink 11/4 and 12/4, MeatPack; experimental).
- G-code follower: G0–G3 (arcs, I/J and R), G90/G91, M82/M83, G92, G20/G21, M200 volumetric, no-space G-code;
  labels of Cura, PrusaSlicer, OrcaSlicer, Bambu Studio and Simplify3D; objects from `;MESH:`, `; printing object`,
  `EXCLUDE_OBJECT_START` and `M486`; vase-mode layers from layer-change comments.
- Layer areas from outer walls (even-odd, grown by half the line width) or, without labels, from every line with
  small gaps filled and skirt/purge islands dropped.
- Closed mesh by marching tetrahedra over antialiased layer coverage, streamed two layers at a time; thinning with
  pyfqmr kept only if the saved STL is still closed.
- STEP by the layers route (extruded slabs with lines and arcs, lofts through Douglas-Peucker-picked sections,
  fused, checked against the mesh), falling back to the toolbox's surface fitter, then faceted.
- G-code → STEP tab, `unslice` command, diagnostic facts for the toolbox's Diagnostic panel.
- Double-click launchers for Linux, Windows and macOS that start the toolbox with the plug-in.
- A memory plan made before any work: the mesh grid is coarsened so the surface fits half the free memory (at most
  1.2 GB); closed check, volume and STL writing in plain NumPy (a 120 x 80 x 40 mm block: 6.2 GB before, 2.0 GB after).
- Tests (29, one of them the browser test) of the tab, `tools/fake_slicer.py`, `tools/accuracy.py`, research notes, PDF manual.

**Tested for real:** the plug-in inside the real toolbox (0.11.4-wip) from its command line and its web page
(headless Chromium); the Linux launcher against a stand-in toolbox folder. **Simulated only:** every G-code file
(generated by `tools/fake_slicer.py`). **Not run:** Windows and Mac launchers, real slicer files, a 7th-gen i3,
the GitHub workflows.
