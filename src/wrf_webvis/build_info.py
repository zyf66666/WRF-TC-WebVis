"""Identify the installed or directly imported application code and assets."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import wrf_processing_v3

from . import __version__


def _runtime_files():
    web = Path(__file__).resolve().parent
    processing = Path(wrf_processing_v3.__file__).resolve().parent
    for package in (web, processing):
        files = set(package.rglob("*.py"))
        if package == web:
            files.update((package / "app" / "static").glob("*"))
            files.update((package / "app" / "services").glob("*.json"))
        for path in files:
            relative = path.relative_to(package.parent)
            if path.is_file() and all(not part.startswith(".") for part in relative.parts):
                yield relative.as_posix(), path


@lru_cache(maxsize=1)
def _build_id():
    digest = sha256()
    for name, path in sorted(_runtime_files()):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()


def runtime_build():
    """Return a fresh JSON-ready version and content identity for this process."""
    return {"version": __version__, "build_id": _build_id()}
