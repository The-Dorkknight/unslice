<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Third-party software and sources

The PolyForm Noncommercial licence covers only Matthew Armstrong's own code in this repository. Everything below
keeps its own licence. Unslice copies no third-party code; it uses these libraries as the toolbox installs them.

| What | Used for | Licence |
|---|---|---|
| [Twoo STEP CAD Toolbox](https://github.com/The-Dorkknight) | the host app; its mesh → STEP fitter and sketch fitter (`mesh2step`) | PolyForm Noncommercial 1.0.0 (same author) |
| [NumPy](https://numpy.org) | arrays | BSD-3-Clause |
| [Pyodide](https://pyodide.org) 0.26.4 | the browser page only: Python in the browser, loaded from cdn.jsdelivr.net, not shipped here | MPL-2.0 |
| [SciPy](https://scipy.org) | body list (separate footprints) | BSD-3-Clause |
| [OpenCV](https://opencv.org) (`opencv-python-headless`) | drawing layers, tracing outlines | Apache-2.0 |
| [shapely](https://github.com/shapely/shapely) | exact layer outlines | BSD-3-Clause |
| [trimesh](https://github.com/mikedh/trimesh) | mesh checks, STL writing | MIT |
| [pyfqmr](https://github.com/Kramer84/pyfqmr-Fast-Quadric-Mesh-Reduction) | thinning the mesh | MIT |
| [OCP / cadquery-ocp](https://github.com/CadQuery/OCP) (OpenCASCADE) | building the STEP | Apache-2.0 (OCP), LGPL-2.1 with exception (OpenCASCADE) |
| [Playwright](https://playwright.dev) | the browser test only | Apache-2.0 |
| [Matplotlib](https://matplotlib.org), [Pillow](https://python-pillow.org), [Markdown](https://python-markdown.github.io) | drawing the README picture and the PDF (tools only) | PSF-based, MIT-CMU, BSD-3-Clause |

**Formats read from published descriptions, no code copied:** the
[libbgcode specification](https://github.com/prusa3d/libbgcode) (binary G-code), heatshrink's LZSS format, MeatPack's
packing table ([OctoPrint-MeatPack](https://github.com/scottmudge/OctoPrint-MeatPack)), and the labels slicers write
into their G-code. The bead cross-section model is the one PrusaSlicer documents for its flow calculations. No code
from PrusaSlicer, CuraEngine, OrcaSlicer, Bambu Studio or ArcWelder (AGPL) is used.

Unslice is not affiliated with Prusa Research, UltiMaker, Bambu Lab, the OrcaSlicer project, Simplify3D or any other
company named here. Their names are used only to say whose files can be read.
