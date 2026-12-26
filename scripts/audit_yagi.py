"""Cross-check full Yagi plot and wrf-python JSON reports, without reading raw data."""

import argparse
import json
import math
from pathlib import Path
import sys

from check_yagi_reference import LIMIT
from wrf_webvis.app.services import yagi


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def index(rows, key, label):
    result = {}
    for row in rows:
        identifier = row[key]
        require(
            isinstance(identifier, str) and identifier and identifier not in result,
            f"{label}: duplicate or invalid {key} {identifier!r}",
        )
        result[identifier] = row
    return result


def check_plots(plot):
    require(plot["reopened"] == 32, "Expected 32 reopened cards")
    cards = index(plot["plots"], "id", "plots")
    pair = "THOM + WDM6"
    expected = {
        (pair, "track", None, "date"),
        (pair, "time_series", "speed10", "elapsed"),
        (pair, "time_series", "pressure", "date"),
        (pair, "horizontal", "speed10", "date"),
    }
    for scheme, count in (("THOM", 24), ("WDM6", 23)):
        s = plot["schemes"][scheme]
        require(
            s["shape"] == [426, 471] and s["nz"] == 50 and s["pressure"] == "derived",
            f"{scheme}: expected full grid and derived SLP",
        )
        require(
            s["origin"] == "2024-09-04T00:00:00"
            and s["gaps"] == []
            and s["elapsed_hours"] == list(range(24, 24 + count)),
            f"{scheme}: incomplete model clock",
        )
        for field in ("speed10", "pressure", "theta_anomaly", "shear"):
            expected.add((scheme, "horizontal", field, None))
        for kind in ("track", "time_series", "custom_code", "budget", "agradient"):
            expected.add((scheme, kind, None, None))
        for kind, field in (
            ("time_radius", "speed"),
            ("radius_height", "w"),
            ("time_height", "w"),
            ("time_azimuth", "w"),
            ("height_azimuth", "tangential"),
        ):
            expected.add((scheme, kind, field, None))
    actual = {(c["scheme"], c["kind"], c["field"], c.get("axis")) for c in cards.values()}
    require(
        len(cards) == 32 and actual == expected,
        f"Expected 32 distinct plot variants, missing {expected - actual}, extra {actual - expected}",
    )


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def check_center(name, tracked, record):
    center, lowest = record["center"], record["reference_min_slp"]
    require(
        tracked["flag"] == "" and center["source"] == "derived",
        f"{name}: flagged track or wrong pressure source",
    )
    for point in (center, lowest):
        for key, size in (("x", 471), ("y", 426)):
            require(
                type(point[key]) is int and 0 <= point[key] < size, f"{name}: invalid {key} index"
            )
    for key in ("x", "y", "lon", "lat", "pressure_hpa"):
        a, b = tracked[key], center[key]
        tolerance = LIMIT["slp_hpa"] if key == "pressure_hpa" else 0
        require(
            number(a) and number(b) and abs(a - b) <= tolerance,
            f"{name}: tracked and instantaneous centre disagree on {key}: {a} vs {b}",
        )
    x, y = center["x"], center["y"]
    require(
        center["limit_km"] == min(x, 470 - x, y, 425 - y) >= 3,
        f"{name}: inconsistent or insufficient complete rings",
    )
    # Different wrf-python minimum indices are allowed for near-tied pressures.
    deficit = center["reference_deficit_hpa"]
    slp = lowest["value_hpa"]
    require(
        number(deficit)
        and 0 <= deficit <= 2 * LIMIT["slp_hpa"]
        and number(slp)
        and (deficit == 0 or (x, y) != (lowest["x"], lowest["y"]))
        and abs(center["pressure_hpa"] - slp - deficit) <= record["max_abs"]["slp_hpa"] + 1e-10,
        f"{name}: inconsistent wrf-python minimum or centre pressure",
    )


def check_record(row, tracked, reference, maxima):
    name, stamp = row["name"], row["time"]
    minutes = (24 + int(stamp[11:13])) * 60
    require(
        tracked["verified"] is True
        and tracked["bytes"] == row["size"]
        and tracked["checksum"] == row["checksum"],
        f"{name}: unverified size or MD5",
    )
    require(
        tracked["missing_3d"] == []
        and tracked["missing_pbl"] == ["RUBLTEN", "RVBLTEN"]
        and tracked["mp_physics"] == {"THOM": 8, "WDM6": 16}[row["scheme"]],
        f"{name}: unexpected fields or microphysics",
    )
    require(
        reference["status"] == "passed"
        and reference["missing"] == []
        and len(reference["records"]) == 1,
        f"{name}: need one complete reference record",
    )
    record = reference["records"][0]
    require(record["shape_zyx"] == [50, 426, 471], f"{name}: incomplete reference grid")
    require(
        tracked["time"] == record["time"] == stamp
        and tracked["xtime_minutes"] == record["xtime_min"] == minutes
        and record["elapsed_s"] == 60 * minutes,
        f"{name}: clock mismatch",
    )
    errors = record["max_abs"]
    require(errors.keys() == LIMIT.keys(), f"{name}: missing or unexpected numerical checks")
    for key, limit in LIMIT.items():
        value = errors[key]
        require(
            number(value) and 0 <= value <= limit,
            f"{name}: {key} error {value!r} outside [0, {limit}]",
        )
        maxima[key] = max(maxima[key], value)
    check_center(name, tracked, record)


def audit(plot, ref):
    require(
        plot["status"] == "passed"
        and plot["stage"] == "finished"
        and plot["partial_requested"] is False
        and plot["verified_originals"] == 47
        and plot["missing"] == []
        and plot["skipped"] == {"THOM": [], "WDM6": []},
        "Plot report must pass full verification with 47 originals and no skips",
    )
    require(
        ref["status"] == "passed"
        and ref["demo"] is False
        and ref["compared_records"] == 47
        and ref["wrf_python"],
        "Reference report must pass 47 real wrf-python comparisons",
    )
    require(ref["absolute_limits"] == LIMIT, "Unexpected reference tolerances")
    require(
        plot["common_times"] == [f"2024-09-05T{h:02d}:00:00" for h in range(23)]
        and plot["common_elapsed_s"] == list(range(86400, 47 * 3600, 3600)),
        "Expected 23 common valid times and lead times",
    )
    check_plots(plot)
    catalog = index(yagi.select_files(), "name", "catalog")
    plots = index(plot["files"], "name", "plots")
    refs = index(ref["files"], "name", "reference")
    require(
        len(catalog) == 47 and catalog.keys() == plots.keys() == refs.keys(),
        "Both reports must cover exactly the 47 original catalog filenames",
    )
    maxima = dict.fromkeys(LIMIT, 0.0)
    for name, row in catalog.items():
        check_record(row, plots[name], refs[name], maxima)
    require(ref["max_abs"] == maxima, "Reported maximum errors disagree with per-file errors")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plot_report", type=Path)
    parser.add_argument("reference_report", type=Path)
    args = parser.parse_args(None if argv is None else list(map(str, argv)))
    try:
        audit(
            *(
                json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
                for p in (args.plot_report, args.reference_report)
            )
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
    ) as exc:
        print(f"Yagi audit failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print("Yagi reports agree: 47 verified originals, 47 full-grid comparisons, 32 reopened cards.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
