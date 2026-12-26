# Install and launch

## Install from source

Install `uv` for your operating system, then run `scripts/install-source.sh`
and `scripts/start-source.sh` on macOS/Linux, or the matching `.ps1` scripts
in PowerShell on Windows. The scripts create a separate Python 3.11 environment
in the user's application data directory; they do not modify a system Python
or the source tree. A marker protects existing environments: only one already
marked for this project is reused and updated; an unmarked path is left alone
and reported. Set `WRF_WEBVIS_SOURCE_ENV` to choose another environment
directory. The launcher opens the local browser by default. Pass `--no-browser`
to keep it in the terminal, or pass `--home` and `--port` to change its local
data directory and port.

## Build a standalone ZIP

Build on the target operating system and architecture. A native build host and
`uv` are required. The builder installs a managed Python interpreter into a
temporary staging directory, installs the project and its dependencies there,
checks `python -m wrf_webvis.app.main --help`, and creates a ZIP, SHA256
sidecar, `VERSION.json`, and copy of the MIT `LICENSE`.

```sh
scripts/build-bundle.sh --output /path/to/release-dir
```

On Windows, use `scripts/build-bundle.ps1 --output C:\path\to\release-dir`.
The generated package is specific to the OS and CPU architecture shown in its
filename. After extracting it, launch `start.sh` on macOS/Linux or
`start.ps1` on Windows. Both launchers call the bundled interpreter directly
and forward command-line options such as `--no-browser`, `--home`, and
`--port`.

The first build may download the managed interpreter and Python dependencies.
The resulting ZIP includes runtime dependencies and does not require a
separately installed Python or Conda environment.

For source installation, `WRF_WEBVIS_PYTHON` can select an existing Python
executable or version (default `3.11`). The environment is still created in the
separate user data directory and `uv pip install` targets that environment's
interpreter explicitly.
