#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if ! command -v uv >/dev/null 2>&1; then
  echo "Install uv first: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi
if [ "$(uname -s)" = "Darwin" ]; then
  BASE="${HOME}/Library/Application Support/WRF-TC-WebVis"
else
  BASE="${XDG_DATA_HOME:-${HOME}/.local/share}/wrf-tc-webvis"
fi
ENV_DIR="${WRF_WEBVIS_SOURCE_ENV:-${BASE}/source-env}"
PYTHON="${WRF_WEBVIS_PYTHON:-3.11}"
MARKER="$ENV_DIR/.wrf-webvis-source-env"
if [ -e "$ENV_DIR" ]; then
  if [ ! -f "$MARKER" ] || [ "$(cat "$MARKER")" != "wrf-tc-webvis" ]; then
    echo "Refusing to modify an existing environment that is not marked for WRF-TC-WebVis: $ENV_DIR" >&2
    exit 1
  fi
else
  uv venv --python "$PYTHON" "$ENV_DIR"
  printf 'wrf-tc-webvis\n' > "$MARKER"
fi
if [ -x "$ENV_DIR/bin/python" ]; then PY="$ENV_DIR/bin/python"; else PY="$ENV_DIR/bin/python3"; fi
if [ ! -x "$PY" ]; then
  echo "Marked source environment has no Python interpreter: $ENV_DIR" >&2
  exit 1
fi
"$PY" -I -B "$ROOT/scripts/source_checkout.py" install
echo "Installed source environment: $ENV_DIR"
echo "Run: scripts/start-source.sh"
