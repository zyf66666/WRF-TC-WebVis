"""Reduced WRF histories may have a numeric CF time axis and no Times."""

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3 import data


def history(tmp_path, units="minutes since 2024-08-01 00:00:00", calendar="standard"):
    path, _ = data.demo(tmp_path)
    with nc.Dataset(path, "r+") as f:
        f.renameVariable("Times", "omitted")
        f["XTIME"].units = units
        f["XTIME"].calendar = calendar
        f["XTIME"][:] = [0, 5, 12.5, 14, 17, 45, 60]
    return path


def test_cf_numeric_axis_preserves_native_uneven_records(tmp_path):
    s, = data.scan(history(tmp_path))
    assert [r["elapsed"] for r in s["records"]] == [0, 300, 750, 840, 1020, 2700, 3600]
    assert data.track(s)[2]["date"] == "2024-08-01T00:12:30"
    assert any("XTIME" in warning for warning in s["warnings"])


@pytest.mark.parametrize("units, calendar", [
    ("minutes", "standard"),
    ("minutes since 2024-08-01", "360_day"),
    ("minutes since unknown", "gregorian"),
])
def test_cf_clock_rejects_ambiguous_or_incompatible_dates(tmp_path, units, calendar):
    with pytest.raises(ValueError, match="XTIME"):
        data.scan(history(tmp_path, units, calendar))


def test_cf_clock_rejects_missing_stamp(tmp_path):
    path = history(tmp_path)
    with nc.Dataset(path, "r+") as f:
        f["XTIME"][2] = np.ma.masked
    with pytest.raises(ValueError, match="XTIME"):
        data.scan(path)


def test_explicit_times_still_authoritative(tmp_path):
    path, _ = data.demo(tmp_path)
    with nc.Dataset(path, "r+") as f:
        f["XTIME"][:] = 0
    assert data.scan(path)[0]["records"][-1]["elapsed"] == 1800


def test_averaged_wind_components_warn_in_catalog_and_plot(tmp_path):
    from wrf_webvis.app.services.analysis import perform

    path = history(tmp_path / "data")
    with nc.Dataset(path, "r+") as f:
        for k in ("U10", "V10"):
            f[k].cell_methods = "Time: mean"
    s, = data.scan(path)
    assert any("时间平均" in w and "U10" in w for w in s["warnings"])
    card = perform(tmp_path / "board", dict(
        inputs=[dict(path=str(path), domain="d01")], kind="horizontal",
        field="speed10", time=0, axis="elapsed", radius=6,
    ))
    assert any("时间平均" in w for w in card["warnings"])
