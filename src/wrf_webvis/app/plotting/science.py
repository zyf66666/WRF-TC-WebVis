"""Map coverage and diagnostic limitations saved alongside unmodified NPZ data."""

import numpy as np


def statistics(a, valid, points):
    count = int(np.count_nonzero(valid))
    return dict(
        points=int(points),
        finite=count,
        minimum=float(np.min(a, where=valid, initial=np.inf)) if count else None,
        maximum=float(np.max(a, where=valid, initial=-np.inf)) if count else None,
    )


def coverage(values, name, x, y, radius, plotted):
    a = values[name]
    xkeep = abs(values[x]) <= radius
    ykeep = abs(values[y]) <= radius
    shape = [int(ykeep.sum()), int(xkeep.sum())]
    inside = ykeep[:, None] & xkeep[None, :]
    n = shape[0] * shape[1]
    valid = np.isfinite(a)
    return dict(
        x=x,
        y=y,
        plotted=plotted,
        stored=dict(shape=list(a.shape), **statistics(a, valid, a.size)),
        window=dict(shape=shape, **statistics(a, valid & inside, n)),
        outside=statistics(a, valid & ~inside, a.size - n),
    )


def map_scope(meta, values, plotted):
    """Use the actual confirmed extent and grid-point centres, including the boundary."""
    radius = meta["actual"]
    if meta["kind"] == "horizontal":
        cropped = meta["request"].get("field") in ("theta_anomaly", "shear")
        storage = "cropped" if cropped else "full_domain"
        source = "目标域裁剪区" if cropped else "全域"
        arrays = {
            name: coverage(values, name, f"x_{i}", f"y_{i}", radius, True)
            for i, name in enumerate(plotted)
        }
        basis = "window"
    else:
        storage, source = "diagnostic_halo", "含差分边缘的裁剪区"
        arrays = {
            name: coverage(values, name, "x", "y", radius, name in plotted)
            for name in meta["terms"]
        }
        basis = "stored"
    return dict(
        half_width_km=radius,
        storage=storage,
        color_scale_basis="fixed" if meta["request"].get("color_limits") is not None else basis,
        summary=f"图面为 ±{radius:g} km 方窗。NPZ 保存{source}，清单按格点中心统计窗内有效值。",
        arrays=arrays,
    )


def diagnostic_evidence(kind, arrays):
    """Availability means at least one finite sample in the displayed window."""
    if kind == "agradient":
        return dict(
            status="research",
            summary="研究性用途。超梯度力不含摩擦、湍流混合和移动参考系加速度，不能直接当作径向加速度。",
        )

    def available(key):
        return key in arrays and arrays[key]["window"]["finite"] > 0

    five = available("vtb_sum5")
    note = "五项合计可用，尚未验证真实个例闭合。" if five else "方窗内无可用的五项合计。"
    return dict(
        status="research",
        five_term_available=five,
        tendency_available=available("vtb_tend"),
        summary=f"研究性用途。{note}残差可能含变科氏参数下的平移贡献，不能据此单独推断摩擦。",
    )
