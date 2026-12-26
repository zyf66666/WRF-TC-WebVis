# Environmental reference annuli

`wrf_processing_v3.environment.environment(kind, frame, ref, inner, outer, height)`
returns a target-grid map, a unit string and a JSON-compatible dictionary
of reference diagnostics. Use mass-grid frames from `data.volume` with
physical fields enabled. Each domain uses its own grid spacing, centre,
vertical coordinates and number of levels. A reference may be the target
itself. Both domains must follow the same storm.

The time check uses matching valid dates. If both dates are absent, the
elapsed seconds must agree and must refer to a common time origin.
The caller selects the reference domain and frame. There is no nearest-time
substitution. The selected model-level index does not determine the physical
interpolation surfaces.

## Sampling

Both `inner` and `outer` are **radii in km** from the reference storm centre,
with 0 ≤ inner < outer. For example, 4 and 8 sample distances from 4 to 8 km.
The manifest records the requested bounds in `request`, the effective radii
in `ring`, and the sample counts in `environment`. Version 0.1.0a2 also records
`ring_quantity="radius"` and `ring_unit="km"`. Older cards used the same
numerical convention despite the old diameter labels. Keep their stored
values when reproducing a plot.

The reference domain must contain the whole outer circle. The routine samples 360 azimuths at integer
multiples of the smaller reference grid spacing, including boundary radii
that lie on that lattice. It linearly interpolates each vertical column
before bilinear interpolation onto circles. Exact level comparisons allow
1 mm in height or 0.01 Pa in pressure for coordinate rounding.

An incomplete reference ring raises an error. Invalid target columns are
masked. If none are usable, the diagnostic fails. No extrapolation across
terrain or above the model top is performed. The metadata records both
ring bounds, radial spacing, number of sampled circles and weighting.

## Potential temperature anomaly

For `kind="theta_anomaly"`, set `height` in metres **above local ground**.
Dry potential temperature is T (100000 Pa / p)^κ. New WRF frames from
`data.volume` use κ = 2/7 in both directions. Older frames without an
exponent retain κ = 287/1004. The baseline is the mean of the
reference circles weighted by radius. The map is target potential
temperature minus `details["environment_theta_K"]`, in K. An anomaly
is positive for warmer potential temperature than the baseline.

The input centre applies at all levels. Legacy runs may have used a
different reference domain, a level-dependent centre and heights above
mean sea level. Over varying terrain, equal AGL heights can follow different
geometric surfaces. Keep those choices consistent when comparing products.

## 200–850 hPa wind shear

For `kind="shear"`, the routine interpolates mass-grid winds linearly
in total pressure to 200 and 850 hPa. Both pressure surfaces must be
available. The `height` argument is unused. The map shows the local
magnitude of upper minus lower wind in m/s on the target grid.

The environmental vector is the mean upper minus lower wind over the
reference annulus, with equal weight for each polar sample. `details`
contains `u`, `v`, `magnitude` and `direction`. The magnitude of a mean
vector may be far smaller than the mean of local magnitudes. Direction
is −atan2(v, u) in degrees, clockwise from the reference grid's positive
x axis, and null for a vanishing vector. This convention reports the
direction toward which shear points. It is grid-relative. A geographic
bearing would require rotating winds into a common earth-relative basis
before averaging.

Run `python -m pytest -q tests/test_environment.py` to check cross-domain
interpolation, weighting, time matching, incomplete rings and missing
pressure levels.
