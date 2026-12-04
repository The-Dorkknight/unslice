# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""Command line: tostep unslice part.gcode [out.step] [--step auto|layers|surface|faceted] [--support] ..."""
import os

CLI_HELP = "Rebuild a sliced file (G-code, .gcode.3mf, .ufp, .bgcode) as an STL and a STEP."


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


def params_from_args(a, output):
    stem = os.path.splitext(output)[0]
    return {"step": a.step, "engine": a.engine, "method": a.method, "include_support": a.support,
            "include_brim": a.brim, "object": a.object, "plate": a.plate, "recenter": not a.keep_position,
            "resolution": a.resolution, "undo_compensation": not a.keep_compensation, "export_support": a.support_body, "engraving": a.engraving, "threads": a.threads, "faces": a.faces, "stl_out": a.stl or stem + ".stl"}


def defaults_for(argv):
    return None
