"""Offline acceptance check. Run with the installed source or bundle Python.

    python scripts/smoke.py

This command creates an isolated data directory and starts two successive
loopback servers. It never launches a browser or downloads a dataset.
"""

from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import socket
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from zipfile import ZipFile


KINDS = (
    "horizontal",
    "track",
    "time_series",
    "time_radius",
    "radius_height",
    "time_height",
    "time_azimuth",
    "height_azimuth",
    "budget",
    "agradient",
    "custom_code",
)
HOST = "127.0.0.1"


class Failure(Exception):
    """Only fixed messages and known-safe status codes can reach the console."""


def require(condition, message):
    if not condition:
        raise Failure(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Client:
    def __init__(self, port, token):
        self.endpoint = f"http://{HOST}:{port}"
        self.headers = {"X-WebVis": token, "Content-Type": "application/json"}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def read(self, path, payload=None, *, timeout=30):
        body = None if payload is None else json.dumps(payload).encode()
        req = Request(self.endpoint + path, data=body, headers=self.headers)
        try:
            with self.opener.open(req, timeout=timeout) as response:
                return response.read()
        except HTTPError as exc:
            exc.close()
            raise Failure(f"unexpected HTTP status {exc.code}") from None

    def api(self, path, payload=None):
        return json.loads(self.read("/api/" + path, payload))

    def job(self, args, expected="ok"):
        job = self.api("jobs", args)["job"]
        require(re.fullmatch(r"[0-9a-f]{32}", job), "invalid job identifier")
        deadline = time.monotonic() + 120
        try:
            while time.monotonic() < deadline:
                result = self.api("jobs/" + job)
                if result["status"] != "running":
                    require(result["status"] == expected, "unexpected job result")
                    return result
                time.sleep(0.12)
            raise Failure("render timeout")
        except BaseException:
            try:
                self.read(f"/api/jobs/{job}/cancel", {}, timeout=3)
            except Exception:
                pass
            raise


def _announcement(stream, ready):
    # Drain stdout without forwarding arbitrary server output or the URL.
    for line in stream:
        match = re.search(rb"http://127\.0\.0\.1:(\d+)/#([A-Za-z0-9_-]+)", line)
        if match:
            ready.put((int(match[1]), match[2].decode("ascii")))
    ready.put(None)


def server_environment(home):
    env = dict(
        os.environ,
        MPLCONFIGDIR=str(home / "mpl-cache"),
        MPLBACKEND="Agg",
        PYTHONUTF8="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "CONDA_PREFIX", "VIRTUAL_ENV"):
        env.pop(key, None)
    env["PYTHONNOUSERSITE"] = "1"
    return env


def wait_for_homepage(client, child, *, deadline):
    """Retry transport failures only, within the overall cold-start limit."""
    while True:
        remaining = deadline - time.monotonic()
        require(remaining > 0, "server readiness timeout")
        try:
            page = client.read("/", timeout=min(3, remaining))
        except (URLError, TimeoutError):
            require(child.poll() is None, "server stopped during startup")
            time.sleep(max(0, min(0.15, deadline - time.monotonic())))
        else:
            require(b"<html" in page.lower(), "no HTML page")
            return


@contextmanager
def server(home, occupied_port, interpreter=sys.executable):
    command = [
        interpreter,
        "-m",
        "wrf_webvis.app.main",
        "--no-browser",
        "--home",
        str(home),
        "--port",
        str(occupied_port),
    ]
    env = server_environment(home)
    with subprocess.Popen(
        command,
        cwd=home,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as child:
        # A freshly extracted macOS interpreter can take time both to load
        # the libraries and to establish its first outbound loopback connection.
        deadline = time.monotonic() + 180
        ready = Queue()
        reader = Thread(target=_announcement, args=(child.stdout, ready), daemon=True)
        reader.start()
        try:
            try:
                info = ready.get(timeout=max(0, deadline - time.monotonic()))
            except Empty:
                raise Failure("server announcement timeout") from None
            require(info is not None, "server exited before announcing a port")
            port, token = info
            require(port != occupied_port, "occupied port was reused")
            client = Client(port, token)
            wait_for_homepage(client, child, deadline=deadline)
            require(Path(client.api("info")["home"]).samefile(home), "wrong data directory")
            yield client
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=10)
            reader.join(timeout=3)


def check_card(client, result, kind):
    cid = result["id"]
    require(re.fullmatch(r"[0-9a-f]{32}", cid), "invalid card identifier")
    prefix = "cards/" + cid + "/"
    manifest = client.api(prefix + "manifest.json")
    require(
        manifest["id"] == cid and manifest["request"]["kind"] == kind,
        "manifest does not match submission",
    )
    png = client.read("/api/" + prefix + "figure.png")
    require(png.startswith(b"\x89PNG\r\n\x1a\n") and png[-8:-4] == b"IEND", "invalid PNG framing")
    width, height = struct.unpack(">II", png[16:24])
    require(width > 600 and height > 0, "unexpected image size")
    return cid


def check_export(client, expected):
    with ZipFile(BytesIO(client.read("/api/export"))) as archive:
        require(archive.testzip() is None, "export checksum mismatch")
        names = set(archive.namelist())
        required = set()
        for cid, kind in expected.items():
            required.update((cid + "/manifest.json", cid + "/figure.png"))
            if kind != "custom_code":
                name = cid + "/values.npz"
                required.add(name)
                with ZipFile(BytesIO(archive.read(name))) as values:
                    require(values.namelist() and values.testzip() is None, "bad values archive")
            require(
                json.loads(archive.read(cid + "/manifest.json"))["kind"] == kind,
                "exported manifest mismatch",
            )
        require(names == required, "unexpected files in export")


def run(*, reinstall=None, interpreter=sys.executable):
    with TemporaryDirectory(prefix="webvis-") as tmp, socket.socket() as occupied:
        home = Path(tmp) / "验收 临时数据"
        home.mkdir()
        occupied.bind((HOST, 0))
        occupied.listen(1)
        port = occupied.getsockname()[1]
        print("Starting an isolated server with an occupied port", flush=True)
        expected = {}
        with server(home, port, interpreter) as client:
            paths = client.api("demo", {})["paths"]
            inputs = [dict(path=p, domain="d01") for p in paths]
            require(len(inputs) == 2, "demo grid count")
            for item, delta, count in zip(inputs, (300, 900), (7, 3)):
                records = client.api("scan", item)[0]["records"]
                require(
                    [r["elapsed"] for r in records] == [delta * j for j in range(count)],
                    "demo sampling changed",
                )

            request = dict(inputs=inputs, kind="horizontal", radius=60)
            confirm = client.job(request, "confirm")
            require(confirm["limit"] == 37 and not client.api("cards"), "range confirmation")
            result = client.job(dict(request, accept_radius=confirm["limit"]))
            require(
                result["actual"] == 37 and result["request"]["radius"] == 60,
                "confirmed range was lost",
            )
            expected[check_card(client, result, "horizontal")] = "horizontal"
            print("PASS  native sampling and radius confirmation", flush=True)

            for kind in KINDS:
                print("Testing  " + kind, flush=True)
                result = client.job(
                    dict(
                        kind=kind,
                        inputs=inputs,
                        time=900,
                        radius=24,
                        trusted=(kind == "custom_code"),
                    )
                )
                if kind == "time_series":
                    require(
                        [len(s["track"]) for s in result["sources"]] == [7, 3],
                        "time series lost native samples",
                    )
                expected[check_card(client, result, kind)] = kind
            require(len(expected) == len(KINDS) + 1, "duplicate card identifier")
            check_export(client, expected)
            print("PASS  11 plot types and board export", flush=True)

        if reinstall is not None:
            reinstall()

        with server(home, port, interpreter) as client:
            cards = client.api("cards")
            require(
                {c["id"]: c["kind"] for c in cards} == expected and len(cards) == len(expected),
                "cards did not survive restart",
            )
            for card in cards:
                check_card(client, card, card["kind"])
        print("PASS  12 cards verified after restart", flush=True)


if __name__ == "__main__":
    try:
        run()
    except Failure as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        # Exception messages may contain local filenames or connection details.
        print(f"FAIL  {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
