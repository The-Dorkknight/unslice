<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

**WORK IN PROGRESS: MANY FEATURES MAY BE BROKEN** (0.2.8-wip)

# How Unslice works, in plain English

## What it reads, changes and never does

* **Reads** the sliced file you drop on the tab (or name on the command line). A zip (`.gcode.3mf`, `.ufp`) is opened
  in place; nothing is unpacked to disk.
* **Writes** two new files: `name_unsliced.step` and `name_unsliced.stl`, into the toolbox's `Files` folder (the
  web page) or beside the output you named (the command line). It never changes the sliced file.
* **Never** connects to anything, never talks to a printer, never installs anything. The launcher only starts the
  toolbox with one extra setting (`TOSTEP_PLUGIN_PATH`) pointing at this folder.

## The steps

1. **Get the G-code text.** Plain G-code is read line by line; a sliced 3MF or UFP is a zip with the G-code inside;
   a `.bgcode` is unpacked block by block (deflate, heatshrink, MeatPack).
2. **Follow the nozzle.** Every move is followed the way the printer would (absolute or relative positions and
   filament, arcs, inches). A run of moves that push filament is one *path*. The slicer's comments say what each path
   is: outer wall, inner wall, infill, support, skirt... and which object it belongs to.
3. **Sort into layers** by height, and keep only what belongs to the part.
4. **One layer's area.** The outer-wall loops of a layer are the part's outline shrunk by half a line width. Filling
   them (a loop inside a loop is a hole) and drawing every wall at its real width gives the area the part covered at
   that height. The line width comes from the slicer's comment, or from how much filament the path used.
5. **The STEP, first.** Layers with the same outline are grouped into slabs; each slab is one flat face pushed up
   (holes included), with straight edges as lines and round ones as arcs. Layers that change smoothly (a cone) are
   joined by one lofted surface through a few of them. If the file says the slicer grew or shrank the outlines on
   purpose (elephant-foot, size or hole compensation), that is taken back out first, so the part has the size it was
   designed at. The pieces are glued into one solid, which is only kept if it is a valid closed solid whose cut at
   every slab matches the printed outline.
6. **The STL from the STEP.** When step 5 worked, the STL is simply the solid cut into triangles: exact sizes, a
   few hundred triangles, no big computation.
7. **The rest, as bodies of their own.** The lines that are not the part (skirt, brim, purge: flat rings, so they
   become a small STEP and STL; support, raft, wipe tower: sparse lines, so a mesh STL, only if you ask) are rebuilt
   separately and moved exactly as the part was. Nothing is joined to the part: delete what you do not want in your
   CAD program or slicer.
8. **The mesh, only if needed.** If the part is not made of flat steps and smooth slopes, each layer is drawn on a
   fine grid, so every grid cell knows how much of it the part covers. Stacked up, that is a 3D field, and the
   surface where it is half covered is the part's skin. It is made of triangles two layers at a time (marching
   tetrahedra), so a big part does not need a big computer, then thinned out without opening it, checked and saved
   as the STL. The toolbox's own mesh → STEP fitter then builds the STEP from that STL.

## Staying alive on a slow computer

One core, two layers in memory at a time, a grid coarsened up front to fit the memory there is, a *Still working*
line every few seconds, and the STEP built in a separate process that is stopped if it goes silent for 15 minutes.
The STL is saved before the STEP is started, so a STEP problem never costs you the mesh.

## Drop-in packaging

Unslice stays a contract-1 toolbox plug-in (`manifest.toml`). Beside it sits `plugin.json` (id, version, entry, which
toolbox API range it was written for, what it needs), and `tools/pack_dropin.py` packs the folder as
`unslice-dropin-<version>.zip` so it can be installed or updated alone. Nothing in the toolbox is changed or read
differently: today the toolbox ignores `plugin.json`.

## Why some sloped faces come out stepped

The layers route builds a part from prisms (one per run of layers with the same outline) and lofted skins (where the
outline changes a little every layer). A skin lofted through outlines traced from printed lines can wander off them,
and OpenCASCADE then makes a mess of the next join - on one test file a single bad skin turned 1,783 mm3 of solid into
60. A loft is also built through a sample of the layers (at most 24), so anything that lives only in the layers it
skipped - engraved text, a small notch - would be smoothed into ripples. So every skin is cut at **every** layer it
spans and compared with that layer's outline, every join is checked by volume, and a skin that fails is thrown away and
the layers themselves are stacked instead (neighbours with the same outline merged). That is why a slope can come out
smooth in one place and stepped in another: stepped means the smooth version did not match what was printed.

## Engraving: keep, fill or recognise
Text and patterns cut into a curved face change the outline of every layer they touch. `keep` stacks the layers as
printed, so the engraving survives but the face is stepped. `fill` first fills every notch up to 1.2 mm deep in each
layer (a smooth "carrier" outline), so the face lofts smoothly; deeper features such as a 3 mm slot stay. The engraving
is lost in `fill`. A third mode that cuts each numeral back in on a tangent plane exists only as an unfinished experiment.

**recognise** (0.2.7) treats the steps as what they are: the slicer takes each layer's outline through the middle of
the layer, so every printed outline is a sample of the designed surface. Unslice follows each corner of the outline up
through the layers, fits a smooth curve through those samples, and builds the run as one smooth surface. A sudden
sideways jump that the curve cannot follow is a real step in the part, and the run is split there. Anything the
printed layer lacks more than 0.15 mm below the fitted surface (and deeper than 0.3 mm in all) is engraving: it is cut
back in, first as a few flat cuts along the face (like a CAD extrude-cut), and if that does not match the printed
layers, as the printed layers themselves. Only runs whose smooth outline is a single convex shape without holes are
fitted; everything else is built as in keep. The result is checked against the printed layers to three layer heights.

## Threads

A screw thread printed standing up looks, layer by layer, like the same lumpy circle turned a little further each
layer: one layer up, it has turned by 360 degrees x layer height / lead. Engraving, a knurl, a hex or a slot never turn
at a steady rate. Unslice follows every round-ish loop up through the layers, measures how far each layer has to be
turned to match the one below, and calls it a thread only if that turn is steady, the match is close and the profile is
deep enough. It then reports what you would model the thread from in CAD: the axis, the outside (major) and root
(minor) diameters, the pitch, the hand and the nearest standard size, in a text file beside the part and inside the
STEP as a named construction body (circles and axis). With *mark + plain cylinder* the threaded stretch is also
rebuilt as a plain cylinder, so your CAD program's thread tool can be put straight on it. Threads printed lying down
are not looked for: their profile is in each layer's outline and stays as printed.
