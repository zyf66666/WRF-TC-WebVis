"""Offline projected-nest acceptance checks using small native-shaped fixtures."""

from datetime import datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json

import netCDF4 as nc
import numpy as np
from pyproj import Transformer
import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "check_nested_surface.py"
START = datetime(2018, 10, 10, 12)


@pytest.fixture
def audit():
    spec = spec_from_file_location("check_nested_surface", SCRIPT)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def wrfout(file, domain, hours, *, ratio=3):
    resolution = 12000 if domain == 1 else 4000
    ny, nx = (19, 21) if domain == 1 else (17, 19)
    y, x = np.indices((ny, nx))
    transform = Transformer.from_crs(
        "+proj=lcc +lat_0=29 +lat_1=25 +lat_2=35 +lon_0=-85 +R=6370000",
        "EPSG:4326", always_xy=True,
    )
    lon, lat = transform.transform((x - nx // 2) * resolution, (y - ny // 2) * resolution)
    with nc.Dataset(file, "w") as ds:
        for name, size in zip(("Time", "DateStrLen", "south_north", "west_east"), (len(hours), 19, ny, nx)):
            ds.createDimension(name, size)
        ds.setncatts(dict(
            GRID_ID=domain, PARENT_ID=0 if domain == 1 else 1, PARENT_GRID_RATIO=1 if domain == 1 else ratio,
            MAP_PROJ=1, DX=resolution, DY=resolution, TRUELAT1=25.0, TRUELAT2=35.0, STAND_LON=-85.0,
            START_DATE=START.isoformat(),
        ))
        times = [(START + timedelta(hours=h)).strftime("%Y-%m-%d_%H:%M:%S") for h in hours]
        ds.createVariable("Times", "S1", ("Time", "DateStrLen"))[:] = np.array([list(s) for s in times], dtype="S1")
        dims = ("Time", "south_north", "west_east")
        for variable, units, values in (
            ("XLONG", "degree_east", [lon for _ in hours]),
            ("XLAT", "degree_north", [lat for _ in hours]),
            ("PSFC", "Pa", [97000 + 50 * h + 20 * ((x - nx // 2) ** 2 + (y - ny // 2) ** 2) for h in hours]),
            ("U10", "m s-1", [x / 3 - 2 + h for h in hours]),
            ("V10", "m s-1", [y / 2 - h for h in hours]),
        ):
            field = ds.createVariable(variable, "f4", dims)
            field.units = units
            field[:] = values


@pytest.fixture
def nested(tmp_path):
    source = tmp_path / "private-simulation"
    source.mkdir()
    wrfout(source / "wrfout_parent_private.nc", 1, [0, 2, 4])
    wrfout(source / "wrfout_child_private.nc", 2, [0, 1, 2, 3, 4])
    return source


@pytest.mark.parametrize("numeric_clock", [False, True])
def test_public_report_tracks_real_sampling_and_contains_no_local_sources(audit, nested, tmp_path, numeric_clock):
    if numeric_clock:
        with nc.Dataset(nested / "wrfout_child_private.nc", "r+") as ds:
            ds.renameVariable("Times", "removed_times")
            clock = ds.createVariable("XTIME", "f8", ("Time",))
            clock.units = "minutes since 2018-10-10 12:00:00"
            clock.calendar = "standard"
            clock[:] = [0, 60, 120, 180, 240]
    report_path = tmp_path / "public.json"
    board = tmp_path / "local-board"
    audit.main([
        str(nested), "--domain", "d01", "--domain", "d02", "--date", "2018-10-10T14:00:00",
        "--start", "2018-10-10T13:00:00", "--end", "2018-10-10T15:00:00", "--radius", "20",
        "--center", "d02", "2018-10-10T14:00:00", "8", "8", "--lock-center", "d01", "10", "9",
        "--artifacts", str(board), "--report", str(report_path),
    ])
    public = report_path.read_text(encoding="utf-8")
    assert all(text not in public for text in [str(tmp_path), "private", "wrfout_", str(board)])
    report = json.loads(public)
    assert report["map_date"] == "2018-10-10T14:00:00" and report["common_dates"] == 1
    assert report["radius_km"] == 20
    link, = report["nesting"]
    assert (link["parent"], link["child"], link["ratio"]) == ("d01", "d02", 3)
    assert 0 < link["map_center_separation_km"] < 10
    parent, child = (report["domains"][d] for d in ("d01", "d02"))
    assert (parent["series"]["records"], child["series"]["records"]) == (1, 3)
    assert (parent["center"]["x"], child["center"]["x"]) == (10, 8)
    assert child["series"]["first_date"] == "2018-10-10T13:00:00"
    assert child["series"]["last_date"] == "2018-10-10T15:00:00"
    for domain in (parent, child):
        assert domain["map"]["max_abs_error_m_s"] == 0
        assert domain["series"]["max_abs_error_m_s"] == 0
        assert domain["path"]["max_abs_error_deg"] <= 1e-10
        assert domain["pressure"]["basis"] == "PSFC" and domain["pressure"]["max_abs_error_hpa"] == 0
    manifests = [json.loads(path.read_text(encoding="utf-8")) for path in board.glob("*/manifest.json")]
    assert {manifest["kind"] for manifest in manifests} == {"horizontal", "track", "time_series"}
    assert len(list(board.glob("*/figure.png"))) == len(list(board.glob("*/values.npz"))) == 3


@pytest.mark.parametrize("reason,kwargs,extra", [
    ("common output date", {"hours": [1, 3]}, []),
    ("PARENT_GRID_RATIO", {"hours": [0], "ratio": 5}, []),
    ("common output date", {"hours": [0, 2]}, ["--date", "2018-10-10T13:00:00"]),
])
def test_rejects_unverified_pairing_and_nesting(audit, tmp_path, capsys, reason, kwargs, extra):
    wrfout(tmp_path / "wrfout_d01.nc", 1, [0, 2, 4])
    wrfout(tmp_path / "wrfout_d02.nc", 2, **kwargs)
    with pytest.raises(SystemExit) as raised:
        audit.main([str(tmp_path), *extra])
    assert raised.value.code == 2
    assert reason in capsys.readouterr().err


def test_refuses_nonempty_artifact_directory(audit, nested, tmp_path, capsys):
    existing = tmp_path / "board"
    existing.mkdir()
    sentinel = existing / "existing"
    sentinel.write_text("saved", encoding="utf-8")
    with pytest.raises(SystemExit):
        audit.main([str(nested), "--artifacts", str(existing)])
    assert sentinel.read_text(encoding="utf-8") == "saved"
    assert "empty" in capsys.readouterr().err


def test_independent_map_comparison_rejects_a_modified_archive(audit, nested, tmp_path, capsys, monkeypatch):
    perform = audit.perform

    def corrupted(home, request):
        result = perform(home, request)
        if request["kind"] == "horizontal" and result["status"] == "ok":
            file = home / result["id"] / "values.npz"
            with np.load(file, allow_pickle=False) as saved:
                values = dict(saved)
            values["field_1"][0, 0] += 1
            np.savez(file, **values)
        return result

    monkeypatch.setattr(audit, "perform", corrupted)
    report = tmp_path / "report.json"
    with pytest.raises(SystemExit):
        audit.main([str(nested), "--radius", "20", "--report", str(report)])
    assert not report.exists()
    assert "native wind speed map" in capsys.readouterr().err
