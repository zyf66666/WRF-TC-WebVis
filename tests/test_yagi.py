"""Network-free catalog, streaming, resume and publication tests."""

import hashlib
import io
import json

import pytest

from wrf_webvis.app.services import yagi


def test_catalog_and_time_boundaries():
    rows = yagi.select_files()
    assert len(rows) == len({r["name"] for r in rows}) == 47
    assert sum(r["size"] for r in rows) == 48426487076
    assert all(
        r["name"].startswith("wrfout_d03_")
        and r["url"] == "https://zenodo.org/api/records/13986793/files/" + r["name"] + "/content"
        for r in rows
    )
    assert len(yagi.select_files("thom")) == 24
    assert len(yagi.select_files("WDM6")) == 23
    result = yagi.select_files(start="2024-09-05T22:00", end="2024-09-05T23:00")
    assert [(r["scheme"], r["time"][-8:]) for r in result] == [
        ("THOM", "22:00:00"),
        ("WDM6", "22:00:00"),
        ("THOM", "23:00:00"),
    ]
    assert yagi.select_files(filename=rows[0]["name"]) == [rows[0]]
    with pytest.raises(ValueError):
        yagi.select_files(start="2024-09-05T06", end="2024-09-05T05")


def test_offline_listing_and_required_destination(capsys):
    assert yagi.main(["--scheme", "WDM6", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["files"]) == 23
    assert payload["total_bytes"] == sum(r["size"] for r in payload["files"])
    assert payload["doi"] == "10.5281/zenodo.13986793"
    assert payload["license"] == "CC BY 4.0"
    with pytest.raises(SystemExit):
        yagi.main(["--download", "--scheme", "THOM"])


class Response(io.BytesIO):
    def __init__(self, body, status=200, content_range=None):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Length": str(len(body))}
        if content_range:
            self.headers["Content-Range"] = content_range


@pytest.fixture
def item(monkeypatch):
    entry = yagi.select_files()[0]
    entry.update(
        size=8, checksum="md5:" + hashlib.md5(b"12345678", usedforsecurity=False).hexdigest()
    )
    monkeypatch.setattr(yagi, "_FILES", (entry.copy(),))
    return entry


def test_interruption_resume_verify_and_skip(tmp_path, monkeypatch, item):
    responses = [Response(b"123"), Response(b"45678", 206, "bytes 3-7/8")]
    ranges = []

    def open_response(request, timeout):
        ranges.append(request.get_header("Range"))
        return responses.pop(0)

    monkeypatch.setattr(yagi, "urlopen", open_response)
    with pytest.raises(OSError):
        yagi.download(item, tmp_path)
    assert not list(tmp_path.rglob("wrfout*"))
    assert next(tmp_path.rglob("*.part")).read_bytes() == b"123"
    progress = []
    result = yagi.download(item, tmp_path, lambda n, size: progress.append((n, size)))
    assert result == tmp_path / item["scheme"] / item["name"]
    assert result.read_bytes() == b"12345678"
    assert not list(tmp_path.rglob("*.part"))
    assert progress[-1] == (8, 8)
    assert yagi.download(item, tmp_path) == result
    assert ranges == [None, "bytes=3-"]


def test_wrong_range_and_ignored_range(tmp_path, monkeypatch, item):
    responses = [Response(b"12"), Response(b"345678", 206, "bytes 0-5/8"), Response(b"12345678")]
    monkeypatch.setattr(yagi, "urlopen", lambda req, timeout: responses.pop(0))
    for _ in range(2):
        with pytest.raises(OSError):
            yagi.download(item, tmp_path)
        assert next(tmp_path.rglob("*.part")).read_bytes() == b"12"
    assert yagi.download(item, tmp_path).read_bytes() == b"12345678"


def test_checksum_failure_can_be_retried_and_existing_file_is_preserved(
    tmp_path, monkeypatch, item
):
    responses = [Response(b"1234567x"), Response(b"12345678")]
    monkeypatch.setattr(yagi, "urlopen", lambda req, timeout: responses.pop(0))
    with pytest.raises(OSError, match="MD5"):
        yagi.download(item, tmp_path)
    assert not list(tmp_path.rglob("wrfout*"))
    verified = yagi.download(item, tmp_path)
    verified.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        yagi.download(item, tmp_path)
    assert verified.read_bytes() == b"existing"


def test_untrusted_names_and_urls_cannot_change_catalog(tmp_path):
    item = yagi.select_files()[0]
    for changed in (dict(url="https://example.org"), dict(name="../other"), dict(size=1)):
        with pytest.raises(ValueError):
            yagi.download({**item, **changed}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_short_error_page_does_not_replace_partial(tmp_path, monkeypatch, item):
    responses = [Response(b"1234"), Response(b"err")]
    monkeypatch.setattr(yagi, "urlopen", lambda req, timeout: responses.pop(0))
    for _ in range(2):
        with pytest.raises(OSError):
            yagi.download(item, tmp_path)
        assert next(tmp_path.rglob("*.part")).read_bytes() == b"1234"


def test_full_partial_after_interruption_needs_no_network(tmp_path, monkeypatch, item):
    responses = [Response(b"12345678")]
    monkeypatch.setattr(yagi, "urlopen", lambda req, timeout: responses.pop(0))

    def stop(received, total):
        if received == total:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        yagi.download(item, tmp_path, progress=stop)
    assert not list(tmp_path.rglob("wrfout*"))
    assert yagi.download(item, tmp_path).read_bytes() == b"12345678"


def test_download_cli_requires_opt_in(tmp_path, monkeypatch, item):
    responses = [Response(b"12345678")]
    monkeypatch.setattr(yagi, "urlopen", lambda req, timeout: responses.pop(0))
    args = ["--file", item["name"], "--dest", str(tmp_path)]
    assert yagi.main(args) == 0
    assert not list(tmp_path.iterdir())
    assert yagi.main([*args, "--download"]) == 0
    assert (tmp_path / item["scheme"] / item["name"]).read_bytes() == b"12345678"
