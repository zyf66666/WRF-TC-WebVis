"""The visible mesh, colorbar, manifest and exported fields must agree."""

import json
import warnings

import matplotlib as mpl
import netCDF4 as nc
import numpy as np
import pytest
from matplotlib.figure import Figure

from wrf_processing_v3.data import demo
from wrf_webvis.app.plotting import draw
from wrf_webvis.app.services.analysis import perform, source


@pytest.fixture
def inputs(tmp_path):
    return [dict(path=str(p), domain="d01") for p in demo(tmp_path / "input")]


def render(tmp_path, items, **options):
    req = dict(kind="horizontal", radius=6, inputs=items, time=900)
    result = perform(tmp_path, {**req, **options})
    folder = tmp_path / result["id"]
    with np.load(folder / "values.npz", allow_pickle=False) as a:
        values = dict(a)
    return json.loads((folder / "manifest.json").read_text(encoding="utf-8")), values


def test_two_times_common_scale_preserves_native_arrays_and_counts_only_window(tmp_path, inputs):
    old, original = render(tmp_path, inputs)
    assert old["color_limits"] == pytest.approx([0, 26.84577031], abs=1e-5)
    for t in (0, 900):
        m, a = render(tmp_path, inputs, time=t, color_limits=[2, 27])
        assert m["scope"]["color_scale_basis"] == "fixed"
        assert m["color_limits"] == m["request"]["color_limits"] == [2, 27]
        scale, = m["color_scales"]
        assert scale["arrays"] == ["field_0", "field_1"]
        assert scale["unit"] == "m/s" and scale["cmap"] == "viridis"
        below = above = 0
        for i in range(2):
            data = a[f"field_{i}"]
            window = data[np.ix_(abs(a[f"y_{i}"]) <= 6, abs(a[f"x_{i}"]) <= 6)]
            below += (window < 2).sum()
            above += (window > 27).sum()
        assert (scale["below"], scale["above"]) == (below, above)
        assert scale["extend"] == "min" and above == 0 and below > 0
        assert any("色标" in w for w in m["warnings"])
        if t == 900:
            assert set(original) == set(a)
            for name in a:
                np.testing.assert_array_equal(original[name], a[name])


@pytest.mark.parametrize("limits", [
    [], [1], [1, 2, 3], [True, 2], [0, "2"], [1, 1], [3, 2],
    [np.nan, 10], [0, np.inf], [None, 2], "12", [-1e308, 1e308],
])
def test_bad_limits_are_rejected_before_writing_png(tmp_path, limits, inputs):
    s = source(inputs[0])
    s["index"] = 3
    m = dict(kind="horizontal", actual=6, request={"color_limits": limits}, sources=[s], warnings=[])
    with pytest.raises(ValueError, match="色标"):
        draw.draw(m, tmp_path / "should-not-exist.png", lambda: None)
    assert not (tmp_path / "should-not-exist.png").exists()


@pytest.mark.parametrize("kind", ["track", "time_series", "time_height"])
def test_curve_does_not_silently_accept_color_limits(tmp_path, inputs, kind):
    with pytest.raises(ValueError, match="色标"):
        render(tmp_path, inputs[:1], kind=kind, heights_m=[500], color_limits=[0, 35])


@pytest.mark.parametrize("kind", [
    "time_radius", "time_height", "time_azimuth", "radius_height", "height_azimuth",
])
def test_section_mesh_and_colorbar_match_signed_range(inputs, kind):
    s = source(inputs[0])
    s["index"] = 3
    req = dict(field="tangential", color_limits=[-5, 10])
    m = dict(kind=kind, request=req, sources=[s], axis="elapsed", actual=6, warnings=[])
    fig, values = Figure(), {}
    draw.diagnostic(fig, m, values, lambda: None)
    mesh, = fig.axes[0].collections
    assert mesh.get_clim() == (-5, 10)
    assert mesh.colorbar.mappable is mesh
    assert mesh.norm(0) == pytest.approx(0.5)
    assert mesh.cmap.name == "RdBu_r" and mesh.colorbar.extend == "max"
    assert mesh.colorbar.ax.get_ylabel() == m["unit"] == "m/s"
    assert m["color_limits"] == [-5, 10]
    assert m["color_scales"][0]["above"] == (values["field"] > 10).sum()


@pytest.mark.parametrize("kind,terms", [
    ("agradient", ["cen_r", "cor_r"]), ("budget", ["vtb_mr", "vtb_res"]),
])
def test_diagnostic_limits_apply_to_every_visible_component(tmp_path, inputs, kind, terms):
    auto, before = render(tmp_path, inputs[:1], kind=kind, components=terms)
    assert auto.get("color_limits") is None
    assert len(auto["color_scales"]) == 2
    fixed, after = render(tmp_path, inputs[:1], kind=kind, components=terms,
                          color_limits=[-0.002, 0.002])
    assert fixed["color_limits"] == [-0.002, 0.002]
    assert [s["arrays"] for s in fixed["color_scales"]] == [[t] for t in terms]
    for s in fixed["color_scales"]:
        assert s["limits"] == fixed["color_limits"] and s["unit"] == "m/s²"
        assert s["cmap"] == "RdBu_r"
    assert set(before) == set(after)
    for key in before:
        np.testing.assert_array_equal(before[key], after[key])


def test_uniform_pressure_auto_and_manual_limits_are_the_actual_colorbar(tmp_path, inputs):
    with nc.Dataset(inputs[0]["path"], "r+") as d:
        d["SLP"][:] = 980
    item = dict(inputs[0], corrections={str(i): dict(x=40, y=40, exact=True) for i in range(7)})
    m, _ = render(tmp_path, [item], field="pressure")
    assert m["color_limits"][0] < 980 < m["color_limits"][1]
    m, _ = render(tmp_path, [item], field="pressure", color_limits=[970, 990])
    assert m["color_limits"] == [970, 990] and m["unit"] == "hPa"
    assert m["color_scales"][0]["extend"] == "neither"


def test_cjk_and_long_labels_render_without_missing_glyphs(tmp_path, inputs):
    names = ["摩羯对照试验", "W" * 1000]
    items = [dict(item, label=name) for item, name in zip(inputs, names)]
    before = list(mpl.rcParams["font.family"])
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*Glyph .*missing.*")
        m, _ = render(tmp_path, items)
    assert m["plot_labels"][1].startswith("B  /")
    expected = "摩羯对照试验" if draw.cjk_family("摩羯对照试验") else "A"
    assert m["plot_labels"][0].startswith(expected + "  /")
    assert any("标签" in w for w in m["warnings"])
    assert m["sources"][1]["legend"] == names[1]
    assert list(mpl.rcParams["font.family"]) == before


def test_missing_chinese_font_falls_back_without_paths_or_missing_glyphs(tmp_path, inputs, monkeypatch):
    monkeypatch.setattr(draw, "CJK_FAMILIES", (), raising=False)
    labels = ["气压中心", "a\nb", "/private/path", "$unsafe$", "Q" * 99, "THOM"]
    items = [dict(inputs[0], label=name) for name in labels]
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*Glyph .*missing.*")
        m, _ = render(tmp_path, items, kind="track")
    assert [s.split("  /")[0] for s in m["plot_labels"]] == ["A","B","C","D","E","THOM"]
    assert any("字体" in s for s in m["warnings"])


def test_large_finite_scale_must_not_overflow_colorbar():
    from wrf_webvis.app.plotting.scales import fixed_limits

    # Matplotlib adds consecutive boundaries to calculate colorbar centres.
    with pytest.raises(ValueError, match="色标"):
        fixed_limits(dict(color_limits=[1e308, 1.1e308]))


def test_asymmetric_limits_do_not_show_different_ticks_as_zero(inputs):
    s = source(inputs[0])
    s["index"] = 3
    opts = dict(kind="time_height", axis="elapsed", sources=[s], actual=6, warnings=[],
                request=dict(field="tangential", color_limits=[-0.001, 100]))
    fig = Figure()
    draw.diagnostic(fig, opts, {}, lambda: None)
    labels = [tick.get_text() for tick in fig.axes[1].get_yticklabels()]
    assert len(set(labels)) == 5
    assert float(labels[0].replace("−", "-")) == -0.001


def test_long_label_legend_is_clear_of_the_axes_and_native_labels(tmp_path, inputs):
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    s = source(inputs[0])
    labels = ["W" * 12, "Q" * 24, "A" * 50, "X" * 200, "MiXeD", "F"]
    m = dict(kind="time_series", axis="date", request={}, warnings=[],
             sources=[dict(s, legend=name) for name in labels])
    with mpl.rc_context(draw.plot_style(m)):
        fig = Figure(figsize=(9, 5.2), layout="constrained")
        canvas = FigureCanvasAgg(fig)
        draw.lines(fig, m, {})
        canvas.draw()
        ax = fig.axes[0]
        box = ax.get_legend().get_window_extent()
        assert not ax.get_window_extent().overlaps(box)
        assert not ax.xaxis.label.get_window_extent().overlaps(box)
        assert fig.bbox.contains(box.x0, box.y0) and fig.bbox.contains(box.x1, box.y1)


def test_fixed_scale_rejects_indistinguishable_endpoints_without_deprecated_api():
    from wrf_webvis.app.plotting.scales import fixed_limits

    with warnings.catch_warnings():
        warnings.simplefilter("error", mpl.MatplotlibDeprecationWarning)
        assert fixed_limits({"color_limits": [-1e-10, 1e-10]}) == (-1e-10, 1e-10)
        for limits in ([1.0, np.nextafter(1.0, 2.0)], [0.0, 1e-300]):
            with pytest.raises(ValueError, match="色标"):
                fixed_limits({"color_limits": limits})


def test_one_common_date_uses_one_exact_tick_instead_of_several_years(inputs):
    stamp = "2024-08-01T00:15:00"
    groups = [source(dict(item, start=stamp, end=stamp)) for item in inputs]
    meta = dict(kind="time_series", axis="date", request={}, sources=groups)
    fig, values = Figure(), {}
    draw.lines(fig, meta, values)
    ax = fig.axes[0]
    np.testing.assert_array_equal(ax.get_xticks(), values["x_0"])
    assert [t.get_text() for t in ax.get_xticklabels()] == ["2024-08-01 00:15:00"]
    assert np.ptp(ax.get_xlim()) < 1
    np.testing.assert_array_equal(values["x_0"], values["x_1"])
