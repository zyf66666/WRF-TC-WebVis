#!/usr/bin/env python3
"""Extract a native bundle elsewhere and smoke-test its launcher and version."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


def verify(bundle: Path) -> dict:
    if not bundle.is_file() or not zipfile.is_zipfile(bundle):
        raise ValueError(f"Not a ZIP bundle: {bundle}")
    with tempfile.TemporaryDirectory(prefix="wrf-webvis-relocation-check-") as temporary:
        extraction = Path(temporary) / "relocated bundle with spaces"
        extraction.mkdir()
        with zipfile.ZipFile(bundle) as archive:
            for member in archive.infolist():
                destination = (extraction / member.filename).resolve()
                if (
                    extraction.resolve() not in destination.parents
                    and destination != extraction.resolve()
                ):
                    raise ValueError("Bundle contains an unsafe archive path")
                if member.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(member))
                mode = (member.external_attr >> 16) & 0o777
                if os.name != "nt" and mode:
                    destination.chmod(mode)
        roots = [path for path in extraction.iterdir() if path.is_dir()]
        if len(roots) != 1:
            raise ValueError("Bundle must contain exactly one top-level application directory")
        app = roots[0]
        version_file = app / "VERSION.json"
        if not version_file.is_file() or not (app / "LICENSE").is_file():
            raise ValueError("Bundle is missing VERSION.json or LICENSE")
        version = json.loads(version_file.read_text(encoding="utf-8"))
        if version.get("name") != "WRF-TC-WebVis" or not version.get("version"):
            raise ValueError("Bundle version metadata is invalid")
        build_id = version.get("build_id")
        legacy = build_id is None and version["version"] in {"0.1.0a1", "0.1.0a2"}
        if not legacy and (not isinstance(build_id, str) or not re.fullmatch("[0-9a-f]{64}", build_id)):
            raise ValueError("Bundle build identity is invalid")
        if not (app / "THIRD_PARTY_NOTICES.md").is_file() or not (app / "LICENSES").is_dir():
            raise ValueError("Bundle is missing third-party notices or copied licenses")
        for path in (app / "runtime").rglob("*"):
            if path.is_symlink():
                raise ValueError(f"Symlink remains in bundle: {path.relative_to(app)}")
            if path.name == "direct_url.json" or path.suffix in {".pyc", ".pyo"}:
                raise ValueError(f"Build-local metadata remains in bundle: {path.relative_to(app)}")
        if platform.system() == "Windows":
            interpreter = app / "runtime" / "python.exe"
            launcher = app / "start.ps1"
            if not interpreter.is_file() or "runtime/python.exe" not in launcher.read_text(
                encoding="utf-8"
            ):
                raise ValueError("Windows launcher does not target its bundled runtime")
            powershell = shutil.which("pwsh") or shutil.which("powershell")
            if not powershell:
                raise RuntimeError("PowerShell is required to verify the Windows launcher")
            help_command = [powershell, "-NoProfile", "-File", str(launcher), "--help"]
        else:
            launcher = app / "start.sh"
            interpreter = app / "runtime" / "bin" / "python3.11"
            if not interpreter.is_file():
                interpreter = app / "runtime" / "bin" / "python3"
            if not interpreter.is_file() or "runtime/bin/python3" not in launcher.read_text(
                encoding="utf-8"
            ):
                raise ValueError("POSIX launcher does not target its bundled runtime")
            help_command = [str(launcher), "--help"]
        # Windows PowerShell can relay a native code page through the pipe.
        # The launcher contract only needs the ASCII usage marker.
        help_result = subprocess.run(
            help_command, cwd=app, capture_output=True, timeout=180,
        )
        response = help_result.stdout + help_result.stderr
        if help_result.returncode != 0 or b"usage:" not in response.lower():
            message = response.decode("utf-8", errors="backslashreplace")
            raise RuntimeError(f"Relocated launcher failed:\n{message}")
        if not legacy:
            runtime_version = subprocess.check_output(
                [*help_command[:-1], "--version"], cwd=app, text=True, timeout=180
            ).strip()
            expected = f"{version['name']} {version['version']} ({build_id})"
            if runtime_version != expected:
                raise RuntimeError(f"Relocated launcher reported {runtime_version!r}; expected {expected!r}")
        smoke = Path(__file__).resolve().parents[1] / "scripts" / "smoke.py"
        environment = os.environ.copy()
        environment.pop("PYTHONPATH", None)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        environment["PATH"] = (
            os.environ.get("SystemRoot", r"C:\Windows") + r"\System32"
            if os.name == "nt"
            else "/usr/bin:/bin"
        )
        result = subprocess.run(
            [str(interpreter), str(smoke)],
            cwd=extraction,
            env=environment,
            text=True,
            timeout=300,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"Relocated runtime smoke check failed with exit code {result.returncode}"
            )
        return version


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    version = verify(args.bundle.expanduser().resolve())
    print(
        f"Verified relocated {version['name']} {version['version']} ({version['platform']}-{version['architecture']})"
    )
    print(
        "Relocated runtime smoke, launcher path, version, license, notices, and cleanup checks passed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
