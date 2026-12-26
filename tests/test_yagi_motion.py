"""Replay the published Yagi centre tracks, without requiring any WRF downloads."""

import json
from pathlib import Path

import numpy as np
import pytest
from pyproj import Proj

from wrf_processing_v3 import data


@pytest.mark.parametrize("scheme,count", [("THOM", 24), ("WDM6", 23)])
def test_translation_on_published_track(monkeypatch, scheme, count):
    report = Path(__file__).resolve().parents[1] / "docs/yagi-2024/report.json"
    rows = sorted(
        (r for r in json.loads(report.read_text(encoding="utf-8"))["files"]
         if r["name"].endswith("_" + scheme)),
        key=lambda r: r["time"],
    )
    assert len(rows) == count
    # Fix the previously verified centres. Only the coordinates at those points
    # enter the translation calculation. No pressure field is reconstructed.
    shape = (426, 471)
    records = [dict(date=r["time"], elapsed=60 * r["xtime_minutes"]) for r in rows]
    series = dict(records=records, shape=shape, dx=1000.0, dy=1000.0, projection=1)
    corrections = {
        str(i): dict(x=r["x"], y=r["y"], exact=True, date=r["time"]) for i, r in enumerate(rows)
    }

    def surface(s, j):
        def plane(value):
            return np.broadcast_to(float(value), shape)

        r = rows[j]
        return plane(r["max_wind_ms"]), plane(r["pressure_hpa"]), (plane(r["lon"]), plane(r["lat"]))

    monkeypatch.setattr(data, "surface", surface)
    track = data.track(series, corrections=corrections)
    for i, p in enumerate(track):
        # Independently project into local metres, then fit a line or quadratic.
        local = Proj(proj="aeqd", ellps="WGS84", lon_0=rows[i]["lon"], lat_0=rows[i]["lat"])
        neighbors = rows[max(i - 1, 0) : i + 2]
        xy = np.array([local(r["lon"], r["lat"]) for r in neighbors])
        dt = [60 * (r["xtime_minutes"] - rows[i]["xtime_minutes"]) for r in neighbors]
        derivative = np.linalg.solve(np.vander(dt, increasing=True), xy)[1]
        np.testing.assert_allclose(p["earth_motion"], derivative, atol=1e-8, rtol=0)
