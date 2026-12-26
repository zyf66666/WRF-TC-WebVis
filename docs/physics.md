# Tangential wind and radial force diagnostics

`wrf_processing_v3.physics.diagnose(kind, frames, index)` returns a dictionary
of horizontal mass-grid fields in **m s⁻²**. Multiply by 3600 to compare with
legacy budget files in (m/s)/h. The radial and tangential unit vectors point
outward and counterclockwise. Positive vertical velocity points up.

**Research use.** Both diagnostics are sensitive to centre motion, the
vertical coordinate and horizontal sampling. A computed five-term sum
does not establish physical closure. See [the evidence and its limits](science-validation.md)
and [how to separate displayed values from the exported halo](array-scope.md).
The plotted radial force omits several acceleration terms listed below.

## Inputs and reference frame

Each frame contains `dx, dy` in metres, zero-based fractional centre indices
`cx, cy`, zero-based native `level`, elapsed seconds `t`, and the following
mass-grid data. The horizontal axes follow increasing grid x and y.

| Fields | Shape | Quantity |
|---|---|---|
| u, v, w | nz, ny, nx | Earth-relative velocity along grid axes, m/s |
| z | nz, ny, nx | Height above ground, m |
| terrain | ny, nx | Ground elevation, m. Omit only on flat terrain |
| f | ny, nx | Coriolis parameter, s⁻¹ |
| p, temp, qv | nz, ny, nx | Total pressure in Pa, temperature in K, water vapour mixing ratio in kg/kg |
| pbl_u, pbl_v | nz, ny, nx | Optional PBL acceleration along grid axes, m s⁻² |

Supply `motion=(cx_speed, cy_speed)` in m/s along the same grid axes. For
a moving nest this must include the motion of the grid. Automatic tracking
reads the centre longitude and latitude of each projected WRF record,
including moving nests. It resolves each neighbouring WGS84 geodesic
displacement into east and north at the target centre, applies the time
stencil to those components, and rotates the resulting `earth_motion`
to `motion` using the target centre's `COSALPHA` and `SINALPHA`.
The kernel requires that rotation when `earth_motion` is supplied.

On ideal Cartesian grids the application can register whole-cell shifts
when XLONG and XLAT supply matching grid labels on the overlap. These
labels locate the grid, while DX and DY still determine the displacement in
metres. Without usable position information, index differences alone apply
only to a fixed grid. Direct callers must supply physical motion for a
moving grid, including when each frame was cropped around its own centre.

Automatic tracking and the fixed Cartesian grid fallback use the same time
stencil. At interior records the derivative comes from the quadratic through
the target and both neighbours, using actual elapsed seconds. With adjacent
intervals a and b, it weights the preceding slope by b/(a + b) and the
following slope by a/(a + b). The first and last records use one-sided
secants at their respective centres. A single frame without motion uses a
stationary reference. A local Cartesian approximation neglects spatial
variations of grid rotation and map factor.

The kernels work on the chosen native level. At each point they correct
derivatives for layer slope or displacement using
`D|height = D|level − (∂/∂z) D(height)`, with height equal to z + terrain.
Vertical derivatives use a polynomial through three consecutive levels,
one-sided for the first and last levels, or a secant for two levels.
Invalid or non-increasing vertical stencils give missing derivatives.
This correction does not move every sample on a ring onto one fixed
geometric height. Strong terrain gradients and vertical shear can still
introduce errors. Exact replication of a fixed-height product requires
resampling the source data to matching height levels first.

## Radial force balance

For `kind="agradient"`, let V be storm-relative tangential speed and Cθ
the tangential projection of the translation velocity. The output fields are

| Key | Expression |
|---|---|
| pgf_r | −(∂p/∂r) / ρ at constant geometric height |
| cen_r | V²/r, missing inside 2 km |
| cor_r | f V |
| motf_r | f Cθ |
| agf_r | Sum of the four terms |

Density is p/(Rd Tv), with Tv = T (qv + ε) / [ε (1 + qv)] and ε the
water-to-dry-air molar mass ratio. The exact centre has no radial direction.
A positive sum indicates an outward force. It excludes friction, turbulent
mixing and the acceleration of the moving reference frame. In a translating
balanced vortex the environmental pressure gradient cancels the translation
term. Subtracting translation twice destroys that balance.

## Tangential wind budget

For `kind="budget"`, Cartesian components are sampled bilinearly before
rotation on 360 spokes, starting along +x. Radii are multiples of
min(dx, dy) up to the largest complete circle. At least two positive
radii are required. The azimuth derivative wraps at 360°, and the radial
derivative uses a three-point stencil. Write U for storm-relative radial
wind, V for storm-relative tangential wind, W for vertical velocity,
G = ∂V/∂z and A = f + [∂(rV)/∂r − ∂U/∂θ]/r for absolute vorticity.
Angle brackets indicate the full-circle mean and primes the departures.

| Key | Expression |
|---|---|
| vtb_mr, vtb_mv | −⟨U⟩⟨A⟩, −⟨W⟩⟨G⟩ |
| vtb_er, vtb_ev | −⟨U′A′⟩, −⟨W′G′⟩ |
| vtb_sum | Sum of these four terms |
| vtb_tend | Time derivative of circle-mean V following each frame's centre |
| vtb_res | vtb_tend − vtb_sum |
| vtb_pbl | Mean tangential projection of the two PBL accelerations |
| vtb_sum5, vtb_res5 | vtb_sum + vtb_pbl, vtb_tend − vtb_sum5 |

These profiles appear as concentric fields by linear interpolation in radius.
The additional local maps `vtb_radial`, `vtb_vertical`, `vtb_eddy_radial`,
`vtb_eddy_vertical` and `vtb_pbl_local` retain the azimuthal dependence of
−UA, −WG, −U′A′, −W′G′ and the PBL projection, respectively.
They describe contributions to a mean budget. They do not by themselves
close a local tangential momentum equation.

Missing samples invalidate their affected circle means. One missing PBL
component suppresses the PBL and five-term products. A single frame has
no tendency or residual. The time stencil uses adjacent supplied frames
and actual seconds, with a quadratic derivative for irregular interior
times and a one-sided secant at either end. Select consecutive times and
a common native level. A missing output lengthens the window used for
tendency and translation estimates. The application marks gaps when a
nominal cadence is provided. No separate level-dependent tracking correction
is applied.

The residual can include unrepresented forcing, pressure and density
asymmetries, sampling, centre errors and numerical differencing. It cannot
isolate friction. A spatially varying f contributes to the eddy covariance.
On a constant-f plane this reduces to the legacy relative-vorticity covariance.

### Translation on a beta plane

The four-term convention uses storm-relative U in the absolute-vorticity
transport. Earth-relative radial wind is U + Cᵣ, where Cᵣ is the radial
component of centre translation. The additional Coriolis contribution
−⟨f Cᵣ⟩ is outside the four terms and can remain in the residual. Adding
the PBL projection does not explicitly restore this term.

Take zero earth-relative wind, flat layers and a centre translating north
at signed speed Cᵧ. At the target time let f = f₀ + β r sin θ on a ring.
Then Cᵣ = Cᵧ sin θ, the ring-mean tangential tendency vanishes, and
the eddy radial term contributes +β Cᵧ r / 2 to the sum. The residual
is −β Cᵧ r / 2, since the means of sin θ and sin² θ are 0 and 1/2.
It reverses with southward motion and vanishes for a stationary centre
or constant f in this control. This identity neither determines the cause
of a real simulated residual nor supplies a general closure correction.

## Reproduction

Run `python -m pytest -q tests/test_physics.py tests/test_motion.py tests/test_science_limits.py tests/test_beta_dynamics.py`.
The tests include rigid rotation on an anisotropic grid with a moving
fractional centre, nonuniform time and vertical spacing, azimuthal covariance, pressure on
inclined layers, both translating and stationary balanced vortices, and
storm translation on irregular trajectories and a moving projected nest.
These tolerances measure numerical errors on synthetic fields. Assess
simulation accuracy separately.

The [beta manufactured solutions](beta-dynamics.md) include nonzero radial
and vertical eddy covariances, moving levels and force checks through the
grid corners. They distinguish agreement with the discrete stencil from
accuracy relative to a continuous derivative. For example, if angular
speed varies as Ω₀ + k t³, the instantaneous spin-up at t = 0 vanishes,
but the three-record derivative at times −a, 0 and b is k a b. With all
five terms zero, the residual at radius r is then k r a b.
