"""Analytic reference cases. These do not establish physical closure in a WRF run."""

import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3 import data
from wrf_processing_v3.physics import diagnose
from wrf_webvis.app.services.analysis import perform


@pytest.mark.parametrize(
    "beta,cy,at_20km",
    [(2e-11, 10, -2e-6), (2e-11, -10, 2e-6), (0, 10, 0), (2e-11, 0, 0)],
    ids=["north", "south", "constant-f", "stationary"],
)
def test_beta_plane_translation_stays_in_residual(beta, cy, at_20km):
    y, x = np.indices((51, 51))
    radius = np.hypot(x - 25, y - 25) * 1000
    z = np.array([100, 200, 300])[:, None, None] + np.zeros_like(radius)
    # Zero earth-relative flow. Here the prescribed centre need not be a vortex.
    frames = [
        dict(
            u=0 * z, v=0 * z, w=0 * z, z=z, level=1, dx=1000, dy=1000, t=t,
            cx=25, cy=25 + t * cy / 1000, f=5e-5 + beta * (y - 25) * 1000,
        )
        for t in (-100, 0, 100)
    ]
    terms = diagnose("budget", frames, 1)
    valid = (radius >= 1000) & (radius <= 20000)
    # <sin^2(theta)> = 1/2. The eddy term enters the sum with the opposite
    # sign to the residual. An arbitrary change in sign or an added correction
    # would therefore break at least one nonzero control.
    expected = -beta * cy * radius[valid] / 2
    for key, ref in [
        ("vtb_tend", 0), ("vtb_mr", 0), ("vtb_mv", 0), ("vtb_ev", 0),
        ("vtb_er", -expected), ("vtb_sum", -expected), ("vtb_res", expected),
    ]:
        np.testing.assert_allclose(terms[key][valid], ref, rtol=0, atol=1e-14)
    assert terms["vtb_res"][25, 45] == pytest.approx(at_20km, abs=1e-14, rel=0)


@pytest.mark.parametrize("stride", [1, 2])
def test_five_term_ring_values_from_synthetic_native_fields(tmp_path, stride):
    """Follow two different sampling intervals through the actual NetCDF path."""
    path, _ = data.demo(tmp_path / "input")
    # With a linear inflow and solid rotation all horizontal fields are affine,
    # so bilinear sampling and the radial derivative are exact up to rounding.
    f, inflow, omega = 5e-5, 2e-4, 1e-3
    spinup, shear, drag = 2e-7, -1e-6, 1e-7
    z = np.array([100, 400, 900, 1800, 3500])[:, None, None]
    y, x = (np.indices((81, 81)) - 40) * 1000
    yu, xu = (np.indices((81, 82)) - 40) * 1000
    yv, xv = (np.indices((82, 81)) - 40) * 1000
    with nc.Dataset(path, "r+") as d:
        d["F"][:] = f
        d["SLP"][:] = 940 + (x**2 + y**2) * 1e-8
        d["W"][:] = 1
        d["RUBLTEN"][:] = drag * y
        d["RVBLTEN"][:] = -drag * x
        # Keep the target at 900 s and vary its two neighbouring times.
        times = range(0, 1801, 300) if stride == 1 else [0, 60, 300, 900, 1500, 1740, 1800]
        for i, t in enumerate(times):
            stamp = f"2024-08-01_00:{t // 60:02d}:00"
            d["Times"][i] = np.asarray(list(stamp), dtype="S1")
            d["XTIME"][i] = t / 60
            dt = t - 900
            rate = omega + spinup * dt + 1e-10 * dt**2 + shear * (z - 400)
            d["U"][i] = -inflow * (xu - 500) - rate * yu
            d["V"][i] = -inflow * (yv - 500) + rate * xv
    item = dict(path=str(path), domain="d01")
    request = dict(kind="budget", inputs=[item], components=["vtb_res5"], time=900,
                   radius=6, level=1)
    m = perform(tmp_path, request)
    with np.load(tmp_path / m["id"] / "values.npz", allow_pickle=False) as a:
        # Compare each radius once along +x. Only azimuthal means are tested here.
        ring = np.arange(1, 7) * 1000
        points = np.ix_(a["y"] == 0, (a["x"] >= 1) & (a["x"] <= 6))
        mr = inflow * ring * (2 * omega + f)
        mv, pbl, tend = -shear * ring, -drag * ring, spinup * ring
        expected = dict(mr=mr, mv=mv, er=0, ev=0, pbl=pbl, tend=tend, sum=mr + mv,
                        sum5=mr + mv + pbl, res=tend - mr - mv, res5=tend - mr - mv - pbl)
        for term, ref in expected.items():
            np.testing.assert_allclose(a["vtb_" + term][points][0], ref, rtol=0, atol=1e-8)
    assert m["evidence"]["status"] == "research"
    assert m["evidence"]["five_term_available"] and m["evidence"]["tendency_available"]
