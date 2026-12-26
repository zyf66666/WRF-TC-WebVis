"""Small deterministic, WRF-shaped teaching data. Never replace an existing file."""

from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timedelta
import os
import uuid
import netCDF4 as nc
import numpy as np


def demo(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    paths = []
    for step, minutes, n in [(1000, 5, 81), (3000, 15, 41)]:
        path = root / f"wrfout_demo_{step}m.nc"
        if not path.exists():
            temp = path.with_suffix("." + uuid.uuid4().hex + ".part")
            _create(temp, step, minutes, n)
            os.replace(temp, path)
        paths.append(path)
    return paths


@contextmanager
def _demo_dataset(path):
    try:
        dataset = nc.Dataset(path, "w")
    except OSError:
        if str(path.absolute()).isascii():
            raise
        # These small teaching files fit in memory. Python can write the resulting
        # bytes to the original path even when the native NetCDF library cannot.
        dataset = nc.Dataset("wrfout_demo.nc", "w", memory=1024 * 1024)
        try:
            yield dataset
        finally:
            contents = dataset.close()
        path.write_bytes(contents)
    else:
        with dataset:
            yield dataset


def _create(path, step, minutes, n):
    start = datetime(2024, 8, 1)
    levels = np.array([0, 200, 600, 1200, 2400, 4600.0])
    z = (levels[:-1] + levels[1:]) / 2
    times = list(range(0, 31, minutes))
    with _demo_dataset(path) as d:
        for k, v in dict(
            Time=len(times),
            DateStrLen=19,
            south_north=n,
            west_east=n,
            bottom_top=5,
            bottom_top_stag=6,
            west_east_stag=n + 1,
            south_north_stag=n + 1,
        ).items():
            d.createDimension(k, v)
        d.DX = d.DY = float(step)
        d.GRID_ID = 1
        d.MAP_PROJ = 0
        d.START_DATE = d.SIMULATION_START_DATE = start.strftime("%Y-%m-%d_%H:%M:%S")
        d.TITLE = "Synthetic teaching vortex v1"
        d.createVariable("Times", "S1", ("Time", "DateStrLen"))[:] = np.array(
            [list((start + timedelta(minutes=m)).strftime("%Y-%m-%d_%H:%M:%S")) for m in times],
            dtype="S1",
        )
        d.createVariable("XTIME", "f8", ("Time",))[:] = times
        for i, m in enumerate(times):

            def put(k, value, unit):
                if k not in d.variables:
                    dims = ["Time"]
                    if np.ndim(value) == 3:
                        dims.append("bottom_top_stag" if k in ("W", "PH", "PHB") else "bottom_top")
                    dims += [
                        "south_north_stag" if k == "V" else "south_north",
                        "west_east_stag" if k == "U" else "west_east",
                    ]
                    d.createVariable(k, "f4", tuple(dims), zlib=True, complevel=1).units = unit
                d[k][i] = value

            def xy(stag=""):
                y, x = np.indices((n + int(stag == "V"), n + int(stag == "U")))
                return (
                    (x - n // 2 - 0.5 * (stag == "U")) * step / 1000 + 3 - m / 5,
                    (y - n // 2 - 0.5 * (stag == "V")) * step / 1000,
                )

            def velocity(x, y):
                r = np.hypot(x, y)
                omega = (
                    (24 + m * 0.2)
                    * np.exp(1 - r / 14)
                    / 14
                    * (1 + 0.12 * np.sin(np.arctan2(y, x) - m / 8))
                )
                return -y * omega, x * omega

            x, y = xy()
            u, v = velocity(x, y)
            u[0, 0], v[0, 0] = 3, 4
            put("U10", u, "m s-1")
            put("V10", v, "m s-1")
            ps = 100000 - 5000 * np.exp(-(x * x + y * y) / 180)
            put("PSFC", ps, "Pa")
            put("HGT", 0.0, "m")
            put("F", 5e-5, "s-1")
            put("T2", 300.0, "K")
            put("SLP", ps / 100, "hPa")
            put("PHB", levels[:, None, None] * 9.81, "m2 s-2")
            put("PH", np.zeros((6, 1, 1)), "m2 s-2")
            put("P", ps[None, :, :] - 100000 - 12 * z[:, None, None], "Pa")
            put("PB", np.full((5, 1, 1), 100000.0), "Pa")
            put("T", z[:, None, None] * 0.004 + 3 * np.exp(-(x * x + y * y) / 180)[None], "K")
            put("QVAPOR", np.full((5, 1, 1), 0.012), "kg kg-1")
            put(
                "W",
                np.exp(-(x * x + y * y) / 144)[None] * np.linspace(0, 1, 6)[:, None, None],
                "m s-1",
            )
            for j, k in enumerate(("U", "V")):
                weight = np.exp(-z[:, None, None] / 12000)
                put(k, velocity(*xy(k))[j][None] * weight, "m s-1")
                put("R" + k + "BLTEN", -velocity(x, y)[j][None] * weight * 1.0e-5, "m s-2")
