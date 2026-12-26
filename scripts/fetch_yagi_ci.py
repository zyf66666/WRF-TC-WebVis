"""Download all public Yagi inputs on the temporary, quota-checked runner."""
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import os
from pathlib import Path
import shutil
import time
from urllib.error import HTTPError, URLError

from wrf_webvis.app.services import yagi


def inventory():
    rows = list(yagi.select_files())
    if (
        len(rows) != 47
        or len({r["name"] for r in rows}) != 47
        or sum(r["size"] for r in rows) != 48_426_487_076
    ):
        raise ValueError("Unexpected Yagi inventory")
    # Verify the two latest records first, before committing to the whole run.
    return rows[-2:] + rows[:-2]


def retry_seconds(error, attempt):
    delay = min(300, 60 * 2**attempt)
    if isinstance(error, HTTPError):
        if error.code not in (408, 429, 500, 502, 503, 504):
            raise error
        value = (error.headers or {}).get("Retry-After")
        if value:
            try:
                delay = max(delay, int(value))
            except ValueError:
                delay = max(delay, parsedate_to_datetime(value).timestamp() - time.time())
    return delay


def receive(row, root, pause=time.sleep):
    start = time.monotonic()
    for attempt in range(13):
        try:
            path = yagi.download(row, root)
        except (URLError, TimeoutError, ConnectionError, HTTPException) as error:
            if attempt == 12:
                raise
            delay = retry_seconds(error, attempt)
            print(row["name"], getattr(error, "code", type(error).__name__), "retry after", delay)
            pause(delay)
        else:
            print("Verified", path.name, row["checksum"], round(time.monotonic() - start), "s")
            return


def main():
    root = Path(os.environ["YAGI_ROOT"])
    rows = inventory()
    if not root.is_absolute() or shutil.disk_usage(root).free < 35_000_000_000:
        raise SystemExit("Insufficient free scratch space")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(0, len(rows), 6):
            list(pool.map(lambda row: receive(row, root), rows[i : i + 6]))
            print("Scratch bytes remaining:", shutil.disk_usage(root).free)


if __name__ == "__main__":
    main()
