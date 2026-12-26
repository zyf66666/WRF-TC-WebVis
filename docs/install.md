# Install and launch

## Run a tested ZIP

Use the [release list](https://github.com/zyf66666/WRF-TC-WebVis/releases)
to select your operating system and CPU. Download the ZIP and the
matching `.zip.sha256` file into the same directory. Check the digest
before extracting. Choose the command for your system.

| System | Check in the download directory | Launch inside the extracted application directory |
| --- | --- | --- |
| macOS on Apple silicon | `shasum -a 256 -c WRF-TC-WebVis-0.1.0a2-macos-arm64.zip.sha256` | `./start.sh` |
| Linux x86_64 | `sha256sum -c WRF-TC-WebVis-0.1.0a2-linux-x86_64.zip.sha256` | `./start.sh` |
| Windows x86_64, PowerShell | `Get-FileHash -Algorithm SHA256 .\WRF-TC-WebVis-0.1.0a2-windows-x86_64.zip` | `.\start.ps1` |

On Windows, compare the hash to the first 64 characters of the matching
checksum file, ignoring case. Stop on any mismatch. Extract the entire
archive and keep the launcher next to the runtime. Keep the terminal open
while using the web page. Use Ctrl+C to stop. The first launch can take a
minute. The macOS ZIP uses an ad-hoc signature and lacks Apple notarization.
If your device policy blocks a ZIP or launcher, use a permitted source
installation. See [bundled dependency versions](runtime-versions.md)
and [test coverage](validation.md) for platform details.

## Install from source

Install `uv` for your operating system, then run `scripts/install-source.sh`
and `scripts/start-source.sh` on macOS/Linux, or the matching `.ps1` scripts
in PowerShell on Windows. The scripts create a separate Python 3.11 environment
in the user's application data directory. The system Python is left alone.
A local build can create build/ and *.egg-info directories in the checkout. A marker protects existing environments: only one already
marked for this project is reused and updated; an unmarked path is left alone
and reported. Set `WRF_WEBVIS_SOURCE_ENV` to choose another environment
directory. The launcher opens the local browser by default. Pass `--no-browser`
to keep it in the terminal, or pass `--home` and `--port` to change its local
data directory and port.

## Upgrade from 0.1.0a1

Keep your original inputs and back up the board before upgrading. Close the
old server. Extract the new standalone ZIP into a separate directory, or run
the source install script again from the updated checkout before starting.
The start script alone can reuse a previous installation. Verify that a new
card's manifest lists version `0.1.0a2`. Recheck the selected record, centre,
reference domain and ring radii before regenerating any affected figures.
Keep the original cards for comparison.

## Build a standalone ZIP

Build on the target operating system and architecture. A native build host and
`uv` are required. The builder installs a managed Python interpreter into a
temporary staging directory, installs the project and its dependencies there,
checks `python -m wrf_webvis.app.main --help`, and creates a ZIP, SHA256
sidecar, `VERSION.json`, and copy of the MIT `LICENSE`.

```sh
scripts/build-bundle.sh --output /path/to/release-dir
```

When a matching uv standalone runtime has already been downloaded, the builder
can copy that runtime without changing its source directory. Supply only the
clean runtime root from uv. Never supply a development environment or an
arbitrary parent directory.

```sh
scripts/build-bundle.sh --python 3.11 --runtime-source /path/to/cpython-3.11.12-macos-aarch64 --output /path/to/release-dir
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


## Check a candidate

Use `python packaging/verify_bundle.py <archive.zip>` after verifying the
SHA256 sidecar. The verifier extracts the archive to a path containing
spaces, invokes the supplied launcher and exercises the embedded interpreter
with a restricted search path. Browser opening is disabled during automation.
The application prints its local address only after server startup.

Packaging removes transient entry points from pip's staging directory.
The copied interpreter resolves its configuration against its runtime prefix.
The macOS build requires the command-line developer tools to update the
library ID and apply an ad-hoc signature to the staged library. This is
not a Developer ID signature or Apple notarization. The build also checks
for embedded workstation paths before writing the ZIP. Review both the
package and logs before sharing.

## NetCDF paths on Windows

Keep Chinese names and spaces in your working directory. When the native
NetCDF library rejects a non-ASCII path, WebVis tries the Windows short
path and then a temporary alias. If the disk cannot provide a usable link,
it may need enough temporary space for one input file. For repeated access
to very large files on such a disk, an ASCII directory and filenames avoid
the extra copying. The built-in custom plot uses the same reader.
