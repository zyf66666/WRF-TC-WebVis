"""A single timestamp or height must display actual data, with no invented time span."""

import numpy as np
import pytest
from matplotlib.figure import Figure

from wrf_processing_v3.sample import demo
from wrf_webvis.app.plotting.draw import diagnostic
from wrf_webvis.app.services.analysis import source


@pytest.mark.parametrize("kind", ["time_radius", "time_height", "time_azimuth"])
@pytest.mark.parametrize("axis", ["elapsed", "date"])
def test_single_time_shows_native_profile(tmp_path, kind, axis):
    item = dict(path=demo(tmp_path)[0], domain="d01", end="2024-08-01T00:00:00")
    s = source(item)
    s["index"] = 0
    assert len(s["track"]) == 1
    meta = dict(sources=[s], kind=kind, axis=axis, actual=10, request=dict(field="speed"))
    fig, values = Figure(), {}
    diagnostic(fig, meta, values, lambda: None)
    ax = fig.axes[0]
    assert len(ax.lines) == 1
    np.testing.assert_allclose(ax.lines[0].get_xdata(), values["field"][:, 0])
    np.testing.assert_array_equal(ax.lines[0].get_ydata(), values["y"])
    assert "m/s" in ax.get_xlabel()
    assert ("2024-08-01" if axis == "date" else "0 h") in ax.get_title()
    assert len(values["x"]) == 1


def test_single_height_shows_each_native_time(tmp_path):
    s = source(dict(path=demo(tmp_path)[0], domain="d01"))
    s["index"] = 0
    meta = dict(sources=[s], kind="time_height", axis="elapsed", actual=10,
                request=dict(heights_m=[500], field="speed"))
    fig, values = Figure(), {}
    diagnostic(fig, meta, values, lambda: None)
    ax = fig.axes[0]
    assert len(ax.lines) == 1 and "500" in ax.get_title()
    np.testing.assert_allclose(ax.lines[0].get_xdata(), np.arange(7) / 12)
    np.testing.assert_allclose(ax.lines[0].get_ydata(), values["field"][0])
    assert "m/s" in ax.get_ylabel()
