# Storm-centred sections

Use frames from one simulation on a locally Cartesian, rectangular grid.
Each frame supplies mass-grid wind components and height above the ground
(`u, v, w, z` with shape `(nz, ny, nx)`), grid spacing `dx, dy` in metres,
zero-based fractional centre indices `cx, cy`, zero-based model `level`
and elapsed seconds `t`. Supply strictly increasing times for a time section.

```python
from wrf_processing_v3.sections import section

x, y, a, xlabel, ylabel, unit = section(
    "time_height", frames, index=0, radius_km=30, field="w",
    dr_km=1, heights_m=[250, 500, 1000, 1500, 2000],
)
assert a.shape == (len(y), len(x))
```

| Kind | x | y | Reduction |
|---|---|---|---|
| time_radius | hours | km | Complete circle at each radius, frame's model level |
| radius_height | km | m AGL | Complete circle at each radius, selected frame |
| time_height | hours | m AGL | Area mean inside the selected disk |
| time_azimuth | hours | degrees | Outer annulus, frame's model level |
| height_azimuth | degrees | m AGL | Outer annulus, selected frame |

Time sections use all frames at their actual sample times. The two single-frame
sections use `index`. Each frame uses its own storm centre. The default radial
step is the smaller grid spacing of the first selected frame. Radius axes
include the centre and the requested outer radius R, with a shorter last
interval when necessary. The outer annulus spans max(0, R − dr) to R. Area
means integrate with radial weight r using two Gauss nodes per interval.
The disk uses every radial interval and all 360 angles. The annulus uses
one interval at each angle. Angles run from 0° to 359° counterclockwise
from grid +x towards grid +y. There is no repeated endpoint at 360°.

Wind components and AGL heights are sampled bilinearly on each native layer.
Height sections then interpolate each component linearly between adjacent
levels at the same horizontal sample. By default the physical height axis is
the nearest centre column in the first selected frame. Set `heights_m` for
comparisons across domains or when that column is unsuitable. Sloping layers
can leave the lowest and highest default rows only partially supported.

All three fields use m/s. `speed` is the horizontal magnitude of interpolated
components. `w` is positive upwards. `tangential` is v cos θ − u sin θ,
positive for counterclockwise flow and undefined at the centre. Wind is
grid relative as supplied. No track velocity is subtracted.

Each mean needs every contributing sample. Out-of-grid points, masked or
nonfinite required values and unsupported vertical targets propagate NaN.
A non-monotone or incomplete height column invalidates that column for
height interpolation. There is no extrapolation, temporal smoothing or
gap filling. A small angular step improves sampling of the interpolant
without adding independent grid-scale information. Reduce R if circles
extend beyond the domain. Keep radial sections to 4096 intervals or fewer.

When a selection contains just one time, the three time sections display
the native profile and label its timestamp. Selecting just one height for
multiple times shows the corresponding line series. These cases have no
cell width on one axis. The saved arrays retain their original coordinates
and singleton dimensions.
