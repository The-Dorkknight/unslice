<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Research notes: getting the part back out of a sliced file

**WORK IN PROGRESS: MANY FEATURES MAY BE BROKEN** (Unslice 0.1.1-wip, 29 November 2026)

These are the working notes behind Unslice: what a sliced file still knows about the part, how each step was
chosen, what was measured, what was tried and dropped, and what has **not** been tested. Every number here comes
from the test parts in `tools/fake_slicer.py` run on a 2-core cloud Linux machine, not on a 7th-gen i3, and not on
files written by a real slicer (see "Not tested" at the end). Sources are linked where a claim is not ours.

## 1. The question and the short answer

*Can a sliced file (G-code, Bambu/Orca `.gcode.3mf`, Cura `.ufp`, Prusa `.bgcode`) be turned back into an STL and a
STEP?* Yes, for the outside of the part, and surprisingly well. A slicer throws nothing away that a CAD model
needs: every layer is a cross-section of the model, and the outer wall of every layer is the model's surface moved
inwards by half a line width. What *is* lost is everything finer than a layer in Z (a slope comes back as a smooth
ramp between layer centres, not as the true curve) and anything the slicer changed on purpose (elephant-foot
compensation, XY compensation, fuzzy skin, hole compensation).

On the generated test parts the rebuilt mesh is within about 0.03 mm of the true size and 0.3–0.7 % of the true
volume, and the STEP made by the "layers" route is a handful of true planes, cylinders and one lofted surface,
within 0.1 % of the true volume (table in the README).

## 2. What a sliced file still knows

| What | Where it is in the file | Used for |
|---|---|---|
| Cross-sections | every layer (moves at one Z) | the shape |
| The surface | the **outer wall** loops: model edge moved in by half a line width | the exact outline |
| Holes | an outer-wall loop inside another one | even-odd fill |
| Line width | `;WIDTH:` (Prusa/Orca), `; LINE_WIDTH:` (Bambu), or worked out from the filament used | growing walls back out |
| What each move is | `;TYPE:` (Cura, Prusa, Orca, ideaMaker), `; FEATURE:` (Bambu), `; feature` (Simplify3D) | leaving out support, skirt, brim, towers, start code |
| Objects | `;MESH:` (Cura), `; printing object` (Prusa/Orca/Bambu), `EXCLUDE_OBJECT_START` (Klipper), `M486` | one body per object, object filter |
| Layer height | Z steps, `;HEIGHT:`, `; LAYER_HEIGHT:` | slab heights, line widths |

**Line width from filament used.** Without a width comment (Cura), the width comes from the volume of filament
pushed: cross-section `A = E × π(d/2)² / length`, and a flattened bead is modelled as a rectangle with round ends,
`A = (w − h)·h + π(h/2)²`, so `w = A/h + h(1 − π/4)` (the model PrusaSlicer documents for its flow maths). On the
test parts this gives 0.420 mm for 0.42 mm lines.

*Trap found while testing:* the height `h` must be the real layer height. A purge line printed at Z0.3 before a
first layer at Z0.2 made the layer at Z0.4 look 0.1 mm tall, so its lines came out 0.776 mm wide and the part's
second layer bulged by 0.2 mm. Fixed twice over: support-only and start-code layers are dropped before heights are
worked out, and a layer whose worked-out lines are over 1.35 times the print's typical width is scaled back.

**Labels by slicer** (as read by `gcode.classify`; the test covers each one):

| Category | Cura | PrusaSlicer | OrcaSlicer / Bambu Studio | Simplify3D |
|---|---|---|---|---|
| outer wall | `WALL-OUTER` | `External perimeter` | `Outer wall` | `outer perimeter` |
| other walls | `WALL-INNER` | `Perimeter`, `Overhang perimeter` | `Inner wall`, `Overhang wall` | `inner perimeter` |
| inside | `FILL`, `SKIN` | `Internal infill`, `Solid infill`, `Top solid infill`, `Bridge infill`, `Gap fill`, `Ironing` | `Sparse infill`, `Internal solid infill`, `Top surface`, `Bottom surface`, `Bridge`, `Gap infill` | `solid layer`, `infill`, `gap fill` |
| left out | `SUPPORT`, `SUPPORT-INTERFACE`, `SKIRT`, `PRIME-TOWER` | `Support material`, `Skirt/Brim`, `Wipe tower`, `Custom` | `Support`, `Support interface`, `Skirt`, `Brim`, `Prime tower`, `Custom` | `support`, `skirt` |

## 3. Containers

* **Bambu / Orca sliced 3MF** (`.gcode.3mf`): a zip; the G-code of plate N is `Metadata/plate_N.gcode`. A 3MF with
  no G-code is a model or project file: Unslice says so in words and points to the STL → STEP tab (or Unbox 3MF).
* **Cura `.ufp`**: a zip; the G-code is `/3D/model.gcode`.
* **Prusa binary G-code `.bgcode`**: read from the libbgcode specification
  ([prusa3d/libbgcode, doc/specifications.md](https://github.com/prusa3d/libbgcode)): file header `GCDE`, blocks with
  type, compression (none, deflate, heatshrink 11/4, heatshrink 12/4) and G-code encoding (none or MeatPack). The
  heatshrink decoder and the MeatPack decoder are written from their descriptions in ~120 lines of plain Python.
  **Honesty:** they were checked only against files written by this project's own test encoder, which was written
  from the same reading of the specification. A real PrusaSlicer `.bgcode` has not been read yet. A wrong guess
  shows as a failure to parse, never as a wrong part.

## 4. One layer: the area it covered

Two ways, picked per file:

* **walls** (any slicer that labels its moves): the outer-wall loops of the layer, joined end to end where a slicer
  breaks them (PrusaSlicer splits loops at overhangs; every slicer clips the end of a loop short of its start),
  filled by the **even-odd** rule (a hole's outer wall is a loop inside the part's loop), then every wall drawn as a
  line as wide as it was printed, which pushes each edge back out by half a line width. Infill is never needed:
  it is inside the walls. Open walls (thin features printed as single lines) are drawn too.
* **everything** (no labels): every extrusion is drawn as a line and gaps between lines smaller than a set area
  (50 mm² by default) are taken as infill gaps and filled. Skirts and purge lines are recognised as **islands that
  no layer within two above or below touches** (a real feature always rests on, or carries, its neighbours). This
  is a guess and the report says so. On the unlabelled test file it found both the skirt and the purge line, and
  the part came back at 30.1 x 20.1 mm.

Each layer is drawn with OpenCV on a grid of 4 x 4 sub-pixels per cell, then averaged down, so every cell knows how
much of it is covered (0 to 1). Grid cell: half the line width by default, coarsened automatically so the job fits
the memory there is (cells, and an estimate of the surface size against 60 % of free memory).

## 5. From a stack of layers to a closed surface

The covered fraction per cell, layer by layer, is a 3D field; the part's surface is where it crosses one half.
**Marching tetrahedra** extracts it: every cube of 8 samples between two layers is cut into six tetrahedra along
its main diagonal (the same cut in every cube, so neighbours match), and each tetrahedron holds one or two
triangles. It needs a 4-corner table instead of marching cubes' 256 cases, has no ambiguous cases, and is
watertight by construction. Vertices are keyed by the grid edge they sit on, so one vertex made in two cubes or
two slabs is one vertex. Only two layers are in memory at any time.

Measured: a sphere of radius 10 on a 0.25 mm grid came back closed, consistently oriented, volume 4187.5 mm³
against 4188.8 (−0.03 %), 180,000 triangles in 0.5 s.

Where layers sit: each layer is a slice at its own centre height; an empty slice is added below the bed and above
the top. The surface then crosses exactly at the bottom of the first layer and the top of the last, every flat
top or bottom lands at the height it was printed at, and a slope comes back as a straight ramp between layer
centres rather than as the printed staircase.

### Two traps, measured and fixed

1. **The saved STL pinched.** Coverage is a multiple of 1/16, so a level of exactly ½ put many vertices exactly on
   grid points. Two vertices of different edges then sat on the same spot: fine in memory, but an STL stores only
   positions, so reading it back joined them and the surface was no longer closed (the T-shaped part reloaded as
   3,720 pieces). The level is now ½ − 1/64, which never lands on a sample and moves the surface by at most 1/64 of
   a cell (0.003 mm on a 0.21 mm grid). Every result is now checked by a round trip through STL before it is
   called closed.
2. **Thinning opened the surface.** Marching tetrahedra makes a lot of triangles (440,000 for the 30 x 20 x 10 mm
   block). pyfqmr (MIT) thins them, but (a) trimesh's default vertex merging after pyfqmr joined close vertices and
   broke the surface, (b) pyfqmr leaves some faces twice, (c) it can move two vertices onto one spot. Fixed by: no
   merging, both copies of a doubled face removed, vertices joined only where single precision makes them one spot,
   then the STL round-trip check; the first thinned result that passes is kept, otherwise the full mesh. Its
   "lossless" pass alone took the T from 214,000 to 8,400 triangles, moving the surface 0.002 mm at most.

## 6. The STEP: research borrowed from Twoo STEP CAD Toolbox

The toolbox's own slicer research (`docs/research/SLICER.md` in the Twoo STEP CAD Toolbox folder, October 2026) asked whether slicer techniques could turn an STL into a STEP. Its findings, and what they mean here:

* *"A flat face must be a section level, and a new region starting mid-slab must start a new slab"*, and *"extrude
  slabs whose two ends agree, holes included as inner loops of the face; loft only slabs that vary"*. In the
  toolbox this route failed on every part with holes, because a mesh's sections with holes would not loft, and it
  was never built. **A G-code file is that list of sections already**, cut by the slicer at every layer, holes and
  all; and constant slabs are extruded, not lofted, so holes are no problem.
* *"The real virtual nozzle is the contour tolerance"*: outlines here are exact geometry (outer-wall centre lines
  grown by half a line width with mitred corners, like the slicer's own inset), fitted with lines, arcs and splines
  by the toolbox's own sketch fitter (`mesh2step.profile2d`, the code behind Extrude outline's smooth sketch).
* *The knob result*: a turned part sliced, lofted and checked was the one clear win of the slice route (2.9 s,
  108 faces). Here a run of layers whose single outline changes smoothly (a cone, a chamfer, a dome) is lofted.
  Sections are picked by Douglas-Peucker in height on √area and centre: a straight-sided run needs two. The
  research warned that the kernel's loft fails past ~160 sections, so a loft is capped at 24.
* *Licences*: nothing from PrusaSlicer, CuraEngine or ArcWelder (AGPL) is copied; only published descriptions of
  formats and algorithms are used.

So the STEP is made by the **layers route** by default: runs of layers with one outline become extruded slabs,
smoothly changing runs become lofts, all fused and the shared faces merged. It is accepted only if it is one valid
closed solid within max(0.3 mm, 1.5 layer heights) of the rebuilt mesh. Otherwise (no labels, islands splitting
on a slope, more than 60 pieces) the **surface route** hands the rebuilt STL to the toolbox's own mesh → STEP
fitter in its worker process.

**Why the layers route is the default, measured:** the toolbox's surface fitter on the rebuilt 30 x 20 x 10 mm block
spent 181 s and fell back to an exact faceted solid of 3,314 faces (it cleaned 25,400 sliver triangles first: a
marching-tetrahedra mesh is not what it was tuned for). The layers route made 7 faces (6 planes and the hole as a
cylinder) in 2.9 s. On the cone the surface fitter found 522 curved pieces and was still working after 80 s; the
layers route made 3 faces (bottom, top and one lofted side) with the volume 0.09 % under the true cone.

## 7. Running safely on a slow computer

* One thread; layers are streamed (two in memory); the grid is coarsened from free memory before work starts.
* A "Still working: layer 120/480, 25 s so far, about 70 s left, 380 MB" line every 4 s while reading and
  rebuilding.
* Both STEP routes run in a process of their own. OpenCASCADE can hold Python's lock for minutes, so only another
  process can watch it: no output for 15 minutes (`UNSLICE_STEP_QUIET_S`) stops it, and the surface route then
  tries once more as an exact faceted solid. A test makes the converter go silent on purpose
  (`UNSLICE_TEST_STEP_HANG`) and checks it is stopped. The worker dies with the job (the toolbox's
  `TOSTEP_PARENT_PID` watch).
* The STL is written before the STEP is started, so a failed STEP still leaves a usable mesh.
* **Memory, measured on a 120 x 80 x 40 mm block (200 layers, 8 MB of G-code):** the first version made
  7.7 million triangles at the default 0.21 mm grid and needed 6.2 GB without thinning (the test machine killed
  it). Now the triangle count is planned before any work starts (about 12 triangles per grid cell of surface,
  measured) against a budget of half the free memory, at most 1.2 GB, and the closed check, volume and STL
  writing are plain NumPy instead of a second copy of the mesh. The same block now takes a 0.41 mm grid,
  3.2 million triangles before thinning, 58 s, and a peak of 2.0 GB for the whole process (about 1.2 GB of it the
  mesh). The STEP of that block (layers route: 2 slabs) does not depend on the grid: its outlines are exact.
* **Thinning on big meshes:** pyfqmr's plain reduction often leaves a few edges shared by four faces; when the
  result is not closed as an STL it is not used, and the "lossless" pass is kept instead (the block: 3.2 million
  to 593,000 triangles). Worth a better reducer later.

## 8. Tried and dropped

| Idea | Why not |
|---|---|
| Stack one prism per layer and union them | Neighbouring layers' walls meet in T-junctions: closed to the eye, not to a CAD kernel or a mesh check |
| Marching cubes via scikit-image | One more 30 MB dependency the toolbox does not have, and 256-case ambiguity |
| Exact signed distance per layer | Antialiased coverage gives the same sub-cell edge at a fraction of the cost |
| Loft every layer | The toolbox research: kernel errors past ~160 sections, minutes of fitting; a straight slope needs two |
| Simulate the bead shape (rounded sides) | The model's surface is where the slicer put the line *edge*, not the bead's bulge; the bulge is printing, not design |
| Feed the rebuilt mesh to the surface fitter by default | Measured above: slow and faceted on these meshes |

## 9. Not tested (read this before trusting a result)

* **No file from a real slicer has been through Unslice yet.** Downloading PrusaSlicer into the test machine was
  refused, so every test file is written by `tools/fake_slicer.py` in the dialects of Cura, PrusaSlicer and
  Bambu Studio as documented and as seen in their output, not by the slicers themselves. Real files will have
  seams, Arachne's variable widths, scarf seams (Orca), ironing, wipes, travel moves inside walls, sequential
  printing and multi-material tool changes that the fake slicer does not write.
* `.bgcode` from PrusaSlicer (see §3); Bambu multi-plate files from Bambu Studio itself; `.ufp` from Cura itself.
* Vase (spiral) mode, sequential (one object at a time) printing, adaptive layer heights, non-planar G-code.
* The Windows and Mac launchers (written, not run). The Linux launcher was run against a stand-in toolbox folder;
  the plug-in itself was run in the real toolbox from its command line and its real web page (headless Chromium).
* Timing on a 7th-gen i3. The heartbeat, memory budget and stall limit are there; the numbers are from a 2-core
  cloud Xeon.

## 10. Ideas for later

* **A hardpoint STL as the go-between (asked 29 November 2026, not built yet).** The toolbox's hardpoint STL
  (`HARDPOINT_STL.md` in the toolbox) is an ordinary STL whose spare bytes say which CAD face each triangle came
  from, its surface type (plane, cylinder, cone ...) and which corners are CAD vertices; the toolbox's Hardpoints
  tool then rebuilds the solid from those faces instead of guessing. Unslice knows much of that from the G-code
  and throws it away when it writes a plain STL: which triangles are flat tops and bottoms (and at which layer),
  which side triangles belong to which outline segment of which slab, and whether that segment was fitted as a
  line (a plane wall) or an arc (a cylinder wall). Writing the STL with those labels would (1) give the surface
  route the faces it currently has to guess (it found 522 curved pieces on the cone), (2) let the STL itself carry
  its design intent into FreeCAD/Fusion through the toolbox's adapters, and (3) still open in any slicer, because
  the labels live in bytes slicers ignore. The writer exists (`tostep.core.hstl.encode`); the missing part is
  giving each triangle of the marching-tetrahedra surface its face from the slab outlines (nearest fitted
  segment and slab for side triangles, layer height for flat ones). To check first: whether the Hardpoints tool
  copes with a mix of labelled and unlabelled triangles (free-form slopes would be labelled "freeform").
* Multi-material: one body per tool (`T0`, `T1` ...), so a two-colour print comes back as two solids.
* Snap tops and bottoms to the layer boundary exactly in the mesh (they already are in the STEP).
* Recognise holes printed with hole compensation and give back the designed diameter (needs the slicer's setting).
* Undo elephant-foot compensation using the slicer's settings block at the end of the file.
* A "cross-check" mode: rebuild from the G-code of an STL you also have, and show where the two differ (a slicer
  bug finder).

## 11. Second round: refinements and cheap wins (29 November 2026)

What was checked against published sources and measured on the code, cheapest first. "Cheap" = light for the
user's computer, or little code.

### Done in this round (in the working copy, for 0.1.1)

* **Scarf seams no longer flatten the part.** OrcaSlicer's scarf joint starts the outer wall at the top of the
  previous layer and ramps it up to the full layer height over the scarf length
  ([OrcaSlicer wiki, seam settings](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_seam)),
  and PrusaSlicer has the same feature ([Prusa help, seam position](https://help.prusa3d.com/article/seam-position_151069)).
  0.1.0 grouped moves by their height and joined heights less than 0.02 mm apart, so the ramp's many small steps
  chained every layer into one: a 10 mm block came back **0.2 mm tall**. Layers now come from the slicer's own
  layer-change comments, each at the height most of its line was printed at; without comments, heights holding
  little line join the next main height above. Same block with scarf seams: 50 layers, 10.0 mm, closed. A test
  covers it. This also covers vase mode and objects printed one at a time.
* **Reading is 1.6–2 times faster.** Splitting on spaces before falling back to the regex (kept for MeatPack's
  space-less G-code): 290,000 lines in 0.8–1.0 s instead of 1.6 s, same result.

### Verified, no change needed

* `.bgcode` layout: block header 8 bytes without compression, 12 with (sizes uncompressed / compressed), as the
  reader assumes ([libbgcode specification via Debian sources](https://sources.debian.org/src/libbgcode/0.0~git20260306.c019e78-1/doc/specifications.md),
  [gcode-nom block_header.rs](https://docs.rs/crate/gcode-nom/0.7.0/source/src/binary/block_header.rs)).
* MeatPack: low nibble first; 0b1111 means a full byte follows; code 11 is a space, or `E` in no-space mode;
  0xFF 0xFF then 251/250/249/247/246 as the reader has it ([g-code crate, meatpack.rs](https://docs.rs/crate/g-code/0.6.0/source/src/parse/compact/meatpack.rs)).
  The G-code encodings are 0 none, 1 MeatPack, 2 MeatPack with comments ([bgcode man page](https://manpages.ubuntu.com/manpages/plucky/man1/bgcode.1.html)).
  **Open risk:** with encoding 1 the comments, and so the `;TYPE:` labels, may be gone; Unslice then guesses the
  inside. Not verified against a real file.

### Measured, not built yet

| # | Idea | Win | Cost to program | Evidence |
|---|---|---|---|---|
| 1 | **STL from the STEP** when the layers route succeeds (tessellate the solid), the marching-tetrahedra mesh only when it fails; check the STEP against the layer outlines (a section per sampled layer) instead of against a mesh | The block: 520 triangles, exact 30.00 x 20.00 x 10.00 mm, 5,497.5 mm³ (true 5,497.4), **0.01 s**, instead of 49,500 triangles, +0.63 % volume, seconds and up to 2 GB | moderate (reorder `run`, a section check in `slabstep`) | measured on the block |
| 2 | **Undo the slicer's compensations** from the settings it writes into the file: PrusaSlicer `xy_size_compensation`, `elefant_foot_compensation` (in the `; key = value` block at the end), Orca/Bambu `xy_hole_compensation`, `xy_contour_compensation`, Cura's `;SETTING_3` JSON (changed settings only) | the designed size back, not the printed-for size | small: read the block, buffer outlines (holes and contours separately), first layers for the elephant foot | keys confirmed in published configs and the Orca wiki; Cura key names (`xy_offset`, `xy_offset_layer_0`, `hole_xy_offset`) still to confirm |
| 3 | **Fuzzy skin**: read `fuzzy_skin` / `fuzzy_skin_thickness` and smooth the outlines by that much before planning slabs | otherwise every layer differs and the layers route falls back to the slow surface route | small | setting seen in a PrusaSlicer 2.9 config; not tried on a fuzzy file |
| 4 | **Klipper `EXCLUDE_OBJECT_DEFINE NAME= CENTER= POLYGON=`** lines at the top of the file: object names and footprints before any move is read | object list and filter for Klipper files whose moves lack names | tiny | [Klipper docs, Exclude Object](https://www.klipper3d.org/Exclude_Object.html) |
| 5 | **Hardpoint STL** (§10) | the STL carries its faces | moderate | — |
| 6 | Infill points not kept when the file has labels (only their length and filament) | memory on big files | small | infill was 16 % of the stored points on the 120 mm block; bigger with dense infill |
| 7 | One body per tool (`T0`, `T1`) for multi-material prints | two-colour prints come back as two solids | small | not tried |
| 8 | Tell the user plainly when a `.bgcode` has no labels: convert it to text G-code in PrusaSlicer (File → Convert) | a better result than the guess | tiny | see the open risk above |

### Built in 0.1.1-wip (items 1, 2 and 4 above)

* **1, STL from the STEP: built.** `run()` now reads the file once (`rebuild.prepare`), plans the slabs, builds the
  STEP in its worker, and that worker tessellates the finished solid with the toolbox's own mesher and writes the
  STL. Two things had to be right. The mesher must be run with the toolbox's `mesh_shape` (it never refines without
  end), and every face must be flipped when its orientation is reversed: using the toolbox's `shape_to_mesh` as it
  is gave an STL with 67 doubly used edges, which the closed-check rightly refused. The STEP is checked without any
  mesh: cut at the middle of every extruded slab and inside both ends and the middle of every loft section, and
  compared with the outline the plan holds there (worst distance by Hausdorff, limit 1.5 layer heights, at least
  0.3 mm), plus its volume against area x height. If the tessellation is not closed, or the layers route fails, the
  marching-tetrahedra mesh is built as before (`rebuild.build_mesh`). Measured on the examples (README table):
  block 268 triangles and 0.01 % volume error instead of 49,148 triangles and +0.63 %; the whole run 3 s instead of 16 s.
* **2, compensation: built** (`compensation.py`). Confirmed key names: Orca/Bambu `xy_hole_compensation` (positive =
  bigger holes) and `xy_contour_compensation` ([Orca wiki](https://www.orcaslicer.com/wiki/print_settings/quality/quality_settings_precision.html),
  [Bambu wiki](https://wiki.bambulab.com/en/software/bambu-studio/xy-hole-contour-compensation)); Cura `xy_offset`,
  `xy_offset_layer_0` and `hole_xy_offset` (positive hole expansion = bigger holes; the Cura community confirms the
  key names are what the end-of-file settings list). Whether a real Cura file's `;SETTING_3` blob keeps its escaped
  newlines the way the reader assumes was checked against the format described in the Cura forum threads, not on a
  real file. PrusaSlicer's `xy_size_compensation` offsets the whole outline (holes shrink when it grows). Orca's
  elephant-foot compensation can cover several layers; only the first is undone. Undone on the layers route only
  (outlines are exact polygons there); the mesh route says in its notes that it could not.
* **4, Klipper object list: built.** Names, centres and polygons are read; lines of no object that lie outside every
  polygon (grown by 2 mm) are left out before anything else is done.
* **Not built:** 3 (fuzzy skin), 5 (hardpoint STL), 6, 7, 8.

### Built in 0.2.0-wip: support and adhesion as bodies, not a preview-and-delete step

The first idea was to flag support in the toolbox's preview for the user to tick and delete, with a sanity check.
Splitting the lines into separate bodies is cheaper in both senses: the slicer's labels already sort every line
(so little new code), no two-pass flow, preview state or check is needed (the CAD program or slicer is where a
body is deleted), and nothing is thrown away. Brim and skirt are one or two layers of flat ring, so they become a
small STEP; support is sparse lines with no clean outline, so it is a mesh STL, off unless asked for. Bodies are
built with the part's own shift so they line up, and are never fused with it (they touch it at the contact layers).
Two lessons: the traced ring outline (0.1 mm grid) is fitted with arcs by the toolbox sketch fitter and once came
back 0.48 mm off in the section check, so the worker retries with straight segments before giving up; and the
neighbour test that drops lone skirt islands must be off for these bodies (`keep_islands`).
Not built: finding support in a file without labels (an air gap below plus sparse lines) and the preview flagging.

## Built in 0.2.1-wip (drop-in packaging)
The toolbox dropped its pluggy/plugkit drop-in system (decision D4) and loads plug-ins by `manifest.toml` only, so
"drop-in compatible" is done as packaging: `plugin.json` follows the drop-in manifest rules (id pattern, X.Y.Z[-wip]
version, `.py` entry inside the folder, `hosts` ranges), and the zip layout matches (top folder = id, no caches or
dot-folders). The unpacked zip loads in the real toolbox through `TOSTEP_PLUGIN_PATH`. D4 says install-from-zip
"can be added on top of the registry"; if it is, this zip is already in the right shape.

## Solved in 0.2.3-wip (was: loft-to-slab joins)
On a Cura print with raised numerals, fusing the slab stack goes wrong at the first slab with two islands after a loft:
OpenCASCADE returns two solids (one nearly empty). Sequential plain fuse, a fuzzy value up to 1e-3, glue modes and
overlapping slabs all fail or lose material. Idea not tried: make the loft's end section and the next slab's outline the
same geometry (build them from one polygon), or sew faces instead of fusing solids.


### How it was solved (0.2.3-wip)
Measuring each loft against its own planned volume showed the real fault: a skin lofted through traced outlines wanders
(42 % under to 3 % over on the test file), and OpenCASCADE then loses the whole stack at a later join. A loft is now
built ruled with its wires matched up, cut at its own sections and compared with the outlines it came from; every join
is checked by volume both ways; and a loft that spoils the next join is undone and stacked as slabs instead, each
section taking the height from halfway below it to halfway above so the volume still matches the trapezoid rule.
Slabs whose fitted outline misses the traced area by more than 0.3 % are rebuilt with straight segments, because arcs
round off the sharp corners of embossed text. Keeping good lofts matters: stacking every loft turns a cone into a
cylinder (the cone test catches it).

## Idea not built: an arc sweep is one revolve (found with the 0.2.4-wip test file)
The curved arm in the overhang test is a sweep: every layer's outline is the one below it rotated a little about a
fixed axis. Fitting a circle to the outline centroids layer by layer (least squares, three or more layers) would tell
whether that holds; if the residual is under the layer height, the whole run can be one revolve of one outline instead
of 24 lofted sections: a handful of faces and a file of a few hundred kB instead of 16 MB. The same test would also
catch straight tilts (a linear sweep). Cheap in both senses: a circle fit is a few lines of NumPy and runs in
milliseconds; the revolve is one OpenCASCADE call per run.

## 0.2.5-wip: a loft must be checked where it was not built (and the carrier idea)
A loft through 24 sampled layers fits those layers by construction, so checking it only there proves nothing. On the
overhang test the engraved numerals sit in the skipped layers, and 0.2.4's smooth skin turned them into ripples and
spikes. The check now cuts the loft at every layer it spans; the fallback stacks every layer, not the samples.

The better-looking answer, measured and set aside for now: build a smooth **carrier** and cut the engraving back in.
Each layer of the arm is a four-cornered outline with notches where the numerals are, so the smallest rectangle around
each layer (`minimum_rotated_rectangle`, used when the hull fills more than 97 % of it) is a clean quad; a closing
(buffer out, buffer in) did not close notches as wide as a digit's horizontal stroke, and the plain convex hull kept
5-12 corners where a notch reached a corner. Planned with the corner count as part of the loft topology, the carrier
lofts cleanly: 13 pieces, 185 faces, 21 s, 0.17 mm worst from the rectangles. The engraving is then 167 thin prisms
(carrier minus layer). Cutting them out in one boolean took over 8 minutes, and over 3.5 minutes with bounding boxes
and threads switched on - not usable on a 7th-gen i3. Ideas to make it cheap: cut one numeral at a time from only the
carrier piece it touches; or build the engraved face as its own patch instead of cutting a solid.

Smaller findings: pairwise fusing of stacked layers halves the time (136 s to 64 s for 235 layers); and the STEP's own
tessellation of stacked layers has T-junctions (162 open edges, not fixed by welding at 1e-5 to 1e-3 mm), so the STL
still comes from the mesh route.


## 0.2.6-wip: pre-trace, fill, and cut back in (engraving)

Question: trace first, convert smooth, then average peaks like the toolbox's Texture = peaks. Result: a switch.

- **keep** (0.2.5): every layer stacked as printed. Exact, crisp numerals, 21.5 MB, ~70 s.
- **fill**: per layer a carrier (enclosing rectangle when the hull fills >97 % of it, else a sharpened hull); notches
  no deeper than 1.2 mm are filled, depth measured from the notch's own opening (measured to the nearest outer edge, a
  3 mm slot looked shallow and was filled). An opening (buffer -0.005 then +0.005, mitre) removes pinched holes that
  made invalid solids. Corner count joins the loft topology test. Loft sampling must then be tight (0.004): with 0.02 the
  15-section lofts wander, fail the volume check, rewind for minutes and the job falls back to the surface route.
  Overhang test: 40 s, 13 MB, 1,170 faces.
- **tangent extrude-cut** for numerals: SVD plane through each numeral's mouth points, strips projected along the cut
  direction, cut per 2 mm band BEFORE joining the stack (0.2-1.8 s each, against 3.5-8 min on the whole part).
  Verification against printed layers rejects most cuts (0.4-0.9 mm); numerals on level faces are left filled.
  Unresolved, so hidden.

## 0.2.7 plan: step recognition instead of blind smoothing (researched 2026-12-01; built in 0.2.7-wip, see below)

Matthew, after 0.2.6: "still heavy Z layer stepping. Maybe step recognition is a better route than blind smoothing."
"Keep" gives the stepped arm by design. "Fill" smooths only where its lofts pass the check; higher up they fail and
fall back to stacked layers, so it stays stepped there too.

### What is known already
- **The slicer tells us where each sample is.** By default CuraEngine takes each layer's cross-section through the middle
  of the layer's height span ("slicing tolerance: middle"; "inclusive" and "exclusive" exist). So a printed outline is an
  exact sample of the designed surface at mid-layer height, give or take line width and compensation, which Unslice
  already undoes. The stepping comes only from drawing each sample as a 0.2 mm prism.
- **Reconstruction from parallel cross-sections** is an old, well-studied problem (medical imaging, microscopy): match
  contours between slices, then interpolate. Recent work (OReX, 2023) uses neural fields: too heavy for an i3.
- **Staircase-aware smoothing** (Mönch, Adler, Preim, VCBM 2010) is the closest match to "step recognition": find the
  staircase artefacts from face orientation relative to the slice direction, then smooth only there and keep the real
  features. That works on meshes. Unslice can do better, because it has the slices themselves, not a mesh of them.
- **Published G-code-to-model work** (Tsoutsos et al. at NYU; the Tel Aviv gcode2stl student project using alpha
  shapes; an FDM extrusion-simulation route to point cloud and STL) all stops at a mesh, and none separates
  stepping from features.

### Measured on the overhang test (research/ scripts, run on the cached layers)
| Question | Result |
|---|---|
| How far does the outline move from one layer to the next? | 0.035 mm/layer at the foot, 0.12 at mid-height, 0.35 near the top (steep overhang). An engraving edge jumps about 0.55 mm. **A fixed per-layer threshold cannot tell them apart near the top.** (`stepmove.py`) |
| Is the drift smooth enough to fit? | The carrier is a rectangle in 230 of 231 layers. Fitting each corner's x and y against mid-layer height with a smoothing spline: x is a straight line (2 knots), y follows the arc in 17-23 knots, residual 0.02-0.045 mm rms, 0.1-0.2 mm worst. (`colfit.py`) |
| Does engraving stand out against the fitted surface? | Yes, clearly. Notch depths below the fitted surface: about 174 slivers under 0.1 mm (fit noise), then almost nothing from 0.1 to 0.4 mm, then the numerals at 0.4-0.8 mm (median about 0.55). Deeper notches of 1-3 mm are the top's own features. **A 0.3 mm cut-off separates steps from engraving on this part.** |
| Can OpenCASCADE build the smooth body from fitted sections? | Yes. A smooth (not ruled) ThruSections through fitted sections every 1 mm: valid, **6 faces, 0.01 s**, within 0.012 mm of the fit at every printed layer, volume -0.02 %. Every 2 mm: the loft overshoots by 2.4 mm, so spacing must be checked and refined. The traced outlines wandered because each layer was parametrised differently; fitted sections match point for point by construction. (`buildfit.py`, `buildtime.py`) |
| Can the numerals be cut back in? | Stepped notch prisms cut in one boolean: valid, 1,290 faces, volume within 0.4 % of the printed layers, but **36 s** for 54 prisms, and the depth filter missed most numeral layers (only the "10" came through). The cut works; the selection needs fixing, and stepped prisms are slow against B-spline faces. (`cutin.py`, render `recog.png`) |

For comparison on the same arm: keep = 70 s / 5,717 faces / 21.5 MB, fill = 40 s / 1,170 faces / 13 MB (and still partly stepped).

### Plan (third option, `engraving = recognise`; keep and fill unchanged)
1. **Carrier per layer** (existing `fill_engraving` / `_carrier`), with corner-matched topology (existing `_corners`).
   Split runs where the corner count changes, as now.
2. **Columns.** Resample each carrier to the same number of points per side, anchored at matched corners (arc length
   between corners), so point k of layer i lies on the same column as point k of layer i+1.
3. **Fit each column against mid-layer height** with a smoothing spline (scipy `UnivariateSpline`, numpy only otherwise).
   Tolerance from the data, not a constant: the residual must stay under max(0.05 mm, a quarter of the line width).
   Report the worst residual and where it is.
4. **Real steps stay steps.** A step designed into the part (a ledge, a boss) shows as a jump in one layer and no jump
   back: split the column run there and start a new piece, as runs are split now. Only drift that the spline follows
   within tolerance is smoothed. Cut-off: a jump bigger than about 1.5x the column's own trend change in one layer.
5. **Build** one smooth ThruSections per run through fitted sections (1 mm apart to start). Check every printed layer's
   mid-height section against the fit (the 0.2.5 rule: check where it was not built) and halve the spacing locally until
   the check passes; give up on a run after two halvings and fall back to the current fill or keep route for that run only.
6. **Features.** Per layer: printed outline minus fitted carrier. Keep pieces deeper than 0.3 mm (measured from the
   fitted surface, not the outer edge; the cut-off should come from the depth histogram's gap, recorded in the log).
   Group neighbouring layers into features (union-find, as in `engrave.py`).
7. **Cut features back in**, cheapest first: (a) a tangent extrude-cut per feature on the fitted surface (the 0.2.6
   experiment, which failed only because its base surface was wrong: retest on the fitted base); (b) if that check fails,
   the stepped notch prisms for that feature only. One boolean per feature, so a bad cut costs that feature, logged
   "numeral 40 left stepped".
8. **Checks** as now: volume against the printed layers both ways, section check, valid solid; STL still from the mesh
   route.

### Cost (cheap = light for the user)
Fitting is numpy/scipy on a few thousand points: well under a second. The smooth build is 0.01 s. The cost is the
feature cuts (36 s here for the stepped kind), so expect about 40 s on this part on a fast PC, hopefully less with
tangent cuts. That is about the same as fill and half of keep, with an expected 50-300 faces in place of 1,170 or 5,717.
On a 7th-gen i3 (up to 5x slower) about 3-4 min, with the existing per-piece heartbeat. Not measured there.

### Risks and open questions
- Parts whose outline changes topology often (holes opening and closing) give short runs: little gain, falls back to keep.
- Corner matching across layers when a fillet turns into a corner (corner count changes): split the run there.
- Engraving on level faces (top or bottom skin) is not in the layer outlines at all; it stays as the slicer printed it.
- Only one real file tested (Cura). Prusa/Orca/Bambu engraving untested. The 0.3 mm cut-off is from one part.
- Embossed (raised) text is the mirror case: material outside the fitted carrier. Same method, a fuse instead of a cut.

### Sources
- CuraEngine wiki, "Slicing": cross-sections are taken through the middle of each layer by default.
- T. Mönch, S. Adler, B. Preim, "Staircase-Aware Smoothing of Medical Surface Meshes", VCBM 2010, doi:10.2312/VCBM/VCBM10/083-090.
- H. Sawdayee, A. Vaxman, A. Bermano, "OReX: Object Reconstruction from Planar Cross-sections Using Neural Fields", arXiv 2211.12886.
- N. G. Tsoutsos, H. Gamil, M. Maniatakos, "Secure 3D Printing: Reconstructing and Validating Solid Geometries using Toolpath Reverse Engineering" (NYU).
- Tel Aviv University Computational Geometry Lab, "Converting GCode to STL" (alpha shapes).


## 0.2.7-wip: step recognition, built (what worked and what did not)

Built as planned (`recognise.py`, `slabstep._fitted_loft`, banded tangent cuts in `slabstep._tool`). On the overhang
test the arm splits into three fitted runs (Z2.0-29.6, 29.8-38.0, 38.2-42.8; the splits fall where a carrier is not a
clean convex outline), each 0.11-0.12 mm worst from the printed layers. Result: one valid solid, 3,793 faces, all 16
numerals cut back in, 0.54 mm worst, about 2 min.

![Prototype before the build: only the "10" found](images/research-recognise-proto.webp)
![0.2.7-wip close-up: "10" as tangent bands, "20" as printed layers](images/recognise-numerals.webp)

| Problem met | Cause | Fix |
|---|---|---|
| Final check 1.06 mm off, most numerals "not cut" | Where the printed layer sits a hair inside the fitted outline all round, the notch is one ring, so the numeral inside it measured 0 mm deep | Look for notches below a surface shrunk by 0.15 mm (depth only, so narrow strokes survive), then grow each back to the surface |
| Cuts that never reached the floor | The numeral and its outward extension met along a hairline; the union split in two and the bigger (outside) part was kept | Overlap them by 0.02 mm |
| Stepped cuts slow: 0.1-0.3 s per prism, 400 prisms | Each layer's prism wall is intersected with the smooth face | Tangent cuts: one sketch per numeral, extruded along the face normal (0.3-2 s per numeral) |
| Tangent cut 0.5 mm too deep at the numeral's ends | One plane for a 6 mm numeral on a face of radius ~11 mm sits up to 0.4 mm off the surface (flat floor) | Bands 1.5 mm tall, each with its own plane (about 0.03 mm off) |
| Tangent sketch in 12-49 pieces | Each layer's band was placed using that layer's own notch position, which drifts sideways | Place bands by height alone on the plane |
| A "1" cut far too wide | Two strokes in one layer measured as one span | One span per stroke part |
| Many cuts 0.41-0.63 mm "off" | On a nearly level edge (top of a "0", a bar) a cut across a sloped face differs from the slicer's mid-layer sample by up to one layer in height, which reads as a large sideways distance | `recognise` is held to three layer heights (0.6 mm); lofts still to two |
| A follow-surface cut (sketch prism minus the part offset inwards by the depth) | Tried: 5 s per offset and 0.59 mm worst | Dropped |
| Shifting bands by the stroke's mid-depth tilt | Helped the lower numerals, hurt the upper ones and broke the final check | Reverted: open question |
| Final STEP invalid after tangent cuts | Merging faces that share a surface (UnifySameDomain) breaks some cut faces | Try tidy, then less tidy, keep the first that is valid |

Open: 4 of 16 numerals still fall back to printed layers (the "20", and three on the steeper upper arm), which costs
about 30 s and most of the faces; recognise is slower than keep on this part (2 min against 70 s) because of the cuts and
the top of the part, which is built as printed; STEP 16.9 MB with faces unmerged; one Cura file only.


## 0.2.8-wip: thread detection (credit: Wei Bin's question on DEV)

Asked in the comments on the DEV post (Wei Bin, 3 December 2026): on a threaded part the profile is a repeating step
that moves every layer; how does the 0.25 mm split rule tell a designed thread flank from engraving to cut back in? And
then: how much angular drift still counts as a thread? Honest answer at the time: it didn't. Step recognition would
either smooth a thread away or split it into pieces too short to fit, and fill mode would fill the grooves (shallower
than its 1.2 mm limit).

**The signature.** An upright helix cut at height z is the thread's profile wrapped once round the axis (n times for
n starts); one layer up it has turned by 2 pi h / lead. So each layer is lined up with the one below by rotation alone:
the radius-by-angle curves about the run's common centre (the per-layer centroid wobbles with the thread, the mean over
whole turns does not) are cross-correlated round the circle (FFT), the peak refined with a parabola, the search limited
to |d| < pi / starts because an n-start thread repeats every 360/n degrees.

**The tolerances, in millimetres at the crest radius** (the same angle error matters more on a big thread): cumulative
angle within 0.2 mm of a straight line in height (about half a line width; per layer the angle may wobble, the drift may
not); turned onto the layer below, a match to 0.08 mm rms (the outline noise on the overhang test is 0.02-0.045 mm);
at least 1 degree per layer; profile at least 0.2 mm deep; at least 1.5 pitches tall; pitch 0.2-12 mm. Diameters are
the 98th and 2nd percentile radius per layer, median over the run (robust to a stray vertex).

**Results (generated parts, Cura dialect, 0.2 mm layers).** M8 x 1.25 bolt: 60 layers, 57.9 deg per layer, steady to
0.13 mm, leftover 0.007 mm rms, major 8.00 / minor 6.46, pitch 1.250, right-hand, "close to M8 x 1.25". M10 x 1.5 hole:
59 layers, 48.1 deg, 0.08 mm, 0.004 mm rms, 10.00 / 8.37, 1.500, right-hand. Synthetic stacks: left-hand found as left;
a two-start 12 mm thread gives starts 2, pitch 1.50, lead 3.00. Not found: a hex (deep enough but never turns), a plain
hole (turns, nothing to see), the engraved leaning bar and the real overhang arm. Detection costs about 0.04 s.

**What goes into the STEP.** Not a modelled helix: CAD thread tools do that properly and users would rather choose the
standard themselves. Instead the STEP carries what you'd model it from: a named construction body per thread (major and
minor circles at both ends, the axis line; XCAF names and an orange curve colour), the part named with the threads it
has, and the same text in the file header. The marked file is accepted only if it reads back as the same solid (count,
bounding box, volume to 0.1 %; the first try compared volume to 1e-6 and failed on the M10 block, because volume
integration over curved faces varies by about 0.03 % between two writes of the same shape).

**Cylinder mode.** Replacing the threaded loop by a circle before planning turns the stretch into same-outline layers,
so it becomes one extruded slab with a true cylinder face (bolt: 8 faces, r = 4.000; block: 7 faces, r = 4.183). Fusion's
and FreeCAD's thread tools pick their size from such a face (major for outside threads, minor for holes).

**Open:** no real printed thread yet; threads printed lying down not handled; tapered (pipe) threads would fail the
common-centre and steady-depth assumptions; very fine pitches near two layer heights alias (the turn per layer nears
180/starts degrees); marker bodies not yet opened in FreeCAD or Fusion.

## 0.2.9-wip: organic parts, and an STL-only mode (asked for after a 70-minute job)

Trigger: an unknown G-code from a second-hand printer, probably a figure, took 70 minutes. Reproduced with a generated
organic part (`fake_slicer.py blob`: 60 mm, lumpy, every layer different), on the 2-core cloud machine:

| Stage (auto mode, before) | Time |
|---|---|
| Layers route: lofts tried smooth, ruled, then stacked, all rejected | about 130 s |
| Then the failed run stacked: 280 slices, 56,095 faces, joining | many minutes (stopped after 8) |
| Then the toolbox's surface fitter on the mesh | not reached; slow on organic meshes in its own right |
| Mesh route alone (marching tetrahedra) | about 6 s; 17 s with thinning to 100,000 triangles and the adhesion body |

So the STL was never the slow part. Two changes:

1. **STL only** as its own plug-in (`unslice_stl`) and button, so the user can choose it before starting. A sibling
   plug-in, not a parameter, because the toolbox decides the saved file name from the manifest's `[io] output`.
   Toolbox rules met on the way: plug-in ids are lower-case letters, digits and `_` only (`unslice-stl` was refused);
   a `[web]` section must name a tab (so the STL plug-in has none, and its button sits on Unslice's tab). Cost of the
   latter: the toolbox's tab-side clean-up of `.gcode.3mf` stems is not applied, so the output may be named
   `plate.gcode_unsliced.stl`.
2. **Stop the layers attempt early in auto mode.** Tried in order:
   - a fixed cap of 60 stacked layers: rejected, the real overhang arm stacks 163 layers in about 7 s and with the
     cap fell to a 10-minute surface fit;
   - a time projection from building the slices: did not trigger on the blob, because building is fast and joining is
     slow;
   - kept: a face limit (12,000; the arm's stack is about 5,700, the blob's 56,095) plus a projection from actually
     joining the first 20 slices, scaled by n log n (tree fuse) x 1.5, against a 240 s budget. Blob: stops at once,
     tip shown, mesh route. Arm in auto: "joined the first 20 of 163 slices in 0.2 s: about 7 s for the lot", layers
     route kept, 89 s.

**Not fixed, and why:** a STEP of an organic part is still slow, because it goes through the toolbox's surface fitter,
which Unslice does not change. Ideas for later: a coarse faceted STEP from a decimated mesh (a few thousand triangles)
as a fast "STEP for fixtures" option; measuring the fitter on a real figure on a 7th-gen i3.

## 0.3.0-wip: CNC router and laser G-code (and three fixes from a real Bambu plate)

**Why it fits.** A printer adds material; a router and a laser remove it. The printer route rebuilds a part from the
area each layer covered; for removal machines the same idea runs the other way: stock minus everything the tool swept.
Both are cheap where the printer route is not, because the tool's path is exact in the file and nothing has to be
guessed about walls or infill.

**What the G-code does not say, and so must be a setting:** a router's cutter diameter and shape (it lives in the CAM
program and the machine's tool table); a laser's kerf and the sheet thickness. CAM comments often name the tool
(Fusion: `(T1 D=6. CR=0. - flat end mill)`; Carbide Create: `(TOOL/MILL,6.35,...)`), so those are read, and the log says
every time which value was used and where it came from.

**Telling machines apart** (`machine.guess`, one pass over at most 400,000 lines): extrusion (E rising on G1 with X/Y)
is decisive for a printer; then a score each for laser (M3/M4/M106 with S at most 1000, M4 dynamic power, burning moves
with Z changing four times or fewer, program names in comments) and router (cutting moves below Z0, tool changes, S of
3000 or more, CAM names). Correct on every generated file (Cura and Bambu printer files, the laser plate, the router
plate, the V-groove). Mixed machines (a printer with a laser head on M106) score as laser, which is right for that job.

**Laser, measured** (60 x 40 plate, R5 corners, two 8 mm holes cut twice, 20 x 8 raster block at 0.1 mm rows, a scored V):
part area at kerf 0 / 0.15 / 0.3 matches the offset geometry to within 0.5 mm2 (0.13 at 0.15); two passes counted once;
row spacing found as 0.100 mm; raster rows closed into one area (within 4 mm2 of 20 x 8 grown by the kerf). STEP volume
within 0.01 %. Cut or engraving is decided by energy per mm (power x passes / feed), half the strongest closed path being
the line; a vector-engraved outline at low power stays engraving. If a laser program offsets the path for kerf already,
set the kerf to 0.

**CNC, measured** (Fusion-style file: 6 mm flat end mill, R10 round pocket 3 deep in two steps, a 20 x 10 slot pocket 2
deep, a pecked 6 mm hole and the 60 x 40 outline in three passes through 6 mm): exact route, six depths, one boolean
cut of six extrude-cuts from the stock, frame dropped, 60.00 x 40.00 x 6.00 mm, volume +0.012 % of the true value;
the round pocket and the hole are cylinder faces. Expected volume is checked band by band from the swept areas.

**Height map** for everything the exact route can't do. Grid at most 4 million cells (16 MB), cell R/6 clamped to
0.05-0.2 mm and coarsened to fit; the tool's shape as a small kernel of heights (flat 0; ball R - sqrt(R^2 - r^2);
V-bit r / tan(angle/2)) applied with one in-place `minimum` per position, positions every half cell along the path.
V-groove 1 mm deep, 40 mm long, 90 degrees: 41.04 mm3 removed against 41.05 true. The STEP is terraced (cut depths, or
even steps for sloped tools) from contours of the height map, so it never cuts deeper than the tool; 40.6 mm3 removed.

**3D surfaces, measured** (a 110 x 110 mm ball-nose dome, rows 0.5 mm apart, 40,600 moves): carving 300,123 tool
positions took 3.4 s; the STL thinned to 100,000 triangles, closed. The first STEP (39 overlapping extrude-cuts, every
contour through the toolbox's spline fitter) was killed for memory after 197 s. Now the material is stacked slabs
between terrace heights (20 here), straight-edged, each cut only where the tool reached the slab's bottom, joined pair
by pair: 69 s in all, 5,468 faces, 11.6 % more material than the carved STL. Fine for fixtures and checking fits; for a
true 3D surface the STL is the answer.

**Tried and dropped:** drawing the walls of the height-map mesh with the bottom ring clockwise (the walls and bottom
faced in while the top faced out: a mesh that was "closed" to trimesh but had a volume 41 mm3 too big); a single
terrace at each cut depth for a V-bit (a one-cell-wide groove has no area, so nothing was cut: sloped tools now get
even terraces).

**From the Raven Jewelry Set log** (a whole Bambu Studio plate, 846,203 lines, 80 x 170 mm, 0.2.8): (1) Bambu writes
`; start printing object, unique label id: N`, which was not read, so the whole plate became one mesh; now one body per
object. (2) The surface fitter ran over an hour (17,197 regions, 40-minute budget hit, then the sewing of 45,785 faces
went quiet and was stopped, then a faceted retry): the log now says, before it starts, that the STL is already saved
and the fitter may take an hour, and suggests one object at a time. (3) Thinning stopped at 1,023,720 of a 100,000
target: the plain reduction must have opened the surface, so the lossless pass was kept. Not reproduced on generated
plates (they thin to target); the target is now doubled until a result stays closed, and the log names the open edges.

**Open:** real laser and router files; drilling cycles G81-G83; tabs; lead-ins that cut outside the part; inch CAM;
LightBurn's "M4 with S per G1" files with S0 travel moves (handled in the parser, untested on real output); a STEP of
3D-carved surfaces better than terraces (fit the height map with the toolbox's surface fitter, slow; or a B-spline
surface straight from the grid, cheap, the next idea).

## 0.3.1-wip: choosing bodies on a sliced plate (Twoo STEP CAD Toolbox 0.12.4 recipe)

**The recipe** (toolbox `docs/research/BODIES_ALL_TOOLS.md`): list the separate bodies cheaply before any conversion,
let the person untick some, and leave those out of the input so every tool simply gets a smaller job.

**Fitting it to G-code.** A sliced file has no triangles, so "a body" needs its own meaning. Two ways, tried on the
generated `charms` plate (five lumpy pendants and a ring):
- the slicer's object labels, used when under 5 % of the moves are outside every object (a prime line or a wipe does
  not stop it; a plate with a lot drawn outside objects falls back to footprints);
- footprints: every move sampled every quarter-millimetre onto a 0.5 mm grid seen from above (coarsened past 4 million
  cells), grown by one cell, labelled with `scipy.ndimage.label`; each move goes to the piece most of its samples
  fall in. Touching parts are one body; a part standing on another would be one body too (rare on a plate).
Both found the same six bodies, in the same numbered order (box corner: left to right, front to back, bottom to top).
Listing took 0.8 s (labels) and 1.2 s (footprints), almost all of it reading the file.

**Pictures.** The toolbox's page draws a body from up to 2,500 triangles. Upright ribbons along the outer walls of
about 24 layers, thinned evenly along each wall; picking 2,500 triangles at random (the first try) left a speckled,
see-through picture.

**Why not the toolbox's own machinery.** In 0.12.4 the server's `/api/bodies` and the job's `exclude` filter call
`tostep.core.bodies`, which reads mesh and CAD files only; given G-code it refuses. Its command-line `--list-bodies`
and `--skip-body` are added to every plug-in command but end in the same refusal. So Unslice lists with a quick job
of its own (`unslice_bodies`, a JSON result the page fetches) and filters with its own parameter (`skip_bodies`), never
sending `exclude`.

**Proposal for the toolbox** (not made: Unslice does not change the toolbox). A plug-in could say in its manifest how its
inputs are listed and filtered, e.g. `[bodies] list = "unslice.plate:list_file"` and `filter = "...:filter"`, and
`tostep.core.bodies` would call it for those file types. Then the shared Bodies card, `--list-bodies` and `--skip-body`
would work for any plug-in's input, and Unslice's own card and `--leave-out` could go.

**Found on the way.** The sibling plug-ins (STL only since 0.2.9, CNC and laser in 0.3.0) have no `[web]` section
(a `[web]` section must name a tab and would add a nav button), so the page did not know their kinds: an STL-only
result opened the 3D viewer, which tried the STL as a STEP and failed (HTTP 400). Unslice's script now adds them to the
page's kind lists.

## 0.3.2-wip: one plug-in, and the files that never left the work folder

Asked whether Unslice's five plug-ins could be one. Reading the 0.12.4 job path to check: the server gives every job a
temporary output in its work folder (`<id>.step`), names the saved file from the manifest's `[io] output` with
`ctx.stem`, and copies only that one file (and, since 0.12.3, an STL beside it when the `formats` setting asks for one)
to the project folder. `prepare_job`, which knows the project folder and may change `ctx.stem`, runs only for plug-ins
that own a tab.

Two consequences. (1) Merging works: with `output = "{stem}"` the hook can give each mode its whole name, ending and
all; the manifest check only asks that `{stem}` is in it. (2) A bug: every extra file was written beside the work file.
From the tab that lost the laser drawings and the CNC STL since 0.3.0, and the threads list and support / brim bodies
since they were added; the command line writes beside the real output, so it was never seen there. Now `prepare_job`
passes `extras_base`, a path in the project folder, and every extra file is written from it. A test runs a laser job
the way the page does and checks that nothing extra is left in the work folder.

Costs of one plug-in: the page's no-preview list is per kind, so the tab switches it for STL-only jobs; the toolbox's
command line prints "Saved <name>" with the name it was given, so without an output name Unslice prints the real one
after it; and the old commands are gone (a WIP project, so no aliases).

## 0.3.3-wip: running on its own (an app and a browser page) without forking the toolbox

**What Unslice borrows from the toolbox.** Two small things (the Job it is handed, the UserError it raises) and one big
one: the STEP engine (OpenCASCADE plus the toolbox's sketch fitter and surface fitter, over 3,000 lines). Copying the
engine would fork the toolbox. So the standalone app uses the toolbox as its STEP engine when it finds it beside it
(restarting under the toolbox's own Python, which has OpenCASCADE), and without it does everything that needs no STEP.
A stand-in for Job and UserError (20 lines) lets the plug-in run with no toolbox at all.

**One tab, three hosts.** The toolbox's page gives a plug-in tab a handful of helpers. The tab uses: `$`, `api`, `esc`,
`hookDrop`, `start`, `sel`, `UPLOADED`, `bpThumb`, `TOKEN` and the page's kind lists. `app/web/host.js` gives the same
names, with a local back end (fetch to the app's server) and a browser back end (a Pyodide worker, the file held in
memory, results as blob downloads; the tab's one direct `fetch('/api/download/...')` is answered from memory).
Found on the way: wrapping the tab's script in `try { }` hid its functions from the buttons' `onclick` (block-scoped
`const`s stop the old sloppy-mode hoisting), so the page reports errors with a window error listener instead.

**What runs in the browser.** Everything Unslice does without a STEP uses numpy, scipy, shapely and OpenCV, all built
for Pyodide 0.26; pyfqmr is not, so thinning is skipped there (full-density STL) unless it becomes available; psutil
and trimesh are optional and skipped. The worker runs `app/runweb.py`, the same code the tests run under ordinary
Python with the same stand-in. Pyodide's CDN is blocked in the build sandbox, so the real in-browser run is untested:
the Python was run under CPython with nothing but the browser copy on the path, and the page in Chromium with a
stand-in worker.
