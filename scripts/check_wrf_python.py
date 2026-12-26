"""Optional independent check. Run in an environment with wrf-python installed."""

from tempfile import TemporaryDirectory

import netCDF4 as nc
import numpy as np
import wrf

from wrf_processing_v3.data import scan, track, volume
from wrf_processing_v3.sample import demo
from wrf_processing_v3.sea_level import sea_level
from wrf_processing_v3.sections import section


def check(errors, name, actual, reference, tolerance):
    """Require complete coverage and absolute agreement in the printed units."""
    ref = np.ma.filled(reference, np.nan)
    if not np.isfinite(actual).all() or not np.isfinite(ref).all():
        raise AssertionError(f"{name} contains missing values")
    if np.shape(actual) != np.shape(ref):
        raise AssertionError(f"{name} shape mismatch")
    np.testing.assert_allclose(actual, ref, atol=tolerance, rtol=0, err_msg=name)
    errors[name] = max(errors.get(name, 0.0), float(np.max(np.abs(actual - ref))))


def main():
    print(f"wrf-python {wrf.__version__}, numpy {np.__version__}, netCDF4 {nc.__version__}")
    errors = {}
    count = 0
    with TemporaryDirectory() as root:
        for path in demo(root):
            series = scan(path)[0]
            points = track(series)
            for i, point in enumerate(points):
                f = volume(series, point, i)
                with nc.Dataset(path) as d:
                    p = wrf.getvar(d, "p", timeidx=i, units="Pa", meta=False)
                    u = wrf.getvar(d, "ua", timeidx=i, units="m s-1", meta=False)
                    z = wrf.getvar(d, "height_agl", timeidx=i, units="m", meta=False)
                    w = wrf.getvar(d, "wa", timeidx=i, units="m s-1", meta=False)
                    slp = wrf.getvar(d, "slp", timeidx=i, units="hPa", meta=False)
                    check(errors, "pressure (Pa)", f["p"], p, 0.01)
                    check(errors, "destaggered u (m/s)", f["u"], u, 1e-5)
                    check(errors, "mass AGL (m)", f["z"], z, 0.001)
                    check(errors, "sea-level pressure (hPa)", sea_level(d, i), slp, 0.0001)
                # Two different brackets. At r=0, the azimuthal average is
                # the same grid column as the WRF interpolation reference.
                targets = [650.0, 1350.0]
                _, _, result, *_ = section("radius_height", [f], 0, 6, "w", heights_m=targets)
                interp = wrf.interplevel(w, z, targets, meta=False)
                check(
                    errors, "interpolated w (m/s)", result[:, 0], interp[:, f["cy"], f["cx"]], 1e-6
                )
                count += 1
            # Exercise elevated terrain and the MM5 temperature adjustment.
            # Change only the temporary file after all original record checks.
            with nc.Dataset(path, "r+") as d:
                d["PH"][0, :, :, :] = 1600.0 * 9.81
                d["HGT"][0, :, :] = 1600.0
                d["T"][0, :, :, :] -= 27.0
                d["QVAPOR"][0, :, :, :] = -0.01
                slp = wrf.getvar(d, "slp", timeidx=0, meta=False)
                check(errors, "cold elevated SLP (hPa)", sea_level(d, 0), slp, 0.0001)
    print(f"Records checked: {count}. Maximum absolute differences")
    for label, error in errors.items():
        print(f"  {label}  {error:.9g}")


if __name__ == "__main__":
    main()
