"""Beta regressions for native WRF domain identity and asynchronous output."""

from datetime import datetime, timedelta

from fastapi.testclient import TestClient
import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3 import data
from wrf_webvis.app.main import create_app


START = datetime(2024, 9, 4)


def wrf_header(path, minutes, *, shape=(21, 21), dx=1000, dy=1000, **attrs):
    with nc.Dataset(path, "w") as d:
        for key, size in zip(
            ("Time", "DateStrLen", "south_north", "west_east", "bottom_top"),
            (len(minutes), 19, *shape, 2),
        ):
            d.createDimension(key, size)
        d.setncatts(dict(
            DX=dx, DY=dy, MAP_PROJ=1, START_DATE=START.isoformat(),
            SIMULATION_START_DATE=START.isoformat(),
        ) | attrs)
        times = [START + timedelta(minutes=m) for m in minutes]
        d.createVariable("Times", "S1", ("Time", "DateStrLen"))[:] = np.array(
            [list(t.strftime("%Y-%m-%d_%H:%M:%S")) for t in times], dtype="S1",
        )
        for field in ("U10", "V10", "SLP"):
            d.createVariable(field, "f4", ("Time", "south_north", "west_east"))
    return path


def test_directory_scan_catalogs_grid_id_spacing_projection_and_native_time(tmp_path):
    folder = tmp_path / "nested"
    folder.mkdir()
    # Header GRID_ID is authoritative, including when the filename is inconsistent.
    wrf_header(folder / "wrfout_d09_00.nc", [0, 15, 30], shape=(31, 31), dx=9000, dy=6000,
               GRID_ID=1, PARENT_ID=0, TRUELAT1=20.0, STAND_LON=115.0)
    wrf_header(folder / "wrfout_d02_00.nc", [0, 5, 10, 15, 20], dx=3000, dy=2000,
               GRID_ID=2, PARENT_ID=1, PARENT_GRID_RATIO=3, TRUELAT1=20.0, STAND_LON=115.0)
    wrf_header(folder / "wrfout_d02_01.nc", [30, 25], dx=3000, dy=2000,
               GRID_ID=2, PARENT_ID=1, TRUELAT1=20.0, STAND_LON=115.0)
    with TestClient(create_app(tmp_path / "board", "test"), base_url="http://127.0.0.1",
                    headers={"X-WebVis": "test"}) as client:
        response = client.post("/api/scan", json={"path": str(folder)})
    assert response.status_code == 200
    by_domain = {s["domain"]: s for s in response.json()}
    parent, fine = by_domain["d01"], by_domain["d02"]
    assert fine["parent_id"] == 1 and fine["parent_grid_ratio"] == 3
    assert fine["projection_parameters"] == {"TRUELAT1": 20.0, "STAND_LON": 115.0}
    assert (fine["dx"], fine["dy"], fine["projection"]) == (3000, 2000, 1)
    assert [r["elapsed"] for r in fine["records"]] == [0, 300, 600, 900, 1200, 1500, 1800]
    assert data.common([fine, parent], "elapsed") == [0, 900, 1800]
    assert data.common([fine, parent], "date") == [r["date"] for r in parent["records"]]
    assert data.recommend([parent, fine], 15, required=("U10", "V10")) == 1
    assert data.recommend([parent, fine], 25) == 0
    assert data.recommend([parent, fine], 95) is None
    fine, = [s for s in data.scan(folder) if s["domain"] == "d02"]
    assert [r["i"] for r in fine["records"][-2:]] == [1, 0]


def test_legacy_filename_fallback_and_moving_nest_allow_missing_parent(tmp_path):
    wrf_header(tmp_path / "wrfout_d03_00.nc", [0], I_PARENT_START=10, CEN_LON=115.0)
    wrf_header(tmp_path / "wrfout_d03_01.nc", [5], GRID_ID=3, PARENT_ID=2,
               I_PARENT_START=13, CEN_LON=115.2)
    child, = data.scan(tmp_path)
    assert child["domain"] == "d03" and child["parent_id"] == 2
    assert [r["elapsed"] for r in child["records"]] == [0, 300]


@pytest.mark.parametrize("attr,values", [
    ("PARENT_ID", (1, 2)),
    ("PARENT_GRID_RATIO", (3, 5)),
    ("TRUELAT1", (20.0, 25.0)),
    ("STAND_LON", (110.0, 115.0)),
])
def test_catalog_rejects_conflicting_known_grid_metadata(tmp_path, attr, values):
    for i, value in enumerate(values):
        wrf_header(tmp_path / f"wrfout_d03_{i}.nc", [i * 5], GRID_ID=3, **{attr: value})
    with pytest.raises(ValueError, match=f"d03.*{attr}.*冲突"):
        data.scan(tmp_path)


def test_spacing_override_does_not_hide_conflicting_native_spacing(tmp_path):
    for i, dx in enumerate((1000, 1500)):
        wrf_header(tmp_path / f"wrfout_d03_{i}.nc", [i * 5], dx=dx, GRID_ID=3)
    with pytest.raises(ValueError, match="d03.*DX.*冲突"):
        data.scan(tmp_path, spacing={"DX": 2000})
