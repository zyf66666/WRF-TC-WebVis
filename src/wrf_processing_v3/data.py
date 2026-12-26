"""Read-only WRF catalog, per-record coordinates, tracking and 3-D extraction."""

from datetime import datetime
from itertools import pairwise
from pathlib import Path
import math
import os
import re
import netCDF4 as nc
import numpy as np
from pyproj import Geod
from .netcdf import open_dataset
from .physics_grid import time_stencil
from .sample import demo
from .sea_level import FIELDS, sea_level

GEOD = Geod(ellps="WGS84")
WIND = {"ms-1", "m/s", "ms^-1", "ms**-1"}
_EXCLUDED_SUFFIXES = (".part", ".tmp", ".json", ".idx", ".log", ".txt")
_TIME_BATCH = 256
_DOMAIN_FILENAME = re.compile(r"^wrfout_d([0-9]+)(?:[_.]|$)")
_PROJECTION_PARAMETERS = {
    1: ("TRUELAT1", "TRUELAT2", "STAND_LON"),
    2: ("TRUELAT1", "STAND_LON"),
    3: ("TRUELAT1",),
}


def date(value):
    return datetime.fromisoformat(str(value).strip().replace("_", "T"))


def _no_check():
    pass


def _number_attr(dataset, key):
    try:
        value = float(getattr(dataset, key, np.nan))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _stamps(clock, first):
    values = clock[first : first + _TIME_BATCH]
    if clock.name == "Times":
        return nc.chartostring(values)
    # Reduced histories may preserve only a numeric CF axis. The clock's
    # reference date is distinct from a user-supplied elapsed-time origin.
    calendar = getattr(clock, "calendar", "standard").lower()
    try:
        if (
            calendar not in ("standard", "gregorian", "proleptic_gregorian")
            or clock.dimensions != ("Time",)
            or np.ma.is_masked(values)
            or not np.isfinite(values).all()
        ):
            raise ValueError
        return nc.num2date(
            values, getattr(clock, "units", ""), calendar=calendar,
            only_use_cftime_datetimes=False, only_use_python_datetimes=True,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("XTIME 需为有效公历时间，单位须含起算日期，且不得缺测") from exc


def scan(source, origin=None, spacing=None, check=None):
    """Read the catalog. A check callback may raise to cancel at I/O boundaries."""
    check = check or _no_check
    check()
    path = Path(source).expanduser().resolve(strict=True)
    if path.is_dir():
        files = []
        with os.scandir(path) as entries:
            for entry in entries:
                check()
                if (entry.name.startswith("wrfout") and not entry.name.endswith(_EXCLUDED_SUFFIXES)
                        and entry.is_file()):
                    files.append(Path(entry.path))
        files.sort()
    else:
        files = [path]
    check()
    if not files:
        raise ValueError("目录没有 wrfout，请选择包含文件的目录")
    domains = {}
    spacing = spacing or {}
    for p in files:
        check()
        with open_dataset(p) as d:
            check()
            gid = _number_attr(d, "GRID_ID")
            if "GRID_ID" not in d.ncattrs():
                match = _DOMAIN_FILENAME.match(p.name)
                gid = float(match[1]) if match else 1.0
            if gid is None or not gid.is_integer() or gid < 1:
                raise ValueError(f"{p.name} 的 GRID_ID 无效，需为正整数")
            name = f"d{int(gid):02d}"
            shape = tuple(len(d.dimensions[k]) for k in ("south_north", "west_east"))
            proj = int(getattr(d, "MAP_PROJ", 0))
            if proj == 6:
                raise ValueError("经纬度等角网格不能直接按米处理，请先转换至等距网格")

            native = {k: _number_attr(d, k) for k in ("DX", "DY")}

            def interval(k):
                v = float(spacing.get(k, native[k]) or 0)
                if not math.isfinite(v) or v <= 0:
                    raise ValueError(f"{p.name} 的 {k} 缺失或无效，需提供米制间距")
                return v

            dx, dy = interval("DX"), interval("DY")
            start = (
                origin
                or getattr(d, "START_DATE", None)
                or getattr(d, "SIMULATION_START_DATE", None)
            )
            base = date(start) if start else None
            sim = getattr(d, "SIMULATION_START_DATE", None)
            if "Times" not in d.variables and "XTIME" not in d.variables:
                raise ValueError(f"{p.name} 缺少 Times 及带日期单位的 XTIME")
            times = d["Times"] if "Times" in d.variables else d["XTIME"]
            labels = sum(1 << i for i, k in enumerate(("XLONG", "XLAT")) if k in d.variables)
            count = len(times)
            if not count:
                raise ValueError(f"{p.name} 没有输出记录")
            nz = len(d.dimensions["bottom_top"]) if "bottom_top" in d.dimensions else 0
            head = dict(
                domain=name,
                dx=dx,
                dy=dy,
                shape=shape,
                projection=proj,
                distance_basis="nominal_projected" if proj else "cartesian",
                nz=nz,
                origin=base.isoformat() if base else None,
                simulation_start=sim,
            )
            if name not in domains:
                domains[name] = dict(
                    **head,
                    records=[],
                    fields=set(d.variables),
                    label=path.stem + " · " + name,
                    source=str(path),
                    warnings=[],
                    grid_attributes={},
                    time_means=set(),
                )
            s = domains[name]
            for key, val in head.items():
                if s[key] != val:
                    raise ValueError(f"{name} 的 {key} 冲突，请分开导入各试验或显式指定起报时间")
            attrs = {k: v for k, v in native.items() if v is not None and v > 0}
            for key in _PROJECTION_PARAMETERS.get(proj, ()):
                value = _number_attr(d, key)
                if value is not None:
                    attrs[key] = value
            for key, minimum in (("PARENT_ID", 0), ("PARENT_GRID_RATIO", 1)):
                value = _number_attr(d, key)
                if value is not None and value.is_integer() and value >= minimum:
                    attrs[key] = int(value)
            if gid == 1 and attrs.get("PARENT_ID") == 1:
                attrs["PARENT_ID"] = 0
            # The position of a moving nest can vary by record. Only compare
            # stable projection parameters, native spacing and known ancestry.
            for key, value in attrs.items():
                known = s["grid_attributes"].setdefault(key, value)
                if not math.isclose(known, value, rel_tol=1e-7, abs_tol=1e-7):
                    raise ValueError(f"{name} 的 {key} 冲突，请分开导入各试验")
            if sim and base and date(sim) != base and not s["warnings"]:
                s["warnings"].append(f"起算时间 {base}，SIMULATION_START_DATE 为 {sim}")
            if times.name == "XTIME":
                note = "部分或全部记录缺 Times，使用带日期单位的 XTIME 解码实际时次"
                if note not in s["warnings"]:
                    s["warnings"].append(note)
            for field in ("U10", "V10", "PSFC", "SLP"):
                methods = getattr(d.variables.get(field), "cell_methods", "")
                if re.search(r"\btime\s*:\s*mean\b", methods, flags=re.I):
                    s["time_means"].add(field)
            s["fields"].intersection_update(d.variables)
            stat = p.stat()
            filename = str(p)
            for first in range(0, count, _TIME_BATCH):
                check()
                stamps = _stamps(times, first)
                for i, value in enumerate(stamps, first):
                    stamp = date(value)
                    s["records"].append(
                        dict(
                            path=filename,
                            coordinate_labels=labels,
                            i=i,
                            date=stamp.isoformat(),
                            elapsed=(stamp - base).total_seconds() if base else None,
                            size=stat.st_size,
                            mtime=stat.st_mtime_ns,
                        )
                    )
    for s in domains.values():
        check()
        means = sorted(s.pop("time_means"))
        if means:
            s["warnings"].append(
                f"{'、'.join(means)} 包含时间平均场。平均风分量合成的风速不能当作瞬时风速或风速的时间平均值"
            )
        attrs = s.pop("grid_attributes")
        s.update(
            parent_id=attrs.get("PARENT_ID"),
            parent_grid_ratio=attrs.get("PARENT_GRID_RATIO"),
            projection_parameters={
                key: attrs[key] for key in _PROJECTION_PARAMETERS.get(s["projection"], ())
                if key in attrs
            },
        )
        rs = s["records"]
        rs.sort(key=lambda r: r["date"])
        s["fields"] = sorted(s["fields"])
        for a, b in pairwise(rs):
            check()
            if a["date"] == b["date"]:
                raise ValueError(
                    f"重复时次 {a['date']}，请选择一个来源 {a['path']} [{a['i']}] / {b['path']} [{b['i']}]"
                )
        if s["projection"]:
            s["warnings"].append(
                "图轴、半径及差分使用投影网格标称 DX、DY，未按地图因子校正。"
                "地理路径和移速按经纬度计算"
            )
        if not s["origin"]:
            s["warnings"].append("缺少起报时间，仅支持实际日期，请补充起报时间")
        if not {"RUBLTEN", "RVBLTEN"} <= set(s["fields"]):
            s["warnings"].append("缺边界层倾向，五项和与五项残差不可用")
        s["pressure"] = (
            "SLP" if "SLP" in s["fields"] else ("derived" if FIELDS <= set(s["fields"]) else "PSFC")
        )
        if s["pressure"] == "PSFC":
            s["warnings"].append("用地面气压定位。地形起伏处需核对中心或提供 SLP")
    check()
    return list(domains.values())


def common(series, axis):
    sets = [{r[axis] for r in s["records"] if r[axis] is not None} for s in series]
    return sorted(set.intersection(*sets)) if sets else []


def gaps(s, cadence):
    rr = s["records"]
    return [
        i
        for i in range(1, len(rr))
        if cadence
        and (date(rr[i]["date"]) - date(rr[i - 1]["date"])).total_seconds() > cadence * 1.5
    ]


def recommend(series, radius_km, required=(), stamp=None, centers=None):
    options = []
    for i, s in enumerate(series):
        if not set(required) <= set(s["fields"]):
            continue
        if stamp and stamp not in {r["date"] for r in s["records"]}:
            continue
        ny, nx = s["shape"]
        coverage = (
            min((ny - 1) * s["dy"], (nx - 1) * s["dx"]) / 2000
            if centers is None
            else min(v["limit"] for v in centers[i])
        )
        if coverage >= radius_km:
            options.append((max(s["dx"], s["dy"]), i))
    return min(options)[1] if options else None


def get(d, key, i, units=None, region=None):
    if key not in d.variables:
        raise ValueError(f"缺少 {key}")
    v = d[key]
    unit = getattr(v, "units", "").strip().lower().replace(" ", "")
    if units is not None and unit not in units:
        raise ValueError(f"{key} 单位异常 {unit!r}")
    dims = v.dimensions
    if dims[0] != "Time" or dims[-2:] not in (
        ("south_north", "west_east"),
        ("south_north_stag", "west_east"),
        ("south_north", "west_east_stag"),
    ):
        raise ValueError(f"{key} 网格维度异常 {dims}")
    sl = [i] + [slice(None)] * (len(dims) - 1)
    if region:
        y0, y1, x0, x1 = region
        sl[-2:] = [
            slice(y0, y1 + int(dims[-2].endswith("_stag"))),
            slice(x0, x1 + int(dims[-1].endswith("_stag"))),
        ]
    return np.ma.filled(v[tuple(sl)].astype(float), np.nan)


def surface(s, idx, *, check=None, grid_labels=None):
    check = check or _no_check
    check()
    r = s["records"][idx]
    with open_dataset(r["path"]) as d:
        i = r["i"]

        def read(name, units=None):
            check()
            return get(d, name, i, units)

        speed = np.hypot(read("U10", WIND), read("V10", WIND))
        key = s["pressure"]
        if key == "derived":
            check()
            p = sea_level(d, i)
        else:
            p = read(key, {"pa", "hpa", "mb"})
            if d[key].units.lower().strip() == "pa":
                p /= 100
        if speed.shape != tuple(s["shape"]) or p.shape != speed.shape:
            raise ValueError("地面场维度不匹配")
        geo = None
        if s["projection"] != 0:
            geo = read("XLONG"), read("XLAT")
        elif grid_labels is not None:
            grid_labels.extend((read("XLONG"), read("XLAT")))
        check()
        return speed, p, geo


def choose_center(p, dx, dy, seed=None, radius=30000):
    valid = np.isfinite(p)
    if seed is not None:
        x, y = seed
        yy, xx = np.ogrid[: p.shape[0], : p.shape[1]]
        valid &= ((xx - x) * dx) ** 2 + ((yy - y) * dy) ** 2 <= radius**2
    if not valid.any():
        raise ValueError("搜索区无有效气压，请修订目标位置")
    y, x = np.unravel_index(np.argmin(np.where(valid, p, np.inf)), p.shape)
    return int(x), int(y)


def nearest(geo, lon, lat):
    if geo is None:
        raise ValueError("理想平面需使用格点坐标")
    lons, lats = geo
    dist = np.hypot(((lons - lon + 180) % 360 - 180) * np.cos(np.deg2rad(lat)), lats - lat)
    y, x = np.unravel_index(np.nanargmin(dist), dist.shape)
    return int(x), int(y)


def _grid_step(previous, current):
    """Register two ideal WRF grids by labels, never by geographic distance."""
    if not previous:
        return 0, 0
    if any(a.ndim != 2 or a.shape != previous[0].shape for a in (*previous, *current)):
        raise ValueError("理想移动网格坐标形状不一致")
    if all(np.array_equal(a, b) for a, b in zip(previous, current)):
        return 0, 0
    error = "理想移动网格无法核实整格平移，请缩短时段或使用固定网格"
    shifts = []
    for axis, (a, b) in enumerate(zip(previous, current)):
        # WRF may round interpolated labels slightly differently across nests.
        # Bound every discrepancy by 1% of one cell, including cross-axis drift.
        if axis:
            a, b = a.T, b.T
        center = a.shape[1] // 2
        line = a[a.shape[0] // 2]
        if center < 1 or not all(
            np.isfinite(v).all() and np.all(np.diff(v, axis=1) > 0) for v in (a, b)
        ):
            raise ValueError(error)
        step = float(np.median(np.diff(line)))
        tol = 0.01 * step
        if not np.all(np.abs(a - line) <= tol) or not np.all(np.abs(b - b[0]) <= tol):
            raise ValueError(error)
        offset = int(np.argmin(np.abs(line - b[b.shape[0] // 2, center]))) - center
        start, end = max(0, -offset), min(b.shape[1], a.shape[1] - offset)
        if end - start < 2 or not np.all(
            np.abs(a[:, start + offset : end + offset] - b[:, start:end]) <= tol
        ):
            raise ValueError(error)
        shifts.append(offset)
    return tuple(shifts)


def fixed_xy(point):
    """Cartesian indices relative to the first frame's origin."""
    ox, oy = point.get("grid_offset", (0, 0))
    return point["cx"] + ox, point["cy"] + oy


def track(s, seed=None, corrections=None, method="min", cancel=None, search_km=20):
    def check():
        if cancel is not None and cancel.is_set():
            raise ValueError("已取消")

    out = []
    dx, dy = s["dx"], s["dy"]
    ny, nx = s["shape"]
    register = False
    if not s.get("projection"):
        # Check the selected records, not the field intersection of the
        # entire source. A file outside the time window may lack a label.
        fallback = sum(1 << i for i, k in enumerate(("XLONG", "XLAT")) if k in s.get("fields", ()))
        labels = {r.get("coordinate_labels", fallback) for r in s["records"]}
        if labels - {0}:
            if labels != {3}:
                raise ValueError("理想网格坐标不完整，所选时段每条记录均需 XLONG 和 XLAT")
            register = True
    previous = None
    ox = oy = 0
    for j, r in enumerate(s["records"]):
        if register:
            current = []
            speed, p, geo = surface(s, j, check=check, grid_labels=current)
            sx, sy = _grid_step(previous, current)
            ox, oy = ox + sx, oy + sy
            previous = current
        else:
            speed, p, geo = surface(s, j) if cancel is None else surface(s, j, check=check)
        target = (corrections or {}).get(str(j))
        if target and target.get("date", r["date"]) != r["date"]:
            raise ValueError("修订时次与文件已不一致，请重新点选中心")
        if j == 0 and not target:
            target = seed
        dt = (date(r["date"]) - date(s["records"][0]["date"])).total_seconds()
        t = r["elapsed"] if r["elapsed"] is not None else dt
        guess = None
        reach = search_km * 1000
        if target:
            if "lon" in target:
                guess = nearest(geo, target["lon"], target["lat"])
            else:
                guess = (int(target["x"]), int(target["y"]))
            if not (0 <= guess[0] < nx and 0 <= guess[1] < ny):
                raise ValueError("目标超出网格范围")
        elif out:
            prev = out[-1]
            px, py = fixed_xy(prev)
            guess = nearest(geo, prev["lon"], prev["lat"]) if geo else (px - ox, py - oy)
            reach = max(2 * max(dx, dy), min(reach + 25 * (t - prev["t"]), 120000))
        if target and target.get("exact"):
            x, y = guess
        elif method == "pcc":
            if not math.isclose(dx, dy):
                raise ValueError("旧版 PCC 仅支持等距方格，请选择气压极小值定位")
            from .pcc import find_pressure_center

            y, x, _ = find_pressure_center(
                p,
                dx_km=dx / 1000,
                initial_yx=guess[::-1] if guess else None,
                search_radius_km=reach / 1000,
            )
            x, y = int(x), int(y)
        else:
            x, y = choose_center(p, dx, dy, guess, reach)
        limit = min(x * dx, (nx - 1 - x) * dx, y * dy, (ny - 1 - y) * dy) / 1000
        flag = ""
        if not np.isfinite(p[y, x]):
            raise ValueError("中心处气压缺测")
        if limit <= max(dx, dy) / 1000:
            flag = "中心接近边界，需核对"
        if guess and np.hypot((x - guess[0]) * dx, (y - guess[1]) * dy) > 0.9 * reach:
            flag = "位移接近搜索边界，请复核或修正"
        if not np.isfinite(speed).any():
            raise ValueError("10 m 风速全部缺测")
        point = dict(
            cx=x,
            cy=y,
            limit=limit,
            t=t,
            date=r["date"],
            vmax=float(np.nanmax(speed)),
            p=float(p[y, x]),
            flag=flag,
        )
        if register:
            point["grid_offset"] = [ox, oy]
        if geo:
            point.update(lon=float(geo[0][y, x]), lat=float(geo[1][y, x]))
            if (
                target
                and "lon" in target
                and abs(GEOD.inv(target["lon"], target["lat"], point["lon"], point["lat"])[2])
                > reach + 2 * max(dx, dy)
            ):
                raise ValueError("指定经纬度超出可搜索范围")
        if out:
            prev = out[-1]
            delta = t - prev["t"]
            if geo:
                jump = abs(GEOD.inv(prev["lon"], prev["lat"], point["lon"], point["lat"])[2])
            else:
                px, py = fixed_xy(prev)
                jump = np.hypot((x + ox - px) * dx, (y + oy - py) * dy)
            if jump > max(2 * max(dx, dy), 35 * delta):
                point["flag"] = f"中心跳变 {jump/1000:.1f} km / {delta:g} s，请核对目标"
        out.append(point)
    for j, point in enumerate(out):
        check()
        stencil = time_stencil(out, j)
        if not stencil:
            continue
        geographic = "lon" in point
        u, v = 0.0, 0.0
        for i, weight in stencil:
            if i == j:
                continue
            other = out[i]
            if geographic:
                # Express both displacements in the tangent plane at the target.
                az, _, distance = GEOD.inv(point["lon"], point["lat"], other["lon"], other["lat"])
                az = math.radians(az)
                delta_x, delta_y = distance * math.sin(az), distance * math.cos(az)
            else:
                x0, y0 = fixed_xy(point)
                x1, y1 = fixed_xy(other)
                delta_x, delta_y = (x1 - x0) * dx, (y1 - y0) * dy
            u += weight * delta_x
            v += weight * delta_y
        if geographic:
            if math.hypot(u, v) > 45 and not point["flag"]:
                point["flag"] = "地理移速异常，请确认目标是否出界"
            point["earth_motion"] = [u, v]
        else:
            point["motion"] = [u, v]
    check()
    return out


def volume(s, point, idx, level=0, radius=None, physics=True, *, check=None):
    check = check or _no_check
    check()
    r = s["records"][idx]
    ny, nx = s["shape"]
    x, y = point["cx"], point["cy"]
    if not 0 <= level < s["nz"]:
        raise ValueError("所选垂直层不可用")
    if radius:
        rx, ry = [int(math.ceil(radius * 1000 / s[k])) + 3 for k in ("dx", "dy")]
        y0, y1, x0, x1 = max(0, y - ry), min(ny, y + ry + 1), max(0, x - rx), min(nx, x + rx + 1)
    else:
        y0, y1, x0, x1 = 0, ny, 0, nx
    f = dict(point, level=level, cx=x - x0, cy=y - y0, dx=s["dx"], dy=s["dy"])
    with open_dataset(r["path"]) as d:

        def read(k, units=None):
            check()
            a = get(d, k, r["i"], units, (y0, y1, x0, x1))
            for axis, dim in enumerate(d[k].dimensions[1:]):
                if dim.endswith("_stag"):
                    a = (
                        np.take(a, range(a.shape[axis] - 1), axis=axis)
                        + np.take(a, range(1, a.shape[axis]), axis=axis)
                    ) * 0.5
            return a

        f["terrain"] = read("HGT", {"m"})
        f["z"] = (read("PH", {"m2s-2", "m^2s^-2"}) + read("PHB", {"m2s-2", "m^2s^-2"})) / 9.81 - f[
            "terrain"
        ]
        for k in ("U", "V", "W"):
            f[k.lower()] = read(k, WIND)
        if any(f[k].shape != (s["nz"], y1 - y0, x1 - x0) for k in ("u", "v", "w", "z")):
            raise ValueError("质量点形状不一致")
        if physics:
            if physics not in ("theta_anomaly", "shear"):
                f["f"] = read("F", {"s-1", "1/s", "s^-1"})
            f["p"] = read("P", {"pa"}) + read("PB", {"pa"})
            # Match the dry Poisson exponent in WRF's sea-level pressure reduction.
            f["poisson_exponent"] = 2 / 7
            f["temp"] = (read("T", {"k"}) + 300) * (f["p"] / 100000) ** f["poisson_exponent"]
            if physics not in ("theta_anomaly", "shear"):
                f["qv"] = read("QVAPOR", {"kgkg-1", "kg/kg", "kgkg^-1"})
            if physics not in ("theta_anomaly", "shear") and {"RUBLTEN", "RVBLTEN"} <= set(
                s["fields"]
            ):
                for k in ("U", "V"):
                    f["pbl_" + k.lower()] = read("R" + k + "BLTEN", {"ms-2", "m/s2", "ms^-2"})
        if "earth_motion" in point and physics and physics not in ("theta_anomaly", "shear"):
            u, v = point["earth_motion"]
            if "COSALPHA" in s["fields"] and "SINALPHA" in s["fields"]:
                c, sn = [read(k)[y - y0, x - x0] for k in ("COSALPHA", "SINALPHA")]
                if not np.isfinite([c, sn]).all() or abs(c * c + sn * sn - 1) > 1e-5:
                    raise ValueError("中心风向旋转角 COSALPHA、SINALPHA 缺测或未归一化")
                f["motion"] = (c * u + sn * v, -sn * u + c * v)
            else:
                raise ValueError("真实个例缺少风向旋转角，不能计算风暴相对诊断")
    check()
    return f
