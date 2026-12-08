<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

**WORK IN PROGRESS: MANY FEATURES MAY BE BROKEN** (0.3.4-wip)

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

## STL only, and why organic parts are slow (0.2.9-wip)

A STEP solid is made of faces with real shapes: planes, cylinders, smooth patches. Unslice is quick when the part is
made of those already (a bracket: slabs and slopes). A figure or a sculpt is not: every layer is a different blob, so
the only way to a STEP is to fit smooth patches over the whole mesh, which is the toolbox's surface fitter, and that
can take an hour on a slow computer.

So there is now a second button, **STL only (fast)**. It reads the layers exactly as before, builds the closed mesh,
and stops: no STEP is tried. For an organic part that is usually what you want anyway (reprint it, or edit it in
Blender or Meshmixer).

And in *auto* mode, Unslice now notices sooner when it is wasting its time: if stacking the layers of a part would make
more than 12,000 faces, or the first 20 layers take long enough that the whole lot would need more than 4 minutes,
it stops trying the layers route, says the part looks organic, and points you at the STL-only button.

## CNC routers and lasers (0.3.0-wip)

A 3D printer builds a part up. A router and a laser take material away. So for those two Unslice works backwards from
the other end: start with a sheet or a block, and take away everything the tool touched.

**Which machine?** The same letters mean different things. On a printer, E is plastic and Z is the layer. On a router,
Z is how deep the bit went and S is spindle speed (thousands). On a laser, S is beam power (0 to 1000 or so) and Z
hardly moves. Unslice reads the first part of the file and counts those signs. If the big switch on the tab says
something different from what the file looks like, you get told, because a printer file read as a router file really
does look wild.

**Laser.** The beam burns a thin line. Where it goes round and comes back to where it started, hard enough, it is a
cut; the part is inside it, minus half the beam width, because the beam eats that much of the edge. A cut inside a cut
is a hole. Everything weaker or not closed is engraving; rows of raster engraving close up into a filled patch. Out come
a DXF and an SVG drawing, and a STEP of the sheet at the thickness you type in (the G-code never says how thick the
sheet was).

**Router.** The file says where the tip of the bit went, never how wide the bit was. So you tell it (or it reads it
from the CAM program's comments, which often name the tool), and it sweeps that bit along the path. With a flat bit
cutting at fixed depths, each depth is a flat-bottomed cut, exact, with real circles where the bit went round. With a
ball nose or a V-bit, or moves that slope, it carves a grid of heights instead: the STL is the true carved shape and the
STEP is a staircase that never goes deeper than the bit did.

## Choosing bodies (0.3.1-wip)

Before anything is rebuilt, Unslice can read the moves and sort them into bodies: the objects the slicer named, or,
if it named none, the pieces that sit apart on the bed (drawn from above on a half-millimetre grid; pieces that touch
count as one). You untick the ones you don't want, and their moves are simply thrown away before the rebuild starts.
It is cheap because nothing is built to make the list: a second or so for a plate. The numbering is the toolbox's, so
body 3 is the same body every time you list the same file with the same settings.

## One plug-in (0.3.2-wip)

Everything Unslice does (3D printer, STL only, CNC router, laser, listing bodies) is one plug-in with one switch. The
file name tells you which it made: `_unsliced.step`, `_unsliced.stl`, `_cnc.step`, `_laser.step`, `_bodies.json`, and
any extra files (the STL, drawings, the threads list, support and brim bodies) sit beside it in the same folder.

## Three ways to run it (0.3.3-wip)

The tab you click is the same everywhere. Inside the toolbox, the toolbox shows it. On its own, a tiny web server on
your computer shows it (the `Unslice-App` launchers), and on GitHub Pages your browser shows it and runs the Python
itself, so your file never leaves your computer. Making a STEP needs the toolbox's engine; without it you still get
the STL, the laser drawings, the carved CNC part and the body list.
