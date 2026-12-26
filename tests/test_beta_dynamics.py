"""Manufactured solutions for the public kernels, independent of polar helpers."""

import numpy as np
import pytest

from wrf_processing_v3.physics import diagnose


TIMES = (-180.0, 0.0, 540.0)
LEVELS = np.array([120.0, 420.0, 1120.0])
LIFT = 0.12  # vertical motion of a model level, not the fluid velocity
D, BETA, CROSS = 2e-4, 2e-11, 2e-8
W0, WX, BZ, DRAG = 1.1, 6e-5, 2e-3, 1e-7
SPIN, ACCEL, SHEAR, CURVE = 2e-7, 1e-10, -8e-7, 8e-10


def moving_layer(t, step, level):
    # A translating grid keeps the centre fixed in index space. Bilinear
    # interpolation reproduces x*y exactly, even on this rectangular grid.
    j, i = np.indices((17, 25))
    x, y = (i - 12) * step, (j - 8) * 1.5 * step
    z = LEVELS[:, None, None] + LIFT * t + np.zeros_like(x)
    h = z - 420
    omega = 1e-3 + SPIN * t + ACCEL * t**2 + SHEAR * h + CURVE * h**2
    return dict(
        dx=step, dy=1.5 * step, cx=12, cy=8, level=level, t=t, z=z,
        motion=(4.0, -3.0), f=5e-5 + BETA * (y - 3 * t),
        u=4 - D * x - omega * y,
        v=-3 - D * y + omega * x + 3.6 + BZ * h + CROSS * x * y,
        w=W0 + WX * x + 0 * z,
        pbl_u=DRAG * y + 0 * z + 2e-4, pbl_v=-DRAG * x + 0 * z - 3e-4,
    )


@pytest.mark.parametrize("step", [1000.0, 3000.0])
@pytest.mark.parametrize("level", [0, 1, 2])
@pytest.mark.parametrize("index", [0, 1, 2])
def test_nonzero_transport_and_tendency_at_every_ring(step, level, index):
    frames = [moving_layer(t, step, level) for t in TIMES]
    out = diagnose("budget", frames, index)
    t = TIMES[index]
    h = LEVELS[level] - 420 + LIFT * t
    b = 3.6 + BZ * h
    omega = 1e-3 + SPIN * t + ACCEL * t**2 + SHEAR * h + CURVE * h**2
    f0 = 5e-5 - 3 * BETA * t
    r = np.arange(1, 13) * step
    mr = D * r * (2 * omega + f0)
    mv = -W0 * r * (SHEAR + 2 * CURVE * h)
    ev = -WX * r * BZ / 2
    # <U d_theta U> is zero by periodic skew symmetry. For the xy
    # velocity, d_r(r^3) = 3r^2 + e with a different e on the last ring.
    e = np.full_like(r, step**2)
    e[-1] *= -2
    er = -b / 2 * ((BETA + CROSS) * r + CROSS * e / (4 * r))
    pbl = -DRAG * r
    # An endpoint secant of the quadratic includes both time curvature
    # and the part of the height curvature left after linear correction.
    tend = r * (SPIN + 2 * ACCEL * t)
    if index != 1:
        tend += r * (ACCEL + CURVE * LIFT**2) * (TIMES[1] - t)
    total = mr + mv + er + ev
    expected = dict(mr=mr, mv=mv, er=er, ev=ev, tend=tend, pbl=pbl,
                    sum=total, sum5=total + pbl, res=tend - total, res5=tend - total - pbl)
    for name, values in expected.items():
        # Every positive native knot including the final one-sided stencil.
        field = out["vtb_" + name]
        np.testing.assert_allclose(field[8, 13:], values, atol=2e-14, rtol=0, err_msg=name)
        assert np.isnan(field[8, 12]) and np.isnan(field[0, 0])

    # Rounding polar coordinates to 11 decimals before interpolation
    # leaves larger errors in local angular differences than in means.
    # On the eastern spoke the constant y-wind leaves a small numerical
    # vorticity because a centred 1° angular difference is not exact.
    g = r * (SHEAR + 2 * CURVE * h) + BZ
    local = dict(
        radial=D * r * (2 * omega + f0 + b * (1 - np.sinc(1 / 180)) / r),
        vertical=-(W0 + WX * r) * g, eddy_vertical=-WX * r * BZ,
        pbl_local=pbl - 3e-4,
    )
    for name, values in local.items():
        np.testing.assert_allclose(out["vtb_" + name][8, 13:], values, atol=1e-12, rtol=0, err_msg=name)
    # North at 3, 6, 9 and 12 steps. Here the xy term contributes through
    # the angular difference of U, while its contribution to V vanishes.
    north = r[2::3]
    delta = np.pi / 180
    er_north = -b * north * (BETA + CROSS * np.sinc(1 / 180) * np.cos(delta)**2)
    np.testing.assert_allclose(out["vtb_eddy_radial"][10::2, 12], er_north, atol=1e-12, rtol=0)


@pytest.mark.parametrize("scale", [1.0, 0.5])
def test_time_window_alone_can_produce_a_residual(scale):
    # In solid rotation with no inflow, vertical wind or PBL forcing,
    # omega = omega0 + k*t^3 has zero instantaneous spin-up at t=0.
    # The interpolating quadratic through -a, 0, b has slope k*a*b.
    frames = []
    y, x = (np.indices((17, 17)) - 8) * 1000.0
    z = LEVELS[:, None, None] + np.zeros_like(x)
    for t in np.asarray(TIMES) * scale:
        omega = 1e-3 + 1e-13 * t**3
        frames.append(dict(
            t=t, dx=1000, dy=1000, cx=8, cy=8, level=1, z=z, f=5e-5 + 0 * x,
            u=-omega * y + 0 * z, v=omega * x + 0 * z, w=0 * z, pbl_u=0 * z, pbl_v=0 * z,
        ))
    out = diagnose("budget", frames, 1)
    bias = 1e-13 * 180 * 540 * scale**2 * 6000
    for name in ("sum", "sum5", "tend", "res", "res5"):
        expected = 0.0 if name in ("sum", "sum5") else bias
        assert out["vtb_" + name][8, 14] == pytest.approx(expected, abs=2e-14, rel=0)


def test_neighbor_shortfall_masks_only_time_dependent_profiles():
    frames = [moving_layer(t, 1000.0, 1) for t in TIMES]
    frames[-1]["cx"] = 10  # only 10 km of support to the west
    out = diagnose("budget", frames, 1)
    for name in ("tend", "res", "res5"):
        assert np.isfinite(out["vtb_" + name][8, 22])
        assert np.isnan(out["vtb_" + name][8, 23:]).all()
    for name in ("sum", "pbl", "sum5"):
        assert np.isfinite(out["vtb_" + name][8, 22:]).all()


@pytest.mark.parametrize("level", [0, 1, 2])
@pytest.mark.parametrize("sign", [-1, 1])
def test_four_radial_forces_on_tilted_levels_through_grid_edges(level, sign):
    j, i = np.indices((17, 25))
    x, y = (i - 12) * 1000.0, (j - 8) * 1500.0
    terrain = 500 + 0.006 * x - 0.005 * y
    z = LEVELS[:, None, None] + 0.002 * x + 0.003 * y
    height = z + terrain
    p = (
        96000 + 0.02 * x - 0.013 * y + 5e-7 * x**2 + 6.5e-7 * x * y - 2.5e-7 * y**2
        - 10 * height + 0.001 * height**2 + (1.5e-5 * x - 2.5e-5 * y) * height
    )
    q, temp = 0.008 + 5e-7 * x + 0 * z, 286 - 0.005 * height
    f = sign * 5e-5 + BETA * y
    omega = sign * 1.2e-3
    frame = dict(
        dx=1000.0, dy=1500.0, cx=12, cy=8, level=level, z=z, terrain=terrain,
        motion=(4.0, -3.0), f=f, temp=temp, p=p, qv=q,
        u=4 - D * x - omega * y - 0.9 + 0 * z, v=-3 - D * y + omega * x + 2.4 + 0 * z,
    )
    out = diagnose("agradient", [frame], 0)
    h = height[level]
    # Differentiate the manufactured pressure at fixed h, without using
    # numerical layer slopes. Compute moist density via partial gas constants.
    px = 0.02 + 1e-6 * x + 6.5e-7 * y + 1.5e-5 * h
    py = -0.013 + 6.5e-7 * x - 5e-7 * y - 2.5e-5 * h
    rd, rv = 8.314462618 / 0.02896546, 8.314462618 / 0.018015268
    rho = p[level] * (1 + q[level]) / (temp[level] * (rd + rv * q[level]))
    r = np.hypot(x, y)
    r[8, 12] = np.nan
    vt = omega * r + (0.9 * y + 2.4 * x) / r
    pgf = -(px * x + py * y) / (rho * r)
    centrifugal = np.where(r >= 2000, vt**2 / r, np.nan)
    cor = f * vt
    motf = f * (-4 * y - 3 * x) / r
    expected = dict(pgf_r=pgf, cen_r=centrifugal, cor_r=cor, motf_r=motf,
                    agf_r=pgf + centrifugal + cor + motf)
    for name, values in expected.items():
        np.testing.assert_allclose(out[name], values, atol=2e-13, rtol=0, err_msg=name)


@pytest.fixture
def native_audit(tmp_path):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path

    from wrf_processing_v3 import data

    script = Path(__file__).parents[1] / "scripts" / "check_native_dynamics.py"
    spec = spec_from_file_location("native_dynamics", script)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    path, _ = data.demo(tmp_path)
    return module, [(path, i, 37 + i, 40) for i in (0, 2, 3, 5, 6)]


def test_native_audit_covers_each_window_and_detects_a_loader_error(native_audit, monkeypatch):
    check, records = native_audit
    result = check.audit(records, level=1, rings=6, require_pbl=True)
    assert set(result["windows"]) == {"base", "east_one_cell", "wide", "wide_fixed_motion"}
    for window in result["windows"].values():
        assert len(window["checks"]) == 15
        assert window["checks"]["vtb_res5"]["count"] == 6
        assert window["checks"]["agf_r"]["count"] == 104  # r <= 6 km excluding r < 2 km

    original = check.data.volume

    def wrong_pbl(*args, **kwargs):
        frame = original(*args, **kwargs)
        frame["pbl_v"] *= -1
        return frame

    monkeypatch.setattr(check.data, "volume", wrong_pbl)
    with pytest.raises(ValueError, match="vtb_pbl"):
        check.audit(records[1:4], level=1, rings=6)


def test_native_audit_rejects_missing_pbl_and_moving_cartesian_origin(native_audit):
    import netCDF4 as nc

    check, records = native_audit
    path = records[0][0]
    with nc.Dataset(path, "r+") as ds:
        ds.renameVariable("RVBLTEN", "NO_PBL_V")
    with pytest.raises(ValueError, match="PBL"):
        check.audit(records[1:4], level=1, rings=6, require_pbl=True)
    report = check.audit(records[1:4], level=1, rings=6)
    assert not report["pbl"]
    assert "vtb_res5" not in report["windows"]["base"]["checks"]
    with nc.Dataset(path, "r+") as ds:
        for key in ("XLONG", "XLAT"):
            ds.createVariable(key, "f4", ("Time", "south_north", "west_east"))[:] = 0
        ds["XLAT"][3, 0, 0] = 0.1
    with pytest.raises(ValueError, match="origin"):
        check.audit(records[1:4], level=1, rings=6)


@pytest.mark.parametrize("actual", [np.array([np.nan, np.nan]), np.array([1.0, 0.0]),
                                    np.array([1.0 + 2e-9, np.nan])])
def test_native_audit_rejects_mask_or_tolerance_mismatch(native_audit, actual):
    check, _ = native_audit
    with pytest.raises(ValueError, match="pgf_r"):
        check.compare("pgf_r", actual, np.array([1.0, np.nan]))
