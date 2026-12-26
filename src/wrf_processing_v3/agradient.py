"""Radial force balance, positive outwards, following the original v3 convention."""

import numpy as np

RD = 8.314462618 / 0.02896546
EPS = 18.015268 / 28.96546
MIN_RADIUS_M = 2000.0


def forces(grid, motion):
    r, c, s = grid.geometry()
    cu, cv = motion
    vt = -(grid.field("u") - cu) * s + (grid.field("v") - cv) * c
    f = grid.plane("f")
    p, temp, q = (grid.field(k) for k in ("p", "temp", "qv"))
    p, temp, q = (
        np.where(p > 0, p, np.nan),
        np.where(temp > 0, temp, np.nan),
        np.where(q >= 0, q, np.nan),
    )
    tv = temp * (q + EPS) / (EPS * (1 + q))
    rho = p / (RD * tv)
    # Native layers are inclined. Remove the pressure change due to height.
    py, px = np.gradient(p, grid.dy, grid.dx, edge_order=2)
    zy, zx = np.gradient(grid.height, grid.dy, grid.dx, edge_order=2)
    pz = grid.dz("p")
    slope = c * zx + s * zy
    correction = np.where(slope == 0, 0.0, pz * slope)
    pgf = np.where(np.isfinite(grid.height), -(px * c + py * s - correction) / rho, np.nan)
    centrifugal = vt**2 / np.where(r >= MIN_RADIUS_M, r, np.nan)
    cor = f * vt
    moving = f * (-cu * s + cv * c)
    return {
        "pgf_r": pgf,
        "cen_r": centrifugal,
        "cor_r": cor,
        "motf_r": moving,
        "agf_r": pgf + centrifugal + cor + moving,
    }
