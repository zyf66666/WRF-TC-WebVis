"""Offline numerical comparison on selected WRF records, independent of archive verification."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import netCDF4 as nc
import numpy as np

from wrf_processing_v3 import data
from wrf_processing_v3.sea_level import FIELDS, sea_level


LIMIT = dict(
    p_pa=0.01,
    u_ms=1e-5,
    v_ms=1e-5,
    z_agl_m=0.001,
    tk_k=5e-5,
    slp_hpa=1e-4,
    uvmet10_ms=1e-4,
    rotation_norm=1e-5,
)
YAGI = re.compile(r"wrfout_d03_(\d{4}-\d\d-\d\d_\d\d_\d\d_\d\d)_(THOM|WDM6)(?:\.nc)?")
NEEDED = FIELDS | {"XTIME", "HGT", "U", "V", "W", "F"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def compare(name, actual, reference):
    """Maximum absolute error in native units. Keep comparison temporaries plane-sized."""
    require(np.shape(actual) == np.shape(reference), f"{name} shape mismatch")
    error = 0.0
    for a, b in zip(np.atleast_2d(actual), np.atleast_2d(reference)):
        a, b = (np.ma.asarray(x, dtype=float).filled(np.nan) for x in (a, b))
        require(np.isfinite(a).all() and np.isfinite(b).all(), f"{name} missing or invalid samples")
        error = max(error, float(np.max(np.abs(a - b))))
    require(error <= LIMIT[name], f"{name} maximum error {error:.10g} exceeds {LIMIT[name]:g}")
    return error


def times(d, path, seen):
    """Match the native text clock, elapsed minutes and, for Yagi, the filename."""
    stamps = [data.date(x) for x in nc.chartostring(d["Times"][:])]
    require(stamps and stamps == sorted(set(stamps)), "Times must increase strictly")
    match = YAGI.fullmatch(path.name)
    if match:
        expected = datetime.strptime(match[1], "%Y-%m-%d_%H_%M_%S")
        require(stamps == [expected], "Times does not match Yagi filename")
        group = match[2]
        require(
            path.parent.name not in ("THOM", "WDM6") or path.parent.name == group,
            "Yagi directory and filename disagree",
        )
    else:
        group = path.stem if path.name.startswith("wrfout_demo_") else path.parent.name
    start = getattr(d, "START_DATE", None) or getattr(d, "SIMULATION_START_DATE", None)
    require(start, "Need START_DATE or SIMULATION_START_DATE to check the model clock")
    origin = data.date(start)
    if "XTIME" in d.variables:
        clock = d["XTIME"]
        units = getattr(clock, "units", "minutes")
        source = re.fullmatch(r"minutes?(?: since (.+))?", units.strip(), re.I)
        require(source is not None, f"Unknown XTIME unit {units!r}")
        base = data.date(source[1]) if source[1] else origin
        values = np.ma.asarray(clock[:], dtype=float).filled(np.nan)
        require(values.shape == (len(stamps),) and np.isfinite(values).all(), "Invalid XTIME")
        for stamp, value in zip(stamps, values):
            expected = base + timedelta(minutes=float(value))
            require(abs((stamp - expected).total_seconds()) <= 0.01, "XTIME disagrees with Times")
    keys = {(group, getattr(d, "GRID_ID", 1), t) for t in stamps}
    require(not seen.intersection(keys), "Duplicate scheme, domain and Times record")
    seen.update(keys)
    return stamps


def center(series, idx, item):
    speed, p, geo = data.surface(series, idx)
    x, y = data.choose_center(p, series["dx"], series["dy"])
    ny, nx = p.shape
    limit = (
        min(
            x * series["dx"],
            (nx - 1 - x) * series["dx"],
            y * series["dy"],
            (ny - 1 - y) * series["dy"],
        )
        / 1000
    )
    require(limit > 0 and np.isfinite(speed[y, x]), "Pressure centre on edge or missing wind")
    pt = dict(x=x, y=y, limit_km=limit, pressure_hpa=float(p[y, x]), source=series["pressure"])
    if geo is not None:
        lon, lat = [float(a[y, x]) for a in geo]
        require(np.isfinite(lon) and -90 <= lat <= 90, "Invalid centre location")
        pt.update(lon=lon, lat=lat)
    item["center"] = pt
    return p


def rotation(d, idx, wrf, errors):
    c, s = [data.get(d, k, idx) for k in ("COSALPHA", "SINALPHA")]
    errors["rotation_norm"] = compare("rotation_norm", c * c + s * s, np.ones_like(c))
    u, v = [data.get(d, k, idx, data.WIND) for k in ("U10", "V10")]
    actual = np.stack([c * u - s * v, s * u + c * v])
    errors["uvmet10_ms"] = compare(
        "uvmet10_ms", actual, wrf.getvar(d, "uvmet10", timeidx=idx, meta=False)
    )


def reference(d, idx, series, item, pressure, wrf):
    """Use full fields, hold only one model volume and one reference product at a time."""
    errors = item["max_abs"] = {}
    if series["projection"]:
        rotation(d, idx, wrf, errors)
    derived = pressure if series["pressure"] == "derived" else sea_level(d, idx)
    slp = wrf.getvar(d, "slp", timeidx=idx, units="hPa", meta=False)
    errors["slp_hpa"] = compare("slp_hpa", derived, slp)
    y, x = np.unravel_index(np.argmin(slp), slp.shape)
    item["reference_min_slp"] = dict(x=int(x), y=int(y), value_hpa=float(slp[y, x]))
    if series["pressure"] == "derived":
        pt = item["center"]
        # Two nearly tied minima can exchange order under native float32 rounding.
        deficit = float(slp[pt["y"], pt["x"]] - slp[y, x])
        require(deficit <= 2 * LIMIT["slp_hpa"], "Selected centre misses the reference SLP minimum")
        pt["reference_deficit_hpa"] = deficit
    point = dict(cx=item["center"]["x"], cy=item["center"]["y"])
    f = data.volume(series, point, idx)
    item["shape_zyx"] = list(f["p"].shape)
    p = wrf.getvar(d, "p", timeidx=idx, units="Pa", meta=False)
    errors["p_pa"] = compare("p_pa", f.pop("p"), p)
    theta = d["T"][idx] + wrf.Constants.T_BASE
    errors["tk_k"] = compare("tk_k", f.pop("temp"), wrf.tk(p, theta, meta=False))
    del p, theta
    for key, axis in (("u", -1), ("v", -2)):
        label = key + "_ms"
        errors[label] = compare(
            label, f.pop(key), wrf.destagger(d[key.upper()][idx], axis, meta=False)
        )
    # Match the reader's input precision before adding geopotentials. Native
    # float32 PH+PHB alone can round by more than 1 mm at the model top.
    cache = {k: d[k][idx].astype(float) for k in ("PH", "PHB")}
    height = wrf.getvar(d, "height_agl", timeidx=idx, units="m", cache=cache, meta=False)
    errors["z_agl_m"] = compare("z_agl_m", f["z"], height)


def check_file(path, info, report, seen):
    require(
        path.is_file() and path.suffix not in {".header", ".part", ".tmp"}, "Not a completed file"
    )
    with nc.Dataset(path, "r") as d:
        if d.data_model.startswith("NETCDF3"):
            size = sum(v.size * v.dtype.itemsize for v in d.variables.values())
            require(path.stat().st_size >= size, "Truncated NetCDF3 data")
        stamps = times(d, path, seen)
        missing = NEEDED - set(d.variables)
        if getattr(d, "MAP_PROJ", 0):
            missing |= {"COSALPHA", "SINALPHA", "XLAT", "XLONG"} - set(d.variables)
        info["missing"] = sorted(missing)
        info["format"] = d.data_model
        (series,) = data.scan(path)
        if not missing:
            import wrf

            report["wrf_python"] = wrf.__version__
        for idx, stamp in enumerate(stamps):
            item = {
                "time": stamp.isoformat(),
                "elapsed_s": series["records"][idx]["elapsed"],
                "xtime_min": float(d["XTIME"][idx]) if "XTIME" in d.variables else None,
            }
            info["records"].append(item)
            require(series["records"][idx]["date"] == item["time"], "Record index mismatch")
            pressure = center(series, idx, item)
            if not missing:
                reference(d, idx, series, item, pressure, wrf)
                for name, value in item["max_abs"].items():
                    prior = report["max_abs"].get(name, 0.0)
                    report["max_abs"][name] = max(value, prior)
    info["status"] = "partial" if missing else "passed"


def files(args, tmp):
    if args.demo:
        return data.demo(tmp)
    if args.file:
        return args.file
    folders = [args.root, args.root / "THOM", args.root / "WDM6"]
    return sorted(
        p
        for folder in folders
        for p in folder.glob("wrfout*")
        if p.is_file() and p.suffix in {"", ".nc", ".nc4"}
    )


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    choice = cli.add_mutually_exclusive_group(required=True)
    choice.add_argument(
        "--file", type=Path, action="extend", nargs="+", help="One or more WRF files"
    )
    choice.add_argument(
        "--root", type=Path, help="Directory with wrfout files or THOM/WDM6 folders"
    )
    choice.add_argument("--demo", action="store_true", help="Check temporary teaching data only")
    cli.add_argument("--output", type=Path, required=True, help="Destination JSON report")
    args = cli.parse_args(argv)
    if args.output.suffix.lower() != ".json":
        cli.error("--output must name a JSON file")
    report = dict(
        status="failed",
        scope="selected records only",
        archive_verified=False,
        demo=args.demo,
        numpy=np.__version__,
        netcdf4=nc.__version__,
        absolute_limits=LIMIT,
        files=[],
        max_abs={},
    )
    with TemporaryDirectory() as tmp:
        paths = files(args, tmp)
        if args.output.resolve() in {p.resolve() for p in paths}:
            cli.error("The report destination must differ from the inputs")
        if not paths:
            report["error"] = "No wrfout files found"
        elif len({p.resolve() for p in paths}) != len(paths):
            report["error"] = "Duplicate input files"
        else:
            seen = set()
            for path in paths:
                info = dict(name=path.name, status="failed", records=[])
                report["files"].append(info)
                try:
                    check_file(path, info, report, seen)
                except Exception as exc:
                    info["error"] = f"{type(exc).__name__}: {exc}"
                print(path.name, info["status"], info.get("error", ""), flush=True)
            statuses = {item["status"] for item in report["files"]}
            report["status"] = (
                "failed"
                if "failed" in statuses
                else "partial" if "partial" in statuses else "passed"
            )
    report["compared_records"] = sum(
        1 for f in report["files"] for row in f["records"] if "z_agl_m" in row.get("max_abs", {})
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    return {"passed": 0, "failed": 1, "partial": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
