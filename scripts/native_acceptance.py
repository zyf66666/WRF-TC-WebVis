"""Run the same isolated source and standalone checks locally and in Actions."""

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
REVIEW_BYTES = {"Darwin": 115_000_000, "Linux": 190_000_000, "Windows": 155_000_000}


def archive_digest(path):
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    expected = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
    if expected != f"{digest.hexdigest()}  {path.name}":
        raise ValueError("Archive or filename differs from the checksum sidecar")
    return digest.hexdigest()


def keep_for_review(archive, target, limit=None):
    """Copy only the just-tested ZIP and its sidecar into a new staging directory."""
    sidecar = archive.with_suffix(".zip.sha256")
    if limit is None:
        limit = REVIEW_BYTES[platform.system()]
    size = archive.stat().st_size + sidecar.stat().st_size
    print(f"Review files total {size} bytes, storage cap {limit} bytes")
    if size > limit:
        raise ValueError("Review files exceed the per-platform storage cap")
    target.mkdir()
    for path in (archive, sidecar):
        shutil.copyfile(path, target / path.name)
    archive_digest(target / archive.name)


def launcher(name):
    path = ROOT / "scripts" / name
    if os.name == "nt":
        return ["pwsh", "-NoProfile", "-NonInteractive", "-File", str(path.with_suffix(".ps1"))]
    return [str(path.with_suffix(".sh"))]


def main():
    # Do not reuse a developer's environment or data directory.
    with TemporaryDirectory(prefix="webvis-ci-") as temp:
        work = Path(temp)
        venv = work / "source env"
        python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        env = dict(
            os.environ,
            WRF_WEBVIS_SOURCE_ENV=str(venv),
            UV_PYTHON_BIN_DIR=str(work / "uv-bin"),
            PYTHONUTF8="1",
            MPLBACKEND="Agg",
            PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
            PYTHONNOUSERSITE="1",
        )
        for key in (
            "PYTHONPATH",
            "PYTHONHOME",
            "PYTHONUSERBASE",
            "VIRTUAL_ENV",
            "CONDA_PREFIX",
            "WRF_WEBVIS_PYTHON",
        ):
            env.pop(key, None)

        def run(*args, cwd=ROOT):
            subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True)

        print(platform.platform(), platform.machine(), "commit", env.get("GITHUB_SHA", "local"))
        run("uv", "--version")
        install = launcher("install-source")
        run(*install)
        run(*launcher("start-source"), "--help", cwd=work)
        run(
            python,
            "-I",
            "-c",
            "import sys; print(sys.version); assert sys.version_info[:2] == (3, 11)",
        )
        run("uv", "pip", "install", "--python", python, "pytest>=8", "httpx>=0.27,<0.29")
        run("uv", "pip", "check", "--python", python)
        run("uv", "pip", "list", "--python", python)
        run(python, "-m", "pytest", "-q")
        # Exercise an actual reinstall after saving the board, before reopening it.
        sys.path.insert(0, str(ROOT / "scripts"))
        import smoke

        smoke.run(reinstall=lambda: run(*install), interpreter=str(python))
        print("PASS  source installation and same-version reinstall")
        out = work / "dist"
        run(sys.executable, "packaging/build_bundle.py", "--output", out)
        (archive,) = out.glob("*.zip")
        digest = archive_digest(archive)
        run(sys.executable, "packaging/verify_bundle.py", archive)
        if env.get("WEBVIS_KEEP_VERIFIED") == "true":
            keep_for_review(archive, Path(env["RUNNER_TEMP"]) / "verified-bundle")
        print(
            json.dumps(
                dict(
                    commit=env.get("GITHUB_SHA"),
                    system=platform.system(),
                    machine=platform.machine(),
                    source="passed",
                    reinstall="passed",
                    standalone="passed",
                    archive=archive.name,
                    sha256=digest,
                )
            )
        )


if __name__ == "__main__":
    main()
