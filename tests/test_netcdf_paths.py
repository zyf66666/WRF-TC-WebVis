import errno
import json
import os
from pathlib import Path
import shutil
import site
import stat
import subprocess
import sys

import matplotlib.pyplot as plt
import netCDF4 as nc
import numpy as np
import pytest

from wrf_processing_v3.data import scan, surface, track, volume
from wrf_processing_v3.sample import demo
from wrf_webvis.app.services.custom import EXAMPLE, WORKER


@pytest.fixture
def narrow_netcdf(monkeypatch):
    """Emulate the Windows NetCDF wheel's path rejection with real NetCDF I/O."""
    dataset = nc.Dataset
    opened = []

    def narrow(path, *args, **kwargs):
        path = Path(path)
        if not str(path).isascii():
            raise PermissionError(errno.EACCES, "NetCDF rejected the path", str(path))
        opened.append(path)
        return dataset(path, *args, **kwargs)

    monkeypatch.setattr(nc, "Dataset", narrow)
    return opened


@pytest.fixture
def unicode_wrfout(tmp_path):
    source = demo(tmp_path / "source")[0]
    target = tmp_path / "样例 数据" / "wrfout_台风.nc"
    target.parent.mkdir()
    return source.rename(target)


def assert_aliases_cleaned(paths, source):
    assert paths
    # Windows may use an existing 8.3 alias in the source's own directory.
    assert all(not path.exists() or path.parent.samefile(source.parent) for path in paths)


def test_demo_writes_to_unicode_folder(tmp_path, narrow_netcdf):
    root = tmp_path / "样例 数据"
    paths = demo(root)
    assert paths == [root / "wrfout_demo_1000m.nc", root / "wrfout_demo_3000m.nc"]
    assert sorted(root.iterdir()) == paths
    assert all(path.stat().st_size > 0 for path in paths)


def test_analysis_reads_unicode_wrfout(unicode_wrfout, narrow_netcdf, monkeypatch):
    def refuse_copy(*args, **kwargs):
        pytest.fail("A readable NetCDF on the same volume should not be copied")

    monkeypatch.setattr(shutil, "copyfile", refuse_copy)
    (series,) = scan(unicode_wrfout)
    assert series["records"][0]["path"] == str(unicode_wrfout)
    speed, _, _ = surface(series, 0)
    assert speed[0, 0] == 5
    fields = volume(series, track(series)[0], 0, radius=10)
    assert fields["u"].shape[1] < speed.shape[0]
    assert_aliases_cleaned(narrow_netcdf, unicode_wrfout)


def test_unicode_wrfout_on_volume_without_hard_links(unicode_wrfout, narrow_netcdf, monkeypatch):
    def refuse_link(*args, **kwargs):
        raise OSError(errno.EXDEV, "Cannot link the NetCDF file")

    monkeypatch.setattr(os, "link", refuse_link)
    (series,) = scan(unicode_wrfout)
    assert series["records"][0]["path"] == str(unicode_wrfout)
    assert_aliases_cleaned(narrow_netcdf, unicode_wrfout)


def test_unicode_wrfout_with_windows_read_only_attribute(
    unicode_wrfout, narrow_netcdf, monkeypatch
):
    path_stat = Path.stat

    class ReadOnly:
        st_file_attributes = stat.FILE_ATTRIBUTE_READONLY

        def __init__(self, result):
            self.result = result

        def __getattr__(self, name):
            return getattr(self.result, name)

    def read_only_source(path, *args, **kwargs):
        result = path_stat(path, *args, **kwargs)
        return ReadOnly(result) if path == unicode_wrfout else result

    def refuse_link(*args, **kwargs):
        pytest.fail("Cleaning a hard link must not change the source's Windows attributes")

    monkeypatch.setattr(Path, "stat", read_only_source)
    monkeypatch.setattr(os, "link", refuse_link)
    (series,) = scan(unicode_wrfout)
    assert series["records"][0]["path"] == str(unicode_wrfout)
    assert_aliases_cleaned(narrow_netcdf, unicode_wrfout)


def test_custom_example_reads_unicode_wrfout(unicode_wrfout, narrow_netcdf, monkeypatch):
    monkeypatch.setattr(plt, "show", lambda: None)
    source = unicode_wrfout.rename(unicode_wrfout.with_name("wrfout_demo.nc"))
    scope = {"FILES": [str(source)]}
    try:
        exec(EXAMPLE, scope)
        assert np.isclose(scope["speed"][0, 0], 5)
    finally:
        if "fig" in scope:
            plt.close(scope["fig"])


def test_custom_worker_loads_example_from_checkout(tmp_path):
    source = demo(tmp_path / "样例 数据")[0]
    script = tmp_path / "example.py"
    script.write_text(EXAMPLE, encoding="utf-8")
    output = tmp_path / "example.png"
    # Isolate the worker from PYTHONPATH and editable installs. Add only the
    # dependency directories without processing their .pth files.
    launch = (
        "import json, runpy, sys\n"
        "sys.path.extend(json.loads(sys.argv.pop(1)))\n"
        "sys.argv.pop(0)\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')"
    )
    result = subprocess.run(
        [
            sys.executable, "-I", "-S", "-c", launch, json.dumps(site.getsitepackages()),
            str(WORKER), str(script), str(output), "80", json.dumps([str(source)]),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert output.is_file()
