# Independent checks against wrf-python

The application uses NumPy and netCDF4 for these calculations. The optional
reference check requires an environment with the package and wrf-python.
From the project root run

```sh
python scripts/check_wrf_python.py
```

For a source checkout without an installed WebVis package, set
`PYTHONPATH=src` before running the script. It creates and removes two
temporary, deterministic WRF-format teaching files. It makes no network
requests and reads no user dataset.

## Results and scope

The check used wrf-python 1.4.2, NumPy 2.2.6 and netCDF4 1.7.4. It examined
seven 1 km records and three 3 km records. The table gives maximum absolute
differences and the script's absolute acceptance limits. Relative tolerance
is zero. Missing values or unexpected array shapes fail these checks.

| Comparison | Maximum difference | Limit |
|---|---:|---:|
| Pressure in Pa | 0.00390625 | 0.01 |
| Destaggered u in m/s | 1.91 × 10⁻⁶ | 10⁻⁵ |
| Mass-level AGL height in m | 0 | 0.001 |
| Sea-level pressure in hPa | 5.50 × 10⁻⁷ | 0.0001 |
| Interpolated w in m/s | 7.45 × 10⁻⁹ | 10⁻⁶ |
| Additional elevated cold-column SLP in hPa | 1.67 × 10⁻⁵ | 0.0001 |

The script compares full volumes with `wrf.getvar` for `p`, `ua` and
`height_agl`. It checks the full SLP plane against `slp`. For vertical
interpolation, `wrf.interplevel` takes `wa` and `height_agl` at 650 m and
1350 m. The comparison uses the exact centre column of a radius–height
section at each time. These heights lie between distinct pairs of native
levels. A second SLP case raises the temporary terrain by 1600 m, lowers
potential temperature by 27 K and sets negative water-vapour mixing ratios
to exercise clipping. This is a numerical stress case.

The checks establish consistency for the tested fields and sampling
locations. They do not validate a forecast, geographic projection, storm
track or wind budget. The separate analytic tests in `tests/test_sections.py`
exercise polar interpolation, incomplete circles, phase and moving centres.

## Sea-level pressure reduction

`wrf_processing_v3.sea_level.sea_level(d, i)` takes an open WRF NetCDF
dataset and zero-based record index. It reads one horizontal plane at a
time, retaining a bounded number of planes as vertical resolution changes.
The reduction follows NCAR's
[DCOMPUTESEAPRS](https://github.com/NCAR/wrf-python/blob/develop/fortran/wrf_user.f90#L336-L496)
and the [wrf-python SLP wrapper](https://github.com/NCAR/wrf-python/blob/develop/src/wrf/g_slp.py).
The result is a two-dimensional estimate in hPa.

1. Combine P and PB in Pa. Convert T + 300 K from potential to actual
   temperature using the exponent 2/7. Clip negative QVAPOR to zero and
   use the virtual-temperature factor 1 + 0.608 q. Average adjacent
   staggered PH + PHB interfaces and divide by 9.81 m/s² to get mass-level
   height above mean sea level. Do not subtract terrain for this reduction.
2. For each column find the first mass level with pressure strictly below
   the lowest mass-level pressure minus 10,000 Pa. The preceding level and
   this one bound the reference pressure. The highest mass level is excluded
   as an upper bracket, matching the reference.
3. Estimate reference temperature and height using the product of two
   logarithms in the NCAR routine. Apply its 0.0065 K/m lapse rate, MM5
   temperature adjustment at 290.66 K, and hydrostatic reduction. To match
   the reference in this environment the final Pa-to-hPa factor retains
   the Fortran single-precision literal promoted to double.

Missing required variables, unrecognised units or an unexpected stagger
raise a validation error. A missing bracket, invalid pressure or height
sequence, or missing thermodynamic values at the bracket leaves that
column NaN. This local masking preserves neighbouring valid columns where
the reference can fail the whole field. PSFC is surface pressure and
cannot be interpreted as this estimate over terrain. Real WRF products
can lack a complete set of inputs, particularly reduced output streams.
