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


def test_copy_runtime_copies_source_without_mutation(tmp_path: Path, monkeypatch):
    source = tmp_path / "uv-runtime"
    interpreter = source / "python.exe" if os.name == "nt" else source / "bin" / "python3.11"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("fake interpreter")
    calls = []
    monkeypatch.setattr(
        bundle.subprocess,
        "check_output",
        lambda *args, **kwargs: calls.append(args) or "Python 3.11.0",
    )
    destination = tmp_path / "copied-runtime"
    result = bundle.copy_runtime(source, destination, "3.11")
    assert result.read_text() == "fake interpreter"
    assert interpreter.read_text() == "fake interpreter"
    assert calls


def test_copy_runtime_rejects_conda_environment(tmp_path: Path):
    source = tmp_path / "conda-runtime"
    interpreter = source / "python.exe" if os.name == "nt" else source / "bin" / "python3.11"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("not standalone")
    (source / "conda-meta").mkdir()
    try:
        bundle.copy_runtime(source, tmp_path / "runtime", "3.11")
    except RuntimeError as exc:
        assert "standalone uv" in str(exc)
    else:
        raise AssertionError("conda environment was accepted as a portable uv runtime")


def test_copy_runtime_rejects_external_interpreter_symlink(tmp_path: Path):
    if os.name == "nt":
        return
    source = tmp_path / "uv-runtime"
    (source / "bin").mkdir(parents=True)
    outside = tmp_path / "outside-python"
    outside.write_text("external")
    (source / "bin" / "python3.11").symlink_to(outside)
    try:
        bundle.copy_runtime(source, tmp_path / "runtime", "3.11")
    except RuntimeError as exc:
        assert "outside" in str(exc)
    else:
        raise AssertionError("external interpreter symlink was accepted")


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


def test_relocate_sysconfig_removes_build_prefix(tmp_path):
    import runpy

    old = tmp_path / "old installation"
    runtime = tmp_path / "runtime"
    lib = runtime / "lib" / "python3.11"
    lib.mkdir(parents=True)
    config = lib / "_sysconfigdata_platform.py"
    config.write_text(
        "build_time_vars = " + repr({"prefix": str(old), "bin": str(old / "bin"), "n": 2})
    )
    bundle.relocate_sysconfig(runtime, old)
    assert str(old) not in config.read_text()
    values = runpy.run_path(str(config))["build_time_vars"]
    assert values["prefix"] == sys.base_prefix
    assert values["bin"] == str(Path(sys.base_prefix) / "bin")
    assert values["n"] == 2


def test_scan_rejects_embedded_build_path(tmp_path):
    import pytest

    out = tmp_path / "staged"
    out.mkdir()
    blob = out / "binary"
    blob.write_bytes(b"app\x00" + str(tmp_path).encode("utf8") + b"/file")
    with pytest.raises(RuntimeError, match="binary"):
        bundle.check_build_paths(out, [tmp_path])
    blob.write_bytes(b"clean")
    bundle.check_build_paths(out, [tmp_path])


def test_sanitize_removes_uv_target_entry_points(tmp_path):
    runtime = tmp_path / "runtime"
    binary = runtime / "bin/python3.11"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"runtime")
    generated = runtime / "lib/python3.11/site-packages/bin/ncinfo"
    generated.parent.mkdir(parents=True)
    generated.write_text("#!/bin/sh\n'''exec' '/tmp/private build/runtime/bin/python3.11'")
    package = generated.parent.parent / "netCDF4" / "__init__.py"
    package.parent.mkdir()
    package.write_text("# package")
    bundle.sanitize_runtime(runtime, binary)
    assert not generated.exists()
    assert package.exists()


def test_checksum_sidecar_is_ascii_lf_on_every_host(tmp_path):
    archive = tmp_path / "demo-windows-x86_64.zip"
    archive.write_bytes(b"abc")
    checksum = bundle.write_checksum(archive)
    assert checksum == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    sidecar = archive.with_suffix(".zip.sha256")
    assert sidecar.read_bytes() == f"{checksum}  {archive.name}\n".encode("ascii")
