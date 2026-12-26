from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "wrf_webvis_build_bundle", ROOT / "packaging" / "build_bundle.py"
)
assert SPEC and SPEC.loader
bundle = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = bundle
SPEC.loader.exec_module(bundle)


def test_launchers_target_flattened_runtime_paths():
    shell, powershell = bundle.launchers()
    assert '"$HERE"/runtime/bin/python3.*' in shell
    assert "runtime/python.exe" in powershell


def test_flatten_runtime_moves_uv_package_root(tmp_path: Path, monkeypatch):
    install = tmp_path / "uv-install"
    package = install / "cpython-3.11-test"
    interpreter = package / "python.exe" if os.name == "nt" else package / "bin" / "python3.11"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("fake interpreter")
    destination = tmp_path / "app" / "runtime"
    destination.parent.mkdir()
    result = bundle.flatten_runtime(install, destination, "3.11")
    expected = destination / "python.exe" if os.name == "nt" else destination / "bin" / "python3.11"
    assert result == expected
    assert result.read_text() == "fake interpreter"
    assert not package.exists()


def test_sanitize_removes_build_metadata_and_rewrites_shebang(tmp_path: Path):
    runtime = tmp_path / "runtime"
    binary = runtime / "python.exe" if os.name == "nt" else runtime / "bin" / "python3.11"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fake interpreter")
    script = (
        runtime / "Scripts" / "wrf-tc-webvis.exe"
        if os.name == "nt"
        else runtime / "bin" / "wrf-tc-webvis"
    )
    if os.name == "nt":
        script.parent.mkdir(parents=True)
        script.write_bytes(b"launcher")
    else:
        script.write_text(f"#!{tmp_path}/runtime/bin/python3.11\nprint('ok')\n")
    metadata = runtime / "lib" / "python3.11" / "site-packages" / "sample.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "direct_url.json").write_text('{"url":"file:///private/build/path"}')
    cache = metadata.parent / "__pycache__"
    cache.mkdir()
    (cache / "sample.pyc").write_bytes(b"pyc")

    bundle.sanitize_runtime(runtime, binary)

    assert not (metadata / "direct_url.json").exists()
    assert not (cache / "sample.pyc").exists()
    assert not any(path.is_symlink() for path in runtime.rglob("*"))
    if os.name == "nt":
        assert not script.exists()
    else:
        assert script.read_text().startswith("#!/bin/sh\n")
        assert str(tmp_path) not in script.read_text()
        companion = runtime / "bin" / "wrf-tc-webvis.bundle.py"
        assert companion.is_file()
        assert not companion.read_text().startswith("#!")
        assert str(tmp_path) not in companion.read_text()


def test_sanitize_materializes_runtime_symlinks(tmp_path: Path):
    if os.name == "nt":
        return
    runtime = tmp_path / "runtime"
    bin_dir = runtime / "bin"
    bin_dir.mkdir(parents=True)
    interpreter = bin_dir / "python3.11"
    interpreter.write_text("runtime python")
    alias = bin_dir / "python3"
    alias.symlink_to(interpreter.name)

    bundle.sanitize_runtime(runtime, interpreter)

    assert alias.is_file() and not alias.is_symlink()
    assert alias.read_text() == "runtime python"


def test_build_install_target_stays_inside_staging(tmp_path):
    import pytest

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    external = tmp_path / "outside"

    def probe(command, **kwargs):
        return str(external)

    with pytest.raises(RuntimeError, match="runtime"):
        bundle.package_directory(runtime, Path(sys.executable), probe)

    def valid(command, **kwargs):
        return str(runtime / "site-packages")

    assert (
        bundle.package_directory(runtime, Path(sys.executable), valid) == runtime / "site-packages"
    )


def test_distributed_notices_include_computational_method(tmp_path):
    bundle.add_licenses(tmp_path)
    assert (tmp_path / "LICENSES" / "Apache-2.0.txt").is_file()
    assert "NCAR" in (tmp_path / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf8")
