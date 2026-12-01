# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
make_figures — draws the README's "how it works" picture from a real run on the T-shaped test part:
one layer's moves by what they are, the covered fraction of that layer, the rebuilt mesh, and the layers plan.

    python tools/make_figures.py docs/images
"""
from __future__ import annotations

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "plugins"))

import numpy as np  # noqa: E402
import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import fake_slicer as fs  # noqa: E402
from unslice import gcode as G, raster, rebuild, readers, slabs  # noqa: E402

COL = {G.OUTER: "#e4572e", G.WALL: "#f3a712", G.INFILL: "#29335c", G.SUPPORT: "#9aa5b1", G.SKIRT: "#a8c686",
       G.IGNORE: "#cccccc", G.UNKNOWN: "#888888", G.TOWER: "#669bbc"}
NAME = {G.OUTER: "outer wall", G.WALL: "inner wall", G.INFILL: "infill", G.SUPPORT: "support (left out)",
        G.SKIRT: "skirt (left out)", G.IGNORE: "start code (left out)"}


def main(out_dir):
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp()
    src = os.path.join(tmp, "tee.gcode")
    fs.write("tee", "bambu", src, support=True)
    lines, _ = readers.open_lines(src)
    parsed = G.parse(lines)
    layer = parsed.layers[0]
    fig = plt.figure(figsize=(13, 3.6), dpi=110)
    ax = fig.add_subplot(1, 4, 1)
    seen = set()
    for p in layer.paths:
        pts = p.points()
        ax.plot(pts[:, 0], pts[:, 1], color=COL.get(p.cat, "#888"), lw=1.0,
                label=NAME.get(p.cat) if p.cat not in seen and p.cat in NAME else None)
        seen.add(p.cat)
    ax.set_aspect("equal")
    ax.set_title("1. One layer of G-code, by label", fontsize=10)
    ax.legend(fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=2, frameon=False)
    ax.set_xticks([]); ax.set_yticks([])
    # 2. covered fraction of a layer through the stem and arms
    stl = os.path.join(tmp, "tee.stl")
    rep = rebuild.rebuild(src, stl, {"faces": 100000, "recenter": False}, log=lambda s: None)
    layers = rep.layers_used
    grid = raster.choose_grid(layers)
    L = layers[len(layers) // 3]                     # a layer of the stem
    mask, ox, oy, _n = raster.layer_mask(L, grid, "walls")
    cov = raster.coverage(mask, grid, ox, oy)
    ax = fig.add_subplot(1, 4, 2)
    ext = [grid.x0, grid.x0 + grid.nx * grid.px, grid.y0, grid.y0 + grid.ny * grid.px]
    ax.imshow(cov, origin="lower", extent=ext, cmap="Blues", vmin=0, vmax=1, interpolation="nearest")
    for k in range(grid.nx + 1):
        ax.axvline(grid.x0 + k * grid.px, color="white", lw=0.3)
    for k in range(grid.ny + 1):
        ax.axhline(grid.y0 + k * grid.px, color="white", lw=0.3)
    for p in L.paths:
        if p.cat == G.OUTER:
            pts = p.points()
            ax.plot(pts[:, 0], pts[:, 1], color=COL[G.OUTER], lw=0.8)
    ax.set_xlim(104.2, 106.4); ax.set_ylim(104.2, 105.8)
    ax.set_title("2. A stem corner: share of each cell covered", fontsize=10)
    ax.set_xticks([]); ax.set_yticks([])
    # 3. the mesh
    import trimesh
    m = trimesh.load(stl)
    ax = fig.add_subplot(1, 4, 3, projection="3d")
    v, f = m.vertices, m.faces
    light = np.array([0.4, -0.6, 0.7]) / np.linalg.norm([0.4, -0.6, 0.7])
    shade = 0.35 + 0.65 * np.clip(m.face_normals @ light, 0, 1)
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    pc = Poly3DCollection(v[f], facecolors=plt.cm.Blues(0.35 + 0.5 * shade), edgecolor="none")
    ax.add_collection3d(pc)
    ax.set_xlim(v[:, 0].min(), v[:, 0].max()); ax.set_ylim(v[:, 1].min() - 10, v[:, 1].max() + 10)
    ax.set_zlim(0, 20); ax.view_init(22, -60); ax.set_axis_off()
    ax.set_title("3. Closed STL (%d triangles)" % len(f), fontsize=10)
    # 4. the layers plan
    plan = slabs.plan(layers, log=lambda s: None)
    ax = fig.add_subplot(1, 4, 4)
    for i, pc_ in enumerate(plan):
        g = pc_["geom"]
        xs = [g.bounds[0], g.bounds[2]]
        ax.add_patch(plt.Rectangle((xs[0], pc_["z0"]), xs[1] - xs[0], pc_["h"], color=["#4c78a8", "#72b7b2"][i % 2], alpha=0.9))
        ax.text((xs[0] + xs[1]) / 2, pc_["z0"] + pc_["h"] / 2, "slab %d: %d layers" % (i + 1, round(pc_["h"] / 0.2)),
                ha="center", va="center", color="white", fontsize=8)
    ax.set_xlim(93, 127); ax.set_ylim(-0.5, 11)
    ax.set_title("4. STEP: %d slabs, extruded, fused" % len(plan), fontsize=10)
    ax.set_xlabel("X (mm)", fontsize=8); ax.set_ylabel("Z (mm)", fontsize=8)
    ax.tick_params(labelsize=7)
    fig.tight_layout()
    path = os.path.join(out_dir, "how-it-works.png")
    fig.savefig(path)
    print(path)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO, "docs", "images"))
