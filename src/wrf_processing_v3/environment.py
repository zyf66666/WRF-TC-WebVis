"""Environmental reference annuli on independent target and source WRF grids."""

from __future__ import annotations

import numpy as np

from .budget import Rings
from .physics_grid import Grid, numeric


def _same_time(frame, ref):
    if frame.get("date") or ref.get("date"):
        if frame.get("date") != ref.get("date"):
            raise ValueError("目标域和环境参考域的有效日期时次不一致")
    else:
        t = frame.get("t")
        if t is None or not np.isfinite(t) or t != ref.get("t"):
            raise ValueError("缺少匹配的环境参考时次")


def _annulus(grid, inner, outer):
    if not np.isfinite([inner, outer]).all() or not 0 <= inner < outer:
        raise ValueError("参考环带要求 0 ≤ 内半径 < 外半径，单位 km")
    ny, nx = grid.shape[1:]
    reach = min(
        grid.cx * grid.dx,
        (nx - 1 - grid.cx) * grid.dx,
        grid.cy * grid.dy,
        (ny - 1 - grid.cy) * grid.dy,
    )
    if outer * 1000 > reach + 1e-6:
        raise ValueError(f"参考域无法覆盖完整环带，最大可用半径 {reach/1000:g} km")
    step = min(grid.dx, grid.dy)
    radii = step * np.arange(
        np.ceil(inner * 1000 / step - 1e-10), np.floor(outer * 1000 / step + 1e-10) + 1
    )
    if not len(radii) or radii[-1] == 0:
        raise ValueError("环带内无非零半径采样圈，请扩大环带")
    sample = Rings(grid, radii)

    def mean(field, weighted=False):
        values = sample(field)
        if not np.isfinite(values).all():
            needed = "所选离地高度的位温" if weighted else "200、850 hPa 水平风"
            raise ValueError(f"参考环带缺测或垂直层覆盖不足，需要完整的{needed}")
        return float(np.average(values.mean(axis=0), weights=radii if weighted else None))

    return mean, {
        "inner_km": float(inner),
        "outer_km": float(outer),
        "dr_km": step / 1000,
        "radii_count": int(len(radii)),
        "azimuth_count": 360,
        "valid_fraction": 1.0,
    }


def _surface(grid, coordinate, target, fields):
    """Linear column interpolation. Never extrapolate or bridge invalid layers."""
    sign = -1 if coordinate == "p" else 1
    target *= sign
    tolerance = 0.01 if coordinate == "p" else 0.001
    shape = grid.shape[1:]
    valid = np.ones(shape, dtype=bool)
    low = np.zeros(shape, dtype=np.intp)
    weight = np.full(shape, np.nan)
    previous = None
    # Avoid allocating 3-D float64 copies of each full domain.
    for level in range(grid.shape[0]):
        current = sign * grid.field(coordinate, level)
        valid &= np.isfinite(current)
        if coordinate == "p":
            valid &= current < 0
        if previous is not None:
            valid &= current > previous
            bracket = (previous < target - tolerance) & (target + tolerance < current)
            low[bracket] = level - 1
            weight[bracket] = (target - previous[bracket]) / (current[bracket] - previous[bracket])
        exact = abs(current - target) <= tolerance
        low[exact] = level
        weight[exact] = 0.0
        previous = current
    high = np.minimum(low + 1, grid.shape[0] - 1)
    y, x = np.ogrid[: shape[0], : shape[1]]

    def extract(key, k):
        if key not in grid.data or np.shape(grid.data[key]) != grid.shape:
            raise ValueError(f"环境诊断缺少与 z 匹配的 {key}")
        return numeric(grid.data[key][k, y, x])

    def values(key, k):
        if key != "theta":
            return extract(key, k)
        temp, p = extract("temp", k), extract("p", k)
        # Match the generating frame. Earlier in-memory frames used Rd/Cp = 287/1004.
        exponent = grid.data.get("poisson_exponent", 287 / 1004)
        return np.where(temp > 0, temp, np.nan) * (100000 / np.where(p > 0, p, np.nan)) ** exponent

    result = []
    for key in fields:
        a, b = values(key, low), values(key, high)
        interp = np.where(weight == 0, a, a + weight * (b - a))
        result.append(np.where(valid, interp, np.nan))
    return result


def _shear(grid):
    top = _surface(grid, "p", 20000.0, ("u", "v"))
    bottom = _surface(grid, "p", 85000.0, ("u", "v"))
    return top[0] - bottom[0], top[1] - bottom[1]


def environment(kind, frame, ref, inner, outer, height):
    """Return a target-domain map, English unit and JSON-safe annulus diagnostics."""
    _same_time(frame, ref)
    for f in (frame, ref):
        if any(f.get(k) is None for k in ("z", "p")):
            raise ValueError("环境诊断需要三维高度 z 和总气压 p")
    target = Grid(frame)
    source = target if frame is ref else Grid(ref)
    mean, details = _annulus(source, inner, outer)
    if kind == "theta_anomaly":
        if height is None or not np.isfinite(height) or height < 0:
            raise ValueError("位温异常需要有效的离地高度（m）")
        (theta,) = _surface(target, "z", float(height), ("theta",))
        other = theta if source is target else _surface(source, "z", float(height), ("theta",))[0]
        baseline = mean(other, weighted=True)
        details.update(height_m_agl=float(height), environment_theta_K=baseline, weighting="radius")
        result, unit = theta - baseline, "K"
    elif kind == "shear":
        local = _shear(target)
        wind = local if source is target else _shear(source)
        u, v = map(mean, wind)
        magnitude = float(np.hypot(u, v))
        direction = float(-np.degrees(np.arctan2(v, u))) if magnitude > 1e-12 else None
        details.update(
            u=u,
            v=v,
            magnitude=magnitude,
            direction=direction,
            direction_basis="clockwise from reference grid +x (degrees)",
            upper_hpa=200,
            lower_hpa=850,
            weighting="equal polar samples",
        )
        result, unit = np.hypot(*local), "m/s"
    else:
        raise ValueError(f"未知环境诊断类型 {kind!r}")
    if not np.isfinite(result).any():
        raise ValueError("目标域无可用值，请检查目标高度或 200、850 hPa 气压层覆盖")
    return result, unit, details
