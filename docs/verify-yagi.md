# Offline acceptance of Yagi WRF data

Use an installed WebVis environment. The input is the parent of the
`THOM/` and `WDM6/` directories produced by the [Yagi client](yagi.md).
The output must be an absolute directory. Each run creates a fresh
`run-*/` folder there. The verifier never requests remote files.

```sh
python scripts/verify_yagi.py --root ./Yagi --output "$PWD/yagi-results"
python scripts/verify_yagi.py --root ./Yagi/THOM --output "$PWD/yagi-results" --partial
```

| Exit | Status | Meaning |
|---|---|---|
| 0 | passed | The full reference inventory and all checks succeeded. |
| 1 | failed | A required check failed. See the stage and error in `report.json`. |
| 2 | partial | The diagnostic run finished without qualifying for full acceptance. |

Partial mode can also take one original file or a directory of derived
surface-only files with the original names plus `.nc`. Use one directory
per scheme. Derived files do not count towards the official inventory.
Original filenames still require the matching byte count and MD5. A
header or unfinished download alone produces zero plots and no acceptance.
A lone sample cannot establish temporal evolution. No time tendency or
residual may appear in its budget. The missing fields and skipped plot
types are listed explicitly.

## What the verifier does

- It checks the 47 manifest entries against the bytes on disk in a single
  serial digest pass. Each original must contain one matching valid time,
  a Lambert d03 grid with 471 × 426 horizontal points, 50 mass levels,
  correct staggered dimensions, 1 km spacing and a 2024-09-04 00:00
  model origin. The first file is at lead hour 24. The two simulations
  have 24 and 23 hourly samples, with 23 common valid times and leads.
- It reads the real source and trajectory once per scheme. Rendering reuses
  isolated copies of that metadata to avoid repeatedly computing the entire
  sea-level pressure trajectory. Fields come from the original NetCDF files.
  Three-dimensional plots read cropped native volumes one time at a time
  or use a short time stencil. The process is serial. It uses the standard
  built-in example for the trusted custom plot.
- Each complete scheme runs 11 plot types, with four variants of the
  horizontal map, giving 14 cards per scheme. Four further cards compare
  THOM and WDM6, for a total of 32. The paired track and intensity plots
  must preserve every native sample on both axes. Only the side-by-side
  wind map requires a shared valid time. Short explicit experiment names
  identify each panel without exposing a filesystem path.
  The check uses at most a
  24 km radius and uses half that radius to the outer edge for the local
  reference annulus. This small ring exercises the code. It is not a
  recommendation for defining environmental wind shear or warm-core
  anomalies in research.
- Independent NetCDF reads check grid orientation, longitude and latitude
  at the reported centre, the native 10 m wind field and its maximum,
  pressure, destaggered components and AGL heights. Additional comparisons
  include centre-column vertical interpolation, cardinal spokes of the
  azimuthal plot, the eastward spoke's Coriolis projection and local
  vertical advection, and component sums and residuals. Missing PBL inputs
  must leave the PBL and five-term diagnostics absent. These are numerical
  consistency checks. They do not establish that the tracked centre matches
  an external best track or that the model closes a physical budget.
- The verifier reads every saved numeric array without pickle, validates
  PNGs, reopens the persisted board, checks the ZIP CRC and compares
  exported files byte for byte. Custom plots have no accompanying NPZ.
  `report.json` is checkpointed during the run. The standard board manifests
  inside `board/` and `export.zip` contain local input paths. Keep them local
  or review and redact paths before sharing.

## Cross-check the two reports

After both full checks, pass the resulting file paths to the offline auditor.

```sh
python scripts/check_yagi_reference.py --root ./Yagi --output "$PWD/yagi-results/reference.json"
python scripts/audit_yagi.py ./yagi-results/run-EXAMPLE/report.json ./yagi-results/reference.json
```

Replace `run-EXAMPLE` with the directory from this run. The second command
requires the complete original inventory, both native time axes, all 32
cards, and full-grid numerical comparisons for each matching record. It
also compares the tracked centre to the instantaneous pressure minimum
and checks the error relative to wrf-python. A partial subset, a synthetic
demonstration, or a repeated record cannot qualify. If the centres diverge,
inspect the fields and time sequence for competing minima and tracking
warnings before drawing any physical conclusion.

The optional manual Yagi workflow downloads the public originals directly
from Zenodo to a disposable Linux runner. It does not read local research
data. It requires enough free scratch space and stops before downloading
if capacity is insufficient. Review the current included compute and
storage and the hard spending limit before starting it. The job has a
245-minute ceiling, including at most 200 minutes for the transfer.
The last two records are queued first. A temporary gateway or connection
failure retries the same partial file up to 12 times, with a delay of
one to five minutes or a longer server-specified wait. A new runner has
no access to files from a failed run. Only JSON reports, figures, attribution and the
revision identifier may enter the review artifact (under 20 MB, one day).
The workflow cannot publish or change repository visibility.
