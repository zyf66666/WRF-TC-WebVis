"""Single-user, loopback-only WebVis entry point."""

from __future__ import annotations
import argparse
from contextlib import asynccontextmanager, contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import secrets
import socket
import sys
import tempfile
import threading
import webbrowser
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
from wrf_processing_v3 import data
from wrf_webvis.build_info import runtime_build
from .services import analysis, custom, yagi
from .storage import board

STATIC = Path(__file__).with_name("static")
# libnetcdf builds need not be thread-safe. Keep all HDF5 I/O serialized.
IO = threading.RLock()


@contextmanager
def _job_io(cancel):
    while not IO.acquire(timeout=0.05):
        if cancel.is_set():
            raise ValueError("已取消")
    try:
        if cancel.is_set():
            raise ValueError("已取消")
        yield
    finally:
        IO.release()


def create_app(home, token):
    root = Path(home).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="webvis")
    jobs = {}

    @asynccontextmanager
    async def life(app):
        yield
        for event, _ in jobs.values():
            event.set()
        pool.shutdown(wait=True, cancel_futures=True)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=life)

    @app.middleware("http")
    async def local(request: Request, call_next):
        headers = request.headers
        host = headers.get("host", "")
        origin = headers.get("origin")
        if host.split(":")[0] != "127.0.0.1" or (origin and origin != "http://" + host):
            return JSONResponse({"detail": "仅限本机同源访问"}, status_code=403)
        if request.url.path.startswith("/api") and not secrets.compare_digest(
            headers.get("x-webvis", "").encode(), token.encode()
        ):
            return JSONResponse({"detail": "请从启动器重新打开本机页面"}, status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'",
            }
        )
        return response

    async def error(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    for exc in (ValueError, KeyError, IndexError, OSError, RuntimeError, TypeError):
        app.add_exception_handler(exc, error)

    @app.get("/api/info")
    def info():
        return dict(
            **runtime_build(),
            home=str(root),
            python=sys.version.split()[0],
            example=custom.EXAMPLE,
            yagi=yagi.select_files(),
            source=yagi.SOURCE,
        )

    @app.post("/api/demo")
    def example():
        with IO:
            return {"paths": [str(p) for p in data.demo(root / "examples-v2")]}

    @app.post("/api/scan")
    def scan(item: dict):
        with IO:
            groups = data.scan(item["path"], item.get("origin") or None, item.get("spacing"))
            for s in groups:
                s["records"] = [dict(date=r["date"], elapsed=r["elapsed"]) for r in s["records"]]
            return groups

    @app.post("/api/preview")
    def preview(item: dict):
        with IO:
            groups = data.scan(item["path"], item.get("origin") or None, item.get("spacing"))
            raw = next((g for g in groups if g["domain"] == item["domain"]), None)
            if raw is None:
                raise ValueError("已选网格域不存在，请重新检查输入")
            j = int(item.get("index", 0))
            if not 0 <= j < len(raw["records"]):
                raise ValueError("预览时次已超出文件范围")
            _, p, _ = data.surface(raw, j)
            step = max(1, int(max(p.shape) / 400))
            import numpy as np

            masked = np.nan_to_num(p, nan=np.nanmedian(p))
            lo, hi = np.percentile(masked, [0.1, 99.9])
            a = np.clip((masked[::step, ::step] - lo) / max(hi - lo, 0.001), 0, 1)
            return dict(p=(a * 255).astype(int).tolist(), shape=p.shape, step=step)

    @app.post("/api/check")
    def check(body: dict):
        custom.check(body.get("custom_code"))
        return {"status": "ok"}

    @app.get("/api/cards")
    def cards():
        return board.cards(root)

    @app.get("/api/cards/{cid}/{name}")
    def getfile(cid: str, name: str):
        if name not in board.FILES:
            raise HTTPException(404, "图件不存在")
        try:
            board.read_card(root, cid)
        except FileNotFoundError as exc:
            raise HTTPException(404, "图件不存在") from exc
        except board.CorruptCard as exc:
            raise HTTPException(409, str(exc)) from exc
        path = root / cid / name
        if not path.is_file():
            raise HTTPException(404, "图件不存在")
        return FileResponse(path)

    class ExportFile(FileResponse):
        async def __call__(self, scope, receive, send):
            try:
                await super().__call__(scope, receive, send)
            finally:
                Path(self.path).unlink(missing_ok=True)

    def write_export(omit=()):
        with tempfile.NamedTemporaryFile(
            dir=root, prefix=".export-", suffix=".zip", delete=False
        ) as tmp:
            path = Path(tmp.name)
        ready = False
        try:
            board.export(root, path, omit=omit)
            response = ExportFile(path, filename="WRF-TC-WebVis.zip")
            ready = True
            return response
        except board.ExportConflict as exc:
            return JSONResponse(
                {"detail": str(exc), "omitted": exc.omitted, "available": exc.available},
                status_code=409,
            )
        finally:
            if not ready:
                path.unlink(missing_ok=True)

    @app.get("/api/export")
    def export():
        return write_export()

    @app.post("/api/export")
    def export_remaining(body: dict):
        omit = body.get("omit")
        if (
            not isinstance(omit, list)
            or not all(isinstance(cid, str) and board.ID.fullmatch(cid) for cid in omit)
            or len(omit) != len(set(omit))
        ):
            raise HTTPException(400, "请提供要跳过的图卡编号列表")
        return write_export(omit)

    @app.post("/api/jobs")
    def submit(body: dict):
        jid = uuid4().hex
        event = threading.Event()
        state = {"status": "running"}

        def execute():
            try:
                if body.get("kind") == "download":
                    entries = yagi.select_files(filename=body["name"])
                    if len(entries) != 1:
                        raise ValueError("请指定一个清单文件")

                    def progress(n, total):
                        state.update(received=n, total=total)
                        if event.is_set():
                            raise ValueError("已取消下载")

                    path = yagi.download(
                        entries[0], Path(body.get("dest") or root / "Yagi").expanduser(), progress
                    )
                    result = dict(status="ok", path=str(path))
                else:
                    with _job_io(event):
                        result = analysis.perform(root, body, event)
            except Exception as e:
                result = dict(status="error", detail=str(e) or type(e).__name__)
            state.update(result)

        jobs[jid] = event, state
        for key, (_, old) in list(jobs.items())[:-50]:
            if old["status"] != "running":
                jobs.pop(key, None)
        pool.submit(execute)
        return {"job": jid}

    @app.get("/api/jobs/{jid}")
    def status(jid: str):
        if jid not in jobs:
            raise HTTPException(404, "找不到任务")
        return dict(jobs[jid][1])

    @app.post("/api/jobs/{jid}/cancel")
    def cancel(jid: str):
        jobs[jid][0].set()
        return {"status": "cancelling"}

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def main():
    parser = argparse.ArgumentParser(description="WRF-TC-WebVis local browser",
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--version", action="version",
                        version="WRF-TC-WebVis {version} ({build_id})".format(**runtime_build()))
    parser.add_argument("--home", type=Path, default=Path.home() / "WRF-TC-WebVis-data")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口应为 0–65535")
    token = secrets.token_urlsafe(32)
    args.home.mkdir(exist_ok=True, parents=True)
    os.environ.setdefault("MPLCONFIGDIR", str(args.home.resolve() / "mpl-cache"))
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", args.port))
        except OSError:
            sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/#{token}"

        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    print("WRF-TC-WebVis   " + url, flush=True)
                    if not args.no_browser:
                        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()

        server = LocalServer(
            uvicorn.Config(
                create_app(args.home, token),
                log_level="warning",
                access_log=False,
                proxy_headers=False,
            )
        )
        try:
            server.run(sockets=[sock])
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
