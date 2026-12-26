from datetime import datetime
import numpy as np
import netCDF4 as nc
import pytest
from wrf_processing_v3.data import demo, scan, track, common, volume, gaps, recommend, choose_center


def test_native(tmp_path):
    a, b = [scan(p)[0] for p in demo(tmp_path)]
    assert [a["dx"], b["dx"]] == [1000, 3000]
    assert [len(s["records"]) for s in (a, b)] == [7, 3]
    assert common([a, b], "elapsed") == [0, 900, 1800]
    assert len(common([a, b], "date")) == 3
    ta = track(a)
    assert [(v["cx"], v["cy"]) for v in ta] == [(37 + i, 40) for i in range(7)]
    assert gaps(a, 300) == [] and gaps(b, 900) == []
    b["records"].pop(1)
    assert gaps(b, 900) == [1]
    assert common([a, b], "elapsed") == [0, 1800]
    with nc.Dataset(a["records"][0]["path"]) as ds:
        assert np.hypot(ds["U10"][0, 0, 0], ds["V10"][0, 0, 0]) == 5
    f = volume(a, ta[0], 0, 1)
    assert f["u"].shape == (5, 81, 81)
    np.testing.assert_allclose(f["z"][:, 40, 37], [100, 400, 900, 1800, 3500], atol=0.01)
    assert abs(f["p"][0, 40, 37] - 93800) < 1
    assert recommend([b, a], 20) == 1
    assert recommend([b, a], 500) is None


def test_start_and_restarts(tmp_path):
    p, q = demo(tmp_path)
    with nc.Dataset(q, "r+") as d:
        d.START_DATE = "2024-08-01_06:00:00"
        d["Times"][:] = np.array([list("2024-08-01_06:%02d:00" % m) for m in (0, 15, 30)], "S1")
    a, b = scan(p)[0], scan(q)[0]
    assert common([a, b], "date") == []
    assert common([a, b], "elapsed") == [0, 900, 1800]
    with nc.Dataset(p, "r+") as d:
        d["Times"][1] = d["Times"][0]
    with pytest.raises(ValueError, match="重复"):
        scan(p)


def test_non_square_two_systems():
    y, x = np.indices((55, 101))
    for j in range(4):
        field = 1000 - np.maximum(
            (10 - j) * np.exp(-((x - 25 - j) ** 2 + (y - 20) ** 2) / 16),
            (8 + j) * np.exp(-((x - 81) ** 2 + (y - 20) ** 2) / 16),
        )
        assert choose_center(field, 1000, 2000, (25 + j, 20), 15000) == (25 + j, 20)
    field[31, 25] = 900
    assert choose_center(field, 1000, 2000, (25, 20), 15000) == (28, 20)


def test_no_grid_or_bad_unit(tmp_path):
    p, _ = demo(tmp_path)
    with nc.Dataset(p, "r+") as d:
        d.delncattr("DY")
    with pytest.raises(ValueError, match="DY"):
        scan(p)
    with nc.Dataset(p, "r+") as d:
        d.DY = 1000
        d["U10"].units = "knots"
    with pytest.raises(ValueError, match="U10"):
        track(scan(p)[0])


def test_original_pcc():
    from wrf_processing_v3.pcc import find_pressure_center

    y, x = np.indices((301, 301))
    field = 1000 - 50 * np.exp(-((x - 150) ** 2 + (y - 150) ** 2) / 500)
    assert find_pressure_center(field)[:2] == (150, 150)
