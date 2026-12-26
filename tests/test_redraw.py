"""Regression cases from the public release review. Only disposable data is edited."""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from wrf_processing_v3.data import demo
from wrf_webvis.app.services import analysis
from wrf_webvis.app.main import create_app


@pytest.fixture
def args(tmp_path):
    a, b = demo(tmp_path / "input")
    return dict(kind="horizontal", time=900, radius=6,
                inputs=[dict(path=str(p), domain="d01") for p in (a, b)])


def edit_wind(path, *, preserve_time=False):
    from netCDF4 import Dataset
    old = path.stat()
    with Dataset(path, "r+") as ds:
        ds["U10"][:] = ds["U10"][:] + 25
    os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns + (0 if preserve_time else 10**9)))
    if preserve_time:
        assert old.st_size == path.stat().st_size
        assert old.st_mtime_ns == path.stat().st_mtime_ns


def test_manifest_and_runtime_agree(tmp_path, args):
    with TestClient(create_app(tmp_path, "key"), base_url="http://127.0.0.1") as client:
        info = client.get("/api/info", headers={"X-WebVis": "key"}).json()
    result = analysis.perform(tmp_path, args)
    assert result["version"] == info["version"]
    assert len(result["build_id"]) == 64 and result["build_id"] == info["build_id"]
    p = result["provenance"]
    assert p["schema"] == 1 and p["mode"] == "quick" and len(p["files"]) == 2
    assert all("sha256" not in f for f in p["files"])
    assert [s["method"] for s in p["selections"]] == ["min", "min"]
    assert [s["dx"] for s in p["selections"]] == [1000, 3000]
    assert result["actual"] == 6
    for i, s in enumerate(result["sources"]):
        r = s["records"][s["index"]]
        assert r["date"].endswith("00:15:00") and r["i"] == [3, 1][i]
    again = analysis.perform(tmp_path, dict(args, redraw_of=result["id"]))
    assert again["redraw"]["status"] == "matched" and again["id"] != result["id"]


def test_cli_build_info(monkeypatch, capsys):
    from wrf_webvis.app import main
    monkeypatch.setattr(sys, "argv", ["webvis", "--version"])
    with pytest.raises(SystemExit) as e:
        main.main()
    assert e.value.code == 0
    from wrf_webvis.build_info import runtime_build
    assert capsys.readouterr().out.strip() == "WRF-TC-WebVis {version} ({build_id})".format(**runtime_build())


def test_changed_wind_requires_specific_confirmation(tmp_path, args):
    old = analysis.perform(tmp_path, args)
    saved = tmp_path / old["id"] / "manifest.json"
    original = saved.read_bytes()
    req = dict(args, redraw_of=old["id"])
    file = Path(args["inputs"][0]["path"])
    edit_wind(file)
    first = analysis.perform(tmp_path, req)
    assert first["status"] == "confirm" and first["source"] and first["reason"] == "changed"
    assert len(list(tmp_path.glob("*/manifest.json"))) == 1
    assert file.name in first["detail"]
    edit_wind(file)
    second = analysis.perform(tmp_path, dict(req, accept_source=first["token"]))
    assert second["status"] == "confirm" and first["token"] != second["token"]
    new = analysis.perform(tmp_path, dict(req, accept_source=second["token"]))
    assert new["status"] == "ok" and new["redraw"]["status"] == "changed"
    assert new["redraw"]["confirmed"] and "accept_source" not in new["request"]
    assert "来源" in " ".join(new["warnings"]) and saved.read_bytes() == original
    with np.load(saved.with_name("values.npz")) as a, np.load(tmp_path / new["id"] / "values.npz") as b:
        assert np.max(abs(b["field_0"] - a["field_0"])) > 40


def test_full_detects_same_stat_change_and_cannot_be_downgraded(tmp_path, args):
    req = dict(args, verification="sha256")
    card = analysis.perform(tmp_path, req)
    path = Path(args["inputs"][0]["path"])
    f = next(f for f in card["provenance"]["files"] if f["path"] == str(path))
    assert f["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    edit_wind(path, preserve_time=True)
    check = analysis.perform(tmp_path, dict(args, redraw_of=card["id"], verification="quick"))
    assert check["status"] == "confirm" and check["reason"] == "changed"
    assert "SHA-256" in check["detail"]


def test_legacy_card_unverified_and_missing_parent_rejected(tmp_path, args):
    card = analysis.perform(tmp_path, args)
    path = tmp_path / card["id"] / "manifest.json"
    card.pop("provenance", None)
    card.pop("build_id", None)
    path.write_text(json.dumps(card), encoding="utf8")
    req = dict(args, redraw_of=card["id"])
    check = analysis.perform(tmp_path, req)
    assert check["reason"] == "unverified" and "来源未验证" in check["detail"]
    new = analysis.perform(tmp_path, dict(req, accept_source=check["token"]))
    assert new["redraw"]["status"] == "unverified" and new["provenance"]["schema"] == 1
    for cid in ("../oops", "0" * 32):
        with pytest.raises((ValueError, FileNotFoundError)):
            analysis.perform(tmp_path, dict(req, redraw_of=cid))


def test_reference_and_record_selection_are_checked(tmp_path, args):
    first, ref = args["inputs"]
    req = dict(args, inputs=[first], field="theta_anomaly", reference=ref,
               inner=3, outer=9, height=900)
    card = analysis.perform(tmp_path, req)
    assert card["provenance"]["selections"][1]["role"] == "reference"
    assert len(card["provenance"]["files"]) == 2
    changed = dict(req, redraw_of=card["id"])
    result = analysis.perform(tmp_path, dict(changed, inputs=[dict(first, start="2024-08-01T00:15:00")]))
    assert result["reason"] == "changed"
    edit_wind(Path(ref["path"]))
    assert analysis.perform(tmp_path, changed)["reason"] == "changed"


def test_inputs_changed_while_drawing_never_published(tmp_path, args, monkeypatch):
    from wrf_webvis.app.plotting import draw
    def mutate(*unused):
        edit_wind(Path(args["inputs"][0]["path"]))
        return {}
    monkeypatch.setattr(draw, "draw", mutate)
    with pytest.raises(ValueError, match="变化"):
        analysis.perform(tmp_path, args)
    assert not list(tmp_path.glob("*/manifest.json"))


def test_custom_selection_uses_native_indices(tmp_path, args):
    when = "2024-08-01T00:15:00"
    items = [dict(item, start=when, end=when) for item in args["inputs"]]
    req = dict(kind="custom_code", inputs=items, trusted=True)
    card = analysis.perform(tmp_path, req)
    records = card["selected_records"]
    assert [r["index"] for r in records] == [3, 1]
    assert [r["date"] for r in records] == [when, when]
    assert [r["path"] for r in records] == card["files"]
    assert [r["input"] for r in records] == [0, 1]
    assert when in card["log"] and "index=3" in card["log"]
    assert "trusted" not in card["request"]
    code = """import matplotlib.pyplot as plt
assert [r['index'] for r in RECORDS] == [3, 1]
assert RECORDS[0]['path'] == FILES[0]
plt.plot([0,1])
"""
    assert analysis.perform(tmp_path, dict(req, custom_code=code))["status"] == "ok"
    edit_wind(Path(items[0]["path"]))
    check = analysis.perform(tmp_path, dict(req, redraw_of=card["id"], custom_code="raise RuntimeError()"))
    assert check["status"] == "confirm" and check["reason"] == "changed"


def test_custom_empty_selection_never_uses_first_record(tmp_path, args):
    item = dict(args["inputs"][0], start="2040-01-01T00:00:00")
    with pytest.raises(ValueError, match="所选范围"):
        analysis.perform(tmp_path, dict(kind="custom_code", inputs=[item], trusted=True))


def test_legacy_single_domain_and_incomplete_evidence(tmp_path, args):
    old = analysis.perform(tmp_path, dict(kind="custom_code", trusted=True,
                                          inputs=[{"path": args["inputs"][0]["path"]}]))
    assert old["provenance"]["selections"][0]["domain"] == "d01"
    path = tmp_path / old["id"] / "manifest.json"
    old["provenance"]["files"][0].pop("size")
    path.write_text(json.dumps(old), encoding="utf8")
    result = analysis.perform(tmp_path, dict(old["request"], trusted=True, redraw_of=old["id"]))
    assert result["reason"] == "unverified"


def test_projected_grid_comparison_limit(tmp_path, args, monkeypatch):
    args["kind"] = "time_series"
    original = analysis._tracked

    def projected(*params):
        group = original(*params)
        group["projection"] = 1  # isolate warning policy from projection math
        return group

    monkeypatch.setattr(analysis, "_tracked", projected)
    card = analysis.perform(tmp_path, args)
    assert card["evidence"]["status"] == "research"
    assert "不同格距" in card["evidence"]["summary"]
    single = analysis.perform(tmp_path, dict(args, inputs=args["inputs"][:1]))
    assert "evidence" not in single


def test_selection_excludes_earlier_file_but_keeps_files_api(tmp_path, args, monkeypatch):
    from wrf_webvis.app.services import provenance
    source, earlier = args["inputs"]
    group, = provenance.data.scan(source["path"])
    path = Path(earlier["path"])
    first = group["records"][0]
    group["records"][0] = dict(first, path=str(path), size=path.stat().st_size,
                              mtime=path.stat().st_mtime_ns)
    monkeypatch.setattr(provenance.data, "scan", lambda *_: [group])
    when = group["records"][3]["date"]
    req = dict(kind="custom_code", inputs=[dict(source, start=when, end=when)])
    meta = dict(kind="custom_code")
    provenance.prepare(tmp_path, req, meta, lambda: None)
    assert meta["files"] == [str(path), source["path"]]
    record, = meta["selected_records"]
    assert record["path"] == source["path"] and record["index"] == 3
