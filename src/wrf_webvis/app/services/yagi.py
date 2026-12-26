"""Offline Yagi WRF catalog and opt-in, resumable Zenodo downloads."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import shutil
import sys
from urllib.request import Request, urlopen
from uuid import uuid4


SOURCE = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))
_FILES = tuple(SOURCE.pop("files"))
_CHUNK = 1024 * 1024


def _timestamp(text):
    if text is None:
        return None
    value = datetime.fromisoformat(text)
    if value.tzinfo is not None:
        raise ValueError("Use the model clock from the filenames without a time zone")
    return value.isoformat()


def select_files(scheme=None, start=None, end=None, filename=None):
    """Select manifest entries by inclusive model times and/or exact filename."""
    scheme = scheme.upper() if scheme else None
    if scheme not in (None, "THOM", "WDM6"):
        raise ValueError("Expected THOM or WDM6")
    start, end = _timestamp(start), _timestamp(end)
    if start and end and start > end:
        raise ValueError("Start must precede or equal end")
    return [
        f.copy()
        for f in _FILES
        if (scheme is None or f["scheme"] == scheme)
        and (filename is None or f["name"] == filename)
        and (start is None or f["time"] >= start)
        and (end is None or f["time"] <= end)
    ]


def _verified(path, entry):
    if path.stat().st_size != entry["size"]:
        return False
    # Use the file integrity digest supplied in the Zenodo manifest.
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(_CHUNK), b""):
            digest.update(block)
    return "md5:" + digest.hexdigest() == entry["checksum"]


@contextmanager
def _locked(lock):
    # The OS releases the lock even if the interpreter is interrupted.
    with lock.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _receive(entry, partial, offset, progress):
    headers = {"User-Agent": "WRF-TC-WebVis/0.1", "Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    size = entry["size"]
    with urlopen(Request(entry["url"], headers=headers), timeout=90) as response:
        if response.status == 206:
            expected = f"bytes {offset}-{size-1}/{size}"
            if response.headers.get("Content-Range") != expected:
                raise OSError("Unexpected Content-Range. Partial file unchanged")
        elif response.status == 200:
            # A server may ignore Range. Skip the already saved prefix without
            # truncating it, even if the replacement response is interrupted.
            length = response.headers.get("Content-Length")
            if offset and length is not None and length != str(size):
                raise OSError("Unexpected response length. Partial file unchanged")
            skip = offset
            while skip:
                block = response.read(min(skip, _CHUNK))
                if not block:
                    raise OSError("Incomplete response. Partial file unchanged")
                skip -= len(block)
        else:
            raise OSError(f"Unexpected HTTP status {response.status}")
        if shutil.disk_usage(partial.parent).free < size - offset:
            raise OSError("Insufficient free space for the selected file")
        with partial.open("ab") as out:
            while block := response.read(_CHUNK):
                if offset + len(block) > size:
                    raise OSError("Response exceeds the catalog size")
                out.write(block)
                offset += len(block)
                if progress:
                    progress(offset, size)
            out.flush()
            os.fsync(out.fileno())
    if offset != size:
        raise OSError(f"Interrupted after {offset} of {size} bytes. Run again to resume")


def download(entry, dest, progress=None):
    """Publish a verified file to dest/scheme. Progress receives byte counts."""
    if entry not in _FILES:
        raise ValueError("Expected a file from the bundled Yagi catalog")
    entry = entry.copy()
    target_dir = Path(dest).expanduser().resolve() / entry["scheme"]
    staging = target_dir.parent / ".partial"
    for directory in (target_dir, staging):
        if directory.is_symlink():
            raise ValueError(f"Refusing a symbolic link at {directory}")
        directory.mkdir(parents=True, exist_ok=True)
    target = target_dir / entry["name"]
    stem = entry["name"].removeprefix("wrfout_")
    part, lock = staging / (stem + ".part"), staging / (stem + ".lock")
    if lock.is_symlink() or part.is_symlink() or target.is_symlink():
        raise ValueError("Download paths may not be symbolic links")
    size = entry["size"]
    with _locked(lock):
        if target.exists():
            if not _verified(target, entry):
                raise FileExistsError(f"Existing file differs from the catalog: {target}")
            if progress:
                progress(size, size)
            return target
        part.touch(exist_ok=True)
        offset = part.stat().st_size
        if offset < size:
            _receive(entry, part, offset, progress)
        if not _verified(part, entry):
            bad = part.with_suffix(f".invalid-{uuid4().hex}")
            part.rename(bad)
            raise OSError(f"Size or MD5 mismatch. Saved invalid download at {bad}")
        if target.exists():
            raise FileExistsError(target)
        part.rename(target)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="list files offline (default)")
    mode.add_argument("--download", action="store_true", help="fetch the selected files")
    parser.add_argument("--dest", type=Path, help="parent of the THOM and WDM6 directories")
    parser.add_argument("--scheme", type=str.upper, choices=("THOM", "WDM6"))
    parser.add_argument("--start", help="inclusive ISO model time, e.g. 2024-09-05T02:00")
    parser.add_argument("--end", help="inclusive ISO model time")
    parser.add_argument("--file", help="exact catalog filename")
    parser.add_argument("--json", action="store_true", help="print machine-readable catalog")
    args = parser.parse_args(argv)
    if args.download and args.dest is None:
        parser.error("--download requires --dest DIR")
    try:
        rows = select_files(args.scheme, args.start, args.end, args.file)
    except ValueError as exc:
        parser.error(str(exc))
    if not rows:
        parser.error("No matching WRF files")
    total = sum(row["size"] for row in rows)
    if args.json:
        print(json.dumps({**SOURCE, "total_bytes": total, "files": rows}))
    else:
        print(f"{SOURCE['creator']} ({SOURCE['license']}) {SOURCE['source']}")
        print(f"{len(rows)} files, {total:,} bytes ({total / 1e9:.3f} GB)")
        for row in rows:
            print(row["name"], row["size"], row["checksum"])
    if args.download:
        for row in rows:
            print(f"Checking or downloading {row['name']} to {args.dest}", file=sys.stderr)
            try:
                path = download(row, args.dest)
            except (OSError, HTTPException, ValueError) as exc:
                print(f"Download failed: {exc}", file=sys.stderr)
                return 1
            print(f"Verified {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
