"""Audit real WRF nested surface plots against their native NetCDF records.

Use one directory of wrfout* files containing two to six connected Lambert,
polar stereographic or Mercator WRF domains in the installed WebVis Python
environment. Reduced inputs must preserve the native clock, grid attributes,
XLONG, XLAT, U10, V10 and SLP or PSFC. The JSON omits input names and paths.
Optional local plot manifests include the original input paths.
"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from matplotlib.path import Path as Polygon
import netCDF4 as nc
import numpy as np
from pyproj import Geod

from wrf_processing_v3 import data
from wrf_processing_v3.netcdf import open_dataset
from wrf_webvis.app.services.analysis import perform


PROJECTION = {1: ("TRUELAT1", "TRUELAT2", "STAND_LON"), 2: ("TRUELAT1", "STAND_LON"), 3: ("TRUELAT1",)}
GEOD = Geod(ellps="WGS84")
REQUIRED = {"XLONG", "XLAT", "U10", "V10"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def date(value):
    stamp = datetime.fromisoformat(str(value).strip().replace("_", "T"))
    require(stamp.tzinfo is None, "Use WRF model date/time without a time zone")
    return stamp.isoformat()


def raw_times(ds):
    if "Times" in ds.variables:
        return [date(value) for value in nc.chartostring(ds["Times"][:])]
    clock = ds["XTIME"]
    require(not np.ma.getmaskarray(clock[:]).any(), "Native XTIME contains missing times")
    return [date(value) for value in nc.num2date(
        clock[:], clock.units, getattr(clock, "calendar", "standard"),
        only_use_cftime_datetimes=False, only_use_python_datetimes=True,
    )]


def native_grid(ds):
    projection = int(ds.MAP_PROJ)
    require(projection in PROJECTION, "Use Lambert, polar stereographic or Mercator projected WRF grids")
    parent = getattr(ds, "PARENT_ID", None)
    return {
        "dx": float(ds.DX), "dy": float(ds.DY), "projection": projection,
        "shape": [len(ds.dimensions[k]) for k in ("south_north", "west_east")],
        "parent_id": 0 if ds.GRID_ID == 1 and parent == 1 else (int(parent) if parent is not None else None),
        "parent_grid_ratio": int(ds.PARENT_GRID_RATIO) if "PARENT_GRID_RATIO" in ds.ncattrs() else None,
        "projection_parameters": {k: float(ds.getncattr(k)) for k in PROJECTION[projection] if k in ds.ncattrs()},
    }


def audit_catalog(groups, start, end):
    """Read each raw header and verify that catalogue records preserve file indices."""
    records = {}
    for domain, group in groups.items():
        require(REQUIRED <= set(group["fields"]), f"{domain} needs native XLONG, XLAT, U10 and V10")
        native = []
        for file in sorted({r["path"] for r in group["records"]}):
            with open_dataset(Path(file)) as ds:
                require(domain == f"d{int(ds.GRID_ID):02d}", f"{domain} catalogue does not match native GRID_ID")
                for key, value in native_grid(ds).items():
                    if key == "projection_parameters":
                        require(all(np.isclose(v, group[key][k], rtol=1e-7, atol=1e-7) for k, v in value.items()),
                                f"{domain} projection parameters differ from the native header")
                    elif value is not None:
                        expected = list(group[key]) if key == "shape" else group[key]
                        require(value == expected, f"{domain} {key} differs from the native header")
                native.extend((stamp, file, i) for i, stamp in enumerate(raw_times(ds)))
        catalog = [(r["date"], r["path"], r["i"]) for r in group["records"]]
        require(sorted(native) == catalog, f"{domain} catalogue has different native times or indices")
        records[domain] = [r for r in group["records"] if (not start or r["date"] >= start) and (not end or r["date"] <= end)]
        require(records[domain], f"{domain} has no native output in the requested window")
    return records


def nesting(groups):
    links, roots = [], []
    for child, fine in groups.items():
        parent = f"d{fine['parent_id']:02d}" if fine["parent_id"] else None
        if parent not in groups:
            roots.append(child)
            continue
        coarse = groups[parent]
        require(parent != child and coarse["projection"] == fine["projection"], f"{child} invalid parent or projection")
        params = coarse["projection_parameters"].keys() & fine["projection_parameters"].keys()
        require(all(np.isclose(coarse["projection_parameters"][k], fine["projection_parameters"][k], rtol=1e-7, atol=1e-7)
                    for k in params), f"{child} has different fixed projection parameters from {parent}")
        ratio = round(coarse["dx"] / fine["dx"])
        require(ratio > 1 and all(np.isclose(coarse[k], ratio * fine[k], rtol=1e-5) for k in ("dx", "dy")),
                f"{child} and {parent} do not have a consistent integer DX/DY ratio")
        declared = fine["parent_grid_ratio"]
        require(declared is None or declared == ratio, f"{child} PARENT_GRID_RATIO disagrees with native DX/DY")
        links.append(dict(parent=parent, child=child, ratio=ratio, native_ratio=declared))
    require(len(roots) == 1, "Select a connected set of nested domains with native PARENT_ID links")
    return links


def selections(groups, records, directory, args):
    inputs = {domain: dict(path=str(directory), domain=domain, start=args.start, end=args.end) for domain in groups}
    for domain, longitude, latitude in args.seed:
        require(domain in inputs and "seed" not in inputs[domain], "Use one seed per selected domain")
        lon, lat = float(longitude), float(latitude)
        require(np.isfinite([lon, lat]).all() and abs(lon) <= 360 and abs(lat) <= 90, "Invalid seed longitude or latitude")
        inputs[domain]["seed"] = dict(lon=lon, lat=lat)
    locked = set()
    fixes = [(domain, date(stamp), x, y) for domain, stamp, x, y in args.center]
    for domain, x, y in args.lock_center:
        require(domain in records and domain not in locked, "Use one lock per selected domain")
        require("seed" not in inputs[domain] and all(fix[0] != domain for fix in fixes),
                "Use either a centre lock or seed/date-specific corrections for a domain")
        locked.add(domain)
        fixes.extend((domain, r["date"], x, y) for r in records[domain])
    for domain, stamp, x, y in fixes:
        require(domain in groups, "Centre correction requires a selected domain")
        index = next((i for i, r in enumerate(records[domain]) if r["date"] == stamp), None)
        require(index is not None, f"{domain} centre correction date is outside its native outputs in the selected window")
        x, y = int(x), int(y)
        ny, nx = groups[domain]["shape"]
        require(0 <= x < nx and 0 <= y < ny, f"{domain} centre correction is outside the mass grid")
        corrections = inputs[domain].setdefault("corrections", {})
        require(str(index) not in corrections, f"{domain} has duplicate centre corrections at one date")
        corrections[str(index)] = dict(x=x, y=y, date=stamp, exact=True)
    return list(inputs.values())


def render(home, request):
    result = perform(home, request)
    if result["status"] == "confirm":
        raise ValueError(f"Requested radius exceeds the complete-circle limit of {result['limit']:g} km. Select an explicit smaller radius.")
    folder = home / result["id"]
    with (folder / "figure.png").open("rb") as image:
        require(image.read(8) == b"\x89PNG\r\n\x1a\n", "Expected a rendered PNG")
    with np.load(folder / "values.npz", allow_pickle=False) as values:
        return result, dict(values)


def compare(actual, reference, label, tolerance=1e-10):
    actual, reference = np.asarray(actual), np.asarray(reference)
    require(actual.shape == reference.shape, f"{label} shape mismatch")
    valid = np.isfinite(reference)
    require(np.array_equal(np.isfinite(actual), valid) and not (np.isinf(actual).any() or np.isinf(reference).any()),
            f"{label} missing-value mask or infinite value mismatch")
    require(np.any(valid), f"{label} has no finite samples")
    error = float(np.max(np.abs(actual[valid] - reference[valid])))
    require(error <= tolerance, f"{label} maximum absolute error {error:g} exceeds {tolerance:g}")
    return error


def plane(ds, field, index):
    variable = ds[field]
    require(variable.dimensions == ("Time", "south_north", "west_east"), f"{field} is not a native mass-grid field")
    return np.ma.asarray(variable[index], dtype=float).filled(np.nan)


def boundary(field):
    return np.concatenate((field[0, :-1], field[:-1, -1], field[-1, :0:-1], field[:0:-1, 0]))


def validate_domain(i, records, outputs, stamp, radius):
    (map_meta, fmap), (track_meta, route), (time_meta, series) = outputs
    spot, track, intensity = (meta["sources"][i] for meta in (map_meta, track_meta, time_meta))
    domain = spot["domain"]
    dates = [record["date"] for record in records]
    for source in (spot, track, intensity):
        require(source["domain"] == domain and [r["date"] for r in source["records"]] == dates,
                f"{domain} plot changed native acquisition dates")
        require(source["track"] == track["track"], f"{domain} plots disagree about selected centres")
    index = dates.index(stamp)
    require(spot["index"] == index and map_meta["stamp"] == stamp, f"{domain} map uses a different native date")
    require(map_meta["actual"] == radius and map_meta["scope"]["storage"] == "full_domain",
            "Expected full-domain NPZ data and the requested display radius")
    xy, maxima, pressure_errors = [], [], []
    basis = spot["pressure"]
    for j, (record, point) in enumerate(zip(records, track["track"], strict=True)):
        x, y, k = point["cx"], point["cy"], record["i"]
        require(point["date"] == record["date"], f"{domain} centre time changed")
        with open_dataset(Path(record["path"])) as ds:
            u, v = (plane(ds, name, k) for name in ("U10", "V10"))
            speed = np.hypot(u, v)
            maxima.append(float(np.nanmax(speed)))
            require(np.isfinite(maxima[-1]), f"{domain} has no finite native 10 m wind")
            geo = [float(ds[key][k, y, x]) for key in ("XLONG", "XLAT")]
            require(np.isfinite(geo).all() and abs(geo[0]) <= 360 and abs(geo[1]) <= 90,
                    f"{domain} has invalid centre coordinates")
            xy.append(geo)
            if basis in {"PSFC", "SLP"}:
                p = float(ds[basis][k, y, x])
                if ds[basis].units.strip().lower() == "pa":
                    p /= 100
                pressure_errors.append(compare(point["p"], p, f"{domain} native centre pressure"))
            if j == index:
                error = compare(fmap[f"field_{i}"], speed, f"{domain} native wind speed map")
                ax = (np.arange(speed.shape[1]) - x) * spot["dx"] / 1000
                ay = (np.arange(speed.shape[0]) - y) * spot["dy"] / 1000
                compare(fmap[f"x_{i}"], ax, f"{domain} map x coordinates")
                compare(fmap[f"y_{i}"], ay, f"{domain} map y coordinates")
                window = speed[np.ix_(abs(ay) <= radius, abs(ax) <= radius)]
                scope = map_meta["scope"]["arrays"][f"field_{i}"]["window"]
                require(scope["shape"] == list(window.shape) and scope["finite"] == np.isfinite(window).sum(),
                        f"{domain} map window sample count mismatch")
                edges = np.column_stack([boundary(plane(ds, key, k)) for key in ("XLONG", "XLAT")])
                require(np.isfinite(edges).all(), f"{domain} has missing boundary coordinates")
                center = dict(x=x, y=y, lon=geo[0], lat=geo[1])
                wind = dict(shape=list(speed.shape), window_shape=list(window.shape), max_abs_error_m_s=error,
                            finite_points=int(np.isfinite(speed).sum()), center_wind_m_s=float(speed[y, x]) if np.isfinite(speed[y, x]) else None)
    lon, lat = np.array(xy).T
    compare(np.array([[p["lon"], p["lat"]] for p in track["track"]]), xy, f"{domain} native centre locations")
    route_lon = route[f"x_{i}"]
    require(np.all(np.abs(np.diff(route_lon)) <= 180), f"{domain} path does not unwrap longitude")
    lon_error = compare((route_lon - lon + 180) % 360 - 180, np.zeros_like(lon), f"{domain} path longitude")
    lat_error = compare(route[f"y_{i}"], lat, f"{domain} path latitude")
    seconds = np.asarray(dates, dtype="datetime64[us]").astype(np.int64) / 1e6
    clock_error = compare(series[f"x_{i}"] * 86400, seconds, f"{domain} time series clock (s)", tolerance=1e-5)
    speed_error = compare(series[f"y_{i}"], maxima, f"{domain} native maximum 10 m winds")
    compare([p["vmax"] for p in track["track"]], maxima, f"{domain} manifest maximum 10 m winds")
    peak = int(np.argmax(maxima))
    return dict(
        center=center, map=wind,
        path=dict(max_abs_error_deg=max(lon_error, lat_error), flagged_dates=[p["date"] for p in track["track"] if p["flag"]]),
        series=dict(records=len(dates), first_date=dates[0], last_date=dates[-1], max_wind_m_s=maxima[peak],
                    max_wind_date=dates[peak], max_abs_error_m_s=speed_error, max_clock_error_s=clock_error),
        pressure=dict(basis=basis, max_abs_error_hpa=max(pressure_errors) if pressure_errors else None,
                      independent_native_field=bool(pressure_errors), center_hpa=spot["track"][index]["p"]),
    ), edges


def check(args, directory, home):
    available = {s["domain"]: s for s in data.scan(directory)}
    domain_ids = args.domain or sorted(available)
    require(2 <= len(domain_ids) <= 6 and len(domain_ids) == len(set(domain_ids)) and set(domain_ids) <= available.keys(),
            "Choose two to six distinct available domains")
    groups = {domain: available[domain] for domain in domain_ids}
    records = audit_catalog(groups, args.start, args.end)
    links = nesting(groups)
    common = sorted(set.intersection(*({r["date"] for r in recs} for recs in records.values())))
    require(common, "No common output date in the selected window")
    stamp = args.date or common[0]
    require(stamp in common, "Select a common output date from the native records")
    inputs = selections(groups, records, directory, args)
    request = dict(inputs=inputs, axis="date", radius=args.radius, field="speed10")
    outputs = [render(home, dict(request, kind="horizontal", time=stamp)),
               render(home, dict(request, kind="track")), render(home, dict(request, kind="time_series"))]
    report, boundaries = {}, {}
    for i, (domain, group) in enumerate(groups.items()):
        item, boundaries[domain] = validate_domain(i, records[domain], outputs, stamp, args.radius)
        report[domain] = dict(item, dx_m=group["dx"], dy_m=group["dy"], map_proj=group["projection"],
                              parent_id=group["parent_id"], projection_parameters=group["projection_parameters"])
    for link in links:
        parent, child = link["parent"], link["child"]
        lon, lat = (report[child]["center"][k] for k in ("lon", "lat"))
        ring = boundaries[parent] - [lon, lat]
        ring[:, 0] = (ring[:, 0] + 180) % 360 - 180
        require(Polygon(ring).contains_point((0, 0)), f"{child} map centre lies outside the native {parent} perimeter")
        other = report[parent]["center"]
        link["map_center_separation_km"] = float(GEOD.inv(lon, lat, other["lon"], other["lat"])[2] / 1000)
    return dict(schema=1, version=outputs[0][0]["version"], build_id=outputs[0][0]["build_id"],
                radius_km=args.radius, distance_basis="nominal projected DX/DY", map_date=stamp,
                window=[args.start, args.end], common_dates=len(common), common_date_range=[common[0], common[-1]],
                center_controls=dict(seed=args.seed, center=args.center, lock_center=args.lock_center),
                domains=report, nesting=links)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--domain", action="append", default=[], help="repeat to select a connected subset")
    parser.add_argument("--date", type=date, help="common map date (default: first in window)")
    parser.add_argument("--start", type=date, help="inclusive first native model date")
    parser.add_argument("--end", type=date, help="inclusive last native model date")
    parser.add_argument("--radius", type=float, default=100, metavar="KM")
    parser.add_argument("--seed", nargs=3, action="append", default=[], metavar=("DOMAIN", "LON", "LAT"))
    parser.add_argument("--center", nargs=4, action="append", default=[], metavar=("DOMAIN", "DATE", "X", "Y"),
                        help="force a centre at one native date using zero-based mass-grid indices")
    parser.add_argument("--lock-center", nargs=3, action="append", default=[], metavar=("DOMAIN", "X", "Y"),
                        help="force the same local mass-grid indices at each date in the selected domain")
    parser.add_argument("--artifacts", type=Path, help="new or empty local directory for PNG/NPZ/manifests with private paths")
    parser.add_argument("--report", type=Path, help="write public JSON to a new file instead of stdout")
    args = parser.parse_args(argv)
    try:
        directory = args.directory.expanduser().resolve(strict=True)
        require(directory.is_dir(), "Supply a directory containing only the WRF experiment to audit")
        require(np.isfinite(args.radius) and 0 < args.radius < 100000, "Invalid radius in km")
        require(not args.start or not args.end or args.start <= args.end, "Start date must not follow end date")
        target = args.report.expanduser().resolve() if args.report else None
        require(target is None or (not target.exists() and not target.is_relative_to(directory)),
                "Choose a new report file outside the input directory")
        home = args.artifacts.expanduser().resolve() if args.artifacts else None
        if home is not None:
            require(not home.is_relative_to(directory), "Keep plot artifacts outside the input directory")
            require(not home.exists() or (home.is_dir() and not any(home.iterdir())), "Choose a new or empty artifact directory")
        with nullcontext(home) if home is not None else TemporaryDirectory() as output:
            text = json.dumps(check(args, directory, Path(output)), ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if target is None:
            print(text, end="")
        else:
            with target.open("x", encoding="utf-8") as file:
                file.write(text)
    except (OSError, ValueError, KeyError, AttributeError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
