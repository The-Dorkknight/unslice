# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Command line, every mode (0.3.2: one plug-in):
    tostep unslice part.gcode [out.step] [--step auto|layers|surface|faceted] [--support] ...   3D printer
    tostep unslice part.gcode --stl-only        (or an output name ending .stl)              STL only, fast
    tostep unslice plate.gcode --bodies  ->  tostep unslice plate.gcode --leave-out 2         choose bodies
    tostep unslice part.nc --mode cnc --tool-d 6                                              CNC router
    tostep unslice cut.gcode --mode laser --kerf 0.15 --thickness 3                           laser"""
import os

CLI_HELP = ("Rebuild a part from G-code: a 3D printer's (STL and STEP), a CNC router's or a laser's (--mode cnc|laser).")


def add_arguments(ap):
    ap.add_argument("--step", choices=["auto", "layers", "surface", "faceted"], default="auto",
                    help="how the STEP is made (default auto)")
    ap.add_argument("--engine", choices=["classic", "auto", "ladder"], default="classic", help="surface fitter")
    ap.add_argument("--method", choices=["auto", "walls", "everything"], default="auto")
    ap.add_argument("--support", action="store_true", help="keep support material")
    ap.add_argument("--brim", action="store_true", help="keep skirt and brim")
    ap.add_argument("--object", default="", help="only objects whose name contains this")
    ap.add_argument("--plate", type=int, default=0, help="plate number in a multi-plate 3MF")
    ap.add_argument("--keep-position", action="store_true", help="leave the part where it sat on the bed")
    ap.add_argument("--resolution", type=float, default=0.0, help="grid cell in mm (0 = auto)")
    ap.add_argument("--faces", type=int, default=100000, help="thin the STL to about this many triangles")
    ap.add_argument("--support-body", action="store_true",
                    help="also save support, raft, wipe tower and unnamed lines as separate STL bodies")
    ap.add_argument("--keep-compensation", action="store_true",
                    help="do not undo the slicer's size compensation (elephant foot, horizontal expansion)")
    ap.add_argument("--threads", choices=["mark", "cylinder", "off"], default="mark",
                    help="screw threads printed standing up: mark them in the STEP and a _threads.txt file (default), "
                         "also make the threaded stretch a plain cylinder for a CAD thread tool (cylinder), or off")
    ap.add_argument("--engraving", choices=["keep", "fill", "recognise", "cut"], default="keep",
                    help="engraved text, small notches and layer steps in the STEP: keep (stepped, exact), fill (smooth, "
                         "engraving filled) or recognise (smooth faces fitted through the layers, engraving cut back in); "
                         "cut is an unfinished experiment (docs/RESEARCH.md)")
    ap.add_argument("--stl", default="", help="where to save the STL (default: beside the STEP)")
    ap.add_argument("--leave-out", type=int, action="append", default=[], metavar="N",
                    help="leave body N of the plate out before rebuilding (numbers from --bodies); repeat for more. "
                         "(The toolbox's own --skip-body/--list-bodies read mesh and CAD files only.)")
    g = ap.add_argument_group("modes")
    g.add_argument("--mode", choices=["print", "cnc", "laser"], default="print",
                   help="what the G-code was made for (default print: a 3D printer)")
    g.add_argument("--stl-only", action="store_true", help="3D printer: the STL only, no STEP (fast on organic parts)")
    g.add_argument("--bodies", action="store_true",
                   help="only list the plate's separate bodies (numbered, saved as _bodies.json); nothing is rebuilt")
    g = ap.add_argument_group("laser (--mode laser)")
    g.add_argument("--kerf", type=float, default=0.15, help="width of the cut in mm (default 0.15)")
    g.add_argument("--thickness", type=float, default=3.0, help="sheet thickness in mm for the STEP (default 3)")
    g.add_argument("--engrave-depth", type=float, default=0.2, help="engraving depth in the STEP, mm (0 = none)")
    g.add_argument("--cuts", choices=["auto", "all", "none"], default="auto", help="which closed paths are cuts")
    g = ap.add_argument_group("CNC router (--mode cnc)")
    g.add_argument("--tool-d", type=float, default=0.0, help="cutter diameter in mm (0 = from the file, else 3.175)")
    g.add_argument("--tool", choices=["auto", "flat", "ball", "vbit"], default="auto", help="cutter shape")
    g.add_argument("--v-angle", type=float, default=90.0, help="V-bit included angle in degrees")
    g.add_argument("--stock-top", default="auto", help="Z of the stock top (auto: Z0 when the cuts go below it)")
    g.add_argument("--stock-thickness", default="auto", help="mm (auto: the deepest cut)")
    g.add_argument("--stock-margin", type=float, default=2.0, help="mm of stock round the cuts")
    g.add_argument("--keep", choices=["part", "all"], default="part",
                   help="part: drop the frame round pieces cut free (default); all: the whole block")


def params_from_args(a, output):
    if a.mode != "print" or a.bodies:
        p = {"machine": a.mode, "task": "list_bodies" if a.bodies else "rebuild", "kerf": a.kerf,
             "thickness": a.thickness, "engrave_depth": a.engrave_depth, "cuts": a.cuts, "tool_d": a.tool_d,
             "tool": a.tool, "v_angle": a.v_angle, "stock_top": a.stock_top, "stock_thickness": a.stock_thickness,
             "stock_margin": a.stock_margin, "keep": a.keep, "resolution": a.resolution, "faces": a.faces,
             "include_support": a.support, "include_brim": a.brim, "object": a.object, "plate": a.plate}
        return p
    return {"stl_only": a.stl_only, "step": a.step, "engine": a.engine, "method": a.method, "include_support": a.support,
            "include_brim": a.brim, "object": a.object, "plate": a.plate, "recenter": not a.keep_position,
            "resolution": a.resolution, "undo_compensation": not a.keep_compensation, "export_support": a.support_body, "engraving": a.engraving, "threads": a.threads, "faces": a.faces, "stl_out": a.stl or "",
            "skip_bodies": ",".join(str(n) for n in a.leave_out)}


def after_run(a, job, rep, lines, machine=None):
    """The toolbox prints "Saved <output>" with the name it was given; without one, Unslice adds the mode's ending."""
    if not a.output or os.path.abspath(job.out) != os.path.abspath(a.output):
        print("(written as %s)" % job.out, flush=True)


def defaults_for(argv):
    return None
