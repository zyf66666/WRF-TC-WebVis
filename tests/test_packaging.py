from __future__ import annotations

import importlib.util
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
    interpreter = package / "bin" / "python3.11"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("fake interpreter")
    destination = tmp_path / "app" / "runtime"
    destination.parent.mkdir()
    result = bundle.flatten_runtime(install, destination, "3.11")
    assert result == destination / "bin" / "python3.11"
    assert result.read_text() == "fake interpreter"
    assert not package.exists()


def test_sanitize_removes_build_metadata_and_rewrites_shebang(tmp_path: Path):
    runtime = tmp_path / "runtime"
    binary = runtime / "bin" / "python3.11"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fake interpreter")
    script = runtime / "bin" / "wrf-tc-webvis"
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
    assert script.read_text().startswith("#!/bin/sh\n")
    assert str(tmp_path) not in script.read_text()
    assert (runtime / "bin" / "wrf-tc-webvis.bundle.py").is_file()
