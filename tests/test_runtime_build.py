"""Runtime identity and source-launch mismatch checks without network access."""

import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import venv

import pytest


ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("wrf_webvis", "wrf_processing_v3")


def copy_runtime(destination):
    for package in PACKAGES:
        shutil.copytree(ROOT / "src" / package, destination / package,
                        ignore=shutil.ignore_patterns("__pycache__"))


def build_at(location):
    probe = (
        "import json, sys; sys.path.insert(0, sys.argv[1]); "
        "from wrf_webvis.build_info import runtime_build; print(json.dumps(runtime_build()))"
    )
    return json.loads(subprocess.check_output([sys.executable, "-I", "-B", "-c", probe, str(location)]))


def test_bundle_version_uses_the_runtime_release_version():
    builder = runpy.run_path(str(ROOT / "packaging" / "build_bundle.py"))
    assert builder["source_build"](ROOT) == build_at(ROOT / "src")


def test_build_identity_covers_runtime_and_is_independent_of_paths_and_newlines(tmp_path):
    original, relocated = tmp_path / "source", tmp_path / "package without dist-info"
    copy_runtime(original)
    copy_runtime(relocated)
    metadata = build_at(original)
    assert metadata["version"] == "0.1.0a3"
    assert re.fullmatch(r"[0-9a-f]{64}", metadata["build_id"])

    main = relocated / "wrf_webvis" / "app" / "main.py"
    main.write_bytes(main.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert build_at(relocated) == metadata

    physics = relocated / "wrf_processing_v3" / "physics.py"
    physics.write_bytes(physics.read_bytes() + b"\n# local change\n")
    assert build_at(relocated)["build_id"] != metadata["build_id"]
    shutil.copyfile(original / "wrf_processing_v3" / "physics.py", physics)

    asset = relocated / "wrf_webvis" / "app" / "static" / "app.js"
    asset.write_bytes(asset.read_bytes() + b"\n// local change\n")
    assert build_at(relocated)["build_id"] != metadata["build_id"]


@pytest.mark.parametrize("change", ["same-version asset", "version", "legacy install"])
def test_source_launcher_refuses_stale_installation(tmp_path, change):
    checkout = tmp_path / "checkout with spaces"
    copy_runtime(checkout / "src")
    scripts = checkout / "scripts"
    scripts.mkdir()
    for script in (ROOT / "scripts").glob("*source*"):
        if script.is_file():
            shutil.copy2(script, scripts)

    env = tmp_path / "source env"
    venv.EnvBuilder().create(env)
    interpreter = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site_packages = Path(subprocess.check_output(
        [str(interpreter), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        text=True,
    ).strip())
    main = checkout / "src" / "wrf_webvis" / "app" / "main.py"
    main.write_text("print('genuine installed runtime')\n", encoding="utf-8")
    for package in PACKAGES:
        shutil.copytree(checkout / "src" / package, site_packages / package)
    (env / ".wrf-webvis-source-env").write_text("wrf-tc-webvis\n", encoding="ascii")
    if os.name == "nt":
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if not powershell:
            pytest.skip("PowerShell is unavailable")
        command = [powershell, "-NoProfile", "-File", str(scripts / "start-source.ps1")]
    else:
        command = [str(scripts / "start-source.sh")]

    settings = dict(os.environ, WRF_WEBVIS_SOURCE_ENV=str(env), PYTHONPATH=str(checkout / "src"))
    good = subprocess.run(command, cwd=tmp_path, env=settings, capture_output=True, text=True)
    assert good.returncode == 0, good.stderr
    assert good.stdout.strip() == "genuine installed runtime"

    if change == "same-version asset":
        (checkout / "src" / "wrf_webvis" / "app" / "static" / "app.js").write_text(
            "// source checkout changed\n", encoding="utf-8"
        )
    elif change == "version":
        (site_packages / "wrf_webvis" / "__init__.py").write_text(
            "__version__ = '0.1.0a2'\n", encoding="utf-8"
        )
    else:
        (site_packages / "wrf_webvis" / "build_info.py").unlink(missing_ok=True)

    stale = subprocess.run(command, cwd=tmp_path, env=settings, capture_output=True, text=True)
    assert stale.returncode != 0
    assert "install-source" in stale.stderr
    assert "genuine installed runtime" not in stale.stdout


def test_help_and_version_are_readable_across_windows_pipe_encodings():
    # Isolated Windows launchers can use the system code page even if their
    # parent decodes subprocess output as UTF-8. Reproduce that pipe on any OS.
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    for option, expected in (("--help", "usage:"), ("--version", "WRF-TC-WebVis ")):
        output = subprocess.check_output(
            [sys.executable, "-m", "wrf_webvis.app.main", option], env=env, cwd=ROOT
        )
        assert output.decode("utf-8").startswith(expected)
