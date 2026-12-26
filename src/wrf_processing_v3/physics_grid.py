"""Shared mass-grid geometry and finite differences in SI units."""

from __future__ import annotations

from operator import index as integer

import numpy as np


def numeric(values):
    values = np.ma.asarray(values, dtype=float).filled(np.nan)
    return np.where(np.isfinite(values), values, np.nan)


class Grid:
    """One indexed model level, with heights referred to a common datum."""

    def __init__(self, frame):
        self.data = frame
        self.dx, self.dy, self.cx, self.cy = (float(frame[k]) for k in ("dx", "dy", "cx", "cy"))
        self.shape = np.shape(frame["z"])
        if len(self.shape) != 3 or min(self.shape[1:]) < 3:
            raise ValueError("z 需要三维质量网格，水平至少为 3 × 3")
        nz, ny, nx = self.shape
        self.k = integer(frame["level"])
        if not 0 <= self.k < nz:
            raise ValueError("目标层超出 z 的层数范围")
        if not (
            np.isfinite([self.dx, self.dy, self.cx, self.cy]).all()
            and min(self.dx, self.dy) > 0
            and 0 <= self.cx <= nx - 1
            and 0 <= self.cy <= ny - 1
        ):
            raise ValueError("格距必须为正，中心必须位于网格内")
        self.height = self.field("z")
        if frame.get("terrain") is not None:
            self.height += self.plane("terrain")

    def plane(self, key):
        if np.shape(self.data[key]) != self.shape[1:]:
            raise ValueError(f"{key} 须与质量网格水平尺寸一致")
        return numeric(self.data[key])

    def field(self, key, level=None):
        if np.shape(self.data[key]) != self.shape:
            raise ValueError(f"{key} 须与 z 三维尺寸一致")
        return numeric(self.data[key][self.k if level is None else level])

    def geometry(self):
        y, x = np.ogrid[: self.shape[1], : self.shape[2]]
        x, y = (x - self.cx) * self.dx, (y - self.cy) * self.dy
        r = np.hypot(x, y)
        valid = np.where(r > 0, r, np.nan)
        return r, x / valid, y / valid

    def dz(self, key):
        """Three-point polynomial derivative, using one-sided stencils at both ends."""
        nz = self.shape[0]
        if nz == 1:
            return np.full_like(self.height, np.nan)
        i = min(max(self.k - 1, 0), max(nz - 3, 0))
        z0, z1 = self.field("z", i), self.field("z", i + 1)
        v0, v1 = self.field(key, i), self.field(key, i + 1)
        a = np.where(z1 > z0, z1 - z0, np.nan)
        slope = (v1 - v0) / a
        if nz == 2:
            return slope
        z2, v2 = self.field("z", i + 2), self.field(key, i + 2)
        b = np.where(z2 > z1, z2 - z1, np.nan)
        curvature = ((v2 - v1) / b - slope) / (a + b)
        return slope + curvature * ((-a, a, a + 2 * b)[self.k - i])


def time_stencil(frames, index):
    """Secant at endpoints and quadratic-interpolant derivative in the interior."""
    if len(frames) == 1:
        return []
    start, end = max(0, index - 1), min(len(frames) - 1, index + 1)
    times = np.array([float(frames[i]["t"]) for i in range(start, end + 1)])
    if not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
        raise ValueError("相邻时次必须按秒严格递增")
    if end - start == 1:
        dt = times[1] - times[0]
        return [(start, -1 / dt), (end, 1 / dt)]
    a, b = np.diff(times)
    return [(start, -b / (a * (a + b))), (index, (b - a) / (a * b)), (end, a / (b * (a + b)))]


def velocity(frames, index, stencil):
    frame = frames[index]
    if frame.get("motion") is not None:
        motion = numeric(frame["motion"])
        if motion.shape != (2,) or not np.isfinite(motion).all():
            raise ValueError("motion 须为有效的格点坐标系水平移速 (m/s)")
        return motion
    if frame.get("earth_motion") is not None:
        raise ValueError("earth_motion 须先旋转为格点坐标系移速 motion")
    # Only a fixed, unrotated grid permits recovering motion from the indices.
    speed = np.zeros(2)
    for j, weight in stencil:
        other = frames[j]
        if (frame["dx"], frame["dy"]) != (other["dx"], other["dy"]):
            raise ValueError("格距变化时须提供物理移速 motion")
        speed += weight * np.array(
            [(other["cx"] - frame["cx"]) * frame["dx"], (other["cy"] - frame["cy"]) * frame["dy"]]
        )
    if not np.isfinite(speed).all():
        raise ValueError("中心轨迹含无效位置")
    return speed
