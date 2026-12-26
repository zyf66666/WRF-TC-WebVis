"""Offline reference comparison. The compiled wrf-python dependency is optional."""

from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3.sample import demo


def command():
    script = Path(__file__).parents[1] / "scripts" / "check_yagi_reference.py"
    assert script.is_file(), "The standalone reference checker must exist"
    spec = spec_from_file_location("yagi_reference", script)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(tmp_path, *args):
    out = tmp_path / "result.json"
    code = command().main([*map(str, args), "--output", str(out)])
    return code, json.loads(out.read_text())


def test_time_mismatch_fails_before_reference(tmp_path):
    path = demo(tmp_path)[0]
    with nc.Dataset(path, "r+") as d:
        d["XTIME"][0] = 99.0
    code, report = run(tmp_path, "--file", path)
    assert code == 1 and "XTIME" in report["files"][0]["error"]


def test_truncated_classic_header_is_rejected(tmp_path):
    path = tmp_path / "wrfout_d03_2024-09-05_00_00_00_THOM"
    with nc.Dataset(path, "w", format="NETCDF3_64BIT_OFFSET") as d:
        d.createDimension("X", 100000)
        d.createVariable("dummy", "f4", ("X",))[:] = 1.0
    with path.open("r+b") as stream:
        stream.truncate(16384)
    code, report = run(tmp_path, "--file", path)
    assert code == 1 and "truncat" in report["files"][0]["error"].lower()


def test_duplicate_input_and_empty_directory_fail(tmp_path):
    code, report = run(tmp_path, "--root", tmp_path)
    assert code == 1 and report["status"] == "failed"
    path = demo(tmp_path)[1]
    code, report = run(tmp_path, "--file", path, "--file", path)
    assert code == 1 and "duplicate" in report["error"].lower()


def test_missing_3d_fields_remain_partial(tmp_path):
    path = demo(tmp_path)[0]
    with nc.Dataset(path, "r+") as d:
        d.renameVariable("PH", "missing_height")
        d.renameVariable("XTIME", "missing_clock")
    code, report = run(tmp_path, "--file", path)
    assert code == 2 and report["status"] == "partial"
    item = report["files"][0]
    assert "PH" in item["missing"] and "XTIME" in item["missing"]
    assert item["records"][0]["center"]["x"] == 37


def test_absolute_error_and_support_are_strict():
    ref = command()
    with pytest.raises(ValueError, match="p_pa"):
        ref.compare("p_pa", np.array([100000.02]), np.array([100000.0]))
    with pytest.raises(ValueError, match="u_ms"):
        ref.compare("u_ms", np.array([np.nan]), np.array([0.0]))
    with pytest.raises(ValueError, match="shape"):
        ref.compare("u_ms", np.ones((2, 1)), np.ones(2))


def test_full_demo_in_reference_environment(tmp_path):
    pytest.importorskip("wrf")
    demo(tmp_path)
    code, report = run(tmp_path, "--root", tmp_path)
    assert code == 0 and report["status"] == "passed", report
    assert sum(len(f["records"]) for f in report["files"]) == 10
    assert set(report["max_abs"]) >= {"p_pa", "u_ms", "v_ms", "z_agl_m", "tk_k", "slp_hpa"}
    assert report["max_abs"]["tk_k"] < 5e-5


def test_angle_sign_checked_against_geographic_wind(tmp_path):
    pytest.importorskip("wrf")
    path = demo(tmp_path)[1]
    with nc.Dataset(path, "r+") as d:
        d.MAP_PROJ = 1
        d.TRUELAT1, d.TRUELAT2, d.STAND_LON = 10.0, 30.0, 113.0
        y, x = np.indices((41, 41))
        lon = 114 + x * 0.03
        angle = np.deg2rad(-0.3437790108557736 * (lon - 113))
        for k, a in [
            ("XLONG", lon),
            ("XLAT", 19 + y * 0.03),
            ("COSALPHA", np.cos(angle)),
            ("SINALPHA", np.sin(angle)),
        ]:
            d.createVariable(k, "f4", ("Time", "south_north", "west_east"))[:] = a
    code, report = run(tmp_path, "--file", path)
    assert code == 0 and "uvmet10_ms" in report["max_abs"], report
    with nc.Dataset(path, "r+") as d:
        d["SINALPHA"][:] *= -1
    code, report = run(tmp_path, "--file", path)
    assert code == 1 and "uvmet10_ms" in report["files"][0]["error"]


def test_derived_center_and_model_top_precision(tmp_path):
    pytest.importorskip("wrf")
    path = demo(tmp_path)[1]
    with nc.Dataset(path, "r+") as d:
        d.renameVariable("SLP", "unused_SLP")
        # Perturb only the two uppermost interfaces. Their native float32 sum
        # can lose more than a millimetre before geometric destaggering.
        rng = np.random.default_rng(8)
        d["PHB"][:, -2:] = (9.81 * np.array([17000.0, 21750.0]))[None, :, None, None]
        d["PH"][:, -2:] = rng.normal(0.0, 900.0, size=d["PH"][:, -2:].shape)
    code, result = run(tmp_path, "--file", path)
    assert code == 0, result
    assert result["max_abs"]["z_agl_m"] < 1e-8
    assert result["files"][0]["records"][0]["center"]["source"] == "derived"


def test_yagi_name_cannot_cover_multiple_records(tmp_path):
    path = demo(tmp_path)[0].rename(tmp_path / "wrfout_d03_2024-09-05_00_00_00_THOM")
    code, result = run(tmp_path, "--file", path)
    assert code == 1 and "filename" in result["files"][0]["error"]


def test_reference_identifies_duplicate_clock_across_files(tmp_path):
    paths = demo(tmp_path)
    for path in paths:
        with nc.Dataset(path, "r+") as d:
            d.renameVariable("PH", "absent")
    a, b = (p.rename(tmp_path / f"wrfout_{j}.nc") for j, p in enumerate(paths))
    code, result = run(tmp_path, "--file", a, b)
    assert code == 1 and "Duplicate" in result["files"][1]["error"]


def test_missing_clock_units_requires_explicit_origin(tmp_path):
    p = demo(tmp_path)[1]
    with nc.Dataset(p, "r+") as d:
        d.delncattr("START_DATE")
        d.delncattr("SIMULATION_START_DATE")
    code, result = run(tmp_path, "--file", p)
    assert code == 1 and "START_DATE" in result["files"][0]["error"]
