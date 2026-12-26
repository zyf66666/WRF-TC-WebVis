import json
from io import BytesIO
import zipfile

import numpy as np
from fastapi.testclient import TestClient
from PIL import Image
import pytest
from starlette.responses import FileResponse

from wrf_webvis.app.main import create_app
from wrf_webvis.app.storage.board import lock


FIRST = "1" * 32
SECOND = "2" * 32
DAMAGED = "3" * 32


def record(root, cid, day, *, kind="horizontal"):
    path = root / cid
    path.mkdir()
    manifest = {
        "id": cid,
        "created": f"2024-09-{day:02}T00:00:00+00:00",
        "kind": kind,
        "request": {"kind": kind, "inputs": [{"path": "/old/experiment", "domain": "d01"}]},
        "warnings": [],
        "version": "0.1.0a1",
    }
    if kind != "custom_code":
        manifest["sources"] = [{"label": "试验", "track": []}]
        np.savez_compressed(path / "values.npz", speed=np.array([5.0]))
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    Image.new("RGB", (8, 8)).save(path / "figure.png")
    return manifest


def damage(root, cid):
    (root / cid / "manifest.json").write_bytes(b'{"id":')


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(tmp_path, "token"),
        base_url="http://127.0.0.1",
        headers={"X-WebVis": "token"},
    ) as client:
        yield client


def test_listing_isolates_bad_card_and_preserves_old_cards(tmp_path, client):
    first = record(tmp_path, FIRST, 1)
    second = record(tmp_path, SECOND, 2, kind="custom_code")
    record(tmp_path, DAMAGED, 3)
    damage(tmp_path, DAMAGED)

    response = client.get("/api/cards")
    assert response.status_code == 200
    good = [item for item in response.json() if item.get("status") != "corrupt"]
    bad = [item for item in response.json() if item.get("status") == "corrupt"]
    assert good == [second, first]
    assert bad == [{"id": DAMAGED, "status": "corrupt", "reason": bad[0]["reason"]}]
    assert "manifest.json" in bad[0]["reason"]
    assert client.get(f"/api/cards/{FIRST}/manifest.json").json() == first
    assert client.get(f"/api/cards/{SECOND}/figure.png").content.startswith(b"\x89PNG")
    assert client.get(f"/api/cards/{SECOND}/values.npz").status_code == 404
    assert client.get(f"/api/cards/{DAMAGED}/manifest.json").status_code == 409
    assert (tmp_path / DAMAGED / "manifest.json").read_bytes() == b'{"id":'


@pytest.mark.parametrize(
    ("name", "damage_content", "marker"),
    [
        ("manifest.json", b"\xff", "manifest.json"),
        ("manifest.json", b"[]", "manifest.json"),
        ("manifest.json", None, "manifest.json"),
        ("figure.png", None, "figure.png"),
        ("figure.png", b"this is not a PNG", "figure.png"),
        ("values.npz", None, "values.npz"),
        ("values.npz", b"this is not an NPZ", "values.npz"),
    ],
)
def test_invalid_or_missing_parts_are_reported(tmp_path, client, name, damage_content, marker):
    record(tmp_path, FIRST, 1)
    record(tmp_path, SECOND, 2)
    part = tmp_path / SECOND / name
    if damage_content is None:
        part.unlink()
    else:
        part.write_bytes(damage_content)
    response = client.get("/api/cards")
    assert response.status_code == 200
    cards = {card["id"]: card for card in response.json()}
    assert cards[FIRST].get("status") != "corrupt"
    assert cards[SECOND]["status"] == "corrupt"
    assert marker in cards[SECOND]["reason"]


def test_truncated_png_footer_is_reported(tmp_path, client):
    record(tmp_path, DAMAGED, 3)
    figure = tmp_path / DAMAGED / "figure.png"
    figure.write_bytes(figure.read_bytes()[:-4])
    response = client.get("/api/cards")
    assert response.json()[0]["status"] == "corrupt"
    assert "figure.png" in response.json()[0]["reason"]


def test_legacy_custom_code_can_use_a_file_without_a_domain(tmp_path, client):
    metadata = record(tmp_path, FIRST, 1, kind="custom_code")
    metadata["request"]["inputs"] = [{"path": "/old/wrfout"}]
    (tmp_path / FIRST / "manifest.json").write_text(json.dumps(metadata), encoding="utf-8")
    assert client.get("/api/cards").json() == [metadata]


@pytest.mark.parametrize("invalid", ["id", "created", "inputs", "nonfinite", "surrogate", "sources"])
def test_invalid_manifest_values_do_not_hide_other_cards(tmp_path, client, invalid):
    record(tmp_path, FIRST, 1)
    metadata = record(tmp_path, DAMAGED, 3)
    if invalid == "id":
        metadata["id"] = SECOND
    elif invalid == "created":
        metadata["created"] = "missing date"
    elif invalid == "inputs":
        metadata["request"]["inputs"] = [{}]
    elif invalid == "nonfinite":
        metadata["warnings"] = [float("inf")]
    elif invalid == "surrogate":
        metadata["warnings"] = ["\ud800"]
    else:
        metadata["sources"] = [{"label": "旧试验", "track": None}]
    (tmp_path / DAMAGED / "manifest.json").write_text(json.dumps(metadata), encoding="utf-8")
    response = client.get("/api/cards")
    assert response.status_code == 200
    cards = {card["id"]: card for card in response.json()}
    assert cards[FIRST].get("status") != "corrupt"
    assert cards[DAMAGED]["status"] == "corrupt"


def test_export_requires_consent_and_lists_omissions(tmp_path, client):
    record(tmp_path, FIRST, 1)
    record(tmp_path, SECOND, 2, kind="custom_code")
    record(tmp_path, DAMAGED, 3)
    damage(tmp_path, DAMAGED)

    proposal = client.get("/api/export")
    assert proposal.status_code == 409
    assert proposal.json()["available"] == 2
    omitted = proposal.json()["omitted"]
    assert [entry["id"] for entry in omitted] == [DAMAGED]
    assert omitted[0]["reason"]
    assert not list(tmp_path.glob("*.zip"))

    archived = client.post("/api/export", json={"omit": [DAMAGED]})
    assert archived.status_code == 200
    with zipfile.ZipFile(BytesIO(archived.content)) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {
            f"{FIRST}/manifest.json", f"{FIRST}/figure.png", f"{FIRST}/values.npz",
            f"{SECOND}/manifest.json", f"{SECOND}/figure.png", "omitted.json",
        }
        assert json.loads(archive.read("omitted.json")) == {"omitted": omitted}
    assert not list(tmp_path.glob("*.zip"))
    assert (tmp_path / DAMAGED / "manifest.json").read_bytes() == b'{"id":'


def test_export_rechecks_consent_after_board_changes(tmp_path, client):
    record(tmp_path, FIRST, 1)
    record(tmp_path, SECOND, 2)
    record(tmp_path, DAMAGED, 3)
    damage(tmp_path, DAMAGED)
    assert client.get("/api/export").status_code == 409
    damage(tmp_path, SECOND)

    response = client.post("/api/export", json={"omit": [DAMAGED]})
    assert response.status_code == 409
    assert response.json()["available"] == 1
    assert {entry["id"] for entry in response.json()["omitted"]} == {SECOND, DAMAGED}
    assert not list(tmp_path.glob("*.zip"))


@pytest.mark.parametrize("omitted", [None, True, [False], ["invalid"], [DAMAGED, DAMAGED]])
def test_export_rejects_invalid_consent(tmp_path, client, omitted):
    assert client.post("/api/export", json={"omit": omitted}).status_code == 400
    assert not list(tmp_path.glob("*.zip"))


def test_export_with_only_bad_cards_can_not_be_confirmed(tmp_path, client):
    record(tmp_path, DAMAGED, 1)
    damage(tmp_path, DAMAGED)
    response = client.post("/api/export", json={"omit": [DAMAGED]})
    assert response.status_code == 409
    assert response.json()["available"] == 0
    assert not list(tmp_path.glob("*.zip"))


def test_removes_partially_written_zip_after_export_failure(tmp_path, client, monkeypatch):
    record(tmp_path, FIRST, 1)
    write = zipfile.ZipFile.write
    requests = []

    def fail_on_figure(archive, filename, *args, **kwargs):
        name = filename.name
        requests.append(name)
        if name == "figure.png":
            raise OSError("simulated write failure")
        return write(archive, filename, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", fail_on_figure)
    response = client.get("/api/export")
    assert response.status_code == 400
    assert requests == ["manifest.json", "figure.png"]
    assert not list(tmp_path.glob("*.zip"))
    assert (tmp_path / FIRST / "manifest.json").exists()


def test_removes_zip_if_sending_the_download_fails(tmp_path, client, monkeypatch):
    record(tmp_path, FIRST, 1)
    send_file = FileResponse.__call__

    async def fail_on_export(response, scope, receive, send):
        if response.filename == "WRF-TC-WebVis.zip":
            raise OSError("simulated download failure")
        await send_file(response, scope, receive, send)

    monkeypatch.setattr(FileResponse, "__call__", fail_on_export)
    assert client.get("/api/export").status_code == 400
    assert not list(tmp_path.glob("*.zip"))


def test_export_for_healthy_legacy_board_keeps_existing_zip_layout(tmp_path, client):
    record(tmp_path, FIRST, 1)
    record(tmp_path, SECOND, 2, kind="custom_code")
    response = client.get("/api/export")
    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {
            f"{FIRST}/manifest.json", f"{FIRST}/figure.png", f"{FIRST}/values.npz",
            f"{SECOND}/manifest.json", f"{SECOND}/figure.png",
        }
    assert not list(tmp_path.glob("*.zip"))


def test_export_uses_a_snapshot_without_blocking_a_new_card(tmp_path, client, monkeypatch):
    record(tmp_path, FIRST, 1)
    write = zipfile.ZipFile.write

    def write_after_publication(archive, filename, *args, **kwargs):
        if not (tmp_path / SECOND).exists():
            with lock(tmp_path, timeout=0.5):
                record(tmp_path, SECOND, 2)
        return write(archive, filename, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "write", write_after_publication)
    response = client.get("/api/export")
    assert response.status_code == 200
    with zipfile.ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {
            f"{FIRST}/manifest.json", f"{FIRST}/figure.png", f"{FIRST}/values.npz",
        }
    assert [card["id"] for card in client.get("/api/cards").json()] == [SECOND, FIRST]
