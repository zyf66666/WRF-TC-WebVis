"""Frozen wrf-python references and invalid-column cases for the SLP estimate."""

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3.sample import demo
from wrf_processing_v3.sea_level import sea_level


@pytest.fixture
def wrf_file(tmp_path):
    with nc.Dataset(demo(tmp_path)[0], "r+") as dataset:
        # Freeze the thermodynamic profile independently of the demo warm core.
        profile = np.array([0.4, 1.6, 3.6, 7.2, 14.0])
        dataset["T"][:] = profile[None, :, None, None]
        yield dataset


def test_wrf_python_reference_hpa_and_record_selection(wrf_file):
    # wrf.getvar(d, "slp", timeidx=0, meta=False), wrf-python 1.4.2.
    p = sea_level(wrf_file, 0)
    assert p.shape == (81, 81)
    np.testing.assert_allclose(
        p[[0, 40, 40, 40], [0, 37, 38, 54]],
        [999.607881, 949.117033, 949.396786, 989.470366],
        atol=2e-5,
        rtol=0,
    )
    assert np.unravel_index(np.nanargmin(sea_level(wrf_file, 2)), p.shape) == (40, 39)


def test_elevated_cold_column_and_negative_mixing_ratio(wrf_file):
    d = wrf_file
    d["PH"][0, :, 0, 0] = 9.81 * 1600
    d["HGT"][0, 0, 0] = 1600
    d["T"][0, :, 0, 0] -= 27
    d["QVAPOR"][0, :, 0, 0] = -0.01
    assert sea_level(d, 0)[0, 0] == pytest.approx(1218.294284, abs=2e-5)


def test_no_valid_bracket_or_missing_wind_independent_columns(wrf_file):
    d = wrf_file
    d["P"][0, :, 0, 0] = [0, -2000, -4000, -6000, -8000]
    d["P"][0, :, 0, 1] = [0, -2000, -4000, -6000, -11000]
    d["QVAPOR"][0, 3, 0, 2] = np.ma.masked
    d["PHB"][0, 0, 0, 3] = np.ma.masked
    p = sea_level(d, 0)
    assert np.isnan(p[0, :4]).all()
    assert np.isfinite(p[0, 4:]).all()


def test_verifies_units_and_required_fields(wrf_file):
    wrf_file["P"].units = "hPa"
    with pytest.raises(ValueError, match="P"):
        sea_level(wrf_file, 0)
    wrf_file["P"].units = "Pa"
    wrf_file.renameVariable("PHB", "removed")
    with pytest.raises(ValueError, match="PHB"):
        sea_level(wrf_file, 0)


def test_reads_only_individual_lower_levels(wrf_file):
    calls = []

    class Plane:
        def __init__(self, var):
            self.var = var
            self.units = var.units
            self.dimensions = var.dimensions
            self.shape = var.shape

        def __getitem__(self, key):
            assert isinstance(key[1], int)
            calls.append((self.var.name, key[1]))
            return self.var[key]

    class File:
        variables = {
            name: Plane(wrf_file[name]) for name in ("P", "PB", "T", "QVAPOR", "PH", "PHB")
        }
        dimensions = wrf_file.dimensions

        def __getitem__(self, name):
            return self.variables[name]

    p = sea_level(File(), 0)
    assert np.isfinite(p).all()
    assert max(k for key, k in calls if key == "P") == 3
    assert max(k for key, k in calls if key == "PH") == 4
