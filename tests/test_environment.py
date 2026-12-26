"""Synthetic annuli with different grids, levels, terrain and wind profiles."""

import json

import numpy as np
import pytest


def frame(step=1000.0, n=17, ref=False):
    heights = [100.0, 500.0, 9000.0, 13000.0] if ref else [200.0, 1500.0, 11500.0]
    pressures = [95000.0, 80000.0, 38000.0, 12000.0] if ref else [92000.0, 55000.0, 13000.0]
    y, x = np.indices((n, n), dtype=float)
    cx, cy = n // 2, n // 2
    x = (x - cx) * step / 1000
    z = np.array(heights)[:, None, None] + np.zeros_like(x)
    p = np.array(pressures)[:, None, None] + np.zeros_like(x)
    theta = 300 + 0.002 * z + (0 if ref else 4.0) + 0.5 * x
    speed = (85000.0 - p) / 65000.0
    return dict(
        dx=step,
        dy=step * 1.5,
        level=1,
        cx=cx,
        cy=cy,
        date="2024-08-02_12:00:00",
        t=600.0,
        z=z,
        p=p,
        temp=theta * (p / 100000) ** (287 / 1004),
        terrain=x * 0 + 300 * ref,
        u=3 * speed + 5,
        v=4 * speed - 2,
    )


def test_theta_uses_agl_in_both_domains():
    from wrf_processing_v3.environment import environment

    target, ref = frame(), frame(2000.0, 13, True)
    result, units, meta = environment("theta_anomaly", target, ref, 2, 6, 400.0)
    assert result.shape == (17, 17) and units == "K"
    assert meta["environment_theta_K"] == pytest.approx(300.8)
    np.testing.assert_allclose(result[8], 4 + 0.5 * (np.arange(17) - 8), atol=1e-10)
    json.dumps(meta, allow_nan=False)


def test_same_grid_and_radius_weighting():
    from wrf_processing_v3.environment import environment

    ref = frame()
    # Radius weighting differs from a plain mean, even for two circles.
    y, x = np.indices((17, 17), dtype=float)
    delta = abs(x - 8)
    ref["temp"] = (300.0 + delta[None, :, :]) * (ref["p"] / 100000) ** (287 / 1004)
    result, _, meta = environment("theta_anomaly", ref, ref, 1.0, 2.0, 200.0)
    expected = (1**2 + 2**2) / (1 + 2) * abs(np.cos(np.deg2rad(np.arange(360)))).mean()
    assert meta["environment_theta_K"] == pytest.approx(300 + expected)
    assert result[8, 8] == pytest.approx(-expected)


def test_shear_uses_pressure_and_mean_vectors():
    from wrf_processing_v3.environment import environment

    target, ref = frame(), frame(2000.0, 13, True)
    ref["u"] += (85000.0 - ref["p"]) / 65000.0 * (np.arange(13) - 6) * 4
    result, units, meta = environment("shear", target, ref, 2.0, 6.0, None)
    assert units == "m/s"
    np.testing.assert_allclose(result, 5.0)
    assert meta["u"] == pytest.approx(3.0)
    assert meta["v"] == pytest.approx(4.0)
    assert meta["magnitude"] == pytest.approx(5.0)
    assert meta["direction"] == pytest.approx(-np.degrees(np.arctan2(4.0, 3.0)))
    json.dumps(meta, allow_nan=False)


@pytest.mark.parametrize(
    "problem", ["time", "bounds", "missing", "pressure", "height", "levels", "negative", "gap"]
)
def test_invalid_reference_rejected(problem):
    from wrf_processing_v3.environment import environment

    target, ref = frame(), frame(2000.0, 13, True)
    kind, inner, outer, h = "theta_anomaly", 2.0, 6.0, 400.0
    if problem == "time":
        ref["date"] = "2024-08-02_12:05:00"
    elif problem == "bounds":
        outer = 14.0
    elif problem == "missing":
        ref["temp"][0, 6, 8] = np.nan
    elif problem == "pressure":
        kind = "shear"
        ref["p"][-1] = 30000.0
    elif problem == "height":
        h = 30.0
    elif problem == "levels":
        ref["z"][1] = 70.0
    elif problem == "negative":
        inner = -1.0
    elif problem == "gap":
        del ref["date"]
        del ref["t"]
    with pytest.raises(ValueError):
        environment(kind, target, ref, inner, outer, h)


def test_shear_reports_pressure_coverage_and_zero_direction():
    from wrf_processing_v3.environment import environment

    target = frame()
    ref = frame(ref=True)
    ref.update(u=ref["u"] * 0, v=ref["v"] * 0)
    _, _, details = environment("shear", target, ref, 2.0, 6.0, 100.0)
    assert details["magnitude"] == 0 and details["direction"] is None
    ref["p"][-1] = 34000.0
    with pytest.raises(ValueError, match=r"200.*850.*hPa"):
        environment("shear", target, ref, 2.0, 6.0, 100.0)


def test_missing_reference_variable():
    from wrf_processing_v3.environment import environment

    ref = frame(ref=True)
    del ref["p"]
    with pytest.raises(ValueError, match="p"):
        environment("shear", frame(), ref, 2.0, 6.0, 100.0)
