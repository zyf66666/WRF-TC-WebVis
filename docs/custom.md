# 自定义绘图与时次选择

网页会传入按试验和时间排序的 `RECORDS`。内置示例只画第一条所选记录，并在图题和日志显示日期和文件内记录号。用两个内置示例时，将两组的起止时间都设为 00:15，得到的记录号依次是 3 和 1。自定义脚本可读取整个文件，时段筛选不会限制脚本权限。重画旧卡会带回原来的代码，需要自己改用新接口，或备份后点击 **载入示例**。

## Python API

Custom plotting runs trusted Python code on the same machine as WebVis, using
the Python interpreter that started the application. The caller must restrict
this feature to trusted users. A custom script can read and write files and
start other processes with the permissions of the WebVis user.

The service API is:

```python
from pathlib import Path
from wrf_webvis.app.services import custom

custom.check(code)  # compile only; raises ValueError for invalid Python
log = custom.run(code, Path("figure.png"), files, dpi=130, timeout=600, cancel=None, records=records)
```

`run` provides these globals to the script:

- `OUTPUT_PATH`: temporary PNG destination. Saving a valid PNG here takes
  precedence over automatic Matplotlib capture.
- `DPI`: requested output resolution.
- `FILES` contains all file paths for the selected domains, including files
  outside the selected time window. Paths are de-duplicated, as in previous versions.
- `RECORDS` contains the filtered rows. Each row includes zero-based input
  number `input`, `domain`, `path`, zero-based native time `index`, ISO `date`
  and `elapsed` in seconds (or `None` without an origin). These rows are
  also recorded as `selected_records` in the manifest.

```python
from wrf_processing_v3.netcdf import open_dataset
import matplotlib.pyplot as plt
import numpy as np

row = RECORDS[0]
with open_dataset(row["path"]) as ds:
    i = row["index"]
    speed = np.hypot(ds["U10"][i], ds["V10"][i])
plt.imshow(speed, origin="lower")
plt.colorbar(label="10 m wind speed (m/s)")
plt.title(f"{row['date']}  index={i}")
```

If the script does not write `OUTPUT_PATH`, it must create exactly one
Matplotlib figure. That figure may contain multiple axes/subplots and is saved
as PNG. `plt.show()` is disabled for the noninteractive worker. The service
publishes the result atomically only after validating it as a PNG. Missing
input files, script failures, invalid images, timeout, and cancellation leave
an existing target image unchanged.

The web interface rejects a selection with no records. Older Python callers
that omit `records` can still run `custom.EXAMPLE` with just `FILES`. In this
case it reads index 0 of the first file and reports an unknown timestamp.

Matplotlib uses an inherited `MPLCONFIGDIR` when provided. Otherwise the
service reuses a writable per-user cache directory, keeping font initialization
out of each temporary script directory and away from the installed package.
