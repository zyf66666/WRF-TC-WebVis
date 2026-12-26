"""Deterministic cancellation and directory-scan regressions."""

from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3 import data
from wrf_webvis.app import main
from wrf_webvis.app.services import analysis, provenance


def catalog(folder, count=3):
    folder.mkdir()
    start = datetime(2024, 1, 1)
    for i in range(count):
        with nc.Dataset(folder / f"wrfout_{i:03d}.nc", "w", format="NETCDF3_64BIT_OFFSET") as d:
            d.DX = d.DY = 1000.0
            for dim, size in (("Time", 1), ("DateStrLen", 19), ("south_north", 3), ("west_east", 3)):
                d.createDimension(dim, size)
            stamp = (start + timedelta(hours=i)).strftime("%Y-%m-%d_%H:%M:%S")
            d.createVariable("Times", "S1", ("Time", "DateStrLen"))[0, :] = np.array(list(stamp), "S1")
    return folder


def request(path, kind="track"):
    return dict(kind=kind, inputs=[dict(path=str(path), domain="d01")])


def test_cancel_after_first_header_stops_catalog_and_does_not_publish(tmp_path, monkeypatch):
    source = catalog(tmp_path / "inputs")
    board = tmp_path / "board"
    event = threading.Event()
    opened = []
    original = data.open_dataset

    @contextmanager
    def open_dataset(path):
        opened.append(Path(path).name)
        with original(path) as dataset:
            yield dataset
        event.set()

    monkeypatch.setattr(data, "open_dataset", open_dataset)
    with pytest.raises(ValueError, match="已取消"):
        analysis.perform(board, request(source), event)
    assert opened == ["wrfout_000.nc"]
    assert not list(board.iterdir())


def test_scan_does_not_stat_unrelated_entries(tmp_path, monkeypatch):
    source = catalog(tmp_path / "inputs")
    ignored = {"unrelated.bin", "wrfout_interrupted.part"}
    for name in ignored:
        (source / name).touch()
    original = Path.is_file

    def is_file(path):
        assert path.name not in ignored
        return original(path)

    monkeypatch.setattr(Path, "is_file", is_file)
    (series,) = data.scan(source)
    assert len(series["records"]) == 3


def test_scan_keeps_native_record_indices_across_timestamp_batches(tmp_path):
    path = tmp_path / "wrfout_many_times.nc"
    count = 300
    start = datetime(2024, 1, 1)
    stamps = [
        (start + timedelta(hours=i)).strftime("%Y-%m-%d_%H:%M:%S")
        for i in reversed(range(count))
    ]
    with nc.Dataset(path, "w", format="NETCDF3_64BIT_OFFSET") as d:
        d.DX = d.DY = 1000.0
        for dim, length in (("Time", count), ("DateStrLen", 19), ("south_north", 3), ("west_east", 3)):
            d.createDimension(dim, length)
        d.createVariable("Times", "S1", ("Time", "DateStrLen"))[:] = np.array(list(map(list, stamps)), "S1")
    (series,) = data.scan(path, start.isoformat())
    assert [r["i"] for r in series["records"]] == list(reversed(range(count)))
    assert [r["elapsed"] for r in series["records"]] == [3600 * i for i in range(count)]


def test_cancel_during_quick_source_check_stops_next_file(tmp_path, monkeypatch):
    source = catalog(tmp_path / "inputs")
    board = tmp_path / "board"
    event = threading.Event()
    inspected = []
    original = provenance._stat

    def inspect(file):
        original(file)
        inspected.append(Path(file["path"]).name)
        event.set()

    monkeypatch.setattr(provenance, "_stat", inspect)
    with pytest.raises(ValueError, match="已取消"):
        analysis.perform(board, request(source), event)
    assert inspected == ["wrfout_000.nc"]
    assert not list(board.iterdir())


def test_cancel_between_volume_variables(tmp_path, monkeypatch):
    source, _ = data.demo(tmp_path / "inputs")
    board = tmp_path / "board"
    event = threading.Event()
    read_after_cancel = []
    original = data.get

    def read(dataset, key, *args, **kwargs):
        if event.is_set():
            read_after_cancel.append(key)
        result = original(dataset, key, *args, **kwargs)
        if key == "HGT":
            event.set()
        return result

    monkeypatch.setattr(data, "get", read)
    with pytest.raises(ValueError, match="已取消"):
        analysis.perform(board, dict(request(source, "time_height"), radius=12), event)
    assert event.is_set() and not read_after_cancel
    assert not list(board.iterdir())


def test_cancel_waiting_for_hdf5_lock_without_starting_job(tmp_path):
    source = catalog(tmp_path / "inputs")
    board = tmp_path / "board"
    headers = {"X-WebVis": "local"}
    with TestClient(main.create_app(board, "local"), base_url="http://127.0.0.1", headers=headers) as app:
        with main.IO:
            job = app.post("/api/jobs", json=request(source)).json()["job"]
            assert app.post(f"/api/jobs/{job}/cancel").json() == {"status": "cancelling"}
            # A liveness guard only. The lock stays held throughout the assertion.
            deadline = time.monotonic() + 5
            while True:
                result = app.get(f"/api/jobs/{job}").json()
                if result["status"] != "running" or time.monotonic() >= deadline:
                    break
                time.sleep(0.01)
            assert result == {"status": "error", "detail": "已取消"}
            assert not list(board.iterdir())
