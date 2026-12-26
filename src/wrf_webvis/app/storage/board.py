"""Publish an immutable card by renaming its fully assembled directory."""

import json
import re
import zipfile
from pathlib import Path
from contextlib import contextmanager
import portalocker

ID = re.compile("[0-9a-f]{32}")
FILES = ("manifest.json", "figure.png", "values.npz")


@contextmanager
def lock(root, shared=False, timeout=10):
    flags = (portalocker.LOCK_SH if shared else portalocker.LOCK_EX) | portalocker.LOCK_NB
    with portalocker.Lock(str(root / ".board.lock"), mode="a+b", timeout=timeout, flags=flags):
        yield


def cards(root):
    with lock(root, True):
        paths = [p / "manifest.json" for p in root.iterdir() if ID.fullmatch(p.name) and p.is_dir()]
        return sorted(
            [json.loads(p.read_text(encoding="utf8")) for p in paths],
            key=lambda x: x["created"],
            reverse=True,
        )


def export(root, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for c in cards(root):
            for name in FILES:
                path = root / c["id"] / name
                if path.is_file():
                    z.write(path, c["id"] + "/" + name)
