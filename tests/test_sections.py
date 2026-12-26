"""Analytic checks for the axes, physical sampling and missing-data contract."""

import numpy as np
import pytest

from wrf_processing_v3.sections import section


def frame(t=0, cx=21.25, cy=17.5):
    """Solid rotation with height-dependent ascent on a rectangular grid."""
    y, x = np.indices((36, 44))
    x = (x - cx) * 0.5
    y = (y - cy) * 0.75
    z = np.array([100.0, 450.0, 1550.0, 3000.0])[:, None, None] + 2 * x + 3 * y
    return dict(
        dx=500.0,
        dy=750.0,
        cx=cx,
        cy=cy,
        t=t,
        level=1,
        z=z,
        u=-2 * y + 0 * z,
        v=2 * x + 0 * z,
        w=0.01 * z + t / 3600,
    )


def test_time_radius_tracks_moving_center_and_propagating_peak():
    frames = []
    for h in (0, 1.5, 3):
        f = frame(h * 3600, 20.25 + h, 18 - h)
        r = np.hypot(f["u"], f["v"]) / 2
        f["w"] = np.exp(-(((r - (2 + h)) / 0.8) ** 2))
        frames.append(f)
    t, r, values, xt, yr, unit = section("time_radius", frames, 0, 8, "w", 0.5)
    np.testing.assert_allclose(t, [0, 1.5, 3])
    assert values.shape == (len(r), 3)
    np.testing.assert_allclose(r[np.argmax(values, axis=0)], 2 + t)
    assert "h" in xt and "km" in yr and unit == "m/s"


@pytest.mark.parametrize("field, sign", [("speed", 1), ("tangential", -1)])
def test_solid_body_rotation_signed_and_stagger_free(field, sign):
    f = frame()
    f["u"] *= -1
    f["v"] *= -1
    r, z, data, *_ = section("radius_height", [f], 0, 5.2, field, 1, [200, 900])
    assert r[0] == 0 and r[-1] == 5.2
    np.testing.assert_allclose(z, [200, 900])
    np.testing.assert_allclose(data[:, 1:], np.tile(sign * 2 * r[1:], (2, 1)), atol=1e-10)
    if field == "tangential":
        assert np.isnan(data[:, 0]).all()
    else:
        np.testing.assert_allclose(data[:, 0], 0, atol=1e-12)


def test_nonuniform_sloping_layers_time_height_and_no_extrapolation():
    t, z, a, *_ = section(
        "time_height", [frame(), frame(7200)], 0, 4, "w", heights_m=[0, 375, 900, 2300, 3500]
    )
    np.testing.assert_allclose(t, [0, 2])
    assert np.isnan(a[[0, -1]]).all()
    np.testing.assert_allclose(a[1:-1], z[1:-1, None] * 0.01 + t)


def test_time_height_area_weighting_of_solid_rotation():
    _, _, a, *_ = section("time_height", [frame()], 0, 6, "tangential", dr_km=1, heights_m=[800])
    # Mean of 2r on a disk = 4R/3.
    np.testing.assert_allclose(a, [[8]], atol=1e-10)


def test_wave_phase_crosses_seam_and_uses_outer_annulus():
    frames = []
    for h, phase in enumerate([355, 0, 10]):
        f = frame(h * 3600)
        p = np.deg2rad(phase)
        f["w"] = (np.cos(p) * f["v"] - np.sin(p) * f["u"]) / 2
        frames.append(f)
    t, az, a, *_ = section("time_azimuth", frames, 0, 6, "w", 2)
    np.testing.assert_array_equal(az, np.arange(360))
    np.testing.assert_array_equal(az[a.argmax(axis=0)], [355, 0, 10])
    r_mean = (2 / 3) * (6**3 - 4**3) / (6**2 - 4**2)
    expected = r_mean * np.cos(np.deg2rad(az[:, None] - [355, 0, 10]))
    np.testing.assert_allclose(a, expected, atol=1e-10)
    assert a.shape == (360, len(t))


def test_height_azimuth_selects_frame_and_masks_outside_grid():
    f = frame(3600, cx=2, cy=15)
    az, z, a, *_ = section("height_azimuth", [frame(), f], 1, 5, "w", heights_m=[350, 1000])
    assert a.shape == (len(z), len(az))
    np.testing.assert_allclose(a[:, 0], z * 0.01 + 1)
    assert np.isnan(a[:, 180]).all()


def test_missing_levels_are_not_bridged_or_mixed_with_exact_nodes():
    f = frame()
    f["z"][:] = np.array([100, 450, 1550, 3000])[:, None, None]
    f["w"] = np.ma.array(0.01 * f["z"])
    f["w"][1] = np.ma.masked
    _, _, a, *_ = section(
        "radius_height", [f], 0, 3, "w", heights_m=[100, 300, 450, 1000, 1550, 2000]
    )
    assert np.isnan(a[[1, 2, 3]]).all()
    np.testing.assert_allclose(a[[0, 4, 5], 1], [1, 15.5, 20])


def test_native_level_and_partial_circle_is_not_a_whole_ring_mean():
    f = frame(cx=4, cy=8)
    f["w"][:] = np.arange(4)[:, None, None]
    f["level"] = 2
    _, r, a, *_ = section("time_radius", [f], 0, 4, "w", 1)
    np.testing.assert_allclose(a[r <= 2], 2)
    assert np.isnan(a[r > 2]).all()


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(radius_km=0),
        dict(dr_km=-1),
        dict(heights_m=[800, 500]),
        dict(field="bad"),
        dict(kind="bad"),
        dict(radius_km=np.inf),
    ],
)
def test_invalid_parameters(kwargs):
    opts = dict(kind="radius_height", frames=[frame()], index=0, radius_km=4)
    with pytest.raises(ValueError):
        section(**{**opts, **kwargs})


def test_time_order_cannot_be_ambiguous():
    with pytest.raises(ValueError):
        section("time_radius", [frame(3600), frame(3600)], 0, 4)


def test_default_height_axis_and_multiple_strips():
    f = frame(cx=22, cy=18)
    r, z, a, *_ = section("radius_height", [f], 0, 6.5, "w", dr_km=0.125)
    np.testing.assert_allclose(z, [100, 450, 1550, 3000])
    assert len(r) == 53
    np.testing.assert_allclose(a[1], 4.5)
    np.testing.assert_allclose(a[2], 15.5)


def test_temporal_disk_spans_multiple_strips():
    _, _, a, *_ = section(
        "time_height", [frame(), frame(1800)], 0, 7, "w", dr_km=0.25, heights_m=[1100]
    )
    np.testing.assert_allclose(a, [[11, 11.5]])


def test_non_monotone_geometry_does_not_interpolate():
    f = frame()
    f["z"][1] = f["z"][0]
    _, _, a, *_ = section("radius_height", [f], 0, 3, heights_m=[1000])
    assert np.isnan(a).all()
