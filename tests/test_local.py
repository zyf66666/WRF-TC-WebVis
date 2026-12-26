import json, time, threading
from pathlib import Path
import numpy as np
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from wrf_processing_v3.data import demo, scan
from wrf_webvis.app.main import create_app
from wrf_webvis.app.services.analysis import perform
from wrf_webvis.app.storage.board import cards


def inputs(tmp_path):
    return [dict(path=str(p), domain="d01") for p in demo(tmp_path / "样例 数据")]


def test_confirm(tmp_path):
    args = dict(inputs=inputs(tmp_path), kind="horizontal", radius=60)
    p = perform(tmp_path, args)
    assert p["status"] == "confirm" and p["limit"] == 37
    assert not cards(tmp_path)
    p = perform(tmp_path, dict(args, accept_radius=37))
    assert p["actual"] == 37 and p["request"]["radius"] == 60
    assert cards(tmp_path)[0]["id"] == p["id"]
    with np.load(tmp_path / p["id"] / "values.npz") as data:
        assert data["field_0"].shape == (81, 81)
        assert data["field_1"].shape == (41, 41)
        assert data["field_0"][0, 0] == 5


def test_plots(tmp_path):
    items = inputs(tmp_path)
    for k in (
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
    ):
        p = perform(tmp_path, dict(inputs=items, kind=k, time=900, radius=24, trusted=True))
        base = tmp_path / p["id"]
        with Image.open(base / "figure.png") as img:
            assert img.width > 600
            img.verify()
        if k != "custom_code":
            assert (base / "values.npz").exists()
        if k == "time_series":
            assert [len(s["track"]) for s in p["sources"]] == [7, 3]
    assert len(cards(tmp_path)) == 11


def test_api(tmp_path):
    app = create_app(tmp_path, "t")
    h = {"X-WebVis": "t"}
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/").status_code == 200
        assert c.get("/api/cards").status_code == 403
        assert c.get("/api/cards", headers=dict(h, host="bad.example")).status_code == 403
        assert (
            c.post(
                "/api/check",
                headers=dict(h, origin="https://bad.example"),
                json={"custom_code": "pass"},
            ).status_code
            == 403
        )
        assert c.post("/api/check", headers=h, json={"custom_code": "!"}).status_code == 400
        paths = c.post("/api/demo", headers=h, json={}).json()["paths"]
        ix = c.post("/api/scan", headers=h, json={"path": paths[0]}).json()
        assert ix[0]["records"][1]["elapsed"] == 300

        def submit(args):
            job = c.post("/api/jobs", headers=h, json=args).json()["job"]
            for _ in range(500):
                out = c.get("/api/jobs/" + job, headers=h).json()
                if out["status"] != "running":
                    return out
                time.sleep(0.05)
            pytest.fail("job time out")

        data = dict(kind="horizontal", inputs=[dict(path=paths[0], domain="d01")])
        out = submit(data)
        assert out["status"] == "ok", out
        card = out["id"]
        assert c.get("/api/cards/" + card + "/figure.png", headers=h).content.startswith(
            bytes.fromhex("89504e47")
        )
        assert (
            c.get("/api/cards/" + card + "/manifest.json", headers=h).json()["request"]["kind"]
            == "horizontal"
        )
        assert c.get("/api/export", headers=h).content[:2] == b"PK"
        assert submit(dict(data, kind="custom_code", custom_code="pass"))["status"] == "error"
    with TestClient(create_app(tmp_path, "t"), base_url="http://127.0.0.1") as c:
        assert len(c.get("/api/cards", headers=h).json()) == 1


def test_announce_only_after_server_startup(monkeypatch, tmp_path, capsys):
    import asyncio
    import sys
    from wrf_webvis.app import main

    events = []

    async def startup(self, sockets=None):
        assert sockets and sockets[0].getsockname()[0] == "127.0.0.1"
        assert "http://" not in capsys.readouterr().out
        self.started = True
        events.append("ready")

    def run(self, sockets=None):
        asyncio.run(self.startup(sockets))
        assert "http://127.0.0.1:" in capsys.readouterr().out
        events.append("announced")

    monkeypatch.setattr(main.uvicorn.Server, "startup", startup)
    monkeypatch.setattr(main.uvicorn.Server, "run", run)
    monkeypatch.setattr(main.webbrowser, "open", lambda *_: events.append("opened"))
    monkeypatch.setattr(sys, "argv", ["webvis", "--no-browser", "--home", str(tmp_path), "--port", "0"])
    main.main()
    assert events == ["ready", "announced"]
