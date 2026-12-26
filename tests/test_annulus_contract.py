"""The UI, confirmed range and stored sampling must all mean radius in km."""

from pathlib import Path
import re

import pytest

from wrf_processing_v3.sample import demo
from wrf_webvis.app.services.analysis import perform
from wrf_webvis.app.storage.board import cards


def test_annulus_reference_form_and_confirmation_use_radius():
    static = Path(__file__).resolve().parents[1] / "src" / "wrf_webvis" / "app" / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    for key, label in (("inner", "内半径"), ("outer", "外半径")):
        assert re.search(rf'{label}\s*·\s*km\s*<input\s+id="{key}"', html)
    assert "参考环带外半径" in (static / "app.js").read_text(encoding="utf-8")


def case(tmp_path):
    one_km, _ = demo(tmp_path / "data")
    return dict(
        inputs=[dict(path=str(one_km), domain="d01")],
        kind="horizontal", time=900, field="theta_anomaly", height=900, inner=4, outer=8,
    )


def test_invalid_radii_explain_the_physical_quantity(tmp_path):
    req = case(tmp_path)
    with pytest.raises(ValueError, match="内半径.*外半径.*km"):
        perform(tmp_path, dict(req, outer=req["inner"]))
    assert not cards(tmp_path)


def test_saved_reference_radii_match_the_sampled_circles(tmp_path):
    req = case(tmp_path)
    perform(tmp_path, req)
    saved, = cards(tmp_path)
    assert saved["ring"] == [4, 8]
    assert saved["ring_unit"] == "km" and saved["ring_quantity"] == "radius"
    info, = saved["environment"]
    assert (info["inner_km"], info["outer_km"], info["radii_count"]) == (4, 8, 5)
    assert info["environment_theta_K"] == pytest.approx(305.98294, abs=1e-4, rel=0)


def test_confirm_reduces_only_outer_radius_and_preserves_request(tmp_path):
    req = dict(case(tmp_path), outer=80)
    prompt = perform(tmp_path, req)
    assert prompt["status"] == "confirm" and prompt["ring"] is True
    assert (prompt["limit"], prompt["requested"]) == (40, 80)
    assert not cards(tmp_path)
    perform(tmp_path, dict(req, accept_outer=40))
    saved, = cards(tmp_path)
    assert saved["request"]["outer"] == 80 and saved["ring"] == [4, 40]
    assert saved["environment"][0]["radii_count"] == 37
    assert any("外半径" in w and "80" in w and "40" in w for w in saved["warnings"])
