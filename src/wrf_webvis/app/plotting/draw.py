"""Headless, native-grid plots. Numeric arrays go to a companion NPZ."""

from datetime import datetime
import math
import re
import numpy as np
from matplotlib.figure import Figure
from matplotlib import dates as mdates
from matplotlib.colors import Normalize
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib import rc_context
from wrf_processing_v3 import data
from wrf_processing_v3.sections import section
from wrf_processing_v3.physics import diagnose
from .science import diagnostic_evidence, map_scope

PALETTE = ["#087f81", "#cf5d28", "#495cba", "#b13d6a", "#59813d", "#7656af"]
STYLE = {
    "font.size": 10,
    "axes.labelcolor": "#294354",
    "axes.edgecolor": "#bfced4",
    "axes.titleweight": "bold",
    "axes.titlecolor": "#153246",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.titlepad": 10,
    "figure.facecolor": "white",
    "axes.facecolor": "#f6f9fa",
    "xtick.color": "#496070",
    "ytick.color": "#496070",
}


def label(s, i):
    # A directory name can include personal identifiers. Only use an explicit short label.
    name = s.get("legend", "")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,23}", name):
        name = chr(65 + i)
    return f"{name}  /  {s['domain']}   {s['dx']/1000:g} × {s['dy']/1000:g} km"


def xy(f, a):
    return (np.arange(a.shape[1]) - f["cx"]) * f["dx"] / 1000, (
        np.arange(a.shape[0]) - f["cy"]
    ) * f["dy"] / 1000


def date_ticks(ax):
    loc = mdates.AutoDateLocator(minticks=3, maxticks=6)
    ax.xaxis.set_major_locator(loc)
    ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(loc))


def panels(fig, n):
    cols = min(n, 3)
    rows = math.ceil(n / cols)
    fig.set_size_inches(5.4 * cols + 0.7, 4.9 * rows + 0.55)
    axes = fig.subplots(rows, cols, squeeze=False).ravel()
    for ax in axes[n:]:
        ax.remove()
    return list(axes[:n])


def mapplot(ax, x, y, a, limit, norm, cmap):
    mesh = ax.pcolormesh(x, y, a, norm=norm, cmap=cmap, shading="auto", rasterized=True)
    ax.set(
        xlim=(-limit, limit),
        ylim=(-limit, limit),
        xlabel="Grid x offset (km)",
        ylabel="Grid y offset (km)",
        aspect="equal",
    )
    ax.plot(0, 0, "+", ms=10, markeredgewidth=1.5, color="white")
    return mesh


def norm_for(fields, diverge):
    if not any(np.isfinite(a).any() for a in fields):
        raise ValueError("指定范围内没有可用数值")
    vals = [a[np.isfinite(a)] for a in fields if np.isfinite(a).any()]
    hi = max(float(a.max()) for a in vals)
    lo = min(float(a.min()) for a in vals)
    if diverge:
        scale = max(abs(lo), abs(hi), 1e-12)
        return Normalize(-scale, scale), "RdBu_r"
    return Normalize(min(0, lo), max(hi, 1e-9)), "viridis"


def horizontal(fig, m, values):
    req = m["request"]
    sources = m["sources"]
    field = req.get("field", "speed10")
    radius = m["actual"]
    axes = panels(fig, len(sources))
    fields = []
    for i, s in enumerate(sources):
        j = s["index"]
        point = s["track"][j]
        f = dict(point, dx=s["dx"], dy=s["dy"])
        if field in ("theta_anomaly", "shear"):
            from wrf_processing_v3.environment import environment

            ref = m["reference"]
            ri = m["ref_indices"][i]
            inner, outer = m["ring"]
            f = data.volume(s, point, j, 0, radius, field)
            rf = data.volume(ref, ref["track"][ri], ri, 0, outer, field)
            a, unit, details = environment(
                field, f, rf, inner, outer, float(req.get("height", 900))
            )
            m.setdefault("environment", []).append(details)
            title = f"{field.replace('_',' ')} · reference {ref['domain']} {inner:g}–{outer:g} km"
        else:
            speed, p, _ = data.surface(s, j)
            if field == "pressure":
                a, unit = p, "hPa"
                title = "Sea-level pressure" if s["pressure"] != "PSFC" else "Surface pressure"
                if len({z["pressure"] != "PSFC" for z in sources}) > 1:
                    raise ValueError("不可混用海平面与地面气压")
            elif field == "speed10":
                a, unit, title = speed, "m/s", "10 m wind speed"
            else:
                raise ValueError("未知水平变量")
        x, y = xy(f, a)
        fields.append((x, y, a))
        values.update({f"field_{i}": a, f"x_{i}": x, f"y_{i}": y})
    shown = [a[np.ix_(abs(y) <= radius, abs(x) <= radius)] for x, y, a in fields]
    norm, cmap = norm_for(shown, field == "theta_anomaly")
    if field == "pressure":
        norm = Normalize(min(np.nanmin(v) for v in shown), max(np.nanmax(v) for v in shown))
    for i, (ax, s, (x, y, a)) in enumerate(zip(axes, sources, fields)):
        mesh = mapplot(ax, x, y, a, radius, norm, cmap)
        ax.set_title(
            label(s, i) + "\n" + s["records"][s["index"]]["date"].replace("T", "  "), fontsize=10
        )
    fig.colorbar(mesh, ax=axes, shrink=0.8, label=unit)
    m["unit"] = unit
    m["scope"] = map_scope(m, values, [f"field_{i}" for i in range(len(fields))])
    return f"{title}   /   ±{radius:g} km"


def lines(fig, m, values):
    sources = m["sources"]
    geo = {bool(s["projection"]) for s in sources}
    path = m["kind"] == "track"
    use_dates = m["axis"] == "date"
    if path and len(geo) > 1:
        raise ValueError("路径坐标类型不同，需分开绘图")
    ax = fig.subplots()
    traces = []
    for i, s in enumerate(sources):
        pts = s["track"]
        if path:
            if s["projection"]:
                x = np.rad2deg(np.unwrap(np.deg2rad([p["lon"] for p in pts])))
                y = [p["lat"] for p in pts]
                ax.set(xlabel="Longitude (deg E)", ylabel="Latitude (deg N)")
                ax.set_aspect(1 / max(0.01, np.cos(np.deg2rad(np.mean(y)))))
            else:
                x = [(p["cx"] - pts[0]["cx"]) * s["dx"] / 1000 for p in pts]
                y = [(p["cy"] - pts[0]["cy"]) * s["dy"] / 1000 for p in pts]
                ax.set(xlabel="Displacement x (km)", ylabel="Displacement y (km)", aspect="equal")
        else:
            x = [
                mdates.date2num(datetime.fromisoformat(p["date"])) if use_dates else p["t"] / 3600
                for p in pts
            ]
            pressure = m["request"].get("field") == "pressure"
            if pressure and len({z["pressure"] != "PSFC" for z in sources}) > 1:
                raise ValueError("不可混用海平面与地面气压")
            y = [p["p" if pressure else "vmax"] for p in pts]
            ax.set(
                xlabel="Model date" if use_dates else "Elapsed time (h)",
                ylabel="Centre pressure (hPa)" if pressure else "Domain max 10 m wind (m/s)",
            )
            if use_dates:
                date_ticks(ax)
        values.update({f"x_{i}": np.array(x), f"y_{i}": np.array(y)})
        breaks = sorted(set(s["gaps"] + [j for j, p in enumerate(pts) if p["flag"]]))
        traces.append(
            (
                np.insert(np.asarray(x, float), breaks, np.nan),
                np.insert(np.asarray(y, float), breaks, np.nan),
            )
        )
        ax.plot(
            *traces[-1],
            "-o",
            ms=6,
            mfc="white",
            mew=1.7,
            color=PALETTE[i],
            lw=2,
            label=label(s, i) + f"  (n={len(x)})",
            zorder=4 + i,
        )
        if path:
            ax.scatter(x[0], y[0], marker="*", s=120, color=PALETTE[i], zorder=10)
    if path:
        # Equal scales must not collapse the axis for zonal or stationary tracks.
        ax.set_aspect(ax.get_aspect(), adjustable="datalim")
    ax.grid(color="#dbe4e7", lw=0.75)
    ax.legend(loc="best", framealpha=0.96, fontsize=9)
    return "Storm track  /  star marks start" if path else "Intensity  /  native sampling"


def diagnostic(fig, m, values, check):
    s = m["sources"][0]
    j = s["index"]
    k = m["kind"]
    radius = m["actual"]
    req = m["request"]
    level = int(req.get("level", 0))
    physics = k in ("budget", "agradient")

    def load(i):
        check()
        return data.volume(s, s["track"][i], i, level, radius, physics)

    if physics:
        ids = list(range(max(0, j - 1), min(len(s["records"]), j + 2)))
        if any(i in s["gaps"] for i in ids[1:]):
            raise ValueError("诊断时间窗跨越已知缺测，请选择其他时次")
        if len(ids) == 1:
            m["warnings"].append("单时次采用静止参考系，无法计算时间倾向")
        frames = [load(i) for i in ids]
        f = frames[ids.index(j)]
        results = diagnose(k, frames, ids.index(j))
        values.update(results)
        selected = req.get("components") or (
            ["vtb_mr", "vtb_mv", "vtb_er", "vtb_ev", "vtb_pbl", "vtb_sum5", "vtb_tend", "vtb_res5"]
            if k == "budget"
            else list(results)
        )
        if k == "budget" and "vtb_sum5" not in results:
            selected = selected + ["vtb_sum", "vtb_res"]
        terms = [name for name in dict.fromkeys(selected) if name in results]
        if not terms:
            raise ValueError("所选分量不可用")
        axes = panels(fig, len(terms))
        for ax, name in zip(axes, terms):
            a = results[name]
            x, y = xy(f, a)
            values.update(x=x, y=y)
            if not np.isfinite(a).any():
                ax.set_title(name + " (missing)")
                continue
            img = mapplot(ax, x, y, a, radius, *norm_for([a], True))
            ax.set_title(name)
            fig.colorbar(img, ax=ax, label="m/s²", shrink=0.74)
        m["unit"] = "m/s²"
        m["terms"] = list(results)
        m["scope"] = map_scope(m, values, terms)
        m["evidence"] = diagnostic_evidence(k, m["scope"]["arrays"])
        m["warnings"].append(m["evidence"]["summary"])
        title = "Tangential wind budget" if k == "budget" else "Radial force balance"
        return f"{title}  /  Research use\nk={level}  /  {f['date']}  /  ±{radius:g} km"
    field = req.get("field", "speed")
    kwargs = dict(field=field, dr_km=req.get("dr_km"), heights_m=req.get("heights_m"))
    if k.startswith("time_"):
        # Stream one volume per time. The first altitude axis is fixed for later profiles.
        cols = []
        for i in range(len(s["track"])):
            f = load(i)
            _, y, a, xlabel, ylabel, unit = section(k, [f], 0, radius, **kwargs)
            if k == "time_height":
                kwargs["heights_m"] = y
            cols.append(a[:, 0])
        a = np.column_stack(cols)
        x = np.array([pt["t"] / 3600 for pt in s["track"]])
        if m["axis"] == "date":
            x = np.array([mdates.date2num(datetime.fromisoformat(pt["date"])) for pt in s["track"]])
            xlabel = "Model date"
        for idx in reversed(s["gaps"]):
            x = np.insert(x, idx, (x[idx - 1] + x[idx]) / 2)
            a = np.insert(a, idx, np.nan, axis=1)
    else:
        x, y, a, xlabel, ylabel, unit = section(k, [load(j)], 0, radius, **kwargs)
    values.update(x=x, y=y, field=a)
    if not np.isfinite(a).any():
        raise ValueError("剖面全部缺测，请检查高度或半径范围")
    ax = fig.subplots()
    if len(x) == 1 or len(y) == 1:
        # A one-cell axis has no midpoint spacing for pcolormesh. Use the
        # measured profile, keeping the original singleton axis in the NPZ.
        variable = f"{field.replace('_', ' ').title()} ({unit})"
        if len(x) == 1:
            stamp = s["track"][0]["date"].replace("T", " ") if xlabel == "Model date" else f"{x[0]:g} h"
            ax.set_title(f"Single sample at {stamp}", fontsize=10)
            xlabel = variable
            xx, yy = a[:, 0], y
        else:
            ax.set_title(f"{ylabel} = {y[0]:g}", fontsize=10)
            ylabel = variable
            xx, yy = x, a[0]
        ax.plot(xx, yy, "-o", ms=2 if len(xx) > 60 else 5, color=PALETTE[0])
        ax.grid(color="#dbe4e7", lw=0.75)
    else:
        norm, cmap = norm_for([a], field != "speed")
        img = ax.pcolormesh(x, y, a, shading="auto", cmap=cmap, norm=norm)
        fig.colorbar(img, ax=ax, label=unit)
    ax.set(xlabel=xlabel, ylabel=ylabel)
    if xlabel == "Model date":
        date_ticks(ax)
    m["unit"] = unit
    return f"{k.replace('_',' – ').title()}  /  {field}  /  R = {radius:g} km  /  {label(s,0)}"


def draw(meta, png, check):
    with rc_context(STYLE):
        fig = Figure(figsize=(9, 5.2), layout="constrained")
        FigureCanvasAgg(fig)
        values = {}
        if meta["kind"] == "horizontal":
            title = horizontal(fig, meta, values)
        elif meta["kind"] in ("time_series", "track"):
            title = lines(fig, meta, values)
        else:
            title = diagnostic(fig, meta, values, check)
        fig.suptitle(title, fontsize=13, color="#153246", weight="bold")
        check()
        fig.savefig(png, dpi=132, bbox_inches="tight")
        fig.clear()
        return values
