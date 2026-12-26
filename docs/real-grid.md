# Projected WRF grids and centre checks

## Coordinates and winds

For a projected domain the catalogue and plot manifest record
`distance_basis = "nominal_projected"`. The map axes, search radii,
annuli, section coordinates and horizontal derivatives all use the same
DX and DY in metres. This keeps grid coordinates consistent across frames,
cropped volumes and reference domains. A warning identifies projected
distances even when only the environmental reference uses a projection.

Map scale can vary across a grid. For a conformal projection an approximate
ground interval at a mass point is DX / MAPFAC_M. For example, a nominal
1 km interval at a map factor of 0.985 is about 1.015 km on the ground.
The application does not apply this local correction to its axes, force
balance or wind budget. Assess the scale variation before interpreting
small differences between runs. Angular latitude–longitude grids
(MAP_PROJ = 6) require remapping before use.

Tracks use XLONG and XLAT at each record and WGS84 geodesic displacements.
Both neighbouring displacements are resolved in the local tangent plane
at the current centre, including when the domain moves. The interior
velocity uses the derivative of the quadratic interpolant at the current
time. Endpoints use a one-sided secant in their own local axes.
For storm-relative diagnostics the geographic translation (east E, north N)
is rotated at the storm centre into the grid axes. With c = COSALPHA and
s = SINALPHA, the translation is (cE + sN, −sE + cN). Both coefficients
must be finite and |c² + s² − 1| must be at most 10⁻⁵. The local Cartesian
approximation uses this translation throughout the domain. Environmental
shear direction remains relative to the reference grid. A single frame
without a motion estimate assumes a stationary reference.

## Centres, coverage and sampling

The default tracker uses pressure minima. The catalogue reports the source
as SLP, derived sea-level pressure, or PSFC. Terrain can move a PSFC minimum
away from the storm centre. Check the source before comparing runs. The
10 m maximum is taken over the domain and can be outside any selected circle.

Legacy PCC requires square spacing and a complete 243 × 243 window, with
121 grid intervals to each boundary at the first guess and each iterate.
The 44-grid-interval interpolation radius lies inside that window.
An unsupported centre raises an error. Select pressure-minimum tracking
or supply a verified manual centre in that case. Successful interior
iterations retain the original window and weighting.

A budget request checks the complete-circle limit of each time used by its
derivative. An interior record needs both adjacent records. An endpoint
uses its one available neighbour. For example, if the current centre has
52 km of coverage and a neighbour has only 33 km, a 50 km request prompts
for confirmation at 33 km. Missing data within this geometric limit can
still mask a circle. Use the actual output cadence to check for gaps.

## Temperature

WRF volumes record the dry Poisson exponent 2/7 used to convert T + 300 K
to temperature. The environmental potential temperature calculation uses
that same exponent in reverse. Legacy in-memory frames without
`poisson_exponent` retain their original 287/1004 convention. The two
expressions differ by about 0.043 K for 300 K potential temperature at
200 hPa. See [the pressure reduction](wrf-reference.md) for the separate
sea-level pressure calculation.

## Verification

Run `python -m pytest -q tests/test_real_grid.py`. The synthetic cases
cover PCC support, time-window coverage, a projected reference domain,
a known rotation and invalid angles, and a constant-potential-temperature
column. Independent real-data checks should also compare Times with XTIME
and the simulation start, inspect rotation signs against an eastward grid
transect, and compare pressure, wind and mass-level heights with a separate
WRF reader. A surface-only subset cannot verify three-dimensional balances
or the derived sea-level pressure.

## Independent numerical checks on selected files

Use a Python environment containing wrf-python, netCDF4, NumPy, SciPy and
pyproj. Run from the source checkout with `PYTHONPATH=src` or install the
application package into that environment. The checker works offline.

```sh
python scripts/check_yagi_reference.py --demo --output reference-demo.json
python scripts/check_yagi_reference.py --file ./Yagi/THOM/wrfout_d03_2024-09-05_00_00_00_THOM --output reference-one.json
python scripts/check_yagi_reference.py --root ./Yagi --output reference-all.json
```

Use repeated `--file` options or supply several files after one option.
Directory discovery checks the root and its THOM and WDM6 subdirectories
for completed wrfout names. The test runs sequentially, retaining one
WebVis volume at a time. It checks the whole mass grid, compares errors in
horizontal slices and releases field arrays as the comparisons finish.
Three wrf-python `getvar` calls per record provide SLP, pressure and AGL
height. A fourth gives geographic 10 m winds on projected grids. The
checker uses `wrf.destagger` for each horizontal wind component and
`wrf.tk` for air temperature.

A Yagi filename must match exactly one Times record. Duplicate scheme,
domain and timestamp combinations fail. XTIME minutes must reproduce
Times to 0.01 s using the origin in the units, or the model start if the
clock is in bare minutes. The checker records the instantaneous pressure
minimum, position, and nominal complete-circle radius. For centres based
on derived SLP, the reference pressure there must be within twice the SLP
error limit of the independent minimum. This allows a change in the order
of two rounded, nearly equal minima. The check does not test trajectory
continuity. A saved model SLP field and PSFC can differ from the independently
derived SLP.

| Compared quantity | Absolute limit |
|---|---:|
| Total pressure | 0.01 Pa |
| Destaggered u and v | 0.00001 m/s each |
| Mass-grid height AGL | 0.001 m |
| Air temperature | 0.00005 K |
| Derived sea-level pressure | 0.0001 hPa |
| Geographic 10 m wind components | 0.0001 m/s each |
| Deviation of squared rotation-vector length from one | 0.00001 |

The relative tolerance is zero. Shape mismatches and non-finite values
fail the numerical checks. The reference uses the native pressure sum
and `wrf.tk` with the WRF dry exponent 287/1004.5 = 2/7. At 300 K the
spacing between adjacent float32 numbers is about 0.0000305 K.
For AGL height the checker supplies the original PH and PHB separately
as doubles to the wrf-python cache. Adding them in single precision near
the model top can itself lose more than one millimetre. The independent
reader still performs the addition, vertical destaggering, conversion to
height and terrain subtraction.

The JSON report records per-file status, time, centre, observed errors,
limits and software versions. Exit code 0 means all selected records passed.
Code 1 signals failure. Code 2 reports partial coverage, for example when
a surface subset allows centre inspection but lacks native three-dimensional
variables or XTIME. An explicitly supplied incomplete NetCDF3 header fails.
The checker always records `archive_verified=false`. Use
`scripts/verify_yagi.py` separately for the complete official inventory
and checksums. A numerical comparison on selected files cannot establish
archive completeness or forecast skill.
