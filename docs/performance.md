# Local catalog performance and cancellation

## Offline benchmark

Run from the project root with the project dependencies installed. Choose
an existing local directory for temporary files. On Windows, use a path
that the native NetCDF library accepts for writing, such as an ASCII path.

```sh
PYTHONPATH="$PWD/src" python -B scripts/benchmark_io.py \
  --work-dir /path/to/local-work --sizes 200 1200 \
  --ignored-per-file 8 --repeats 3 --cancel-after-header 8
```

In PowerShell, set `$env:PYTHONPATH = "$PWD/src"` and run the same Python
command on one line. The script writes one small NetCDF3 file per synthetic
output record, plus unrelated files and unfinished WRF entries. All generated
inputs, card directories and the Matplotlib cache use the supplied work
directory. The temporary directory is removed when the run ends. No real
WRF files or network connection are needed.

The JSON records dependency versions and all raw trials. Each trial uses a
fresh Python process and the same case files within one run.

To reproduce a comparison with the former scanner, extract the `src` tree
from local commit `db5adac83cef8844c5b5f7d218a837f2e91dfce8` into an empty
directory. Run the current benchmark script with `PYTHONPATH` pointing to
that extracted `src` directory, using the same Python environment and
arguments. Repeat with `PYTHONPATH` pointing to the current `src`.

| Metric | Measurement |
| --- | --- |
| Catalog elapsed time | From entry into `data.scan` to its return. Includes directory enumeration, native header opens, timestamps, file metadata and catalog validation. Excludes interpreter startup and fixture creation. |
| Peak memory | Process peak resident memory from `getrusage` on macOS and Linux, converted to bytes. The baseline is the peak just before the measured operation. On other systems, `tracemalloc_python_peak` reports traced Python allocation peaks and excludes native allocations. |
| In-progress cancellation | Start a real plot job in a worker thread, pause after opening the chosen header, set its cancellation event and resume. Measure from setting the event to completion of the worker and temporary card cleanup. Verify that no card was published and count the headers opened. |

This measures a local metadata scan and a reproducible cancellation point in
that scan. The operating system's file cache is left in its normal state. The
synthetic files are 16 × 16 and use one record each. Field extraction, plots
of large WRF grids, remote mounts, and downloads require separate measurements.
The reported memory peak includes process imports and retained catalog output.
It measures the high-water mark for the process. The cancellation metric
excludes HTTP and browser handling.

## Local reference run

Apple M4 with 16 GiB RAM, macOS 26.5.1, Python 3.12.2, NumPy 1.26.4 and
netCDF4 1.7.6. Each value below is the median of three runs. Both source
trees used netCDF-C 4.10.1 and HDF5 2.3.0.

| WRF files | Ignored entries | Scan time before / after (ms) | Scan peak RSS before / after (MiB) | Cancellation before / after (ms) | Headers opened in cancelled scan, before / after |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 200 | 1,600 | 139.88 / 306.11 | 75.78 / 69.77 | 156.20 / 0.68 | 200 / 8 |
| 1,200 | 9,600 | 3,190.95 / 847.70 | 70.91 / 75.39 | 2,285.69 / 2.18 | 1,200 / 8 |

Other verification processes shared the host. Scan times and peak RSS
varied, including a slower measured scan for the 200-file candidate. In
every cancellation trial, the candidate stopped at the eighth header and
left no published card or temporary card files.

Source SHA-256 values for the measured versions:

| File | Before | After |
| --- | --- | --- |
| `data.py` | `f2254f75b3251e0ba4fad1fcd6a607e0060b195b938ba5ee8560ee160dc19271` | `05e96964bbf381cb9ab6d0d087e14bed617a177cde3196d89b18fea0b93549dd` |
| `provenance.py` | `faf13c339d8c76a58843d6dd9aa07c0190ade05de528b68181c10746666921f4` | `f01218573e853d8552de2610fca3d267f483d4277ee1c75b517e2b08d5570e8b` |

## Cancellation behavior

Plot jobs check for cancellation during directory enumeration, between
NetCDF header reads, between timestamp batches, between tracking records
and field reads, and during source checks. Download and custom-plot jobs
have their own cancellation paths. A cancelled plot leaves the board
unchanged if it has not reached publication. The status API reports the
existing error state with the cancellation detail.

Cancellation is cooperative. It can wait for a pending native I/O,
pressure calculation, drawing, compression or a board lock to return.
Queued work can wait for the current worker. These cases are outside the
benchmark. A catalog scan invoked by `/api/scan` still uses its synchronous
request API. The cancellation endpoint applies to submitted plot jobs.
