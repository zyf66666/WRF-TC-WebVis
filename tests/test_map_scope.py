"""Recompute plotted and exported ranges using only card files."""

import json

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3.data import demo
from wrf_webvis.app.services.analysis import perform


def render(folder, paths, **options):
    inputs = [dict(path=str(path), domain="d01") for path in paths]
    req = dict(inputs=inputs, radius=6, time=900, kind="horizontal")
    result = perform(folder, {**req, **options})
    base = folder / result["id"]
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    with np.load(base / "values.npz", allow_pickle=False) as archive:
        values = dict(archive)
    return manifest, values


def check_scope(m, values):
    scope = m["scope"]
    assert scope["summary"]
    assert scope["half_width_km"] == m["actual"]
    assert set(scope["arrays"]) == {name for name, a in values.items() if a.ndim == 2}
    for name, info in scope["arrays"].items():
        a = values[name]
        x, y = values[info["x"]], values[info["y"]]
        xkeep, ykeep = abs(x) <= m["actual"], abs(y) <= m["actual"]
        mask = ykeep[:, None] & xkeep[None, :]
        assert info["stored"]["shape"] == list(a.shape)
        assert info["window"]["shape"] == [ykeep.sum(), xkeep.sum()]
        for key, raw in (("stored", a), ("window", a[mask]), ("outside", a[~mask])):
            stats = info[key]
            valid = raw[np.isfinite(raw)]
            assert stats["points"] == raw.size
            assert stats["finite"] == valid.size
            assert stats["minimum"] == (valid.min() if valid.size else None)
            assert stats["maximum"] == (valid.max() if valid.size else None)


def test_two_native_grids_reproduce_the_published_window(tmp_path):
    m, values = render(tmp_path, demo(tmp_path / "inputs"))
    assert set(values) == {"field_0", "field_1", "x_0", "x_1", "y_0", "y_1"}
    assert [s["records"][s["index"]]["i"] for s in m["sources"]] == [3, 1]
    assert m["unit"] == "m/s" and m["stamp"] == 900
    check_scope(m, values)
    assert m["scope"]["storage"] == "full_domain"
    assert m["scope"]["color_scale_basis"] == "window"
    for i, (n, w, peak) in enumerate([(81, 13, 30.23318241), (41, 5, 30.17192423)]):
        info = m["scope"]["arrays"][f"field_{i}"]
        assert info["plotted"]
        assert info["stored"]["shape"] == [n, n]
        assert info["window"]["shape"] == [w, w]
        assert info["stored"]["maximum"] == pytest.approx(peak, abs=1e-5)
        assert info["window"]["maximum"] == pytest.approx(26.84577031, abs=1e-5)


def test_confirmed_window_counts_missing_points_and_has_no_outside(tmp_path):
    path, _ = demo(tmp_path / "inputs")
    with nc.Dataset(path, "r+") as d:
        d["U10"][3, 40, 40] = np.nan
    m, values = render(tmp_path, [path], radius=60, accept_radius=40)
    check_scope(m, values)
    info = m["scope"]["arrays"]["field_0"]
    assert m["scope"]["half_width_km"] == 40
    assert info["window"]["finite"] == 81**2 - 1
    assert info["outside"]["points"] == 0


def test_environment_uses_cropped_target_not_reference_annulus(tmp_path):
    path, _ = demo(tmp_path / "inputs")
    m, values = render(tmp_path, [path], field="theta_anomaly", inner=8, outer=12, radius=5.5)
    check_scope(m, values)
    assert m["scope"]["storage"] == "cropped"
    info = m["scope"]["arrays"]["field_0"]
    assert info["window"]["shape"] == [11, 11]
    assert info["stored"]["shape"] == [19, 19]
    assert m["ring"] == [8, 12]


@pytest.mark.parametrize("kind,term", [("budget", "vtb_res"), ("agradient", "cen_r")])
def test_diagnostic_halo_distinguishes_unplotted_terms_and_missing_points(tmp_path, kind, term):
    path, _ = demo(tmp_path / "inputs")
    m, values = render(tmp_path, [path], kind=kind, components=[term])
    check_scope(m, values)
    assert set(values) == set(m["terms"]) | {"x", "y"}
    scope = m["scope"]
    assert scope["storage"] == "diagnostic_halo"
    assert scope["color_scale_basis"] == "stored"
    assert [k for k, v in scope["arrays"].items() if v["plotted"]] == [term]
    info = scope["arrays"][term]
    assert info["stored"]["shape"] == [19, 19]
    assert info["window"]["shape"] == [13, 13]
    assert info["outside"]["finite"] > 0
    assert info["window"]["finite"] == 169 - (9 if kind == "agradient" else 1)
    evidence = m["evidence"]
    assert evidence["status"] == "research" and "研究性用途" in evidence["summary"]
    assert evidence["summary"] in m["warnings"]
    if kind == "budget":
        assert evidence["five_term_available"] and "摩擦" in evidence["summary"]


def test_four_term_single_record_does_not_claim_residual_or_pbl(tmp_path):
    path, _ = demo(tmp_path / "inputs")
    with nc.Dataset(path, "r+") as d:
        d.renameVariable("RUBLTEN", "NO_PBL_U")
    item = dict(path=str(path), domain="d01", start="2024-08-01T00:15:00", end="2024-08-01T00:15:00")
    m, values = render(tmp_path, [], kind="budget", inputs=[item], components=["vtb_sum"])
    assert {"vtb_tend", "vtb_res", "vtb_pbl", "vtb_sum5", "vtb_res5"}.isdisjoint(values)
    assert not m["evidence"]["five_term_available"]
    assert not m["evidence"]["tendency_available"]
    assert "五项" in m["evidence"]["summary"]
    check_scope(m, values)
