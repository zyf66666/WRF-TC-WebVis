from pathlib import Path
import threading

import netCDF4 as nc
import numpy as np
import pytest
from wrf_processing_v3 import data
from wrf_webvis.app.services.analysis import perform
from wrf_webvis.app.storage.board import cards, lock


def test_jump_blocks_motion_diagnostic(tmp_path):
    p, _ = data.demo(tmp_path)
    s = data.scan(p)[0]
    corrections = {"1": {"x": 55, "y": 40, "exact": True}}
    pts = data.track(s, corrections=corrections)
    assert "跳变" in pts[1]["flag"]
    with pytest.raises(ValueError, match="中心"):
        perform(
            tmp_path,
            dict(kind="budget", inputs=[dict(path=str(p), domain="d01", corrections=corrections)]),
        )
    assert not cards(tmp_path)


def test_manual_centre_does_not_follow_different_date(tmp_path):
    p, _ = data.demo(tmp_path)
    corrections = {"0": {"x": 40, "y": 40, "exact": True, "date": "2020-01-01T00:00:00"}}
    with pytest.raises(ValueError, match="时次"):
        data.track(data.scan(p)[0], corrections=corrections)


def test_same_grid_environment_and_cancel(tmp_path):
    p, _ = data.demo(tmp_path)
    args = dict(
        kind="horizontal",
        field="theta_anomaly",
        inputs=[dict(path=str(p), domain="d01")],
        inner=15.0,
        outer=80.0,
        height=900.0,
    )
    q = perform(tmp_path, args)
    assert q["status"] == "confirm" and q["ring"] and not cards(tmp_path)
    m = perform(tmp_path, dict(args, accept_outer=q["limit"]))
    assert m["ring"] == [15.0, 37.0]
    with np.load(tmp_path / m["id"] / "values.npz") as values:
        assert 2.5 < np.nanmax(values["field_0"]) < 3.1
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ValueError, match="取消"):
        perform(tmp_path, args, cancel)
    assert len(cards(tmp_path)) == 1


def test_shared_and_exclusive_lock(tmp_path):
    from portalocker.exceptions import LockException

    with lock(tmp_path, True), lock(tmp_path, True):
        with pytest.raises(LockException):
            with lock(tmp_path, timeout=0.1):
                pass
    with lock(tmp_path, timeout=0.1):
        pass


def test_ambiguous_grid_and_multi_domain(tmp_path):
    p, q = data.demo(tmp_path)
    with nc.Dataset(p, "r+") as d:
        d.GRID_ID = 3
    groups = data.scan(tmp_path)
    assert groups[data.recommend(groups, 20)]["domain"] == "d03"
    assert groups[data.recommend(groups, 50)]["domain"] == "d01"
    assert data.recommend(groups, 500) is None
    with nc.Dataset(p, "r+") as d:
        d.GRID_ID = 1
    with pytest.raises(ValueError, match="冲突"):
        data.scan(tmp_path)


def test_dates_different_origin_same_record(tmp_path):
    p, q = data.demo(tmp_path)
    a, b = data.scan(p)[0], data.scan(q, "2024-07-31T18:00:00")[0]
    assert data.common([a, b], "elapsed") == []
    assert len(data.common([a, b], "date")) == 3
    assert b["records"][0]["elapsed"] == 6 * 3600


def test_preview_reads_index_once_and_reports_missing_domain(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from wrf_webvis.app.main import create_app

    path = data.demo(tmp_path)[0]
    calls = []
    scan = data.scan

    def count(*args):
        calls.append(1)
        return scan(*args)

    monkeypatch.setattr(data, "scan", count)
    with TestClient(
        create_app(tmp_path, "test"), base_url="http://127.0.0.1", headers={"X-WebVis": "test"}
    ) as client:
        body = dict(path=str(path), domain="d01", index=1)
        preview = client.post("/api/preview", json=body)
        assert preview.status_code == 200 and preview.json()["shape"] == [81, 81]
        assert len(calls) == 1
        assert client.post("/api/preview", json=dict(body, domain="d99")).status_code == 400
        assert client.post("/api/preview", json=dict(body, index=-1)).status_code == 400
