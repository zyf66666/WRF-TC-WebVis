from __future__ import annotations

from pathlib import Path
import threading
import time

import pytest
from PIL import Image

from wrf_webvis.app.services import custom


def test_check_compiles_without_running_code():
    custom.check("raise RuntimeError('must not run during check')")


def test_check_rejects_syntax_error():
    with pytest.raises(ValueError, match="语法"):
        custom.check("if :")


def test_run_captures_one_figure_with_multiple_subplots(tmp_path: Path):
    target = tmp_path / "nested" / "figure.png"
    log = custom.run(
        "import matplotlib.pyplot as plt\n"
        "fig, axes = plt.subplots(1, 2)\n"
        "axes[0].plot([0, 1], [1, 0])\n"
        "axes[1].plot([0, 1], [0, 1])\n"
        "plt.show()\n",
        target,
        [],
        dpi=80,
    )
    assert isinstance(log, str)
    with Image.open(target) as image:
        assert image.format == "PNG"
        assert image.width > 0 and image.height > 0


def test_run_accepts_explicit_output_path(tmp_path: Path):
    target = tmp_path / "plot.png"
    custom.run(
        "from PIL import Image\n" "Image.new('RGB', (31, 17), 'navy').save(OUTPUT_PATH)\n",
        target,
        [],
    )
    with Image.open(target) as image:
        assert image.size == (31, 17)


@pytest.mark.parametrize(
    "code",
    [
        "print('no figure')",
        "import matplotlib.pyplot as plt\nplt.figure()\nplt.figure()\n",
        "open(OUTPUT_PATH, 'wb').write(b'not a png')\n",
    ],
)
def test_failed_run_does_not_replace_existing_target(tmp_path: Path, code: str):
    target = tmp_path / "existing.png"
    Image.new("RGB", (9, 7), "red").save(target)
    before = target.read_bytes()
    with pytest.raises((ValueError, RuntimeError)):
        custom.run(code, target, [])
    assert target.read_bytes() == before


def test_run_rejects_missing_input_file_before_execution(tmp_path: Path):
    target = tmp_path / "never.png"
    with pytest.raises(ValueError, match="文件"):
        custom.run("raise RuntimeError('must not run')", target, [str(tmp_path / "missing.nc")])
    assert not target.exists()


def test_run_validates_explicit_png(tmp_path: Path):
    target = tmp_path / "bad.png"
    with pytest.raises(RuntimeError, match="PNG"):
        custom.run("open(OUTPUT_PATH, 'w').write('not a png')", target, [])
    assert not target.exists()


def test_run_reports_bounded_logs(tmp_path: Path):
    log = custom.run(
        "print('x' * 200000)\n" "import matplotlib.pyplot as plt\n" "plt.plot([0, 1], [0, 1])\n",
        tmp_path / "log.png",
        [],
    )
    assert len(log) <= 70_000
    assert "日志已截断" in log


def test_run_times_out_without_publishing(tmp_path: Path):
    target = tmp_path / "timeout.png"
    with pytest.raises(RuntimeError, match="超时"):
        custom.run("import time\ntime.sleep(5)", target, [], timeout=0.2)
    assert not target.exists()


def test_run_can_be_cancelled_without_publishing(tmp_path: Path):
    target = tmp_path / "cancel.png"
    cancel = threading.Event()
    timer = threading.Timer(0.2, cancel.set)
    timer.start()
    try:
        with pytest.raises(RuntimeError, match="取消"):
            custom.run("import time\ntime.sleep(5)", target, [], cancel=cancel)
    finally:
        timer.cancel()
    assert not target.exists()


def test_example_reads_first_wrfout_u10_v10(tmp_path: Path):
    netCDF4 = pytest.importorskip("netCDF4")
    wrfout = tmp_path / "wrfout_d01_2000-01-01_00:00:00"
    with netCDF4.Dataset(wrfout, "w") as dataset:
        dataset.createDimension("Time", 1)
        dataset.createDimension("south_north", 2)
        dataset.createDimension("west_east", 3)
        u10 = dataset.createVariable("U10", "f4", ("Time", "south_north", "west_east"))
        v10 = dataset.createVariable("V10", "f4", ("Time", "south_north", "west_east"))
        u10[:] = [[[3, 3, 3], [3, 3, 3]]]
        v10[:] = [[[4, 4, 4], [4, 4, 4]]]

    target = tmp_path / "wind.png"
    custom.run(custom.EXAMPLE, target, [str(wrfout)], dpi=80)
    with Image.open(target) as image:
        assert image.format == "PNG"
