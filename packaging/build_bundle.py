#!/usr/bin/env python3
"""Build a native, relocatable WebVis ZIP for the current OS and architecture."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
LICENSE = ROOT / "LICENSE"
SOURCE_TOOLS = runpy.run_path(str(ROOT / "scripts" / "source_checkout.py"))


def run(command: list[str], *, cwd: Path | None = None) -> None:
    print("+", " ".join(str(item) for item in command), flush=True)
    subprocess.run(command, cwd=cwd, check=True)


def source_build(root: Path) -> dict:
    return SOURCE_TOOLS["checkout_build"](root)


def find_python(install_dir: Path, requested: str) -> Path:
    patterns = ["python.exe"] if os.name == "nt" else [f"python{requested}", "python3"]
    candidates = [
        path for pattern in patterns for path in install_dir.rglob(pattern) if path.is_file()
    ]
    if not candidates:
        raise RuntimeError(
            f"uv installed Python {requested}, but no interpreter was found under {install_dir}"
        )
    candidates.sort(key=lambda path: (f"python{requested}" not in path.name, len(path.parts)))
    return candidates[0]


def launchers() -> tuple[str, str]:
    shell = """#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY=""
for candidate in "$HERE"/runtime/bin/python "$HERE"/runtime/bin/python3 "$HERE"/runtime/bin/python3.* "$HERE"/runtime/python; do
  if [ -x "$candidate" ] && [ ! -d "$candidate" ]; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then echo "Bundled Python was not found under runtime" >&2; exit 1; fi
exec "$PY" -I -B -m wrf_webvis.app.main "$@"
"""
    powershell = """$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Here 'runtime/python.exe'
if (-not $Python) { throw 'Bundled Python was not found under runtime' }
if (-not (Test-Path -LiteralPath $Python)) { throw 'Bundled Python was not found under runtime' }
& $Python -I -B -m wrf_webvis.app.main @args
exit $LASTEXITCODE
"""
    return shell, powershell


def flatten_runtime(install_dir: Path, runtime: Path, requested: str) -> Path:
    installed_python = find_python(install_dir, requested)
    package_root = (
        installed_python.parent.parent
        if installed_python.parent.name.lower() == "bin"
        else installed_python.parent
    )
    if runtime.exists():
        raise RuntimeError(f"Runtime destination already exists: {runtime}")
    shutil.move(str(package_root), str(runtime))
    if os.name == "nt":
        return runtime / "python.exe"
    candidates = [
        runtime / "bin" / f"python{requested}",
        runtime / "bin" / "python3",
        runtime / "bin" / "python",
    ]
    interpreter = next((candidate for candidate in candidates if candidate.is_file()), None)
    if interpreter is None:
        raise RuntimeError(f"Moved Python runtime is missing its interpreter: {runtime}")
    return interpreter


def copy_runtime(source: Path, runtime: Path, requested: str) -> Path:
    """Copy a matching uv standalone runtime without modifying its source."""
    source = source.expanduser().resolve()
    if not source.is_dir():
        raise RuntimeError(f"Python runtime source is not a directory: {source}")
    if (source / "conda-meta").exists() or (source / "pyvenv.cfg").exists():
        raise RuntimeError(
            "Runtime source must be one standalone uv Python installation, not an environment"
        )
    interpreter = (
        source / "python.exe" if os.name == "nt" else source / "bin" / f"python{requested}"
    )
    if not interpreter.is_file():
        raise RuntimeError(f"Expected standalone interpreter was not found at {interpreter}")
    resolved_interpreter = interpreter.resolve()
    if source not in resolved_interpreter.parents:
        raise RuntimeError("Runtime interpreter points outside the supplied runtime directory")
    relative_interpreter = interpreter.relative_to(source)
    if runtime.exists():
        raise RuntimeError(f"Runtime destination already exists: {runtime}")
    shutil.copytree(source, runtime, symlinks=True)
    copied_interpreter = runtime / relative_interpreter
    try:
        version_text = subprocess.check_output(
            [str(copied_interpreter), "--version"], text=True
        ).strip()
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Copied Python runtime could not start") from exc
    if not version_text.startswith(f"Python {requested}."):
        raise RuntimeError(f"Runtime version does not match {requested}: {version_text}")
    return copied_interpreter


def relocate_sysconfig(runtime: Path, previous: Path) -> None:
    """Resolve uv's original build prefix against the running interpreter."""
    import ast

    for config in (runtime / "lib").glob("python*/_sysconfigdata*.py"):
        text = config.read_text(encoding="utf-8")
        roots = {str(previous), str(previous.resolve())}
        if not any(prefix in text or repr(prefix)[1:-1] in text for prefix in roots):
            continue
        tree = ast.parse(text)
        assignments = [
            node
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "build_time_vars" for t in node.targets)
        ]
        if len(assignments) != 1 or len(tree.body) != 1:
            raise RuntimeError("Unexpected Python sysconfig data format")
        values = ast.literal_eval(assignments[0].value)
        marker = "__WRF_WEBVIS_RUNTIME_PREFIX__"
        for key, value in values.items():
            if isinstance(value, str):
                for prefix in sorted(roots, key=len, reverse=True):
                    value = value.replace(prefix, marker)
                values[key] = value
        config.write_text(
            "# Relocatable CPython build variables. Derived from the supplied runtime.\n"
            "import sys\n"
            f"build_time_vars = {values!r}\n"
            "build_time_vars = {key: (value.replace(" + repr(marker) + ", sys.base_prefix)\n"
            "                   if isinstance(value, str) else value)\n"
            "                   for key, value in build_time_vars.items()}\n",
            encoding="utf-8",
        )


def check_build_paths(stage: Path, roots) -> None:
    """Do not package a workstation's build directories in text or binaries."""
    paths = {
        name
        for root in roots
        for p in (root.absolute(), root.resolve())
        for name in (str(p), p.as_posix(), repr(str(p))[1:-1])
        if len(name) > 3
    }
    markers = {name.encode(codec) for name in paths for codec in ("utf-8", "utf-16le")}
    for path in stage.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            if any(marker in data for marker in markers):
                raise RuntimeError(f"Embedded build path in {path.relative_to(stage)}")


def relocate_runtime(runtime, previous, version):
    relocate_sysconfig(runtime, previous)
    if sys.platform == "darwin":
        library = runtime / "lib" / f"libpython{version}.dylib"
        if library.exists():
            # uv writes the installation path into the Mach-O library ID.
            # Edit the staged copy only and restore its ad-hoc signature.
            run(["/usr/bin/install_name_tool", "-id", "@rpath/" + library.name, str(library)])
            run(["/usr/bin/codesign", "--force", "--sign", "-", str(library)])
            run(["/usr/bin/codesign", "--verify", str(library)])


def sanitize_runtime(runtime: Path, interpreter: Path) -> None:
    """Remove build-local metadata and rewrite generated POSIX entry points."""
    for path in sorted(runtime.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        if not path.is_symlink():
            continue
        try:
            target = path.resolve(strict=True)
        except OSError as exc:
            raise RuntimeError(
                f"Broken symlink in bundled runtime: {path.relative_to(runtime)}"
            ) from exc
        if runtime.resolve() not in target.parents and target != runtime.resolve():
            raise RuntimeError(
                f"Bundled runtime symlink points outside runtime: {path.relative_to(runtime)}"
            )
        path.unlink()
        if target.is_dir():
            shutil.copytree(target, path, symlinks=False)
        else:
            shutil.copy2(target, path)

    # uv --target emits build-specific launchers in site-packages/bin.
    # The desktop launcher invokes the package as a module and never uses them.
    for folder in runtime.rglob("site-packages/bin"):
        if folder.is_dir():
            for generated in folder.iterdir():
                if generated.is_file() and generated.read_bytes().startswith(b"#!"):
                    generated.unlink()
    for path in list(runtime.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in {".pyc", ".pyo"} or path.name == "direct_url.json":
            path.unlink(missing_ok=True)

    if os.name == "nt":
        for path in runtime.rglob("*.exe"):
            if path.name.lower() not in {"python.exe", "pythonw.exe"}:
                path.unlink(missing_ok=True)
        return

    bin_dir = runtime / "bin"
    for path in list(bin_dir.iterdir()) if bin_dir.is_dir() else []:
        if (
            not path.is_file()
            or path.resolve() == interpreter.resolve()
            or path.name.startswith("python")
        ):
            continue
        try:
            content = path.read_bytes()
            first_line = content.splitlines()[0] if content else b""
        except OSError:
            continue
        if not first_line.startswith(b"#!"):
            continue
        companion = path.with_name(path.name + ".bundle.py")
        python_source = b"".join(content.splitlines(keepends=True)[1:])
        companion.write_bytes(python_source)
        wrapper = (
            "#!/bin/sh\n"
            "set -eu\n"
            'HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
            f'exec "$HERE/{interpreter.name}" "$HERE/{companion.name}" "$@"\n'
        )
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(wrapper)
        path.chmod(0o755)


def package_directory(runtime, interpreter, probe=subprocess.check_output):
    """Refuse to install into any Python outside this particular build."""
    path = probe(
        [str(interpreter), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    )
    target = Path(path.strip()).resolve()
    if runtime.resolve() not in target.parents:
        raise RuntimeError("Site packages would be placed outside the staged runtime")
    return target


def add_licenses(stage: Path) -> None:
    shutil.copytree(ROOT / "LICENSES", stage / "LICENSES", dirs_exist_ok=True)
    notices = [
        (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf8"),
        "# Third-party notices",
        "",
        "Python runtime and package dependencies are distributed in this bundle.",
        "License texts found in installed distributions are copied under `LICENSES/`.",
        "",
    ]
    license_root = stage / "runtime"
    (stage / "LICENSES").mkdir(parents=True, exist_ok=True)
    copied: set[str] = set()
    for metadata in sorted(license_root.rglob("*.dist-info/METADATA")):
        text = metadata.read_text(encoding="utf-8", errors="replace")
        name = re.search(r"^Name:\s*(.+)$", text, re.MULTILINE)
        release = re.search(r"^Version:\s*(.+)$", text, re.MULTILINE)
        license_field = re.search(r"^License:\s*(.+)$", text, re.MULTILINE)
        package_name = (name.group(1).strip() if name else metadata.parent.name).replace("_", "-")
        package_version = release.group(1).strip() if release else "unknown"
        license_name = (
            license_field.group(1).strip() if license_field else "See copied license files"
        )
        notices.append(f"- **{package_name} {package_version}** — {license_name}.")
        info_dir = metadata.parent
        package_license_files = [
            file
            for base in (info_dir / "licenses", info_dir)
            if base.exists()
            for file in base.rglob("*")
            if file.is_file()
            and (
                base != info_dir
                or re.search(r"(^|/)(license|copying|notice)(\.|$)", file.name, re.I)
            )
        ]
        for source in package_license_files:
            relative = source.relative_to(info_dir).as_posix()
            destination = stage / "LICENSES" / package_name / relative
            key = str(destination.relative_to(stage))
            if key in copied:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            copied.add(key)
    if not copied:
        notices.append("No standalone license text files were embedded by installed distributions.")
    (stage / "THIRD_PARTY_NOTICES.md").write_text("\n".join(notices) + "\n", encoding="utf-8")


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def write_checksum(archive: Path) -> str:
    """Write the same shasum-compatible bytes on Windows and POSIX."""
    checksum = digest(archive)
    archive.with_suffix(".zip.sha256").write_bytes(
        f"{checksum}  {archive.name}\n".encode("ascii")
    )
    return checksum


def archive_tree(root: Path, archive: Path) -> None:
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                output.write(path, path.relative_to(root.parent))


def build(output_dir: Path, python_version: str, runtime_source: Path | None = None) -> Path:
    uv = shutil.which("uv")
    if not uv:
        raise RuntimeError("The build host must have uv installed and available on PATH")
    if not LICENSE.is_file():
        raise RuntimeError("LICENSE is missing from the source tree")
    output_dir.mkdir(parents=True, exist_ok=True)
    system = platform.system().lower()
    arch = platform.machine().lower().replace("amd64", "x86_64")
    label = {"darwin": "macos", "windows": "windows", "linux": "linux"}.get(system, system)
    with tempfile.TemporaryDirectory(prefix="wrf-webvis-bundle-") as temporary:
        checkout = Path(temporary) / "checkout"
        SOURCE_TOOLS["stage_source"](ROOT, checkout)
        expected = source_build(checkout)
        build_name = f"WRF-TC-WebVis-{expected['version']}-{label}-{arch}"
        stage = Path(temporary) / build_name
        stage.mkdir(parents=True)
        install_dir = Path(temporary) / "uv-python-install"
        runtime = stage / "runtime"
        if runtime_source is not None:
            previous = runtime_source.resolve()
            interpreter = copy_runtime(runtime_source, runtime, python_version)
        else:
            run([uv, "python", "install", python_version, "--install-dir", str(install_dir)])
            binary = find_python(install_dir, python_version)
            previous = binary.parent if os.name == "nt" else binary.parent.parent
            interpreter = flatten_runtime(install_dir, runtime, python_version)
        target = package_directory(runtime, interpreter)
        run(
            [
                uv,
                "pip",
                "install",
                "--python",
                str(interpreter),
                "--target",
                str(target),
                str(checkout),
            ],
            cwd=stage,
        )
        installed = json.loads(subprocess.check_output(
            [str(interpreter), "-I", "-B", "-c", SOURCE_TOOLS["BUILD_COMMAND"]],
            cwd=stage, text=True,
        ))
        if installed != expected:
            raise RuntimeError(f"Bundled application differs from the staged source: {installed} != {expected}")
        run([str(interpreter), "-I", "-B", "-m", "wrf_webvis.app.main", "--help"], cwd=stage)
        sanitize_runtime(runtime, interpreter)
        relocate_runtime(runtime, previous, python_version)

        shell, powershell = launchers()
        (stage / "start.sh").write_bytes(shell.encode("utf-8"))
        (stage / "start.ps1").write_bytes(powershell.encode("utf-8"))
        (stage / "start.sh").chmod(0o755)
        shutil.copyfile(LICENSE, stage / "LICENSE")
        add_licenses(stage)
        build_info = {
            "name": "WRF-TC-WebVis",
            **installed,
            "python_version": python_version,
            "platform": label,
            "architecture": arch,
            "built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "license_file": "LICENSE",
            "launcher": "start.sh on macOS/Linux; start.ps1 on Windows",
        }
        (stage / "VERSION.json").write_text(
            json.dumps(build_info, indent=2) + "\n", encoding="utf-8"
        )

        archive = output_dir / f"{build_name}.zip"
        roots = [previous, ROOT, Path(temporary)]
        if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
            roots.append(Path.home())
        check_build_paths(stage, roots)
        archive_tree(stage, archive)
        checksum = write_checksum(archive)
        print(f"Built {archive}")
        print(f"SHA256 {checksum}")
        return archive


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "dist", help="directory for ZIP and SHA256 sidecar"
    )
    parser.add_argument("--python", default="3.11", help="embedded Python version (default: 3.11)")
    parser.add_argument(
        "--runtime-source",
        type=Path,
        help="copy a matching uv standalone runtime directory instead of downloading it",
    )
    args = parser.parse_args()
    build(
        args.output.expanduser().resolve(),
        args.python,
        args.runtime_source.expanduser().resolve() if args.runtime_source else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
