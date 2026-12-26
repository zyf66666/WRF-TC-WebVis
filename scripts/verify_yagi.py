"""Offline acceptance for the two Yagi WRF simulations. See docs/verify-yagi.md."""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch
from zipfile import ZipFile

import netCDF4 as nc
import numpy as np
from PIL import Image

from wrf_processing_v3 import data
from wrf_webvis.app.services import analysis, yagi
from wrf_webvis.app.storage import board

SCHEMES = ("THOM", "WDM6")
SURFACE = {"Times", "U10", "V10", "XLONG", "XLAT", "PSFC", "HGT"}
VOLUME = {"U", "V", "W", "PH", "PHB", "P", "PB", "T", "QVAPOR"}
PHYSICS = {"F", "SINALPHA", "COSALPHA"}
PBL = {"RUBLTEN", "RVBLTEN"}
SECTIONS = (
    "time_radius",
    "radius_height",
    "time_height",
    "time_azimuth",
    "height_azimuth",
)
HEIGHTS = [250.0, 500.0, 1000.0, 1500.0, 2000.0, 3000.0]
ORIGIN = "2024-09-04T00:00:00"


def require(value, message):
    if not value:
        raise ValueError(message)


def compare(a, b, label, atol=1e-7):
    a, b = np.asarray(a), np.asarray(b)
    require(a.shape == b.shape and np.isfinite(a).any(), label + " shape or support")
    require(
        np.allclose(a, b, atol=atol, rtol=1e-7, equal_nan=True), label + " mismatch"
    )


def inventory(root, partial, report, save):
    catalog = {r["name"]: r for r in yagi.select_files()}
    require(len(catalog) == 47, "Expected a 47-file manifest")
    files = {}
    directories = [root / scheme for scheme in SCHEMES]
    if partial and not any(folder.is_dir() for folder in directories):
        directories = [root]
    for folder in directories:
        if not folder.exists():
            continue
        for path in sorted(folder.glob("wrfout*")) if folder.is_dir() else [folder]:
            if not path.is_file() or path.suffix in {".header", ".part", ".tmp"}:
                continue
            name = path.name.removesuffix(".nc") if partial else path.name
            require(
                name in catalog and name not in files,
                "Unexpected or duplicate wrfout file",
            )
            if folder != root:
                require(
                    catalog[name]["scheme"] == folder.name, "Wrong scheme directory"
                )
            files[name] = path
    report["missing"] = sorted(set(catalog) - {p.name for p in files.values()})
    if not partial:
        require(not report["missing"], "Incomplete official input set")
    groups = {}
    for name in sorted(files):
        row, path = catalog[name], files[name]
        info = dict(name=path.name, bytes=path.stat().st_size, verified=False)
        report["files"].append(info)
        if path.name == name:
            require(info["bytes"] == row["size"], name + " size mismatch")
            digest = hashlib.md5(usedforsecurity=False)
            with path.open("rb") as source:
                for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    digest.update(block)
            info["checksum"] = "md5:" + digest.hexdigest()
            require(info["checksum"] == row["checksum"], name + " MD5 mismatch")
            info["verified"] = True
            report["verified_originals"] += 1
        groups.setdefault(row["scheme"], []).append((path, row, info))
        save()
    return groups


def inspect_file(path, row, info):
    with nc.Dataset(path) as d:
        names = set(d.variables)
        require(SURFACE <= names, "Missing surface fields")
        stamps = [data.date(t).isoformat() for t in nc.chartostring(d["Times"][:])]
        require(stamps == [row["time"]], path.name + " Times does not match filename")
        info["time"] = stamps[0]
        dims = {k: len(v) for k, v in d.dimensions.items()}
        require(d.GRID_ID == 3 and d.MAP_PROJ == 1, "Expected Lambert d03")
        require(d.DX == 1000 and d.DY == 1000, "Unexpected Yagi spacing")
        require(
            all(
                data.date(getattr(d, k)).isoformat() == ORIGIN
                for k in ("START_DATE", "SIMULATION_START_DATE")
            ),
            "Unexpected model origin",
        )
        if info["verified"] or "MP_PHYSICS" in d.ncattrs():
            mp = getattr(d, "MP_PHYSICS", None)
            require(
                mp == {"THOM": 8, "WDM6": 16}[row["scheme"]],
                "MP_PHYSICS does not match experiment",
            )
            info["mp_physics"] = int(mp)
        if info["verified"] or "XTIME" in names:
            require("XTIME" in names, "Missing XTIME")
            minutes = d["XTIME"]
            require(
                minutes.shape == (1,)
                and getattr(minutes, "units", "")
                == "minutes since 2024-09-04 00:00:00",
                "Unexpected XTIME metadata",
            )
            expected = (data.date(stamps[0]) - data.date(ORIGIN)).total_seconds() / 60
            require(float(minutes[0]) == expected, "XTIME disagrees with Times")
            info["xtime_minutes"] = expected
        info["missing_3d"] = sorted((VOLUME | PHYSICS) - names)
        info["missing_pbl"] = sorted(PBL - names)
        if info["verified"]:
            require(not info["missing_3d"], "Missing native 3-D fields")
            for key, n in dict(
                bottom_top=50,
                bottom_top_stag=51,
                south_north=426,
                south_north_stag=427,
                west_east=471,
                west_east_stag=472,
            ).items():
                require(dims.get(key) == n, "Wrong dimension " + key)
            for name in VOLUME | PHYSICS | (SURFACE - {"Times"}):
                zdim = "bottom_top_stag" if name in {"PH", "PHB", "W"} else "bottom_top"
                axes = ("Time", zdim) if name in VOLUME else ("Time",)
                dims_xy = (
                    "south_north_stag" if name == "V" else "south_north",
                    "west_east_stag" if name == "U" else "west_east",
                )
                require(
                    d[name].dimensions == axes + dims_xy,
                    "Unexpected axis order for " + name,
                )


def read_group(entries):
    for path, row, info in entries:
        inspect_file(path, row, info)
    files = [p for p, _, _ in entries]
    folder = files[0].parent
    if len(files) == 1:
        source = files[0]
    else:
        source = folder
        require(
            {
                p
                for p in folder.glob("wrfout*")
                if p.is_file()
                and p.suffix not in {".part", ".tmp", ".log", ".txt", ".json", ".idx"}
            }
            == set(files),
            "Group each scheme in its own clean input directory",
        )
    item = dict(
        path=str(source), domain="d03", cadence=3600, label=entries[0][1]["scheme"]
    )
    s = analysis.source(item)
    dates = [row["time"] for _, row, _ in entries]
    hours = [
        (datetime.fromisoformat(t) - datetime.fromisoformat(ORIGIN)).total_seconds()
        / 3600
        for t in dates
    ]
    require([r["date"] for r in s["records"]] == dates, "Native timestamp order")
    compare([p["t"] / 3600 for p in s["track"]], hours, "native sampling")
    # Direct NetCDF reads here are independent of the app's wind and track I/O.
    for (path, _, info), pt in zip(entries, s["track"]):
        with nc.Dataset(path) as d:
            speed = np.hypot(d["U10"][0].astype(float), d["V10"][0].astype(float))
            compare(pt["vmax"], speed.max(), "domain maximum wind")
            y, x = pt["cy"], pt["cx"]
            compare(
                [pt["lon"], pt["lat"]],
                [d["XLONG"][0, y, x], d["XLAT"][0, y, x]],
                "centre longitude/latitude",
            )
            if s["pressure"] == "PSFC":
                compare(pt["p"], d["PSFC"][0, y, x] / 100.0, "surface pressure", 1e-4)
            info.update(
                x=x,
                y=y,
                lon=pt["lon"],
                lat=pt["lat"],
                pressure_hpa=pt["p"],
                max_wind_ms=pt["vmax"],
                flag=pt["flag"],
            )
    return (
        item,
        s,
        dict(
            shape=s["shape"],
            nz=s["nz"],
            pressure=s["pressure"],
            elapsed_hours=hours,
            origin=s["origin"],
            variables=s["fields"],
            gaps=s["gaps"],
            warnings=s["warnings"],
        ),
    )


def check_budget(a, pbl, transient):
    if not pbl:
        require(
            not {"vtb_pbl", "vtb_pbl_local", "vtb_sum5", "vtb_res5"}.intersection(a),
            "PBL terms published despite missing native tendencies",
        )
    compare(
        a["vtb_sum"],
        sum(a["vtb_" + k] for k in ("mr", "mv", "er", "ev")),
        "four-term budget",
    )
    if transient:
        compare(a["vtb_res"], a["vtb_tend"] - a["vtb_sum"], "four-term residual")
    else:
        require(
            not {"vtb_tend", "vtb_res", "vtb_res5"}.intersection(a),
            "single-time tendency",
        )
    if pbl:
        compare(a["vtb_sum5"], a["vtb_sum"] + a["vtb_pbl"], "five-term budget")
        if transient:
            compare(a["vtb_res5"], a["vtb_tend"] - a["vtb_sum5"], "five-term residual")


def native_reference(s, j, radius):
    """Independent centre-column reference and four directions on the outer band."""
    p = s["track"][j]
    y, x = p["cy"], p["cx"]
    with nc.Dataset(s["records"][j]["path"]) as d:

        def column(k):
            return np.asarray(d[k][0, :, y, x], dtype=float)

        phi = column("PH") + column("PHB")
        z = (phi[1:] + phi[:-1]) / 19.62 - float(d["HGT"][0, y, x])
        u = np.asarray(d["U"][0, :, y, x : x + 2], float).mean(axis=1)
        v = np.asarray(d["V"][0, :, y : y + 2, x], float).mean(axis=1)
        w = column("W")
        w = 0.5 * (w[1:] + w[:-1])
        require(np.all(np.diff(z) > 0), "Non-increasing centre heights")
        # With a 1 km grid and dr=1 km, each cardinal spoke is linear
        # between the two bounding nodes. Integrate w(r)*r analytically.
        outer = []
        mean_offset = (0.5 * (radius - 1) + 1 / 3) / (radius - 0.5)
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            a, b = [
                np.asarray(d["W"][0, 1:3, y + dy * r, x + dx * r], float).mean()
                for r in (radius - 1, radius)
            ]
            outer.append(a + (b - a) * mean_offset)
        pressure = column("P") + column("PB")
        theta = column("T") + 300.0
        # On the east spoke the tangential unit vector is +y. At k=1 a
        # local three-point polynomial gives an independent shear estimate.
        east = x + 3
        east_v = np.asarray(d["V"][0, :3, y : y + 2, east], float).mean(axis=1)
        east_f = float(d["F"][0, y, east])
        ew = np.asarray(d["W"][0, 1:3, y, east], float).mean()
        edge = (
            np.asarray(d["PH"][0, :4, y, east], float)
            + np.asarray(d["PHB"][0, :4, y, east], float)
        ) / 9.81
        ez = (edge[1:] + edge[:-1]) / 2
        vertical = -ew * np.gradient(east_v, ez)[1]
    frame = data.volume(s, p, j, level=1, radius=radius, physics=True)
    for key, expected in (("z", z), ("u", u), ("v", v), ("w", w), ("p", pressure)):
        compare(frame[key][:, frame["cy"], frame["cx"]], expected, "mass-grid " + key)
    shear = []
    for wind in (u, v):
        bottom, top = np.interp(
            [85000.0, 20000.0], pressure[::-1], wind[::-1], left=np.nan, right=np.nan
        )
        shear.append(top - bottom)
    return dict(
        speed=float(np.hypot(u[1], v[1])),
        cardinal_w=outer,
        east_v=east_v[1],
        east_f=east_f,
        east_vertical=vertical,
        profile=np.interp(HEIGHTS, z, w, left=np.nan, right=np.nan),
        theta=float(np.interp(900, z, theta, left=np.nan, right=np.nan)),
        shear=float(np.hypot(*shear)),
    )


def check_arrays(meta, arrays, reference):
    """Check physical axes, dimensions, independent samples and closure."""
    kind = meta["kind"]
    field = meta["request"].get("field")
    s = meta["sources"][0]
    j = s["index"]
    for key, a in arrays.items():
        require(
            a.size and np.isfinite(a).any() and not np.isinf(a).any(),
            "No support for " + key,
        )
    if kind in {"track", "time_series"}:
        for n, source in enumerate(meta["sources"]):
            pts = source["track"]
            x = [p["lon"] if kind == "track" else p["t"] / 3600 for p in pts]
            y = [p["lat"] if kind == "track" else p["vmax"] for p in pts]
            compare(arrays[f"x_{n}"], x, "native x")
            compare(arrays[f"y_{n}"], y, "native y")
        return
    if kind == "horizontal":
        a, x, y = (arrays[k + "_0"] for k in ("field", "x", "y"))
    else:
        x, y = arrays["x"], arrays["y"]
    require(
        np.all(np.diff(x) > 0) and np.all(np.diff(y) > 0), "Non-increasing coordinates"
    )
    if kind in SECTIONS:
        a = arrays["field"]
        require(a.shape == (len(y), len(x)), "Transposed section")
        radius = int(meta["actual"])
        if kind.startswith("time_"):
            hours = np.array([p["t"] / 3600 for p in s["track"]])
            for i in reversed(s["gaps"]):
                hours = np.insert(hours, i, 0.5 * (hours[i - 1] + hours[i]))
            compare(x, hours, "section time")
            gap_cols = [i + n for n, i in enumerate(s["gaps"])]
            require(np.isnan(a[:, gap_cols]).all(), "Unmarked time gap")
            require(
                np.isfinite(np.delete(a, gap_cols, axis=1)).any(axis=0).all(),
                "Missing native section column",
            )
        if "height" in kind:
            compare(y, HEIGHTS, "AGL heights")
        if "radius" in kind:
            compare(y if kind == "time_radius" else x, np.arange(radius + 1), "radius")
        if "azimuth" in kind:
            compare(y if kind == "time_azimuth" else x, np.arange(360), "azimuth")
        # Time sections have no selected frame in the application metadata.
        if kind == "time_radius":
            compare(a[0, 0], reference["first_speed"], "native centre speed")
        elif kind == "time_azimuth":
            compare(
                a[::90, 0], reference["first_cardinal_w"], "east/north/west/south w"
            )
        elif kind == "radius_height":
            compare(a[:, 0], reference["profile"], "independent AGL w")
        return

    compare(np.diff(x), np.ones(len(x) - 1), "x grid spacing")
    compare(np.diff(y), np.ones(len(y) - 1), "y grid spacing")
    row, col = list(y).index(0), list(x).index(0)
    if kind == "horizontal":
        require(a.shape == (len(y), len(x)), "Map shape")
        if field in {"speed10", "pressure"}:
            pt = s["track"][j]
            require(
                a.shape == tuple(s["shape"]) and (col, row) == (pt["cx"], pt["cy"]),
                "Native map geometry",
            )
            if field == "pressure":
                compare(a[row, col], pt["p"], "centre pressure")
            else:
                with nc.Dataset(s["records"][j]["path"]) as d:
                    raw = np.hypot(d["U10"][0].astype(float), d["V10"][0].astype(float))
                compare(a, raw, "native grid speed")
        elif field == "theta_anomaly":
            baseline = meta["environment"][0]["environment_theta_K"]
            compare(
                a[row, col] + baseline,
                reference["theta"],
                "interpolated potential temperature",
            )
        elif field == "shear":
            compare(a[row, col], reference["shear"], "200–850 hPa shear")
    elif kind in ("budget", "agradient"):
        require(
            all(
                a.shape == (len(y), len(x))
                for key, a in arrays.items()
                if key not in {"x", "y"}
            ),
            "Diagnostic map shape",
        )
        if kind == "budget":
            check_budget(arrays, PBL <= set(s["fields"]), len(s["records"]) > 1)
            compare(
                arrays["vtb_vertical"][row, col + 3],
                reference["east_vertical"],
                "east local vertical advection",
                1e-10,
            )
        else:
            compare(
                arrays["agf_r"],
                sum(arrays[k] for k in ("pgf_r", "cen_r", "cor_r", "motf_r")),
                "radial acceleration terms",
            )
            require(
                np.isnan(arrays["agf_r"][row, col]),
                "Undefined centre force must be masked",
            )
            compare(
                (arrays["cor_r"] + arrays["motf_r"])[row, col + 3],
                reference["east_f"] * reference["east_v"],
                "east Coriolis sign",
                1e-10,
            )


def render(run, item, s, scheme, report, save):
    # Choose a contiguous, unflagged interior time for both dynamical diagnostics.
    track = s["track"]
    n = len(track)
    eligible = [
        j
        for j in range(1, n - 1)
        if j not in s["gaps"]
        and j + 1 not in s["gaps"]
        and not any(p["flag"] for p in track[max(0, j - 2) : j + 3])
    ]
    j = min(eligible, key=lambda k: abs(k - n // 2)) if eligible else 0
    radius = min(24, int(min(p["limit"] for p in track)))
    require(radius >= 3, "Insufficient complete rings for Yagi checks")
    current = report["schemes"][scheme]
    current.update(radius_km=radius, diagnostic_time=track[j]["date"])
    fields = set(s["fields"])
    complete_3d = VOLUME | PHYSICS <= fields and s["nz"] >= 3
    reference = {}
    skipped = report["skipped"][scheme] = []
    if complete_3d:
        reference = native_reference(s, j, radius)
        first = native_reference(s, 0, radius) if j else reference
        reference.update(
            first_speed=first["speed"], first_cardinal_w=first["cardinal_w"]
        )
        require(
            all(np.isfinite(v).all() for v in reference.values()),
            "Missing reference samples at the selected centre or east spoke",
        )
        current["reference"] = {k: np.asarray(v).tolist() for k, v in reference.items()}
    else:
        skipped.extend([*SECTIONS, "budget", "agradient", "theta_anomaly", "shear"])

    def add(kind, **options):
        request = dict(
            inputs=[item],
            kind=kind,
            radius=radius,
            level=1,
            time=track[j]["t"],
            **options,
        )
        if kind == "custom_code":
            request.update(
                inputs=[dict(item, path=s["records"][j]["path"])], trusted=True
            )
        report["stage"] = scheme + " " + kind + " " + options.get("field", "")
        save()
        meta = analysis.perform(run / "board", request)
        require(meta["status"] == "ok", "Unexpected range confirmation")
        folder = run / "board" / meta["id"]
        with Image.open(folder / "figure.png") as image:
            require(image.format == "PNG" and image.width > 600, "Invalid plot")
            image.verify()
        result = dict(
            id=meta["id"],
            kind=kind,
            scheme=scheme,
            field=options.get("field"),
            unit=meta.get("unit"),
            actual_km=meta["actual"],
        )
        if kind != "custom_code":
            with np.load(folder / "values.npz", allow_pickle=False) as saved:
                arrays = {key: saved[key] for key in saved.files}
            check_arrays(meta, arrays, reference)
            result["arrays"] = {
                k: dict(
                    shape=list(a.shape),
                    finite=int(np.isfinite(a).sum()),
                    minimum=float(np.nanmin(a)),
                    maximum=float(np.nanmax(a)),
                )
                for k, a in arrays.items()
            }
        report["plots"].append(result)
        save()

    # Reuse the actual source scan and trajectory only inside this serial run.
    # Snapshot copies isolate per-plot metadata changes. No model field is mocked.
    def cached_source(request, cancel=None):
        require(request == item, "Unexpected uncached reference input")
        return deepcopy(s)

    with patch.object(analysis, "source", cached_source):
        add("horizontal", field="speed10")
        add("horizontal", field="pressure")
        add("track")
        add("time_series")
        add("custom_code")
        if not complete_3d:
            return
        add(
            "horizontal",
            field="theta_anomaly",
            inner=radius / 2,
            outer=radius,
            height=900.0,
        )
        add("horizontal", field="shear", inner=radius / 2, outer=radius)
        for kind in SECTIONS:
            field = {"time_radius": "speed", "height_azimuth": "tangential"}.get(
                kind, "w"
            )
            add(kind, field=field, heights_m=HEIGHTS, dr_km=1.0)
        if (
            n >= 3
            and not eligible
            or n == 2
            and s["gaps"]
            or any(p["flag"] for p in track[max(0, j - 2) : j + 3])
        ):
            skipped.extend(["budget", "agradient"])
            return
        add("budget")
        add("agradient")


def compare_schemes(run, sources, report, save):
    """Exercise both clocks and the native union of tracks, including the extra THOM hour."""
    from matplotlib.dates import date2num

    def cached(item, cancel=None):
        return deepcopy(next(s for row, s, _ in sources if row == item))

    inputs = [item for item, _, _ in sources]
    jobs = [
        ("track", "date", None),
        ("time_series", "elapsed", "speed10"),
        ("time_series", "date", "pressure"),
    ]
    if report["common_times"]:
        jobs.append(("horizontal", "date", "speed10"))
    for kind, axis, field in jobs:
        report["stage"] = f"comparison {kind} {axis}"
        save()
        radius = min(report["schemes"][scheme]["radius_km"] for _, _, scheme in sources)
        request = dict(kind=kind, axis=axis, inputs=inputs, radius=radius)
        if field:
            request["field"] = field
        if kind == "horizontal":
            request["time"] = report["common_times"][0]
        with patch.object(analysis, "source", cached):
            meta = analysis.perform(run / "board", request)
        require(meta["status"] == "ok", "Comparison failed")
        path = run / "board" / meta["id"]
        with Image.open(path / "figure.png") as img:
            require(img.format == "PNG" and img.width > 600, "Invalid comparison image")
            img.verify()
        with np.load(path / "values.npz", allow_pickle=False) as arrays:
            for i, (_, s, scheme) in enumerate(sources):
                require(
                    meta["sources"][i]["legend"] == scheme, "Wrong experiment label"
                )
                pts = s["track"]
                if kind == "horizontal":
                    j = next(
                        k for k, p in enumerate(pts) if p["date"] == request["time"]
                    )
                    require(
                        meta["sources"][i]["index"] == j, "Mismatched comparison time"
                    )
                    rec = s["records"][j]
                    with nc.Dataset(rec["path"]) as d:
                        speed = np.hypot(
                            d["U10"][0].astype(float), d["V10"][0].astype(float)
                        )
                    compare(arrays[f"field_{i}"], speed, "comparison speed")
                    continue
                if kind == "track":
                    x, y = [p["lon"] for p in pts], [p["lat"] for p in pts]
                else:
                    x = [
                        (
                            date2num(datetime.fromisoformat(p["date"]))
                            if axis == "date"
                            else p["t"] / 3600
                        )
                        for p in pts
                    ]
                    y = [p["p" if field == "pressure" else "vmax"] for p in pts]
                compare(arrays[f"x_{i}"], x, "native x")
                compare(arrays[f"y_{i}"], y, "native y")
        report["plots"].append(
            dict(
                id=meta["id"],
                kind=kind,
                scheme="THOM + WDM6",
                axis=axis,
                field=field,
                actual_km=radius,
            )
        )
        save()


def reopen(run, report):
    root = run / "board"
    board.export(root, run / "export.zip")
    expected = {r["id"]: r["kind"] for r in report["plots"]}
    require(len(expected) == len(report["plots"]), "Duplicate card ID")
    require(
        {c["id"]: c["kind"] for c in board.cards(root)} == expected,
        "Board reopen mismatch",
    )
    with ZipFile(run / "export.zip") as archive:
        require(archive.testzip() is None, "Archive CRC failure")
        names = set()
        for cid, kind in expected.items():
            for filename in board.FILES:
                if filename == "values.npz" and kind == "custom_code":
                    continue
                name = cid + "/" + filename
                require(
                    archive.read(name) == (root / name).read_bytes(),
                    "Export changed " + filename,
                )
                names.add(name)
        require(set(archive.namelist()) == names, "Unexpected export contents")
    report["reopened"] = len(expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--partial", action="store_true", help="diagnose incomplete sets, exit 2"
    )
    args = parser.parse_args(argv)
    if not args.output.is_absolute():
        parser.error("--output must be an absolute directory")
    args.output.mkdir(parents=True, exist_ok=True)
    run = Path(mkdtemp(prefix="run-", dir=args.output))
    print("Report directory", run.name, flush=True)
    report = dict(
        status="running",
        source=yagi.SOURCE,
        partial_requested=args.partial,
        stage="inventory",
        files=[],
        verified_originals=0,
        schemes={},
        common_times=[],
        plots=[],
        skipped={},
        reopened=0,
    )

    def save():
        tmp = run / "report.tmp"
        tmp.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        tmp.replace(run / "report.json")

    try:
        root = args.root.resolve(strict=True)
        groups = inventory(root, args.partial, report, save)
        sources = []
        for scheme, entries in groups.items():
            report["stage"] = scheme + " input"
            save()
            print("Inspecting", scheme, len(entries), "files", flush=True)
            item, s, summary = read_group(entries)
            report["schemes"][scheme] = summary
            sources.append((item, s, scheme))
        if len(sources) == 2:
            samples = [s for _, s, _ in sources]
            report["common_times"] = data.common(samples, "date")
            report["common_elapsed_s"] = data.common(samples, "elapsed")
        if not args.partial:
            require(
                report["verified_originals"] == 47, "47 verified originals required"
            )
            for scheme, count in (("THOM", 24), ("WDM6", 23)):
                require(
                    report["schemes"][scheme]["elapsed_hours"]
                    == list(range(24, 24 + count)),
                    "Incomplete native sampling",
                )
            require(
                report["common_times"]
                == [f"2024-09-05T{h:02d}:00:00" for h in range(23)]
                and report["common_elapsed_s"] == [3600 * h for h in range(24, 47)],
                "Expected exactly 23 shared valid times and leads",
            )
        for item, s, scheme in sources:
            print("Rendering", scheme, flush=True)
            render(run, item, s, scheme, report, save)
        if len(sources) == 2:
            compare_schemes(run, sources, report, save)
        report["stage"] = "reopen and export"
        save()
        if sources:
            reopen(run, report)
        else:
            report["skipped"]["all"] = ["No usable WRF payloads"]
        if not args.partial:
            for scheme in SCHEMES:
                kinds = {p["kind"] for p in report["plots"] if p["scheme"] == scheme}
                require(
                    not report["skipped"][scheme] and kinds == set(analysis.KINDS),
                    scheme + " incomplete plot coverage",
                )
        report.update(status="partial" if args.partial else "passed", stage="finished")
        code = 2 if args.partial else 0
    except Exception as error:
        message = (
            str(error)
            .replace(str(args.root.resolve()), "<root>")
            .replace(str(run), "<run>")
        )
        report.update(status="failed", error=type(error).__name__ + ": " + message)
        code = 1
    save()
    print(report["status"], report["stage"], len(report["plots"]), "plots", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
