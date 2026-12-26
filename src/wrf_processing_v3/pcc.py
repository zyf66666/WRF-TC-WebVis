"""从旧中心定位代码抽出的 Bezier/PCC 纯算法，不依赖 Web 或旧处理目录。"""

from __future__ import annotations
import numpy as np

CENTER_ALGORITHM = "bezier_pcc_v1"


def _clamp(value, low, high):
    return min(max(int(value), low), high)


def pcc_first_guess(data, *, dist, initial_yx=None):
    """生成 PCC 首猜。

    没有外部首猜时沿用旧算法，从全场最低压附近寻找；提供上一层中心时，
    只允许在该中心 ``dist`` 格点以内选择本层最低压，防止跳到远处极值。
    """
    values = np.asarray(data, float)
    if initial_yx is not None:
        initial = np.asarray(initial_yx, dtype=float).ravel()
        if initial.size < 2 or not np.isfinite(initial[:2]).all():
            raise ValueError("中心第一猜测必须是有限的 [y, x]")
        y0 = _clamp(round(initial[0]), 0, values.shape[0] - 1)
        x0 = _clamp(round(initial[1]), 0, values.shape[1] - 1)
        yy, xx = np.ogrid[: values.shape[0], : values.shape[1]]
        allowed = (yy - y0) ** 2 + (xx - x0) ** 2 <= dist * dist
        candidate = np.where(allowed, values, np.inf)
        return tuple(map(int, np.unravel_index(np.argmin(candidate), values.shape)))

    y0, x0 = np.unravel_index(np.argmin(values), values.shape)
    if dist <= 0:
        return int(y0), int(x0)
    yy, xx = np.ogrid[-dist : dist + 1, -dist : dist + 1]
    kernel = (yy * yy + xx * xx <= dist * dist).astype(float)
    try:
        from scipy.signal import fftconvolve

        mean = fftconvolve(values, kernel, mode="same") / fftconvolve(
            np.ones_like(values), kernel, mode="same"
        )
    except ImportError:
        mean = np.full_like(values, np.inf)
        for y in range(values.shape[0]):
            for x in range(values.shape[1]):
                sy = slice(max(0, y - dist), min(values.shape[0], y + dist + 1))
                sx = slice(max(0, x - dist), min(values.shape[1], x + dist + 1))
                my, mx = np.ogrid[sy.start : sy.stop, sx.start : sx.stop]
                include = (my - y) ** 2 + (mx - x) ** 2 <= dist * dist
                mean[y, x] = values[sy, sx][include].mean()
    candidate = np.full_like(values, np.inf)
    ys = slice(max(0, y0 - dist), min(values.shape[0], y0 + dist + 1))
    xs = slice(max(0, x0 - dist), min(values.shape[1], x0 + dist + 1))
    yy, xx = np.ogrid[ys.start : ys.stop, xs.start : xs.stop]
    mask = (yy - y0) ** 2 + (xx - x0) ** 2 <= dist * dist
    candidate[ys, xs][mask] = mean[ys, xs][mask]
    return tuple(map(int, np.unravel_index(np.argmin(candidate), candidate.shape)))


def pcc_basic_value(data, *, border=20):
    ny, nx = np.shape(data)
    w = min(max(int(border), 1), ny // 4, nx // 4)
    if w < 1:
        raise ValueError(f"中心场太小，不能计算边界背景值: {np.shape(data)}")
    return float(
        (np.mean(data[:w]) + np.mean(data[-w:]) + np.mean(data[:, :w]) + np.mean(data[:, -w:])) / 4
    )


def pcc_bezier_interp(data, center_y, center_x, radius):
    values = np.asarray(data, float)
    out = np.zeros((360, radius + 1))
    out[:, 0] = values[center_y, center_x]
    if not radius:
        return out
    angle = np.deg2rad(np.arange(360))[:, None]
    r = np.arange(1, radius + 1)[None, :]
    xp = r * np.cos(angle)
    yp = r * np.sin(angle)
    xf = np.floor(xp)
    yf = np.floor(yp)
    tx = xp - xf
    ty = yp - yf
    x0 = center_x + xf.astype(int)
    x1 = center_x + np.ceil(xp).astype(int)
    x2 = x1 + 1
    xm = x0 - 1
    y0 = center_y + yf.astype(int)
    y1 = center_y + np.ceil(yp).astype(int)
    y2 = y1 + 1
    ym = y0 - 1

    def ix(y):
        return (
            values[y, x0]
            + tx * (values[y, x1] - values[y, x0])
            + 0.25 * tx * (tx - 1) * (values[y, x2] - values[y, x1] - values[y, x0] + values[y, xm])
        )

    a, b, c, d = ix(ym), ix(y0), ix(y1), ix(y2)
    out[:, 1:] = b + ty * (c - b) + 0.25 * ty * (ty - 1) * (a + d - b - c)
    return out


def pcc_centroid(polar):
    polar = np.asarray(polar, float)
    radius = polar.shape[1] - 1
    profile = np.concatenate((polar[180:][..., ::-1], polar[:180, 1:]), axis=1)
    positions = np.arange(1, 2 * radius + 2)
    sums = profile.sum(1)
    weighted = (profile * positions).sum(1)
    loc = np.divide(weighted, sums, out=np.zeros_like(weighted), where=np.abs(sums) > 1e-12)
    offset = np.where(np.abs(sums) > 1e-12, loc - (radius + 1), 0)
    angle = np.deg2rad(np.arange(180))
    return float(np.sum(offset * np.cos(angle)) / 180), float(np.sum(offset * np.sin(angle)) / 180)


def pcc_iterate(
    data,
    *,
    center_y,
    center_x,
    background,
    cross_radius=121,
    pcc_radius=44,
    max_iterations=10,
    search_center_yx=None,
    search_radius_grid=None,
):
    values = np.asarray(data, float)
    ny, nx = values.shape
    cross = int(cross_radius)
    radius = int(pcc_radius)
    if ny < 2 * cross + 1 or nx < 2 * cross + 1:
        raise ValueError(f"中心场 {values.shape} 小于 PCC 所需 {(2*cross+1,2*cross+1)}")
    if radius < 0 or cross < radius + 1:
        raise ValueError("PCC 取样窗口需覆盖插值半径及至少一个额外格点")

    def supported(y, x):
        y, x = int(y), int(x)
        margin = min(y, x, ny - 1 - y, nx - 1 - x)
        if margin < cross:
            raise ValueError(
                f"PCC 中心 (x={x}, y={y}) 距边界仅 {margin} 格，需至少 {cross} 格。"
                "请改用气压极小值或手动指定中心"
            )
        return y, x

    def constrain(y, x):
        """把迭代中心限制在上一层中心的搜索圆内。"""
        if search_center_yx is None or search_radius_grid is None:
            return y, x
        origin_y, origin_x = map(float, np.asarray(search_center_yx).ravel()[:2])
        delta_y, delta_x = float(y) - origin_y, float(x) - origin_x
        distance = float(np.hypot(delta_y, delta_x))
        if distance > float(search_radius_grid) and distance > 0:
            scale = float(search_radius_grid) / distance
            y = origin_y + delta_y * scale
            x = origin_x + delta_x * scale
        return round(y), round(x)

    cy, cx = supported(center_y, center_x)
    for _ in range(max_iterations):
        oy, ox = cy, cx
        patch = values[cy - cross : cy + cross + 1, cx - cross : cx + cross + 1] - background
        dx, dy = pcc_centroid(pcc_bezier_interp(patch, cross, cross, radius))
        proposal = constrain(oy + round(dy), ox + round(dx))
        cy, cx = supported(*proposal)
        if (cy, cx) == (oy, ox):
            break
    return cy, cx


def find_pressure_center(
    field,
    *,
    dx_km=1.0,
    dy_km=None,
    initial_yx=None,
    search_radius_km=60.0,
    cross_radius_grid=121,
    pcc_radius_grid=44,
    boundary_width=20,
    max_iterations=10,
):
    """按旧口径执行 firstguess + Bezier PCC，返回取整的 y、x、气压。"""
    del dy_km
    data = np.asarray(field, float)
    if data.ndim != 2 or not np.isfinite(data).all():
        raise ValueError("中心压力场必须为不含缺测值的二维数组")
    dist = int(search_radius_km / float(dx_km))
    y, x = pcc_first_guess(data, dist=dist, initial_yx=initial_yx)
    bg = pcc_basic_value(data, border=boundary_width)
    y, x = pcc_iterate(
        data,
        center_y=y,
        center_x=x,
        background=bg,
        cross_radius=cross_radius_grid,
        pcc_radius=pcc_radius_grid,
        max_iterations=max_iterations,
        search_center_yx=initial_yx,
        search_radius_grid=dist if initial_yx is not None else None,
    )
    return float(y), float(x), float(data[y, x])
