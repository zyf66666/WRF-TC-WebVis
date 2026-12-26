"""Release checks must stay manual, bounded and isolated."""

import hashlib
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_manual_and_bounded():
    workflow = (ROOT / ".github/workflows/native.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in workflow
    for trigger in ("push:", "schedule:", "pull_request:", "workflow_run:"):
        assert trigger not in workflow
    assert "if: inputs.free_usage_confirmed" in workflow
    assert "default: false" in workflow
    assert "os: [ubuntu-24.04, macos-15, windows-2022]" in workflow
    assert "timeout-minutes: 20" in workflow
    assert "contents: read" in workflow
    # Never retain a build by default. Review archives require a separate opt-in.
    assert "keep_verified_bundles:" in workflow
    assert workflow.count("default: false") == 2
    assert workflow.count("actions/upload-artifact@") == 1
    assert "if: success() && inputs.keep_verified_bundles" in workflow
    assert "retention-days: 1" in workflow
    assert "path: ${{ runner.temp }}/verified-bundle/" in workflow
    assert "actions/cache" not in workflow and "cache:" not in workflow
    assert "scripts/native_acceptance.py" in workflow


def test_standalone_digest(tmp_path):
    spec = spec_from_file_location("acceptance", ROOT / "scripts/native_acceptance.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    archive = tmp_path / "sample.zip"
    archive.write_bytes(b"candidate")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    sidecar = tmp_path / "sample.zip.sha256"
    sidecar.write_text(f"{digest}  sample.zip\n", encoding="ascii")
    assert module.archive_digest(archive) == digest
    sidecar.write_text(f"{digest}  another.zip\n", encoding="ascii")
    with pytest.raises(ValueError):
        module.archive_digest(archive)
    sidecar.write_text(f"{digest}  sample.zip\n", encoding="ascii")
    archive.write_bytes(b"wrong")
    with pytest.raises(ValueError):
        module.archive_digest(archive)


def test_smoke_ignores_inherited_python_paths(monkeypatch, tmp_path):
    spec = spec_from_file_location("smoke", ROOT / "scripts/smoke.py")
    smoke = module_from_spec(spec)
    spec.loader.exec_module(smoke)
    for name in ("PYTHONHOME", "PYTHONUSERBASE", "PYTHONPATH", "CONDA_PREFIX", "VIRTUAL_ENV"):
        monkeypatch.setenv(name, "unrelated-installation")
    env = smoke.server_environment(tmp_path)
    assert "unrelated-installation" not in env.values()
    assert env["PYTHONNOUSERSITE"] == "1"
    assert env["MPLCONFIGDIR"] == str(tmp_path / "mpl-cache")

def test_bounded_review_copy(tmp_path):
    spec = spec_from_file_location("acceptance", ROOT / "scripts/native_acceptance.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "test.zip"
    source.write_bytes(b"valid")
    sidecar = tmp_path / "test.zip.sha256"
    sidecar.write_text(f"{hashlib.sha256(source.read_bytes()).hexdigest()}  test.zip\n", encoding="ascii")
    (tmp_path / "secret.txt").write_text("unrelated", encoding="ascii")
    review = tmp_path / "verified-bundle"
    with pytest.raises(ValueError, match="storage"):
        module.keep_for_review(source, review, limit=50)
    assert not review.exists()
    module.keep_for_review(source, review)
    assert {p.name for p in review.iterdir()} == {source.name, sidecar.name}
    assert module.archive_digest(review / source.name) == module.archive_digest(source)
    with pytest.raises(FileExistsError):
        module.keep_for_review(source, review)


def test_review_limits_leave_room_for_yagi_and_archive_metadata():
    spec = spec_from_file_location("acceptance", ROOT / "scripts/native_acceptance.py")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    limits = module.REVIEW_BYTES
    assert set(limits) == {"Darwin", "Linux", "Windows"}
    assert limits["Linux"] > 139_000_000
    assert sum(limits.values()) + 20_000_000 < 490_000_000


@pytest.mark.parametrize("available_after", [45, None])
def test_cold_loopback_is_bounded_without_relaxing_content(monkeypatch, available_after):
    """A slow first connection must fit inside the remaining startup budget."""
    from types import SimpleNamespace

    spec = spec_from_file_location("smoke", ROOT / "scripts/smoke.py")
    smoke = module_from_spec(spec)
    spec.loader.exec_module(smoke)
    now = 75.0  # library loading has already used part of the 180 s budget

    def delay(seconds):
        nonlocal now
        now += seconds

    def read(path, *, timeout):
        assert path == "/" and 0 < timeout <= 3
        if available_after is not None and now >= 75 + available_after:
            return b"<HTML>ready</HTML>"
        delay(timeout)
        raise TimeoutError

    monkeypatch.setattr(smoke, "time", SimpleNamespace(monotonic=lambda: now, sleep=delay))
    client = SimpleNamespace(read=read)
    child = SimpleNamespace(poll=lambda: None)
    if available_after is None:
        with pytest.raises(smoke.Failure, match="readiness timeout"):
            smoke.wait_for_homepage(client, child, deadline=180)
        assert now == pytest.approx(180)
    else:
        smoke.wait_for_homepage(client, child, deadline=180)
        assert 120 <= now < 180
        client.read = lambda *args, **kwargs: b"unexpected"
        with pytest.raises(smoke.Failure, match="no HTML"):
            smoke.wait_for_homepage(client, child, deadline=180)


def test_native_acceptance_exercises_frontend_selection():
    workflow = (ROOT / ".github/workflows/native.yml").read_text(encoding="utf-8")
    assert "node --test tests/test_ui_selection.cjs" in workflow
