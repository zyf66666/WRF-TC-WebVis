# Custom code plots

Custom plotting runs trusted Python code on the same machine as WebVis, using
the Python interpreter that started the application. The caller must restrict
this feature to trusted users. A custom script can read and write files and
start other processes with the permissions of the WebVis user.

The service API is:

```python
from pathlib import Path
from wrf_webvis.app.services import custom

custom.check(code)  # compile only; raises ValueError for invalid Python
log = custom.run(code, Path("figure.png"), files, dpi=130, timeout=600, cancel=None)
```

`run` provides these globals to the script:

- `OUTPUT_PATH`: temporary PNG destination. Saving a valid PNG here takes
  precedence over automatic Matplotlib capture.
- `DPI`: requested output resolution.
- `FILES`: the validated list of input file paths as strings.

If the script does not write `OUTPUT_PATH`, it must create exactly one
Matplotlib figure. That figure may contain multiple axes/subplots and is saved
as PNG. `plt.show()` is disabled for the noninteractive worker. The service
publishes the result atomically only after validating it as a PNG. Missing
input files, script failures, invalid images, timeout, and cancellation leave
an existing target image unchanged.

`custom.EXAMPLE` demonstrates reading `U10` and `V10` from the first WRF output
in `FILES` and plotting 10 m wind speed. It expects at least one existing
NetCDF file with those variables.

Matplotlib uses an inherited `MPLCONFIGDIR` when provided. Otherwise the
service reuses a writable per-user cache directory, keeping font initialization
out of each temporary script directory and away from the installed package.
