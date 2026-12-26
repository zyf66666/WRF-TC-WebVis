"""Storm-relative, azimuthal-mean tangential wind budget in SI units."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import map_coordinates

from .physics_grid import Grid


ANGLE = np.deg2rad(np.arange(360.0))[:, None]
COS, SIN = np.cos(ANGLE), np.sin(ANGLE)
DTHETA = np.pi / 180


def project(x, y):
    return x * COS + y * SIN, -x * SIN + y * COS


def radius_grid(grid):
    ny, nx = grid.shape[1:]
    extent = min(
        grid.cx * grid.dx,
        (nx - 1 - grid.cx) * grid.dx,
        grid.cy * grid.dy,
        (ny - 1 - grid.cy) * grid.dy,
    )
    step = min(grid.dx, grid.dy)
    if extent < 2 * step:
        raise ValueError("中心过近边界，无法得到两个非零半径的完整圆周")
    return np.arange(int(np.floor(extent / step)) + 1) * step


def interpolate(field, coords):
    """Exclude invalid samples only when their bilinear weight is positive."""
    missing = ~np.isfinite(field)
    options = dict(order=1, mode="constant", cval=np.nan)
    if not missing.any():
        return map_coordinates(field, coords, **options)
    weight = map_coordinates(missing.astype(float), coords, **options)
    result = map_coordinates(np.where(missing, 0.0, field), coords, **options)
    return np.where(weight == 0, result, np.nan)


class Rings:
    """Sample Cartesian fields before rotating vectors, including at fractional centers."""

    def __init__(self, grid, radius):
        self.coords = np.round(
            [grid.cy + radius * SIN / grid.dy, grid.cx + radius * COS / grid.dx], 11
        )

    def __call__(self, field):
        return interpolate(field, self.coords)


def radial_terms(ur, vt, uz, vz, height, f, radius):
    """Vorticity on constant geometric height surfaces via the chain rule."""

    def dtheta(a):
        return (np.roll(a, -1, axis=0) - np.roll(a, 1, axis=0)) / (2 * DTHETA)

    def dr(a):
        return np.gradient(a, radius, axis=1, edge_order=2)

    r = np.where(radius > 0, radius, np.nan)
    zr, ztheta = dr(height), dtheta(height)
    # Ignore sub-nanometre interpolation noise on exactly horizontal layers.
    zr = np.where(abs(zr) * radius[1] < 1e-9, 0.0, zr)
    ztheta = np.where(abs(ztheta) * DTHETA < 1e-9, 0.0, ztheta)
    zeta = (dr(radius * vt) - dtheta(ur) + np.where(ztheta == 0, 0.0, uz * ztheta)) / r
    zeta -= np.where(zr == 0, 0.0, vz * zr)
    absolute = np.where(np.isfinite(height), f + zeta, np.nan)
    mean_u, mean_abs = ur.mean(axis=0), absolute.mean(axis=0)
    eddy = -(ur - mean_u) * (absolute - mean_abs)
    return {
        "vtb_mr": -mean_u * mean_abs,
        "vtb_er": eddy.mean(axis=0),
        "vtb_radial": -ur * absolute,
        "vtb_eddy_radial": eddy,
    }


def vertical_terms(w, vz):
    mean_w, mean_vz = w.mean(axis=0), vz.mean(axis=0)
    eddy = -(w - mean_w) * (vz - mean_vz)
    return {
        "vtb_mv": -mean_w * mean_vz,
        "vtb_ev": eddy.mean(axis=0),
        "vtb_vertical": -w * vz,
        "vtb_eddy_vertical": eddy,
    }


def tendency(grid, motion, frames, index, stencil, radius, vt, vz, height):
    # Whole-circle mean of the projection of any uniform translation vanishes.
    # Use the target translation throughout so only the change in wind contributes.
    cu, cv = motion
    change = np.zeros_like(vt)
    for j, weight in stencil:
        if j == index:
            continue
        other = Grid(frames[j])
        if other.k != grid.k:
            raise ValueError("时间差分须选取同一模式层")
        sample = Rings(other, radius)
        _, tangential = project(sample(other.field("u")) - cu, sample(other.field("v")) - cv)
        dh = sample(other.height) - height
        change += weight * (tangential - vt - np.where(abs(dh) < 1e-9, 0.0, vz * dh))
    return change.mean(axis=0)


def maps(grid, radius, terms):
    """Display whole-circle means as radial fields and retain local polar structure."""
    distance, c, s = grid.geometry()
    angle = np.mod(np.arctan2(s, c), 2 * np.pi) / DTHETA
    coords = np.round([np.nan_to_num(angle), distance / radius[1]], 11)
    keep = (distance >= radius[1]) & (distance <= radius[-1])
    out = {}
    for key, values in terms.items():
        if values.ndim == 1:
            field = np.interp(distance, radius, values)
        else:
            # Add the first spoke at 360 degrees so interpolation spans the seam.
            field = interpolate(np.vstack([values, values[:1]]), coords)
        out[key] = np.where(keep & np.isfinite(field), field, np.nan)
    return out


def budget(grid, motion, frames, index, stencil):
    radius = radius_grid(grid)
    sample = Rings(grid, radius)
    cu, cv = motion
    ur, vt = project(sample(grid.field("u")) - cu, sample(grid.field("v")) - cv)
    uz, vz = project(sample(grid.dz("u")), sample(grid.dz("v")))
    height = sample(grid.height)
    terms = radial_terms(ur, vt, uz, vz, height, sample(grid.plane("f")), radius)
    if grid.shape[0] >= 2 and grid.data.get("w") is not None:
        terms.update(vertical_terms(sample(grid.field("w")), vz))
        terms["vtb_sum"] = sum(terms["vtb_" + k] for k in ("mr", "mv", "er", "ev"))
    if stencil:
        terms["vtb_tend"] = tendency(grid, motion, frames, index, stencil, radius, vt, vz, height)
        if "vtb_sum" in terms:
            terms["vtb_res"] = terms["vtb_tend"] - terms["vtb_sum"]
    if all(grid.data.get(k) is not None for k in ("pbl_u", "pbl_v")):
        _, pbl = project(sample(grid.field("pbl_u")), sample(grid.field("pbl_v")))
        terms["vtb_pbl_local"] = pbl
        terms["vtb_pbl"] = pbl.mean(axis=0)
        if "vtb_sum" in terms:
            terms["vtb_sum5"] = terms["vtb_sum"] + terms["vtb_pbl"]
            if "vtb_tend" in terms:
                terms["vtb_res5"] = terms["vtb_tend"] - terms["vtb_sum5"]
    return maps(grid, radius, terms)
