#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Line-shaded pictures of the printed enclosure for the manual (docs/manual/img/enclosure-*.png).

    python docs/manual/tools/make_enclosure.py

Reads the STL files in hardware/enclosure and draws them with a small z-buffer renderer: orthographic view, flat
shading, outlines where the depth or the surface direction jumps.  Needs numpy, numpy-stl and Pillow.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from PIL import Image
from stl import mesh

HERE = os.path.dirname(os.path.abspath(__file__))
MANUAL = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(MANUAL))
ENC = os.path.join(ROOT, "hardware", "enclosure")


def rot_y(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_x(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def render(parts: list[tuple[np.ndarray, tuple[int, int, int]]], yaw: float, pitch: float, px_per_mm: float = 14,
           margin: int = 30) -> Image.Image:
    """parts: (triangles[n,3,3] in mm, base colour).  Y is up in the model."""
    R = rot_x(np.radians(pitch)) @ rot_y(np.radians(yaw))
    light = np.array([-0.45, 0.75, 0.6])
    light = light / np.linalg.norm(light)
    tris, cols, pid, nrm = [], [], [], []
    for k, (t, col) in enumerate(parts):
        tv = t @ R.T
        n = np.cross(tv[:, 1] - tv[:, 0], tv[:, 2] - tv[:, 0])
        ln = np.linalg.norm(n, axis=1)
        ok = ln > 1e-9
        tv, n = tv[ok], n[ok] / ln[ok, None]
        front = n[:, 2] > 1e-6                       # the camera looks along -z
        tv, n = tv[front], n[front]
        shade = 0.6 + 0.4 * np.clip(n @ light, 0, 1)
        tris.append(tv)
        cols.append(np.clip(np.array(col)[None, :] * shade[:, None], 0, 255))
        pid.append(np.full(len(tv), k + 1))
        nrm.append(n)
    tv = np.concatenate(tris)
    col = np.concatenate(cols)
    ident = np.concatenate(pid)
    normal = np.concatenate(nrm)
    mn, mx = tv.reshape(-1, 3).min(0), tv.reshape(-1, 3).max(0)
    W = int((mx[0] - mn[0]) * px_per_mm) + 2 * margin
    H = int((mx[1] - mn[1]) * px_per_mm) + 2 * margin
    X = (tv[:, :, 0] - mn[0]) * px_per_mm + margin
    Y = H - ((tv[:, :, 1] - mn[1]) * px_per_mm + margin)
    Z = tv[:, :, 2]
    zbuf = np.full((H, W), -1e9)
    img = np.full((H, W, 3), 255.0)
    idb = np.zeros((H, W), int)
    nbuf = np.zeros((H, W, 3))
    for i in range(len(tv)):
        x, y, z = X[i], Y[i], Z[i]
        x0, x1 = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())) + 1, W)
        y0, y1 = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())) + 1, H)
        if x1 <= x0 or y1 <= y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        den = (y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2])
        if abs(den) < 1e-12:
            continue
        w0 = ((y[1] - y[2]) * (gx - x[2]) + (x[2] - x[1]) * (gy - y[2])) / den
        w1 = ((y[2] - y[0]) * (gx - x[2]) + (x[0] - x[2]) * (gy - y[2])) / den
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
        sub = zbuf[y0:y1, x0:x1]
        m = inside & (zz > sub)
        if not m.any():
            continue
        sub[m] = zz[m]
        img[y0:y1, x0:x1][m] = col[i]
        idb[y0:y1, x0:x1][m] = ident[i]
        nbuf[y0:y1, x0:x1][m] = normal[i]
    # outlines: where the part changes, the depth jumps or the surface folds
    edge = np.zeros((H, W), bool)
    for dy, dx in ((0, 1), (1, 0)):
        a, b = idb[: H - dy, : W - dx], idb[dy:, dx:]
        za, zb = zbuf[: H - dy, : W - dx], zbuf[dy:, dx:]
        crease = np.sum(nbuf[: H - dy, : W - dx] * nbuf[dy:, dx:], axis=2) < 0.82     # more than about 35 degrees
        e = (a != b) | (np.abs(za - zb) > 0.9) | (crease & (a > 0) & (b > 0))
        edge[: H - dy, : W - dx] |= e
    thick = edge.copy()
    thick[1:, :] |= edge[:-1, :]
    thick[:, 1:] |= edge[:, :-1]
    img[thick] = (38, 50, 64)
    out = Image.fromarray(img.astype(np.uint8))
    return out.resize((W // 2, H // 2), Image.LANCZOS)


def load(name: str) -> np.ndarray:
    return mesh.Mesh.from_file(os.path.join(ENC, name)).vectors.astype(float)


def main() -> int:
    out = os.path.join(MANUAL, "img")
    os.makedirs(out, exist_ok=True)
    case, cover = load("Case V4.STL"), load("Cover V5.STL")
    lifted = cover + np.array([0, case[:, :, 1].max() + 16.0, 0])
    body, lid = (196, 207, 219), (171, 199, 232)
    render([(case, body), (lifted, lid)], yaw=-38, pitch=28).save(os.path.join(out, "enclosure-exploded.png"),
                                                                  optimize=True)
    render([(case, body)], yaw=-38, pitch=52).save(os.path.join(out, "enclosure-inside.png"), optimize=True)
    render([(case, body)], yaw=-142, pitch=-38).save(os.path.join(out, "enclosure-underside.png"), optimize=True)
    print("enclosure pictures -> docs/manual/img")
    return 0


if __name__ == "__main__":
    sys.exit(main())
