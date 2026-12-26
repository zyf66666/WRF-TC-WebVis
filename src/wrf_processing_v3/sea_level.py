"""WRF sea-level pressure estimate in hPa. See docs/wrf-reference.md.

Adapted from NCAR wrf-python DCOMPUTESEAPRS (Apache-2.0).
Changes include layered NetCDF input, unit checks and per-column masks.
"""

import numpy as np


_RD, _G, _LAPSE = 287.0, 9.81, 0.0065
_TC = 273.16 + 17.5
# DCOMPUTESEAPRS promotes a single-precision 0.01 literal to double.
_PA_TO_HPA = float(np.float32(0.01))
_UNITS = {
    "P": {"pa"},
    "PB": {"pa"},
    "T": {"k"},
    "QVAPOR": {"kgkg-1", "kgkg^-1", "kg/kg"},
    "PH": {"m2s-2", "m^2s^-2", "m2/s2", "m^2/s^2"},
}
_UNITS["PHB"] = _UNITS["PH"]
FIELDS = frozenset(_UNITS)


def _validate(d, i):
    for name, units in _UNITS.items():
        if name not in d.variables:
            raise ValueError(f"Missing WRF variable {name}")
        var = d[name]
        zdim = "bottom_top_stag" if name in ("PH", "PHB") else "bottom_top"
        if var.dimensions != ("Time", zdim, "south_north", "west_east"):
            raise ValueError(f"Unexpected grid for {name}")
        unit = getattr(var, "units", "").lower().replace(" ", "").replace("**", "^")
        if unit not in units:
            raise ValueError(f"Unexpected units for {name}: {unit}")
    nt, nz, _, _ = d["P"].shape
    if not 0 <= i < nt or d["PH"].shape[1] != nz + 1:
        raise ValueError("Invalid time index or staggered vertical grid")
    return nz


def _reduce(p0, z0, lower, upper):
    """Apply the NCAR DCOMPUTESEAPRS reduction at bracketed points only."""
    p1, z1, tv1 = lower
    p2, z2, tv2 = upper
    target = p0 - 10000.0
    # Preserve the reference product of two logarithms.
    weight = np.log(target / p2) * np.log(p1 / p2)
    tv = tv2 + weight * (tv1 - tv2)
    z = z2 + weight * (z1 - z2)
    surface = tv * (p0 / target) ** (_LAPSE * _RD / _G)
    sea = np.where(
        (surface <= _TC) & (tv + _LAPSE * z >= _TC), _TC, _TC - 0.005 * (surface - _TC) ** 2
    )
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        pressure = _PA_TO_HPA * p0 * np.exp(2 * _G * z0 / (_RD * (surface + sea)))
    return np.where(np.isfinite(pressure) & (surface + sea > 0), pressure, np.nan)


def sea_level(d, i):
    """Return (south_north, west_east) SLP at WRF record i, or NaN by column."""
    nz = _validate(d, i)

    def plane(name, k):
        data = d[name][i, k, :, :]
        return np.ma.filled(data, np.nan)

    def interface(k):
        return (plane("PH", k) + plane("PHB", k)).astype(float) / _G

    edge = interface(0)
    result = np.full(d["P"].shape[2:], np.nan)
    # The top mass level cannot be the upper bracket in the NCAR method.
    for k in range(nz - 1):
        p = (plane("P", k) + plane("PB", k)).astype(float)
        high_edge = interface(k + 1)
        z = (edge + high_edge) / 2
        edge = high_edge
        theta = (plane("T", k) + 300.0).astype(float)
        q = np.maximum(plane("QVAPOR", k).astype(float), 0.0)
        with np.errstate(invalid="ignore"):
            tv = theta * (p / 100000.0) ** (2 / 7) * (1 + 0.608 * q)
        if k == 0:
            p0, z0 = p, z
            pending = np.isfinite(p) & (p > 10000.0) & np.isfinite(z)
        else:
            pending &= np.isfinite(p) & (p > 0) & (p < prev_p) & (z > prev_z)
            reached = pending & (p < p0 - 10000.0)
            valid = (
                reached
                & np.isfinite(z)
                & np.isfinite(tv)
                & (tv > 0)
                & np.isfinite(prev_tv)
                & (prev_tv > 0)
            )
            if valid.any():
                result[valid] = _reduce(
                    p0[valid],
                    z0[valid],
                    (prev_p[valid], prev_z[valid], prev_tv[valid]),
                    (p[valid], z[valid], tv[valid]),
                )
            pending &= ~reached
            if not pending.any():
                break
        prev_p, prev_z, prev_tv = p, z, tv
    return result
