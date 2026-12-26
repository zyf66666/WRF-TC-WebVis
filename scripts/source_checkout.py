"""Install a staged copy or verify the installed runtime against a checkout."""

import argparse
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
PROJECT_FILES = (
    "pyproject.toml", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CITATION.cff",
    "MANIFEST.in",
)
PACKAGE_DIRS = ("LICENSES", "src/wrf_webvis", "src/wrf_processing_v3")
BUILD_COMMAND = "import json; from wrf_webvis.build_info import runtime_build; print(json.dumps(runtime_build()))"


def stage_source(root, destination):
    destination.mkdir()
    for name in PROJECT_FILES:
        shutil.copyfile(root / name, destination / name)
    for name in PACKAGE_DIRS:
        shutil.copytree(
            root / name, destination / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"),
        )


def checkout_build(root):
    command = "import sys; sys.path.insert(0, sys.argv[1]); " + BUILD_COMMAND
    return json.loads(subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", command, str(root / "src")], text=True
    ))


def check_installation(root):
    expected = checkout_build(root)
    try:
        from wrf_webvis.build_info import runtime_build

        installed = runtime_build()
    except (ImportError, OSError):
        try:
            installed_version = version("wrf-tc-webvis")
        except PackageNotFoundError:
            installed_version = "unknown"
        installed = {"version": installed_version, "build_id": "unavailable"}
    if installed == expected:
        return 0
    print(
        f"WRF-TC-WebVis checkout: {expected['version']} ({expected['build_id']})\n"
        f"WRF-TC-WebVis installed: {installed['version']} ({installed['build_id']})\n"
        "Run scripts/install-source.sh or scripts/install-source.ps1 from this checkout, then retry.",
        file=sys.stderr,
    )
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "check"))
    args = parser.parse_args()
    if args.action == "check":
        return check_installation(ROOT)
    try:
        with TemporaryDirectory(prefix="wrf-webvis-source-") as work:
            staged = Path(work) / "checkout"
            stage_source(ROOT, staged)
            subprocess.run(
                ["uv", "pip", "install", "--python", sys.executable, "--reinstall-package",
                 "wrf-tc-webvis", str(staged)],
                check=True,
            )
    except subprocess.CalledProcessError as error:
        return error.returncode
    # A fresh process imports only the newly installed distributions and .pth files.
    return subprocess.run([sys.executable, "-I", "-B", __file__, "check"]).returncode


if __name__ == "__main__":
    raise SystemExit(main())
