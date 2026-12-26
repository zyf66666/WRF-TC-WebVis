"""Use a fake transport and clock. Tests never fetch the 48 GB archive."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from urllib.error import HTTPError

import pytest


@pytest.fixture
def ci():
    spec = spec_from_file_location("ci", Path(__file__).parents[1] / "scripts/fetch_yagi_ci.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_files_are_planned_once_with_final_pair_first(ci):
    rows = ci.inventory()
    assert len({row["name"] for row in rows}) == len(rows) == 47
    assert rows[:2] == ci.yagi.select_files()[-2:]
    assert sum(r["size"] for r in rows) == 48_426_487_076


def test_late_recovery_uses_same_directory_and_honours_retry_after(ci, tmp_path, monkeypatch):
    entry = ci.inventory()[0]
    waits = []
    attempts = []

    def receive(row, root):
        attempts.append((row, root))
        if len(attempts) == 1:
            raise HTTPError("test", 429, "", {"Retry-After": "97"}, None)
        if len(attempts) <= 6:
            raise HTTPError("test", 504, "", {}, None)
        return root / row["name"]

    monkeypatch.setattr(ci.yagi, "download", receive)
    ci.receive(entry, tmp_path, pause=waits.append)
    assert attempts == [(entry, tmp_path)] * 7
    assert waits[0] >= 97 and len(waits) == 6
    assert all(60 <= n <= 300 for n in waits)


@pytest.mark.parametrize("code", [401, 403, 404, 504])
def test_permanent_errors_stop_and_retries_are_bounded(ci, tmp_path, monkeypatch, code):
    def fail(*args):
        raise HTTPError("test", code, "", {}, None)

    monkeypatch.setattr(ci.yagi, "download", fail)
    waits = []
    with pytest.raises(HTTPError):
        ci.receive(ci.inventory()[0], tmp_path, pause=waits.append)
    if code == 504:
        assert 6 <= len(waits) < 20
    else:
        assert not waits


def test_bad_inventory_stops_before_download(ci, monkeypatch):
    monkeypatch.setattr(ci.yagi, "select_files", lambda: [])
    with pytest.raises(ValueError):
        ci.inventory()
