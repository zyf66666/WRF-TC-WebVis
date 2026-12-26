"""Independent SI-unit cases for the two WRF rotating-flow diagnostics."""

import numpy as np
import pytest

F = 4.9881e-5


def grid(t=0.0, n=41, dx=500.0, dy=500.0, level=1, motion=(0.0, 0.0)):
    cx, cy = n // 2 + motion[0] * t / dx, n // 2 + motion[1] * t / dy
    y, x = np.indices((n, n), dtype=float)
    x, y = (x - cx) * dx, (y - cy) * dy
    z = np.array([100.0, 200.0, 450.0])[:, None, None] + np.zeros_like(x)
    return (
        dict(
            dx=dx,
            dy=dy,
            cx=cx,
            cy=cy,
            t=t,
            z=z,
            level=level,
            motion=motion,
            f=np.full_like(x, F),
            u=z * 0,
            v=z * 0,
            w=z * 0,
            p=96000 - 10 * z,
            temp=z * 0 + 290,
            qv=z * 0 + 0.01,
        ),
        x,
        y,
    )


def vortex(motion=(0.0, 0.0), scale=1.0):
    frame, x, y = grid(n=161, motion=motion)
    r = np.hypot(x, y)
    # Closed-form integral of rho (v²/r + fv), v = a r exp(-r²/(2R²)).
    rho, vmax, radius = 1.1, 30.0, 10000.0
    a = vmax * np.exp(0.5) / radius
    e = np.exp(-0.5 * (r / radius) ** 2)
    phi = radius**2 * (0.5 * a * a * (1 - e**2) + F * a * (1 - e))
    cu, cv = motion
    frame["u"] += cu - scale * a * y * e
    frame["v"] += cv + scale * a * x * e
    frame["p"] += rho * (phi + F * (cv * x - cu * y))
    q = frame["qv"]
    eps = 18.015268 / 28.96546
    rd = 8.314462618 / 0.02896546
    frame["temp"] = frame["p"] / (rd * rho) * eps * (1 + q) / (q + eps)
    return frame, r


@pytest.mark.parametrize("motion", [(0.0, 0.0), (2.0, -4.0)])
def test_balanced_vortex(motion):
    from wrf_processing_v3.physics import diagnose

    frame, r = vortex(motion)
    a = diagnose("agradient", [frame], 0)
    assert set(a) == {"agf_r", "pgf_r", "cen_r", "cor_r", "motf_r"}
    assert all(b.shape == r.shape for b in a.values())
    ring = (r > 3000) & (r < 30000)
    scale = np.max(abs(a["pgf_r"][ring]))
    assert scale > 0.05
    assert np.max(abs(a["agf_r"][ring])) < scale * 0.01
    assert np.nanmax(abs(a["motf_r"])) == pytest.approx(F * np.hypot(*motion), rel=1e-6)
    assert np.isnan(a["cen_r"][r < 2000]).all()


def test_supergradient_and_missing_thermodynamics():
    from wrf_processing_v3.physics import diagnose

    frame, r = vortex(scale=1.2)
    frame["qv"] = np.ma.array(frame["qv"], mask=False)
    frame["qv"][1, 100, 80] = np.ma.masked
    a = diagnose("agradient", [frame], 0)
    assert a["agf_r"][80, 100] == pytest.approx(0.44 * 30**2 / 10000 + 0.2 * F * 30, rel=0.01)
    assert np.isnan(a["agf_r"][100, 80])
    assert np.isfinite(a["cen_r"][100, 80])


@pytest.mark.parametrize("k", [0, 1, 2])
def test_pressure_at_constant_height(k):
    from wrf_processing_v3.physics import diagnose

    frame, x, y = grid(dx=750.0, level=k)
    frame["terrain"] = 400 + 0.01 * x
    frame["z"] += 0.002 * y
    frame["p"] = 1e5 - 10 * (frame["z"] + frame["terrain"])
    a = diagnose("agradient", [frame], 0)
    assert np.nanmax(abs(a["agf_r"])) < 1e-12


def rotation(t=0.0, level=1):
    frame, x, y = grid(t, dx=500.0, dy=750.0, level=level, motion=(2.0, -4.0))
    z = frame["z"] - 200
    rate = 0.001 + 2e-7 * t - 1e-6 * z + 2e-9 * z**2
    frame.update(
        u=2.0 - 0.0002 * x - rate * y,
        v=-4.0 - 0.0002 * y + rate * x,
        w=frame["w"] + 1.0,
        pbl_u=frame["u"] + 1e-7 * y,
        pbl_v=frame["v"] - 1e-7 * x,
    )
    return frame, np.hypot(x, y)


@pytest.mark.parametrize("k", [0, 1, 2])
def test_rigid_rotation_nonuniform_heights_and_time(k):
    from wrf_processing_v3.physics import diagnose

    frames = [rotation(t, k)[0] for t in (-60.0, 0.0, 120.0)]
    for frame in frames:
        del frame["motion"]  # infer from moving fractional centers on this fixed grid
    r = rotation(0, k)[1]
    out = diagnose("budget", frames, 1)
    ring = (r >= 500.0) & (r < 8000.0)
    dz = frames[1]["z"][k, 0, 0] - 200
    omega = 0.001 - 1e-6 * dz + 2e-9 * dz**2
    mr, mv = 0.0002 * r * (2 * omega + F), r * (1e-6 - 4e-9 * dz)
    expected = dict(
        mr=mr,
        mv=mv,
        er=0 * r,
        ev=0 * r,
        tend=r * 2e-7,
        pbl=-r * 1e-7,
        sum=mr + mv,
        res=r * 2e-7 - mr - mv,
        sum5=mr + mv - r * 1e-7,
        res5=r * 3e-7 - mr - mv,
    )
    for key, ref in expected.items():
        field = out["vtb_" + key]
        np.testing.assert_allclose(field[ring] * 3600, ref[ring] * 3600, rtol=0, atol=1e-10)
        assert np.isnan(field[20, 20]) and np.isnan(field[0, 0])
    assert all(v.shape == r.shape for v in out.values())


def test_single_frame_no_pbl_and_incomplete_circle():
    from wrf_processing_v3.physics import diagnose

    frame, r = rotation()
    del frame["pbl_v"]
    frame["w"] = np.ma.array(frame["w"], mask=False)
    frame["w"][1, 20, 28] = np.ma.masked
    a = diagnose("budget", [frame], 0)
    assert {"vtb_pbl", "vtb_sum5", "vtb_res5", "vtb_tend", "vtb_res"}.isdisjoint(a)
    assert np.isnan(a["vtb_sum"][r == 4000]).all()
    assert np.isfinite(a["vtb_sum"][r == 2000]).all()
    assert np.isfinite(a["vtb_mr"][r == 4000]).all()


def test_moving_native_level_and_one_sided_time():
    from wrf_processing_v3.physics import diagnose

    frames = []
    for t in (0.0, 120.0):
        frame, x, y = grid(t)
        frame["z"] += t * 0.1
        frame["u"] = -1e-6 * frame["z"] * y
        frame["v"] = 1e-6 * frame["z"] * x
        frames.append(frame)
    for i in (0, 1):
        out = diagnose("budget", frames, i)
        assert np.nanmax(abs(out["vtb_tend"])) < 1e-12


def test_time_and_shape_errors():
    from wrf_processing_v3.physics import diagnose

    frame = rotation()[0]
    with pytest.raises(ValueError):
        diagnose("budget", [frame, frame], 0)
    with pytest.raises(ValueError):
        diagnose("budget", [dict(frame, f=frame["f"][:-1])], 0)
    with pytest.raises(ValueError):
        diagnose("agradient", [dict(frame, dx=0)], 0)
    with pytest.raises(ValueError):
        diagnose("other", [frame], 0)


def test_polar_covariance_and_seam():
    from wrf_processing_v3.budget import radial_terms, vertical_terms

    r = np.arange(8) * 1000.0
    theta = np.deg2rad(np.arange(360.0))[:, None]
    u = np.broadcast_to(-2 + np.sin(theta), (360, len(r)))
    vt = r * (0.001 + 0.0002 * np.sin(theta))
    w = np.broadcast_to(1 + np.cos(theta), u.shape)
    vz = -0.002 + 0.001 * np.cos(theta) + 0 * r
    out = radial_terms(u, vt, 0 * u, vz, 200 + 0 * u, F + 0 * u, r)
    out.update(vertical_terms(w, vz))
    for key, expected in dict(mr=2 * (0.002 + F) * 3600, mv=7.2, er=-0.72, ev=-1.8).items():
        np.testing.assert_allclose(out["vtb_" + key][1:] * 3600, expected, rtol=0, atol=1e-10)
    delta = np.pi / 180
    seam = 2 * (0.002 + F - np.sin(delta) / delta / 1000)
    assert out["vtb_radial"][0, 1] == pytest.approx(seam)
    for axis, mean, eddy in [("radial", "mr", "er"), ("vertical", "mv", "ev")]:
        np.testing.assert_allclose(
            out["vtb_" + axis].mean(0)[1:],
            (out["vtb_" + mean] + out["vtb_" + eddy])[1:],
            atol=1e-13,
        )


def test_one_flat_layer_still_gives_radial_term():
    from wrf_processing_v3.physics import diagnose

    frame, r = rotation()
    for k, value in frame.items():
        if np.ndim(value) == 3:
            frame[k] = value[1:2]
    frame["level"] = 0
    out = diagnose("budget", [frame], 0)
    assert "vtb_mv" not in out and "vtb_sum" not in out
    ring = (r >= 1000) & (r < 6000)
    np.testing.assert_allclose(out["vtb_mr"][ring], 0.0002 * r[ring] * (0.002 + F), atol=1e-13)


def test_missing_native_height_is_not_usable():
    from wrf_processing_v3.physics import diagnose

    frame, _, _ = grid()
    frame["z"][1, 20, 28] = np.nan
    out = diagnose("agradient", [frame], 0)
    assert np.isnan(out["agf_r"][20, 28])


def test_zero_weight_neighbor_does_not_spoil_circle_or_local_map():
    from wrf_processing_v3.physics import diagnose

    frame, _, _ = grid()
    frame["w"][:] = 1.0
    frame["w"][1, 20, 29] = np.nan
    out = diagnose("budget", [frame], 0)
    for k in ("vtb_mv", "vtb_vertical"):
        assert out[k][20, 28] == pytest.approx(0.0)
        assert np.isnan(out[k][20, 29])


def test_varying_f_uses_absolute_vorticity_covariance():
    from wrf_processing_v3.physics import diagnose

    frame, x, _ = grid()
    frame["u"] += 2.0
    frame["f"] += 1.0e-9 * x
    result = diagnose("budget", [frame], 0)
    # mean(-2 cos(theta) * beta*r*cos(theta)) = -beta*r
    assert result["vtb_er"][20, 28] == pytest.approx(-4e-6)
    assert result["vtb_radial"][20, 28] == pytest.approx(-2 * (F + 4e-6))
