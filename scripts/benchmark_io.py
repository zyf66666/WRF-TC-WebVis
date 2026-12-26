#!/usr/bin/env python3
"""Measure local WRF catalog I/O and in-progress plot cancellation offline."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time


def make_catalog(folder, count, other):
    import netCDF4 as nc
    import numpy as np

    folder.mkdir()
    start = datetime(2024, 1, 1)
    for i in range(count):
        with nc.Dataset(folder / f"wrfout_{i:06d}.nc", "w", format="NETCDF3_64BIT_OFFSET") as d:
            d.DX = d.DY = 1000.0
            d.START_DATE = "2024-01-01_00:00:00"
            for dim, size in (("Time", 1), ("DateStrLen", 19), ("south_north", 16), ("west_east", 16)):
                d.createDimension(dim, size)
            stamp = (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%d_%H:%M:%S")
            d.createVariable("Times", "S1", ("Time", "DateStrLen"))[0, :] = np.array(list(stamp), "S1")
            dims = ("Time", "south_north", "west_east")
            for name, value, units in (("U10", 1.0, "m/s"), ("V10", 0.0, "m/s"), ("SLP", 990.0, "hPa")):
                field = d.createVariable(name, "f4", dims)
                field.units = units
                field[:] = value
    for i in range(other):
        name = f"unrelated_{i:07d}.txt" if i % 2 else f"wrfout_partial_{i:07d}.part"
        (folder / name).touch()


def peak_counter():
    if sys.platform == "darwin" or sys.platform.startswith("linux"):
        import resource

        factor = 1 if sys.platform == "darwin" else 1024

        def peak():
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * factor

        return "process_peak_rss", peak
    import tracemalloc

    tracemalloc.start()
    return "tracemalloc_python_peak", lambda: tracemalloc.get_traced_memory()[1]


def cancel_during_catalog(data, perform, folder, board, cut):
    """Set the real plot cancellation Event after opening a known native header."""
    original = data.open_dataset
    reached, resume, cancel = threading.Event(), threading.Event(), threading.Event()
    opened = 0
    outcome = {}

    @contextmanager
    def open_dataset(path):
        nonlocal opened
        with original(path) as dataset:
            opened += 1
            if opened == cut:
                reached.set()
                if not resume.wait(30):
                    raise TimeoutError("cancellation harness did not resume the worker")
            yield dataset

    def execute():
        request = dict(kind="track", inputs=[dict(path=str(folder), domain="d01")])
        try:
            outcome["status"] = perform(board, request, cancel)["status"]
        except Exception as exc:
            outcome.update(status="error", detail=str(exc))
        finally:
            outcome["finished"] = time.perf_counter()

    data.open_dataset = open_dataset
    job = threading.Thread(target=execute, daemon=True)
    try:
        job.start()
        if not reached.wait(30):
            raise RuntimeError(f"plot job did not reach header {cut}")
        requested = time.perf_counter()
        cancel.set()
        resume.set()
        job.join(120)
        if job.is_alive():
            raise RuntimeError("plot job did not stop after cancellation")
    finally:
        resume.set()
        data.open_dataset = original
    if outcome.get("detail") != "已取消" or any(board.iterdir()):
        raise RuntimeError(f"plot cancellation left unexpected state: {outcome}")
    return dict(latency_s=outcome["finished"] - requested, headers_opened=opened,
                cancel_after_header=cut, published_cards=0)


def case(action, folder, board, count, cut):
    from wrf_processing_v3 import data

    if action == "cancel":
        from wrf_webvis.app.services.analysis import perform

        # Include plotting imports in the pre-operation memory baseline.
        __import__("wrf_webvis.app.plotting.draw")

    memory_kind, peak = peak_counter()
    baseline = peak()
    if action == "scan":
        started = time.perf_counter()
        groups = data.scan(folder)
        elapsed = time.perf_counter() - started
        records = sum(len(s["records"]) for s in groups)
        if len(groups) != 1 or records != count:
            raise RuntimeError(f"expected one domain with {count} records, got {records}")
        result = dict(elapsed_s=elapsed, records=records)
    else:
        result = cancel_during_catalog(data, perform, folder, board, cut)
    return dict(**result, memory_metric=memory_kind, baseline_peak_bytes=baseline,
                peak_bytes=peak())


def benchmark(args):
    import netCDF4 as nc
    import numpy as np
    from wrf_processing_v3 import data
    from wrf_webvis.app.services import provenance
    from wrf_webvis.build_info import runtime_build

    info = dict(platform=platform.platform(), architecture=platform.machine(), python=platform.python_version(),
                numpy=np.__version__, netcdf4=nc.__version__, netcdf_library=nc.__netcdf4libversion__,
                hdf5=nc.__hdf5libversion__, webvis=runtime_build(), data_module=str(data.__file__))
    info["source_sha256"] = {
        Path(module.__file__).name: sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in (data, provenance)
    }
    results = []
    with TemporaryDirectory(prefix="wrf-webvis-io-", dir=args.work_dir) as folder:
        workspace = Path(folder)
        env = dict(os.environ, MPLBACKEND="Agg", MPLCONFIGDIR=str(workspace / "mpl"))
        for count in args.sizes:
            inputs = workspace / f"{count}-files"
            other = args.ignored_per_file * count
            make_catalog(inputs, count, other)
            runs = {}
            for action, metric in (("scan", "elapsed_s"), ("cancel", "latency_s")):
                trials = []
                for repeat in range(args.repeats):
                    board = workspace / f"board-{count}-{repeat}"
                    command = [sys.executable, "-B", __file__, "_case", action, str(inputs), str(board),
                               str(count), str(args.cancel_after_header)]
                    raw = subprocess.check_output(command, env=env, text=True, timeout=180)
                    trials.append(json.loads(raw))
                runs[action] = dict(median_s=statistics.median(t[metric] for t in trials), trials=trials)
            results.append(dict(wrf_files=count, ignored_entries=other, **runs))
    return dict(environment=info, storage_root=str(args.work_dir.resolve()), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True, help="existing directory for temporary files")
    parser.add_argument("--sizes", type=int, nargs="+", default=[200, 1200], help="WRF files per directory")
    parser.add_argument("--ignored-per-file", type=int, default=8, help="unrelated entries per WRF file")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--cancel-after-header", type=int, default=8)
    args = parser.parse_args()
    if not args.work_dir.is_dir():
        parser.error("--work-dir must exist")
    if len(set(args.sizes)) != len(args.sizes) or args.ignored_per_file < 0 or args.repeats < 1:
        parser.error("specify distinct directory sizes, nonnegative ignored entries, and positive repeats")
    if not 1 <= args.cancel_after_header <= min(args.sizes):
        parser.error("cancel header must be positive and inside every input directory")
    print(json.dumps(benchmark(args), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:2] == ["_case"]:
        _, action, inputs, board, count, cut = sys.argv[1:]
        print(json.dumps(case(action, Path(inputs), Path(board), int(count), int(cut))))
    else:
        main()
