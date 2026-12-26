"""Open local NetCDF files through an ASCII alias when the library needs one."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import tempfile

import netCDF4 as nc


def _ascii_path(path):
    if str(path).isascii():
        return path
    if os.name != "nt":
        return None

    import ctypes
    from ctypes import wintypes

    get_short_path = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
    get_short_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    get_short_path.restype = wintypes.DWORD
    size = get_short_path(str(path), None, 0)
    if size:
        buffer = ctypes.create_unicode_buffer(size)
        written = get_short_path(str(path), buffer, size)
        if 0 < written < size and buffer.value.isascii():
            return Path(buffer.value)
    return None


def _alias_directory(path):
    default = Path(tempfile.gettempdir())
    # Try locations on the source drive first, since hard links cannot cross drives.
    candidates = sorted((default, *path.parents), key=lambda root: root.drive != path.drive)
    for root in candidates:
        directory = _ascii_path(root)
        if directory is not None:
            try:
                return tempfile.TemporaryDirectory(prefix="wrf-webvis-netcdf-", dir=directory)
            except OSError:
                continue
    raise OSError("NetCDF 需要可写的 ASCII 临时目录，请检查系统临时目录设置")


@contextmanager
def open_dataset(path):
    """Read a local NetCDF without changing the source or loading it into memory."""
    path = Path(path).absolute()
    try:
        dataset = nc.Dataset(path)
    except OSError:
        if str(path).isascii() or not path.is_file():
            raise
        source = path.resolve()
        short_path = _ascii_path(source)
        if short_path is not None:
            with nc.Dataset(short_path) as dataset:
                yield dataset
            return
        with _alias_directory(source) as directory:
            alias = Path(directory) / "source.nc"
            # Windows may clear a file's read-only attribute to remove a link.
            attributes = getattr(source.stat(), "st_file_attributes", 0)
            if not attributes & stat.FILE_ATTRIBUTE_READONLY:
                try:
                    os.link(source, alias)
                except OSError:
                    pass
            if not alias.exists():
                shutil.copyfile(source, alias)
            with nc.Dataset(alias) as dataset:
                yield dataset
    else:
        with dataset:
            yield dataset
