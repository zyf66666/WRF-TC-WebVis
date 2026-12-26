"""Offline tests for the Yagi acceptance command. No remote data is required."""

from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path

import netCDF4 as nc
import numpy as np
import pytest

from wrf_webvis.app.services import yagi


spec = spec_from_file_location(
    "verify_yagi", Path(__file__).parents[1] / "scripts" / "verify_yagi.py"
)
verify = module_from_spec(spec)
spec.loader.exec_module(verify)


def subset(directory, hour=0, wrong_time=False):
    """Tiny surface-only derivative. It can never qualify as an original."""
    entry = yagi.select_files("THOM")[hour]
    path = directory / (entry["name"] + ".nc")
    y, x = np.indices((61, 65))
    with nc.Dataset(path, "w") as d:
        for name, length in [
            ("Time", 1),
            ("south_north", 61),
            ("west_east", 65),
            ("DateStrLen", 19),
        ]:
            d.createDimension(name, length)
        d.MAP_PROJ = 1
        d.DX = d.DY = 1000.0
        d.GRID_ID = 3
        d.START_DATE = d.SIMULATION_START_DATE = "2024-09-04_00:00:00"
        t = d.createVariable("Times", "S1", ("Time", "DateStrLen"))
        stamp = f"2024-09-05_{hour+int(wrong_time):02d}:00:00"
        t[0] = np.array(list(stamp), dtype="S1")
        for k, a, units in [
            ("PSFC", 95000 + (x - 32 + hour) ** 2 + (y - 30) ** 2, "Pa"),
            ("U10", x + 1, "m s-1"),
            ("V10", y - 1, "m s-1"),
            ("XLAT", 19 + y * 0.01, "degrees_north"),
            ("XLONG", 115 + x * 0.01, "degrees_east"),
            ("HGT", 0 * x, "m"),
        ]:
            v = d.createVariable(k, "f4", ("Time", "south_north", "west_east"))
            v.units = units
            v[0] = a
    return path


def invoke(tmp_path, root, *args):
    dest = tmp_path / "report"
    code = verify.main(["--root", str(root), "--output", str(dest), *args])
    (report,) = dest.glob("run-*/report.json")
    return code, json.loads(report.read_text(encoding="utf-8")), report.parent


def test_rejects_incomplete_official_set(tmp_path):
    code, report, _ = invoke(tmp_path, tmp_path)
    assert code == 1 and report["status"] == "failed"
    assert len(report["missing"]) == 47


def test_surface_subset_exercises_board_but_cannot_pass(tmp_path):
    subset(tmp_path)
    subset(tmp_path, 1)
    code, report, run = invoke(tmp_path, tmp_path, "--partial")
    assert code == 2 and report["status"] == "partial"
    assert report["verified_originals"] == 0
    assert len(report["missing"]) == 47
    assert report["schemes"]["THOM"]["elapsed_hours"] == [24.0, 25.0]
    assert report["common_times"] == []
    assert {"track", "time_series", "horizontal", "custom_code"} == {
        r["kind"] for r in report["plots"]
    }
    assert "budget" in report["skipped"]["THOM"]
    assert report["reopened"] == len(report["plots"])
    assert (run / "export.zip").is_file()


def test_wrong_filename_time_is_a_failure_even_in_partial_mode(tmp_path):
    p = subset(tmp_path, wrong_time=True)
    code, report, _ = invoke(tmp_path, p, "--partial")
    assert code == 1 and "Times" in report["error"]


def test_partial_header_is_never_treated_as_real_output(tmp_path):
    p = tmp_path / (yagi.select_files()[0]["name"] + ".header")
    p.write_bytes(b"CDF")
    code, report, _ = invoke(tmp_path, p, "--partial")
    assert code == 2 and report["status"] == "partial"
    assert not report["plots"] and report["verified_originals"] == 0


def test_bad_md5_is_not_a_valid_partial(tmp_path, monkeypatch):
    entry = yagi.select_files()[0]
    p = tmp_path / entry["name"]
    p.write_bytes(b"abcdefgh")
    entry["size"] = 8
    monkeypatch.setattr(yagi, "_FILES", tuple([entry, *yagi.select_files()[1:]]))
    code, report, _ = invoke(tmp_path, p, "--partial")
    assert code == 1 and "MD5" in report["error"]


def test_budget_fails_closed_on_fabricated_pbl_or_empty_support():
    a = np.ones((3, 3))
    fields = {"vtb_" + k: a for k in ("mr", "mv", "er", "ev")}
    fields.update(vtb_sum=4 * a, vtb_tend=5 * a, vtb_res=a)
    verify.check_budget(fields, False, True)
    with pytest.raises(ValueError, match="PBL"):
        verify.check_budget(dict(fields, vtb_pbl=0 * a), False, True)
    with pytest.raises(ValueError):
        verify.check_budget(dict(fields, vtb_sum=a * np.nan), False, True)
    with pytest.raises(ValueError):
        verify.check_budget(dict(fields, vtb_res=2 * a), False, True)


def add_mass_fields(path, hour):
    """Synthetic 3-D branch with two staggered horizontal axes and no PBL."""
    with nc.Dataset(path, "r+") as d:
        for name, n in (
            ("bottom_top", 6),
            ("bottom_top_stag", 7),
            ("south_north_stag", 62),
            ("west_east_stag", 66),
        ):
            d.createDimension(name, n)

        def put(key, values, units):
            z = ("bottom_top_stag" if key in {"PH", "PHB", "W"} else "bottom_top",)
            if key in {"SINALPHA", "COSALPHA", "F"}:
                z = ()
            dims = (
                ("Time",)
                + z
                + (
                    "south_north_stag" if key == "V" else "south_north",
                    "west_east_stag" if key == "U" else "west_east",
                )
            )
            v = d.createVariable(key, "f4", dims)
            v.units = units
            v[0] = values

        y, x = np.indices((61, 65))
        y, x = y - 30, x - 32 + hour
        edges = np.array([0, 200, 600, 1200, 2400, 5000, 20000])[:, None, None]
        z = (edges[1:] + edges[:-1]) / 2
        p = np.array([99000, 96000, 91000, 84500, 66000, 17000])[:, None, None]
        put("P", p - 100000 + (x * x + y * y) / 2, "Pa")
        put("PB", 100000.0, "Pa")
        put("T", z * 0.004 + (x + y) * 0.01, "K")
        put("QVAPOR", 0.01, "kg kg-1")
        put("PHB", edges * 9.81, "m2 s-2")
        put("PH", 0.0, "m2 s-2")
        put("SINALPHA", 0.0, "")
        put("COSALPHA", 1.0, "")
        put("F", 5e-5, "s-1")
        rate = (1 + z / 20000) * (0.8 + 0.03 * hour)
        put("U", 5 - rate * y[:, :1], "m s-1")
        put("V", 2 + rate * x[:1, :], "m s-1")
        put("W", 0.2 + (x - y) * 0.01 + edges * 0.0002, "m s-1")


def test_three_dimensional_data_and_missing_pbl_end_to_end(tmp_path):
    for hour in range(3):
        add_mass_fields(subset(tmp_path, hour), hour)
    code, report, run = invoke(tmp_path, tmp_path, "--partial")
    assert code == 2, report.get("error")
    assert report["status"] == "partial" and report["verified_originals"] == 0
    assert report["schemes"]["THOM"]["diagnostic_time"] == "2024-09-05T01:00:00"
    assert report["skipped"]["THOM"] == []
    assert len(report["plots"]) == report["reopened"] == 14
    (budget,) = [p for p in report["plots"] if p["kind"] == "budget"]
    assert "vtb_tend" in budget["arrays"] and "vtb_res5" not in budget["arrays"]
    reference = report["schemes"]["THOM"]["reference"]
    assert reference["east_v"] > 0
    assert reference["east_vertical"] < 0


def test_single_time_does_not_publish_a_tendency(tmp_path):
    path = subset(tmp_path)
    add_mass_fields(path, 0)
    code, report, _ = invoke(tmp_path, path, "--partial")
    assert code == 2, report.get("error")
    (budget,) = [p for p in report["plots"] if p["kind"] == "budget"]
    assert not {"vtb_tend", "vtb_res", "vtb_res5"}.intersection(budget["arrays"])


def test_comparison_keeps_scheme_and_native_sampling(tmp_path):
    for scheme, count in (("THOM", 3), ("WDM6", 2)):
        folder = tmp_path / scheme
        folder.mkdir()
        for hour in range(count):
            path = subset(folder, hour)
            if scheme == "WDM6":
                path.rename(folder / path.name.replace("THOM", scheme))
    code, report, run = invoke(tmp_path, tmp_path, "--partial")
    assert code == 2
    pairs = [p for p in report["plots"] if p["scheme"] == "THOM + WDM6"]
    assert len(pairs) == 4
    assert report["reopened"] == 14
    for card in pairs:
        target = run / "board" / card["id"]
        meta = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
        assert [s["legend"] for s in meta["sources"]] == ["THOM", "WDM6"]
        if card["kind"] != "horizontal":
            with np.load(target / "values.npz") as values:
                assert (values["x_0"].size, values["x_1"].size) == (3, 2)


def test_plot_label_never_infers_a_name_from_local_paths():
    from wrf_webvis.app.plotting.draw import label

    grid = dict(domain="d03", dx=1000, dy=1000, label="/local/private")
    assert label(grid, 0).startswith("A  /")
    assert label(dict(grid, legend="THOM"), 0).startswith("THOM  /")
    for text in ("a\nb", "/private/path", "$unsafe$", "a" * 50):
        assert label(dict(grid, legend=text), 1).startswith("B  /")


@pytest.mark.parametrize(
    ("mp", "xtime", "message"), [(16, 1440, "MP_PHYSICS"), (8, 1450, "XTIME")]
)
def test_rejects_wrong_scheme_and_clock(tmp_path, mp, xtime, message):
    path = subset(tmp_path)
    with nc.Dataset(path, "a") as dataset:
        dataset.MP_PHYSICS = mp
        minutes = dataset.createVariable("XTIME", "f4", ("Time",))
        minutes.units = "minutes since 2024-09-04 00:00:00"
        minutes[0] = xtime
    with pytest.raises(ValueError, match=message):
        verify.inspect_file(path, yagi.select_files("THOM")[0], dict(verified=False))
