"""Offline acceptance check. Run with the installed source or bundle Python.

    python scripts/smoke.py

This command creates an isolated data directory and starts two successive
loopback servers. It never launches a browser or downloads a dataset.
"""

from contextlib import contextmanager
from hashlib import sha256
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
            client.info = client.api("info")
            require(Path(client.info["home"]).samefile(home), "wrong data directory")
            require(
                isinstance(client.info.get("version"), str) and client.info["version"]
                and re.fullmatch(r"[0-9a-f]{64}", client.info.get("build_id", "")),
                "missing runtime version or build identity",
            )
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
    require(
        all(manifest.get(key) == result.get(key) == client.info[key]
            for key in ("version", "build_id")),
        "card version or build identity does not match the runtime",
    )
    png = client.read("/api/" + prefix + "figure.png")
    require(png.startswith(b"\x89PNG\r\n\x1a\n") and png[-8:-4] == b"IEND", "invalid PNG framing")
    width, height = struct.unpack(">II", png[16:24])
    require(width > 600 and height > 0, "unexpected image size")
    return manifest


def check_full_provenance(card, paths):
    provenance = card.get("provenance", {})
    files = provenance.get("files", [])
    require(
        provenance.get("schema") == 1 and provenance.get("mode") == "sha256"
        and len(files) == len(paths)
        and {Path(entry["path"]).resolve() for entry in files} == set(paths),
        "missing full input provenance",
    )
    for entry in files:
        path = Path(entry["path"])
        stat = path.stat()
        digest = sha256()
        with path.open("rb") as stream:
            while block := stream.read(1024 * 1024):
                digest.update(block)
        require(
            entry["sha256"] == digest.hexdigest()
            and entry["size"] == stat.st_size and entry["mtime_ns"] == stat.st_mtime_ns,
            "saved input metadata or SHA-256 does not match the demo file",
        )


def check_horizontal_scope(card):
    scope = card.get("scope", {})
    radius = card["actual"]
    require(
        scope.get("half_width_km") == radius and scope.get("storage") == "full_domain"
        and scope.get("color_scale_basis") == "window",
        "horizontal scope does not describe the actual plotted window",
    )
    for i, (stored, step) in enumerate(((81, 1), (41, 3))):
        window = 2 * int(radius // step) + 1
        field = scope["arrays"][f"field_{i}"]
        require(
            field["plotted"] and field["stored"]["shape"] == [stored, stored]
            and field["window"]["shape"] == [window, window]
            and field["window"]["finite"] == window ** 2
            and field["outside"]["points"] == stored ** 2 - window ** 2,
            "horizontal scope lost native coverage outside the plotted window",
        )


def check_diagnostic(card):
    evidence = card.get("evidence", {})
    scope = card.get("scope", {})
    require(
        evidence.get("status") == "research" and evidence.get("summary") in card["warnings"]
        and scope.get("storage") == "diagnostic_halo"
        and scope.get("color_scale_basis") == "stored"
        and scope.get("half_width_km") == card["actual"],
        "missing research-use indication or diagnostic scope",
    )
    if card["kind"] == "budget":
        require(
            evidence.get("five_term_available") is True and evidence.get("tendency_available") is True,
            "demo budget lost its five-term sum or tendency in the plotted window",
        )


def check_export(client, expected):
    with ZipFile(BytesIO(client.read("/api/export"))) as archive:
        require(archive.testzip() is None, "export checksum mismatch")
        names = set(archive.namelist())
        required = set()
        for cid, manifest in expected.items():
            required.update((cid + "/manifest.json", cid + "/figure.png"))
            if manifest["kind"] != "custom_code":
                name = cid + "/values.npz"
                required.add(name)
                with ZipFile(BytesIO(archive.read(name))) as values:
                    require(values.namelist() and values.testzip() is None, "bad values archive")
            require(
                json.loads(archive.read(cid + "/manifest.json")) == manifest,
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
            local_paths = [Path(path).resolve() for path in paths]
            require(
                all(path.is_relative_to(home.resolve()) for path in local_paths),
                "demo file outside the disposable board",
            )
            dates = []
            for item, delta, count in zip(inputs, (300, 900), (7, 3)):
                records = client.api("scan", item)[0]["records"]
                require(
                    [r["elapsed"] for r in records] == [delta * j for j in range(count)],
                    "demo sampling changed",
                )
                dates.append(records[900 // delta]["date"])
            require(len(set(dates)) == 1, "demo groups lack the same 15-minute date")
            stamp = dates[0]

            request = dict(inputs=inputs, kind="horizontal", radius=60, verification="sha256")
            confirm = client.job(request, "confirm")
            require(confirm["limit"] == 37 and not client.api("cards"), "range confirmation")
            result = client.job(dict(request, accept_radius=confirm["limit"]))
            require(
                result["actual"] == 37 and result["request"]["radius"] == 60,
                "confirmed range was lost",
            )
            original = check_card(client, result, "horizontal")
            expected[original["id"]] = original
            check_full_provenance(original, local_paths)
            check_horizontal_scope(original)
            print("PASS  native sampling and radius confirmation", flush=True)

            for kind in KINDS:
                print("Testing  " + kind, flush=True)
                args = dict(kind=kind, inputs=inputs, time=900, radius=24)
                if kind == "horizontal":
                    args["inputs"] = [dict(item, start=stamp) for item in inputs]
                    args["redraw_of"] = original["id"]
                    confirm = client.job(args, "confirm")
                    require(
                        confirm.get("source") is True and confirm.get("reason") == "changed"
                        and re.fullmatch(r"[0-9a-f]{64}", confirm.get("token", ""))
                        and client.api("cards") == [original],
                        "changed native selection did not require confirmation before publishing",
                    )
                    args["accept_source"] = confirm["token"]
                elif kind == "custom_code":
                    args["inputs"] = [dict(item, start=stamp, end=stamp) for item in inputs]
                    args["trusted"] = True
                result = client.job(args)
                card = check_card(client, result, kind)
                if kind == "horizontal":
                    redraw = card.get("redraw", {})
                    require(
                        redraw.get("parent") == original["id"] and redraw.get("confirmed") is True
                        and redraw.get("status") == "changed"
                        and redraw.get("parent_build") == original["build_id"]
                        and "accept_source" not in card["request"]
                        and [s["records"][s["index"]]["i"] for s in card["sources"]] == [3, 1],
                        "confirmed redraw did not retain its source report and native records",
                    )
                    check_full_provenance(card, local_paths)
                    check_horizontal_scope(card)
                elif kind == "custom_code":
                    records = card.get("selected_records", [])
                    require(
                        [(r["date"], r["index"]) for r in records] == [(stamp, 3), (stamp, 1)]
                        and f"{stamp} index=3" in card.get("log", "").splitlines()
                        and card["request"].get("custom_code") == client.info["example"],
                        "built-in custom plot did not read the selected nonzero record",
                    )
                elif kind in ("budget", "agradient"):
                    check_diagnostic(card)
                if kind == "time_series":
                    require(
                        [len(s["track"]) for s in card["sources"]] == [7, 3],
                        "time series lost native samples",
                    )
                expected[card["id"]] = card
            for t, indices in [(0, [0, 0]), (900, [3, 1])]:
                args = dict(kind="horizontal", field="speed10", time=t, radius=6,
                            inputs=inputs, color_limits=[0, 40])
                card = check_card(client, client.job(args), "horizontal")
                require(
                    card["color_limits"] == [0, 40] and card["unit"] == "m/s"
                    and card["scope"]["color_scale_basis"] == "fixed"
                    and card["stamp"] == t and "redraw" not in card
                    and [s["records"][s["index"]]["i"] for s in card["sources"]] == indices,
                    "independent cards lost their native records or shared limits",
                )
                expected[card["id"]] = card
            print("PASS  fixed limits on independent cards at 0 and 15 min", flush=True)
            require(len(expected) == len(KINDS) + 3, "duplicate card identifier")
            check_export(client, expected)
            print("PASS  build identity, input SHA-256, redraw, script records and diagnostic scope", flush=True)
            print("PASS  11 plot types and board export", flush=True)

        if reinstall is not None:
            reinstall()

        with server(home, port, interpreter) as client:
            cards = client.api("cards")
            require(
                {c["id"]: c for c in cards} == expected and len(cards) == len(expected),
                "cards did not survive restart",
            )
            for card in cards:
                check_card(client, card, card["kind"])
        print("PASS  14 cards verified after restart", flush=True)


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
