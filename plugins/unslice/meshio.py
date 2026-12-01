# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""meshio — the few mesh helpers both the mesh route and the STEP worker need (plain NumPy, nothing heavy to import)."""
from __future__ import annotations

import numpy as np


def closed_check(v, f):
    """Closed and consistently oriented *as an STL will be read back* (positions joined in single precision): every
    edge used by exactly two faces, once in each direction. Plain NumPy, about 150 bytes per triangle."""
    if not len(f):
        return False
    u, inv = np.unique(np.asarray(v, np.float32), axis=0, return_inverse=True)
    f2 = inv.ravel()[f].astype(np.int64)
    if np.any((f2[:, 0] == f2[:, 1]) | (f2[:, 1] == f2[:, 2]) | (f2[:, 0] == f2[:, 2])):
        return False
    n = len(u)
    a = np.concatenate([f2[:, 0], f2[:, 1], f2[:, 2]])
    b = np.concatenate([f2[:, 1], f2[:, 2], f2[:, 0]])
    directed = a * n + b
    if len(np.unique(directed)) != len(directed):
        return False                                   # an edge used twice the same way: pinched or flipped
    und = np.minimum(a, b) * n + np.maximum(a, b)
    _k, cnt = np.unique(und, return_counts=True)
    return bool(np.all(cnt == 2))


def signed_volume(v, f):
    p0, p1, p2 = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", p0, np.cross(p1, p2)).sum() / 6.0)


def write_stl(path, v, f):
    """Binary STL, written straight from the arrays (no copy of the mesh in another library)."""
    rec = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
    tri = v[f]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(nrm, axis=1)
    ln[ln == 0] = 1.0
    rec["n"] = nrm / ln[:, None]
    rec["v"] = tri
    with open(path, "wb") as fh:
        fh.write(b"Unslice binary STL".ljust(80, b" "))
        fh.write(np.uint32(len(f)).tobytes())
        fh.write(rec.tobytes())
