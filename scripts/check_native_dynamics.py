"""Compare WRF dynamics with independent raw-stencil calculations at prescribed centres."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path

import netCDF4 as nc
import numpy as np
from pyproj import Geod

from wrf_processing_v3 import data
from wrf_processing_v3.physics import diagnose


ATOL = 1e-9  # m/s², absolute, fixed before inspecting the native comparisons
PBL = ("RUBLTEN", "RVBLTEN")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_reference(ds, i, x, y, k, pad, target):
    """Read native slices without using the application's loader or destaggering."""
    def read(key, levels=None, extra_x=0, extra_y=0):
        ix = slice(x - pad, x + pad + 1 + extra_x)
        iy = slice(y - pad, y + pad + 1 + extra_y)
        index = (i, iy, ix) if levels is None else (i, levels, iy, ix)
        value = np.ma.asarray(ds[key][index], dtype=float).filled(np.nan)
        require(np.isfinite(value).all(), f"Non-finite {key} in reference window")
        return value

    levels = slice(k - 1, k + 2)
    interfaces = slice(k - 1, k + 3)
    u = read("U", levels, extra_x=1)
    v = read("V", levels, extra_y=1)
    phi = read("PH", interfaces) + read("PHB", interfaces)
    z = (phi[:-1] + phi[1:]) / (2 * 9.81)
    require(np.all(np.diff(z, axis=0) > 0), "Non-increasing reference heights")
    ref = dict(z=z, u=(u[:, :, :-1] + u[:, :, 1:]) / 2, v=(v[:, :-1] + v[:, 1:]) / 2)
    if target:
        w = read("W", slice(k, k + 2))
        p = read("P", levels) + read("PB", levels)
        ref.update(w=w.mean(axis=0), f=read("F"), p=p, q=read("QVAPOR", k),
                   temp=(read("T", k) + 300) * (p[1] / 100000)**(2 / 7))
        if all(name in ds.variables for name in PBL):
            for name in PBL:
                require(ds[name].dimensions == ds["T"].dimensions, "Need mass-grid PBL fields")
                ref[name] = read(name, k)
    return ref


def load(records, level, rings):
    require(len(records) in (3, 5), "Supply three or five records in time order")
    require(rings >= 2, "Need at least two positive radii")
    pad = rings + 4  # room for radial derivatives and the shifted-centre control
    series, refs, metadata = [], [], []
    first_time = None
    for j, (path, i, x, y) in enumerate(records):
        i, x, y = int(i), int(x), int(y)
        s, = data.scan(path)
        require(0 <= i < len(s["records"]) and s["records"][i]["i"] == i, "Invalid record index")
        require(0 < level < s["nz"] - 1, "Choose an interior native level")
        ny, nx = s["shape"]
        require(min(x, y, nx - 1 - x, ny - 1 - y) >= pad, "Insufficient native halo")
        require(s["dx"] == s["dy"], "Reference audit requires a square horizontal mesh")
        record = s["records"][i]
        with nc.Dataset(path) as ds:
            meta = dict(x=x, y=y, date=record["date"], step=s["dx"], projection=s["projection"],
                        domain=s["domain"], shape=s["shape"], nz=s["nz"],
                        start=s["simulation_start"])
            if s["projection"]:
                meta["geo"] = [float(ds[key][i, y, x]) for key in ("XLONG", "XLAT")]
                meta["rotation"] = [float(ds[key][i, y, x]) for key in ("COSALPHA", "SINALPHA")]
            elif all(key in ds.variables for key in ("XLONG", "XLAT")):
                meta["origin"] = [float(ds[key][i, 0, 0]) for key in ("XLONG", "XLAT")]
            if metadata:
                for key in ("domain", "shape", "nz", "step", "projection", "origin", "start"):
                    require(meta.get(key) == metadata[0].get(key), f"Grid changed: {key}")
                require(meta["date"] > metadata[-1]["date"], "Times must increase")
            refs.append(read_reference(ds, i, x, y, level, pad, j == len(records) // 2))
        stamp = datetime.fromisoformat(meta["date"])
        if first_time is None:
            first_time = stamp
        point = dict(cx=x, cy=y, t=(stamp - first_time).total_seconds())
        # This call is the production path. Its output is not used by the reference.
        frame = data.volume(s, point, i, level=level, radius=(rings + 1) * s["dx"] / 1000)
        require(frame["cx"] == frame["cy"] == pad, "Unexpected production crop")
        series.append(frame)
        metadata.append(meta)
    return series, refs, metadata


def weights_and_motion(times, meta):
    dt = np.asarray(times) - times[1]
    weights = np.linalg.solve(np.vstack([np.ones(3), dt, dt**2]), [0, 1, 0])
    mid = meta[1]
    if mid["projection"]:
        geod = Geod(ellps="WGS84")
        displacement = []
        for item in meta:
            azimuth, _, distance = geod.inv(*mid["geo"], *item["geo"])
            angle = np.deg2rad(azimuth)
            displacement.append(distance * np.array([np.sin(angle), np.cos(angle)]))
        c, s = mid["rotation"]
        require(abs(c**2 + s**2 - 1) < 1e-5, "Invalid rotation")
        motion = np.array([[c, s], [-s, c]]) @ (weights @ displacement)
    else:
        xy = np.array([[m["x"], m["y"]] for m in meta])
        motion = weights @ (xy - xy[1]) * mid["step"]
    return weights, motion


def dz(field, z):
    """Derivative of the Lagrange interpolant at the middle of three levels."""
    a, b = np.diff(z, axis=0)
    return (-b / (a * (a + b)) * field[0] + (b - a) / (a * b) * field[1]
            + a / (b * (a + b)) * field[2])


def reference_budget(refs, weights, motion, d, rings, cx, cy):
    # Radii first, azimuth second. No use of the application's sampler,
    # derivative, covariance, time-stencil or profile mapping routines.
    angle = np.arange(360) * np.pi / 180
    c, s = np.cos(angle), np.sin(angle)
    r = d * np.arange(rings + 2)[:, None]
    x, y = cx + r * c / d, cy + r * s / d
    i, j = np.floor(x).astype(int), np.floor(y).astype(int)
    a, b = x - i, y - j

    def sample(field):
        return ((1 - b) * ((1 - a) * field[j, i] + a * field[j, i + 1])
                + b * ((1 - a) * field[j + 1, i] + a * field[j + 1, i + 1]))

    def mean(v):
        return v.mean(axis=1)

    def angular(v):
        return (np.roll(v, -1, axis=1) - np.roll(v, 1, axis=1)) * (90 / np.pi)

    def radial(v):
        return (v[2:] - v[:-2]) / (2 * d)

    mid = refs[1]
    z = mid["z"]
    h = sample(z[1])
    u, v = sample(mid["u"][1]) - motion[0], sample(mid["v"][1]) - motion[1]
    uz, vz = (sample(dz(mid[key], z)) for key in ("u", "v"))
    ur, vt = u * c + v * s, v * c - u * s
    uzr, g = uz * c + vz * s, vz * c - uz * s
    inside = slice(1, -1)
    absolute = (sample(mid["f"])[inside] - g[inside] * radial(h)
                + (radial(r * vt) - (angular(ur) - uzr * angular(h))[inside]) / r[inside])
    w, g, ur = sample(mid["w"])[inside], g[inside], ur[inside]
    mr, mv = -mean(ur) * mean(absolute), -mean(w) * mean(g)
    er, ev = -mean(ur * absolute) - mr, -mean(w * g) - mv
    total = -mean(ur * absolute + w * g)
    tend = np.zeros(rings)
    for weight, ref in zip(weights, refs):
        tangential = sample(ref["v"][1]) * c - sample(ref["u"][1]) * s
        tend += weight * mean(tangential[inside] - g * (sample(ref["z"][1]) - h)[inside])
    out = dict(mr=mr, mv=mv, er=er, ev=ev, sum=total, tend=tend, res=tend - total)
    if PBL[0] in mid:
        pbl = mean((sample(mid[PBL[1]]) * c - sample(mid[PBL[0]]) * s)[inside])
        out.update(pbl=pbl, sum5=total + pbl, res5=tend - total - pbl)
    return {"vtb_" + key: val for key, val in out.items()}


def reference_forces(ref, motion, d, rings, cx, cy):
    y, x = np.indices(ref["f"].shape)
    x, y = d * (x - cx), d * (y - cy)
    radius = np.hypot(x, y)
    mask = radius <= rings * d
    r = np.where(radius > 0, radius, np.nan)
    c, s = x / r, y / r
    vt = (ref["v"][1] - motion[1]) * c - (ref["u"][1] - motion[0]) * s

    def dr(a):
        # Only the interior disk is compared. Every point in it has a halo.
        return sum(w * (np.roll(a, -1, axis=ax) - np.roll(a, 1, axis=ax))
                   for ax, w in enumerate((s, c))) / (2 * d)

    p, z, q = ref["p"], ref["z"], ref["q"]
    rd, rv = 8.314462618 / 0.02896546, 8.314462618 / 0.018015268
    rho = p[1] * (1 + q) / ((rd + rv * q) * ref["temp"])
    valid = (p[1] > 0) & (q >= 0) & (ref["temp"] > 0)
    pgf = np.where(valid, (dz(p, z) * dr(z[1]) - dr(p[1])) / rho, np.nan)
    cen = vt**2 / np.where(r >= 2000, r, np.nan)
    cor = ref["f"] * vt
    mot = ref["f"] * (motion[1] * c - motion[0] * s)
    return mask, dict(pgf_r=pgf, cen_r=cen, cor_r=cor, motf_r=mot, agf_r=pgf + cen + cor + mot)


def compare(key, actual, expected):
    require(actual.shape == expected.shape, f"{key}: shape mismatch")
    valid = np.isfinite(expected)
    require(valid.any() and np.array_equal(np.isnan(actual), np.isnan(expected))
            and not np.isinf(actual).any() and not np.isinf(expected).any(), f"{key}: invalid mask")
    error = float(np.max(np.abs(actual[valid] - expected[valid])))
    require(error <= ATOL, f"{key}: maximum absolute error {error} exceeds {ATOL}")
    return dict(count=int(valid.sum()), max_error=error, rms=float(np.sqrt(np.mean(actual[valid]**2))))


def audit(records, level, rings, require_pbl=False):
    frames, refs, metadata = load(records, level, rings)
    mid = len(frames) // 2
    has_pbl = PBL[0] in refs[mid]
    require(has_pbl or not require_pbl, "Missing native PBL tendencies")
    result = dict(status="passed", level=level, rings=rings, absolute_tolerance=ATOL, units="m/s²",
                  pbl=has_pbl, records=metadata, windows={})
    cases = [("base", 1, 0), ("east_one_cell", 1, 1)]
    if mid == 2:
        cases.extend([("wide", 2, 0), ("wide_fixed_motion", 2, 0)])
    for label, stride, east in cases:
        ids = [mid - stride, mid, mid + stride]
        group = [dict(frames[j], cx=frames[j]["cx"] + east) for j in ids]
        weights, motion = weights_and_motion([f["t"] for f in group], [metadata[j] for j in ids])
        if label == "base":
            base_motion = motion
        if label == "wide_fixed_motion":
            motion = base_motion
        group[1]["motion"] = motion
        d, cx, cy = (group[1][key] for key in ("dx", "cx", "cy"))
        # Perturb the grid centre while holding the baseline translation fixed.
        profiles = reference_budget([refs[j] for j in ids], weights, motion, d, rings, cx, cy)
        mask, forces = reference_forces(refs[mid], motion, d, rings, cx, cy)
        terms = diagnose("budget", group, 1)
        if not has_pbl:
            require(all(k not in terms for k in ("vtb_pbl", "vtb_sum5", "vtb_res5")),
                    "Unexpected PBL products")
        actual = {k: terms[k][cy, cx + 1:cx + rings + 1] for k in profiles}
        check = {k: compare(k, actual[k], v) for k, v in profiles.items()}
        ag = diagnose("agradient", group, 1)
        for k, field in forces.items():
            check[k] = compare(k, ag[k][mask], field[mask])
        if label == "base":
            baseline = actual
        else:
            for k, values in actual.items():
                check[k]["max_change"] = float(np.max(np.abs(values - baseline[k])))
        result["windows"][label] = dict(indices=ids, motion_ms=motion.tolist(), checks=check,
                                        profiles={k: a.tolist() for k, a in actual.items()})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="append", nargs=4, required=True,
                        metavar=("FILE", "INDEX", "X", "Y"), help="Repeat in time order, zero-based")
    parser.add_argument("--level", type=int, default=3)
    parser.add_argument("--rings", type=int, default=12)
    parser.add_argument("--require-pbl", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require(not args.output.exists(), "Choose a new output file")
    result = audit(args.record, args.level, args.rings, args.require_pbl)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
