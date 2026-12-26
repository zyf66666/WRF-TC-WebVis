"""Storm translation on fixed and moving WRF-shaped mass grids."""

from datetime import datetime, timedelta

import netCDF4 as nc
import numpy as np
import pytest
from pyproj import Geod

from wrf_processing_v3 import data
from wrf_processing_v3.physics import diagnose
from wrf_processing_v3.physics_grid import time_stencil, velocity
from wrf_webvis.app.services.analysis import source


def synthetic_track(tmp_path, seconds, centers, wind=(0, 0), geographic=None):
    path, _ = data.demo(tmp_path)
    start = datetime(2024, 8, 1)
    y, x = np.indices((81, 81))
    with nc.Dataset(path, "r+") as d:
        d["U"][:] = wind[0]
        d["V"][:] = wind[1]
        d["W"][:] = d["P"][:] = 0
        remaining = len(d.dimensions["Time"]) - len(seconds)
        times = [*seconds] + [seconds[-1] + 300 * i for i in range(1, remaining + 1)]
        for i, t in enumerate(times):
            stamp = (start + timedelta(seconds=t)).strftime("%Y-%m-%d_%H:%M:%S")
            d["Times"][i] = np.array(list(stamp), dtype="S1")
            d["XTIME"][i] = t / 60
        for i, (cx, cy) in enumerate(centers):
            d["SLP"][i] = 950 + ((x - cx) ** 2 + (y - cy) ** 2) * 0.02
        if geographic is not None:
            d.MAP_PROJ = 2
            dims = ("Time", "south_north", "west_east")
            for key, values in geographic.items():
                d.createVariable(key, "f8", dims)[: len(seconds)] = values
    end = start + timedelta(seconds=seconds[-1])
    return dict(path=str(path), domain="d01", end=end.isoformat())


@pytest.mark.parametrize(
    "centers, expected",
    [
        ([(40, 40), (42, 38), (45, 35)], [(20 / 3, -20 / 3)] * 3),
        ([(20, 40), (21, 40), (27, 40)], [(10 / 3, 0), (22 / 3, 0), (40 / 3, 0)]),
        ([(40, 40), (41, 40), (41, 43)], [(10 / 3, 0), (2, 8 / 3), (0, 20 / 3)]),
    ],
    ids=["uniform", "accelerating", "turning"],
)
def test_cartesian_track_matches_kernel_on_irregular_times(tmp_path, centers, expected):
    s = source(synthetic_track(tmp_path, [0, 300, 750], centers, wind=expected[1]))
    points = s["track"]
    assert [(p["cx"], p["cy"]) for p in points] == centers
    np.testing.assert_allclose([p["motion"] for p in points], expected, atol=1e-10, rtol=0)

    frames = [data.volume(s, point, i, level=1) for i, point in enumerate(points)]
    field = diagnose("agradient", frames, 1)["cen_r"]
    cx, cy = centers[1]
    np.testing.assert_allclose([field[cy + 4, cx], field[cy, cx + 4]], 0, atol=1e-12)
    for frame in frames:
        del frame["motion"]
    inferred = [velocity(frames, i, time_stencil(frames, i)) for i in range(len(frames))]
    np.testing.assert_allclose(inferred, expected, atol=1e-10, rtol=0)


def test_tracking_across_a_missing_output_keeps_gap_and_actual_seconds(tmp_path):
    item = synthetic_track(tmp_path, [0, 300, 900], [(20, 40), (21, 40), (29, 40)])
    s = source(dict(item, cadence=300))
    assert s["gaps"] == [2]
    assert s["track"][1]["motion"] == pytest.approx((20 / 3, 0))


def test_single_record_preserves_stationary_fallback(tmp_path):
    s = source(synthetic_track(tmp_path, [0], [(40, 40)]))
    point = s["track"][0]
    assert "motion" not in point
    frame = data.volume(s, point, 0)
    np.testing.assert_array_equal(velocity([frame], 0, time_stencil([frame], 0)), (0, 0))


def test_kernel_requires_grid_rotation_for_known_earth_motion():
    frames = [
        dict(t=t, dx=1000.0, dy=1000.0, cx=40, cy=40, earth_motion=(3, 4))
        for t in (0, 300)
    ]
    with pytest.raises(ValueError, match="earth_motion.*旋转.*motion"):
        velocity(frames, 0, time_stencil(frames, 0))


def test_projected_moving_nest_uses_target_tangent_plane_and_rotation(tmp_path):
    geod = Geod(ellps="WGS84")
    lon, lat = 179.95, 85.0
    # Specify displacements in the middle record's local axes. The third
    # longitude crosses the dateline and the grid index stays fixed throughout.
    before = geod.fwd(lon, lat, np.degrees(np.arctan2(-1200, -900)), 1500)
    after = geod.fwd(lon, lat, np.degrees(np.arctan2(3150, 4200)), 5250)
    assert before[0] > 0 > after[0]
    geographic = {key: [] for key in ("XLONG", "XLAT", "COSALPHA", "SINALPHA")}
    y, x = (np.indices((81, 81)) - 40) * 1000
    for (center_lon, center_lat), (c, sn) in zip(
        [before[:2], (lon, lat), after[:2]], [(1, 0), (0.8, -0.6), (0, 1)]
    ):
        east, north = c * x - sn * y, sn * x + c * y
        glon, glat, _ = geod.fwd(
            np.full(x.shape, center_lon),
            np.full(x.shape, center_lat),
            np.degrees(np.arctan2(east, north)),
            np.hypot(east, north),
        )
        for key, value in zip(geographic, [glon, glat, np.full(x.shape, c), np.full(x.shape, sn)]):
            geographic[key].append(value)

    item = synthetic_track(tmp_path, [0, 300, 750], [(40, 40)] * 3, geographic=geographic)
    s = source(item)
    points = s["track"]
    assert [(p["cx"], p["cy"], p["flag"]) for p in points] == [(40, 40, "")] * 3
    # Endpoints use the back-azimuth at each endpoint. The last record's
    # backward displacement points opposite to its forward-in-time velocity.
    first_dir, last_dir = np.radians([before[2], after[2]])
    expected = [
        5 * np.array([np.sin(first_dir), np.cos(first_dir)]),
        (26 / 5, 83 / 15),
        (-5250 / 450) * np.array([np.sin(last_dir), np.cos(last_dir)]),
    ]
    np.testing.assert_allclose([p["earth_motion"] for p in points], expected, atol=1e-9, rtol=0)
    frame = data.volume(s, points[1], 1, radius=5.0)
    u, v = expected[1]
    np.testing.assert_allclose(
        frame["motion"], [0.8 * u - 0.6 * v, 0.6 * u + 0.8 * v], atol=1e-9, rtol=0
    )


def ideal_nest(tmp_path, shifts, centers):
    item = synthetic_track(tmp_path, [0, 300, 750], centers)
    y, x = np.indices((81, 81))
    with nc.Dataset(item["path"], "r+") as d:
        for key, a, index in (("XLONG", x, 0), ("XLAT", y, 1)):
            v = d.createVariable(key, "f4", ("Time", "south_north", "west_east"))
            for i, offset in enumerate(shifts):
                v[i] = 15 + (a + offset[index]) * 0.01
    return item


def test_moving_ideal_nest_keeps_storm_fixed_in_reference_frame(tmp_path):
    from wrf_webvis.app.services.analysis import perform

    shifts = [(0, 0), (5, -5), (-5, 0)]
    centers = [(40 - i, 40 - j) for i, j in shifts]
    item = ideal_nest(tmp_path, shifts, centers)
    # The search window is smaller than the jump in grid origin.
    item["search_km"] = 1
    points = source(item)["track"]
    assert [(p["cx"], p["cy"]) for p in points] == centers
    np.testing.assert_allclose([p["motion"] for p in points], 0, atol=1e-12)
    card = perform(tmp_path, dict(kind="track", axis="elapsed", inputs=[item]))
    with np.load(tmp_path / card["id"] / "values.npz") as a:
        np.testing.assert_array_equal(a["x_0"], [0, 0, 0])
        np.testing.assert_array_equal(a["y_0"], [0, 0, 0])


def test_ideal_nest_motion_includes_shift_with_stationary_grid_indices(tmp_path):
    item = ideal_nest(tmp_path, [(0, 0), (2, -2), (5, -5)], [(40, 40)] * 3)
    for p in source(item)["track"]:
        np.testing.assert_allclose(p["motion"], [20 / 3, -20 / 3], atol=1e-12)


@pytest.mark.parametrize("offset", [0.5, 81])
def test_ideal_nest_cannot_silently_guess_misaligned_grid_motion(tmp_path, offset):
    item = ideal_nest(tmp_path, [(0, 0), (offset, 0), (0, 0)], [(40, 40)] * 3)
    with pytest.raises(ValueError, match="移动网格"):
        source(item)


def test_moving_ideal_nest_requires_both_labels(tmp_path):
    item = ideal_nest(tmp_path, [(0, 0), (2, -2), (5, -5)], [(40, 40)] * 3)
    with nc.Dataset(item["path"], "r+") as d:
        d.renameVariable("XLAT", "removed")
    with pytest.raises(ValueError, match="XLAT"):
        source(item)


def test_moving_ideal_nest_rejects_folded_new_boundary(tmp_path):
    item = ideal_nest(tmp_path, [(0, 0), (3, 0), (3, 0)], [(40, 40)] * 3)
    with nc.Dataset(item["path"], "r+") as d:
        d["XLONG"][1, :, -3:] = d["XLONG"][0, :, :3]
    with pytest.raises(ValueError, match="移动网格"):
        source(item)


def test_motion_enters_cropped_diagnostics_once(tmp_path):
    item = ideal_nest(tmp_path, [(0, 0), (2, 0), (5, 0)], [(40, 40)] * 3)
    with nc.Dataset(item["path"], "r+") as d:
        d["U"][:] = 20 / 3
    s = source(item)
    frames = [data.volume(s, p, i, radius=6) for i, p in enumerate(s["track"])]
    for kind, key in (("agradient", "cen_r"), ("budget", "vtb_radial")):
        field = diagnose(kind, frames, 1)[key]
        assert np.isfinite(field).any()
        assert np.nanmax(abs(field)) < 1e-10


def test_labels_outside_selected_time_do_not_disable_registration(tmp_path):
    from pathlib import Path

    item = ideal_nest(tmp_path, [(0, 0), (2, 0), (5, 0)], [(40, 40)] * 3)
    folder = tmp_path / "experiment"
    folder.mkdir()
    Path(item["path"]).rename(folder / "wrfout_moving.nc")
    # An earlier file of the same domain omits the coordinate variables.
    other, _ = data.demo(tmp_path / "old")
    with nc.Dataset(other, "r+") as f:
        for i in range(7):
            stamp = f"2024-07-31_23:{i * 5:02}:00"
            f["Times"][i] = np.array(list(stamp), dtype="S1")
    other.rename(folder / "wrfout_earlier.nc")
    item.update(path=str(folder), start="2024-08-01T00:00:00")
    for point in source(item)["track"]:
        np.testing.assert_allclose(point["motion"], [20 / 3, 0], atol=1e-12)
    del item["start"]
    with pytest.raises(ValueError, match="XLAT"):
        source(item)
