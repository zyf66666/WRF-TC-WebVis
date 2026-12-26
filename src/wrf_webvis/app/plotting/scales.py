"""Color mapping for native maps and two-dimensional sections."""

import math

import numpy as np
from matplotlib.colors import Normalize, TwoSlopeNorm


def fixed_limits(request):
    limits = request.get("color_limits")
    if limits is None:
        return None
    error = "色标范围须为两个有限数值，且下限小于上限"
    if not isinstance(limits, (list, tuple)) or len(limits) != 2 or any(
        isinstance(v, bool) or not isinstance(v, (int, float)) for v in limits
    ):
        raise ValueError(error)
    try:
        lo, hi = map(float, limits)
    except OverflowError:
        raise ValueError(error) from None
    if not lo < hi or not math.isfinite(hi - lo):
        raise ValueError(error)
    # Colorbar centres are computed by adding adjacent boundaries before halving.
    if max(abs(lo), abs(hi)) > np.finfo(float).max / 2:
        raise ValueError("色标范围过大，绘制色条时会溢出")
    # Matplotlib silently expands nearly coincident colorbar endpoints.
    magnitude = max(abs(lo), abs(hi))
    if magnitude < 1e-280 or hi - lo <= 8 * np.finfo(float).eps * magnitude:
        raise ValueError("色标上下限过于接近，无法准确显示，请扩大范围")
    return lo, hi


def norm_for(fields, diverge, request, pressure=False):
    valid = [a[np.isfinite(a)] for a in fields]
    valid = [a for a in valid if a.size]
    if not valid:
        raise ValueError("指定范围内没有可用数值")
    fixed = fixed_limits(request)
    if fixed is not None:
        lo, hi = fixed
        if diverge and lo < 0 < hi:
            return TwoSlopeNorm(vmin=lo, vcenter=0, vmax=hi), "RdBu_r"
        return Normalize(lo, hi), "viridis"
    hi = max(float(a.max()) for a in valid)
    lo = min(float(a.min()) for a in valid)
    if diverge:
        scale = max(abs(lo), abs(hi), 1e-12)
        return Normalize(-scale, scale), "RdBu_r"
    if pressure:
        return Normalize(lo, hi), "viridis"
    return Normalize(min(0, lo), max(hi, 1e-9)), "viridis"


def add_colorbar(fig, mesh, axes, meta, keys, shown, unit, shrink=1.0):
    """Count only visible finite values. The mesh owns the normalization."""
    fixed = meta["request"].get("color_limits") is not None
    below = above = 0
    extend = "neither"
    if fixed:
        lo, hi = mesh.get_clim()
        for a in shown:
            valid = np.isfinite(a)
            below += int(np.count_nonzero(valid & (a < lo)))
            above += int(np.count_nonzero(valid & (a > hi)))
        if below or above:
            extend = "both" if below and above else ("min" if below else "max")
            meta.setdefault("warnings", []).append(
                f"{', '.join(keys)} 图面有 {below} 个有效值低于色标下限，"
                f"{above} 个高于上限。越界值按端点着色，NPZ 保留原值。"
            )
    bar = fig.colorbar(mesh, ax=axes, shrink=shrink, label=unit, extend=extend)
    if fixed:
        if tuple(mesh.get_clim()) != tuple(meta["request"]["color_limits"]):
            raise ValueError("绘图时色标范围发生变化，请扩大上下限的间距")
        ticks = mesh.norm.inverse(np.linspace(0, 1, 5))
        # The default formatter can round two distinct small negative ticks to −0
        # when a diverging range is very asymmetric.
        for precision in (6, 9, 12, 15, 17):
            labels = [f"{v:.{precision}g}".replace("-", "−") for v in ticks]
            if len(set(labels)) == len(ticks):
                break
        else:
            raise ValueError("色标范围过窄，无法区分刻度，请扩大范围")
        bar.set_ticks(ticks, labels=labels)
    # The default colorbar may expand an auto-scaled constant pressure field.
    limits = [float(v) for v in mesh.get_clim()]
    centered = isinstance(mesh.norm, TwoSlopeNorm)
    scales = meta.setdefault("color_scales", [])
    scales.append(dict(
        arrays=keys, limits=limits, unit=unit, cmap=mesh.cmap.name,
        normalization="zero_centered" if centered else "linear",
        extend=extend, below=below, above=above,
    ))
    meta["color_limits"] = limits if all(s["limits"] == limits for s in scales) else None
