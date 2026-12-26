"""Storm-centred diagnostic sections on a rectangular WRF mass grid.

All distances are physical distances using both grid spacings. See
docs/sections.md for averaging, missing values and the wind convention.
"""

import numpy as np


_AZ = np.arange(360, dtype=float)
_COS, _SIN = np.cos(np.deg2rad(_AZ)), np.sin(np.deg2rad(_AZ))
_TIME, _RADIUS = "Time (h)", "Radius (km)"
_HEIGHT, _ANGLE = "Height (m AGL)", "Azimuth (deg)"


def _radial_grid(radius, step, kind):
    """Ring locations, or two-point Gauss integration of f(r) r dr."""
    if kind.endswith("azimuth"):
        edges = np.array([max(0.0, radius - step), radius])
    else:
        if radius / step > 4096:
            raise ValueError("Too many radii: increase dr_km or reduce radius_km")
        edges = np.arange(0, radius, step)
        edges = np.append(edges[edges < radius * (1 - 1e-12)], radius)
        if kind in ("time_radius", "radius_height"):
            return edges, None

    half = np.diff(edges) / 2
    midpoint = edges[:-1] + half
    r = (midpoint[:, None] + half[:, None] * np.array([-1, 1]) / np.sqrt(3)).ravel()
    weight = r * np.repeat(half, 2)
    return r, weight / weight.sum()


def _stencil(f, radii):
    """Return a bilinear sampler over a strip of polar sample points."""
    _, ny, nx = f["z"].shape
    x = f["cx"] + radii[:, None] * _COS * (1000 / f["dx"])
    y = f["cy"] + radii[:, None] * _SIN * (1000 / f["dy"])
    # Round off the tiny sin(pi) and cos(pi/2) errors at grid lines.
    x = np.round(x.ravel(), 11)
    y = np.round(y.ravel(), 11)
    outside = (x < 0) | (x > nx - 1) | (y < 0) | (y > ny - 1)
    x = x.clip(0, nx - 1)
    y = y.clip(0, ny - 1)
    i, j = x.astype(int), y.astype(int)
    wx, wy = x - i, y - j

    def sample(data):
        result = np.zeros((data.shape[0], len(i)))
        for ix, a in ((i, 1 - wx), (np.minimum(i + 1, nx - 1), wx)):
            for iy, b in ((j, 1 - wy), (np.minimum(j + 1, ny - 1), wy)):
                w = a * b
                values = np.ma.filled(data[:, iy, ix].astype(float, copy=False), np.nan)
                # An exact grid node is independent of its zero-weight neighbours.
                result += w * np.where(w > 0, values, 0.0)
        result[:, outside] = np.nan
        result[~np.isfinite(result)] = np.nan
        return result

    return sample


def _vertical(z, fields, heights):
    """Interpolate only between adjacent native levels in valid AGL columns."""
    valid = np.isfinite(z).all(axis=0) & (np.diff(z, axis=0) > 0).all(axis=0)
    col = np.arange(z.shape[1])
    out = np.full((len(fields), len(heights), len(col)), np.nan)
    for row, height in enumerate(heights):
        hi = np.minimum((z < height - 1e-8).sum(axis=0), len(z) - 1)
        lo = np.maximum(hi - 1, 0)
        z0, z1 = z[lo, col], z[hi, col]
        exact = valid & np.isclose(z1, height, atol=1e-8, rtol=0)
        inside = valid & (z0 < height) & (height < z1)
        fraction = np.divide(height - z0, z1 - z0, out=np.zeros_like(z0), where=inside)
        for target, data in zip(out, fields):
            a, b = data[lo, col], data[hi, col]
            target[row, inside] = (a + fraction * (b - a))[inside]
            target[row, exact] = b[exact]
    return out


def _strip(f, radii, heights, field):
    sample = _stencil(f, radii)
    keys = ("w",) if field == "w" else ("u", "v")
    if heights is None:
        k = f["level"]
        if not isinstance(k, (int, np.integer)) or not 0 <= k < f["z"].shape[0]:
            raise ValueError("level must be a valid zero-based model level")
        data = [sample(f[key][k : k + 1]) for key in keys]
    else:
        data = _vertical(sample(f["z"]), [sample(f[key]) for key in keys], heights)
    arrays = [a.reshape(len(a), len(radii), 360) for a in data]
    if field == "w":
        return arrays[0]
    u, v = arrays
    if field == "speed":
        return np.hypot(u, v)
    vt = v * _COS - u * _SIN
    vt[:, radii == 0] = np.nan
    return vt


def _reduce(f, radii, weights, heights, field, kind):
    # Limit temporary 3-D arrays, particularly for large time-height sections.
    parts = []
    for start in range(0, len(radii), 32):
        s = slice(start, start + 32)
        values = _strip(f, radii[s], heights, field)
        if not kind.endswith("azimuth"):
            values = values.mean(axis=2, keepdims=True)
        if weights is not None:
            values = (values * weights[None, s, None]).sum(axis=1, keepdims=True)
        parts.append(values)
    if weights is None:
        return np.concatenate(parts, axis=1)[:, :, 0]
    return np.sum(parts, axis=0)[:, 0, :]


def _height_axis(f, heights_m):
    if heights_m is None:
        # Use one fixed axis even when model levels move between frames.
        z = f["z"]
        j, i = round(f["cy"]), round(f["cx"])
        heights_m = np.ma.filled(z[:, j, i].astype(float), np.nan)
    heights = np.asarray(heights_m, dtype=float)
    if (
        heights.ndim != 1
        or not len(heights)
        or not np.isfinite(heights).all()
        or np.any(np.diff(heights) <= 0)
    ):
        raise ValueError("heights_m must contain finite, strictly increasing heights")
    return heights


def section(kind, frames, index, radius_km, field="speed", dr_km=None, heights_m=None):
    """Return x, y, values[y, x], xlabel, ylabel and unit for one section."""
    if kind not in {
        "time_radius",
        "radius_height",
        "time_height",
        "time_azimuth",
        "height_azimuth",
    }:
        raise ValueError("Unknown section kind")
    if field not in {"speed", "w", "tangential"}:
        raise ValueError("Unknown section field")
    if not frames or not 0 <= index < len(frames):
        raise ValueError("A valid frame index is required")
    timed = kind.startswith("time_")
    selected = frames if timed else [frames[index]]
    for f in selected:
        geometry = [f[key] for key in ("cx", "cy", "dx", "dy")]
        if not np.isfinite(geometry).all() or min(f["dx"], f["dy"]) <= 0:
            raise ValueError("Invalid grid spacing or centre")
        shape = f["z"].shape
        if (
            len(shape) != 3
            or min(shape) < 1
            or not (0 <= f["cx"] <= shape[2] - 1 and 0 <= f["cy"] <= shape[1] - 1)
        ):
            raise ValueError("Invalid mass grid or centre outside the grid")
        keys = ("w",) if field == "w" else ("u", "v")
        if any(f[key].shape != shape for key in keys):
            raise ValueError("Wind and height must share the same mass grid")
    first = selected[0]
    step = min(first["dx"], first["dy"]) / 1000 if dr_km is None else dr_km
    if not np.isfinite([radius_km, step]).all() or min(radius_km, step) <= 0:
        raise ValueError("radius_km and dr_km must be positive and finite")
    radius, weights = _radial_grid(radius_km, step, kind)
    heights = _height_axis(first, heights_m) if "height" in kind else None
    if timed:
        t = np.array([f["t"] for f in selected], dtype=float) / 3600
        if not np.isfinite(t).all() or np.any(np.diff(t) <= 0):
            raise ValueError("Frame times must be finite and strictly increasing")
    arrays = [_reduce(f, radius, weights, heights, field, kind) for f in selected]
    if kind == "radius_height":
        return radius, heights, arrays[0], _RADIUS, _HEIGHT, "m/s"
    if kind == "height_azimuth":
        return _AZ.copy(), heights, arrays[0], _ANGLE, _HEIGHT, "m/s"
    y, label = {
        "time_radius": (radius, _RADIUS),
        "time_height": (heights, _HEIGHT),
        "time_azimuth": (_AZ.copy(), _ANGLE),
    }[kind]
    return t, y, np.column_stack([a.ravel() for a in arrays]), _TIME, label, "m/s"
