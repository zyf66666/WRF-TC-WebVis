"""Public WRF diagnostics. All outputs are horizontal accelerations in m s⁻²."""

from __future__ import annotations

from operator import index as integer

import numpy as np

from .agradient import forces
from .physics_grid import Grid, time_stencil, velocity


def diagnose(kind: str, frames: list[dict], index: int) -> dict[str, np.ndarray]:
    """Diagnose the selected native mass level. See docs/physics.md for conventions."""
    index = integer(index)
    if not 0 <= index < len(frames):
        raise ValueError("目标时次超出输入范围")
    grid = Grid(frames[index])
    stencil = time_stencil(frames, index)
    motion = velocity(frames, index, stencil)
    if kind == "agradient":
        return forces(grid, motion)
    if kind == "budget":
        from .budget import budget

        return budget(grid, motion, frames, index, stencil)
    raise ValueError(f"未知诊断类型 {kind!r}")
