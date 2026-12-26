"""Regression cases for the offline, two-report Yagi acceptance gate."""

import json
from pathlib import Path

import pytest

from wrf_webvis.app.services import yagi


@pytest.fixture
def reports(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "scripts"))
    from check_yagi_reference import LIMIT

    plot = dict(
        status="passed",
        stage="finished",
        partial_requested=False,
        missing=[],
        verified_originals=47,
        files=[],
        schemes={},
        skipped={"THOM": [], "WDM6": []},
        plots=[],
        reopened=32,
        common_elapsed_s=[h * 3600 for h in range(24, 47)],
        common_times=[r["time"] for r in yagi.select_files("WDM6")],
    )
    ref = dict(
        status="passed",
        demo=False,
        compared_records=47,
        files=[],
        absolute_limits=LIMIT.copy(),
        max_abs={k: v / 2 for k, v in LIMIT.items()},
        wrf_python="1.4.2",
    )
    for row in yagi.select_files():
        hour = 24 + int(row["time"][11:13])
        center = dict(x=200, y=200, lon=115.0, lat=20.0, pressure_hpa=930.0)
        plot["files"].append(
            dict(
                name=row["name"],
                bytes=row["size"],
                checksum=row["checksum"],
                verified=True,
                time=row["time"],
                xtime_minutes=hour * 60,
                missing_3d=[],
                missing_pbl=["RUBLTEN", "RVBLTEN"],
                flag="",
                mp_physics=8 if row["scheme"] == "THOM" else 16,
                **center,
            )
        )
        record = dict(
            time=row["time"],
            elapsed_s=hour * 3600,
            xtime_min=hour * 60,
            shape_zyx=[50, 426, 471],
            max_abs=ref["max_abs"].copy(),
            center=dict(center, source="derived", reference_deficit_hpa=0.0, limit_km=200),
            reference_min_slp=dict(x=200, y=200, value_hpa=930.0),
        )
        ref["files"].insert(
            0, dict(status="passed", missing=[], name=row["name"], records=[record])
        )

    def card(kind, field=None, axis=None):
        plot["plots"].append(
            dict(
                id=f"{len(plot['plots']):032x}",
                scheme=scheme,
                kind=kind,
                field=field,
                **({"axis": axis} if axis else {}),
            )
        )

    for scheme, count in (("THOM", 24), ("WDM6", 23)):
        plot["schemes"][scheme] = dict(
            shape=[426, 471],
            nz=50,
            pressure="derived",
            origin="2024-09-04T00:00:00",
            gaps=[],
            elapsed_hours=list(range(24, 24 + count)),
        )
        for field in ("speed10", "pressure", "theta_anomaly", "shear"):
            card("horizontal", field)
        for kind in ("track", "time_series", "custom_code", "budget", "agradient"):
            card(kind)
        card("time_radius", "speed")
        card("radius_height", "w")
        card("time_height", "w")
        card("time_azimuth", "w")
        card("height_azimuth", "tangential")
    scheme = "THOM + WDM6"
    card("track", None, "date")
    card("time_series", "speed10", "elapsed")
    card("time_series", "pressure", "date")
    card("horizontal", "speed10", "date")
    return plot, ref


def test_complete_reports_in_different_orders(reports, tmp_path, capsys):
    import audit_yagi

    paths = [tmp_path / name for name in ("plots.json", "reference.json")]
    for path, report in zip(paths, reports):
        path.write_text(json.dumps(report), encoding="utf-8")
    assert audit_yagi.main(paths) == 0
    out = capsys.readouterr().out
    assert "47" in out and "32" in out
    paths[1].write_text('{"status":"partial"}', encoding="utf-8")
    assert audit_yagi.main(paths) != 0
    assert "reference" in capsys.readouterr().err.lower()


@pytest.mark.parametrize(
    "path, value",
    [
        ("0.status", "partial"),
        ("0.partial_requested", True),
        ("1.demo", True),
        ("0.verified_originals", 46),
        ("1.compared_records", 46),
        ("0.reopened", 31),
        ("0.skipped.THOM", ["budget"]),
        ("0.common_times", []),
        ("0.common_elapsed_s", []),
        ("0.schemes.WDM6.elapsed_hours", [24]),
        ("0.schemes.THOM.nz", 49),
        ("0.files.0.verified", False),
        ("0.files.0.bytes", 1),
        ("0.files.0.checksum", "bad"),
        ("0.files.0.time", "wrong"),
        ("0.files.0.xtime_minutes", 0),
        ("0.files.0.flag", "jump"),
        ("0.files.0.x", 202),
        ("0.files.0.lon", 116.0),
        ("0.files.0.pressure_hpa", 920.0),
        ("0.plots.0.field", "pressure"),
        ("0.plots.31.axis", "elapsed"),
        ("1.files.0.status", "partial"),
        ("1.files.0.records", []),
        ("1.files.0.records.0.shape_zyx", [50, 33, 21]),
        ("1.files.0.records.0.xtime_min", 0),
        ("1.files.0.records.0.elapsed_s", 0),
        ("1.files.0.records.0.max_abs", {}),
        ("1.files.0.records.0.max_abs.u_ms", -1),
        ("1.files.0.records.0.max_abs.tk_k", 0.01),
        ("1.files.0.records.0.max_abs.p_pa", float("nan")),
        ("1.absolute_limits.tk_k", 1.0),
        ("1.max_abs.slp_hpa", 0.0),
        ("1.files.0.records.0.reference_min_slp.value_hpa", 925.0),
        ("1.files.0.records.0.center.reference_deficit_hpa", 0.001),
    ],
)
def test_passed_label_does_not_override_bad_evidence(reports, path, value):
    import audit_yagi

    parts = [int(k) if k.isdigit() else k for k in path.split(".")]
    target = reports
    for key in parts[:-1]:
        target = target[key]
    target[parts[-1]] = value
    with pytest.raises(ValueError):
        audit_yagi.audit(*reports)


@pytest.mark.parametrize(
    "index, key, field", [(0, "files", "name"), (1, "files", "name"), (0, "plots", "id")]
)
def test_duplicate_identifiers_fail(reports, index, key, field):
    import audit_yagi

    rows = reports[index][key]
    rows[1][field] = rows[0][field]
    with pytest.raises(ValueError):
        audit_yagi.audit(*reports)


def test_duplicate_json_keys_cannot_hide_partial_status(reports, tmp_path, capsys):
    import audit_yagi

    paths = [tmp_path / name for name in ("plots.json", "reference.json")]
    paths[0].write_text('{"status":"partial",' + json.dumps(reports[0])[1:], encoding="utf-8")
    paths[1].write_text(json.dumps(reports[1]), encoding="utf-8")
    assert audit_yagi.main(paths) != 0
    assert "duplicate" in capsys.readouterr().err.lower()


def test_reference_minimum_may_move_only_with_consistent_pressure_deficit(reports):
    import audit_yagi

    sample = reports[1]["files"][0]["records"][0]
    sample["reference_min_slp"].update(x=201, value_hpa=929.99994)
    sample["center"]["reference_deficit_hpa"] = 0.00006
    audit_yagi.audit(*reports)
    sample["reference_min_slp"]["x"] = 200
    with pytest.raises(ValueError, match="minimum"):
        audit_yagi.audit(*reports)
