"""Real-grid safeguards with synthetic data only."""

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3 import data, pcc
from wrf_processing_v3.environment import environment
from wrf_webvis.app.services.analysis import perform


def test_pcc_rejects_clipped_first_guess():
    y, x = np.indices((426, 471))
    p = 1000 - 55 * np.exp(-((x - 437) ** 2 + (y - 204) ** 2) / 300)
    with pytest.raises(ValueError, match="PCC.*边界"):
        pcc.find_pressure_center(p, search_radius_km=20)


def test_pcc_rejects_iteration_crossing_support(monkeypatch):
    p = np.ones((301, 301))
    p[150, 178] = 0.0
    monkeypatch.setattr(pcc, "pcc_centroid", lambda polar: (3.0, 0.0))
    with pytest.raises(ValueError, match="PCC.*边界"):
        pcc.find_pressure_center(p, initial_yx=(150, 178), search_radius_km=10)


@pytest.mark.parametrize("second,affected", [(300, 0), (1500, 30)])
def test_budget_radius_includes_both_adjacent_times(tmp_path, second, affected):
    path, _ = data.demo(tmp_path)
    args = dict(kind="budget", time=second, inputs=[dict(path=str(path), domain="d01")], radius=38)
    result = perform(tmp_path, args)
    assert result["status"] == "confirm" and result["limit"] == 37
    assert result["affected"] == [f"2024-08-01T00:{affected:02d}:00"]


def projected(tmp_path, cos=0.8, sin=-0.6):
    path, _ = data.demo(tmp_path)
    with nc.Dataset(path, "r+") as d:
        d.MAP_PROJ = 1
        y, x = np.indices((81, 81))
        for key, value in (
            ("XLAT", 19.0 + y * 0.01),
            ("XLONG", 114.0 + x * 0.01),
            ("COSALPHA", cos),
            ("SINALPHA", sin),
            ("MAPFAC_M", 0.985),
        ):
            d.createVariable(key, "f4", ("Time", "south_north", "west_east"))[:] = value
    return data.scan(path)[0]


def test_nominal_projection_and_earth_to_grid_motion(tmp_path):
    s = projected(tmp_path)
    assert s["distance_basis"] == "nominal_projected"
    assert any("投影" in warning and "标称" in warning for warning in s["warnings"])
    point = data.track(s)[0]
    point["earth_motion"] = (3.0, 4.0)
    frame = data.volume(s, point, 0, radius=5.0)
    np.testing.assert_allclose(frame["motion"], [0.0, 5.0], atol=2e-7)
    assert frame["dx"] == frame["dy"] == 1000.0
    assert point["limit"] == 37.0


@pytest.mark.parametrize("cos,sin", [(0.0, 0.0), (np.nan, 1.0), (0.8, 0.1)])
def test_bad_rotation_rejected_for_motion(tmp_path, cos, sin):
    s = projected(tmp_path, cos, sin)
    point = data.track(s)[0]
    with pytest.raises(ValueError, match="旋转"):
        data.volume(s, point, 0, radius=5.0)


def test_wrf_temperature_and_round_trip_potential_temperature(tmp_path):
    path, _ = data.demo(tmp_path)
    with nc.Dataset(path, "r+") as d:
        d["T"][:] = 5.0
    s = data.scan(path)[0]
    frame = data.volume(s, data.track(s)[0], 0, radius=10.0)
    expected = 305 * (frame["p"] / 100000.0) ** (2 / 7)
    np.testing.assert_allclose(frame["temp"], expected, atol=1e-10, rtol=0.0)
    a, _, meta = environment("theta_anomaly", frame, frame, 1, 8, 900.0)
    assert meta["environment_theta_K"] == pytest.approx(305.0, abs=1e-9)
    np.testing.assert_allclose(a, 0.0, atol=1e-9)


def test_projected_reference_keeps_its_warning_and_spacing(tmp_path):
    target, _ = data.demo(tmp_path / "cartesian")
    ref = projected(tmp_path / "projected")
    args = dict(
        kind="horizontal",
        field="theta_anomaly",
        inputs=[dict(path=str(target), domain="d01")],
        reference=dict(path=ref["source"], domain="d01"),
        radius=10,
        inner=12.0,
        outer=22.0,
        height=900.0,
    )
    result = perform(tmp_path, args)
    assert result["reference"]["distance_basis"] == "nominal_projected"
    assert result["reference"]["dx"] == 1000.0
    assert any("投影" in message for message in result["warnings"])


def test_rotation_not_required_for_earth_fixed_thermodynamics(tmp_path):
    s = projected(tmp_path, cos=0.0, sin=0.0)
    point = data.track(s)[0]
    target = data.volume(s, point, 0, radius=5.0, physics="theta_anomaly")
    assert "motion" not in target
    assert np.isfinite(target["temp"]).all()
