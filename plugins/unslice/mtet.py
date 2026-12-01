# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
"""
mtet — a closed, consistently oriented triangle surface from a stack of 2D fields, two slices at a time.

Each slice is a field f = 0.5 - covered fraction (negative inside the part), sampled at the centres of
the grid cells, at a height z. Between two neighbouring slices every cube of 8 samples is cut into six
tetrahedra along its main diagonal (the Kuhn / Freudenthal split, the same in every cube, so faces of
neighbouring cubes match). In a tetrahedron the surface is the plane through the points where f crosses
zero on its edges: one triangle or two. Marching tetrahedra needs a 4-entry table instead of marching
cubes' 256, it has no ambiguous cases, and it gives a watertight surface by construction.

A vertex lies on a grid edge; that edge's number (its lower grid point times 7, plus which of the 7
directions it runs in) is the vertex's key, so the same vertex made in two cubes or two slabs is one
vertex. Only two slices are in memory at any time.
"""
from __future__ import annotations

import itertools

import numpy as np

# cube corners: index = dx + 2 dy + 4 dz
CORNER = np.array([[(c >> 0) & 1, (c >> 1) & 1, (c >> 2) & 1] for c in range(8)])
# the six tetrahedra: 0 -> e_a -> e_a + e_b -> 7 for every order of the axes
TETS = []
for perm in itertools.permutations(range(3)):
    v1 = 1 << perm[0]
    v2 = v1 | (1 << perm[1])
    TETS.append((0, v1, v2, 7))
DIRS = {d: i for i, d in enumerate([(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (1, 0, 1), (0, 1, 1), (1, 1, 1)])}


def _table():
    """For each inside-pattern of a tetrahedron's 4 corners: triangles as triples of corner-pair edges."""
    tab = {}
    for pat in range(1, 15):
        ins = [k for k in range(4) if pat >> k & 1]
        out = [k for k in range(4) if not pat >> k & 1]
        if len(ins) == 1:
            a = ins[0]
            tab[pat] = [[(a, out[0]), (a, out[1]), (a, out[2])]]
        elif len(ins) == 3:
            a = out[0]
            tab[pat] = [[(ins[0], a), (ins[1], a), (ins[2], a)]]
        else:
            a, b = ins
            c, d = out
            tab[pat] = [[(a, c), (a, d), (b, d)], [(a, c), (b, d), (b, c)]]
    return tab


TABLE = _table()


class Surface:
    """Collects triangles slab by slab; .mesh() welds them."""

    def __init__(self, xs, ys):
        self.xs = np.asarray(xs, np.float64)
        self.ys = np.asarray(ys, np.float64)
        self.nx, self.ny = len(xs), len(ys)
        self.vkeys, self.vpos, self.tris = [], [], []
        self.ntri = 0

    def slab(self, k, z0, f0, z1, f1):
        """Add the surface between slice k (height z0, field f0) and slice k+1 (z1, f1)."""
        nx, ny = self.nx, self.ny
        inside0, inside1 = f0 < 0, f1 < 0
        # cubes with corners both inside and outside
        cnt = (inside0[:-1, :-1].astype(np.int8) + inside0[:-1, 1:] + inside0[1:, :-1] + inside0[1:, 1:]
               + inside1[:-1, :-1] + inside1[:-1, 1:] + inside1[1:, :-1] + inside1[1:, 1:])
        jj, ii = np.nonzero((cnt > 0) & (cnt < 8))
        if not len(ii):
            return
        fs = (f0, f1)
        zs = (z0, z1)
        # values and positions of the 8 corners of every active cube
        val = np.empty((8, len(ii)), np.float64)
        gid = np.empty((8, len(ii)), np.int64)
        pos = np.empty((8, len(ii), 3), np.float64)
        for c in range(8):
            dx, dy, dz = CORNER[c]
            val[c] = fs[dz][jj + dy, ii + dx]
            gid[c] = ((k + dz) * ny + (jj + dy)) * nx + (ii + dx)
            pos[c, :, 0] = self.xs[ii + dx]
            pos[c, :, 1] = self.ys[jj + dy]
            pos[c, :, 2] = zs[dz]
        val[val == 0] = 1e-6                     # no sample exactly on the surface: no zero-area triangles
        keys_all, pos_all, tri_all = [], [], []
        for tet in TETS:
            v = val[list(tet)]                   # (4, n)
            pat = ((v[0] < 0) * 1 + (v[1] < 0) * 2 + (v[2] < 0) * 4 + (v[3] < 0) * 8).astype(np.int8)
            for p, tris in TABLE.items():
                sel = np.nonzero(pat == p)[0]
                if not len(sel):
                    continue
                ins = [q for q in range(4) if p >> q & 1]
                outs = [q for q in range(4) if not p >> q & 1]
                # outward direction: from the inside corners towards the outside ones
                cin = sum(pos[tet[q], sel] for q in ins) / len(ins)
                cout = sum(pos[tet[q], sel] for q in outs) / len(outs)
                outward = cout - cin
                for tri in tris:
                    vk, vp = [], []
                    for a, b in tri:
                        ca, cb = tet[a], tet[b]
                        if ca > cb:                 # keep the lower corner first (tetrahedron corners only grow)
                            ca, cb = cb, ca
                        fa, fb = val[ca, sel], val[cb, sel]
                        t = fa / (fa - fb)
                        pa, pb = pos[ca, sel], pos[cb, sel]
                        vp.append(pa + (pb - pa) * t[:, None])
                        d = tuple(CORNER[cb] - CORNER[ca])
                        vk.append(gid[ca, sel] * 7 + DIRS[d])
                    nrm = np.cross(vp[1] - vp[0], vp[2] - vp[0])
                    flip = np.einsum("ij,ij->i", nrm, outward) < 0
                    k1 = np.where(flip, vk[2], vk[1])
                    k2 = np.where(flip, vk[1], vk[2])
                    p1 = np.where(flip[:, None], vp[2], vp[1])
                    p2 = np.where(flip[:, None], vp[1], vp[2])
                    keys_all.append(np.stack([vk[0], k1, k2], 1))
                    pos_all.append(np.stack([vp[0], p1, p2], 1))
        keys = np.concatenate(keys_all)          # (m, 3)
        p3 = np.concatenate(pos_all)             # (m, 3, 3)
        uk, first = np.unique(keys.ravel(), return_index=True)
        self.vkeys.append(uk)
        self.vpos.append(p3.reshape(-1, 3)[first].astype(np.float32))
        self.tris.append(keys)
        self.ntri += len(keys)

    def mesh(self):
        """(vertices float64 (n, 3), faces int64 (m, 3)), shared vertices welded, degenerate faces dropped."""
        if not self.tris:
            return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
        keys = np.concatenate(self.vkeys)
        pos = np.concatenate(self.vpos)
        uk, first = np.unique(keys, return_index=True)
        verts = pos[first].astype(np.float64)
        faces = np.concatenate(self.tris)
        faces = np.searchsorted(uk, faces)
        ok = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
        return verts, faces[ok]
