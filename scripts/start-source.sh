#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$(uname -s)" = "Darwin" ]; then
  BASE="${HOME}/Library/Application Support/WRF-TC-WebVis"
else
  BASE="${XDG_DATA_HOME:-${HOME}/.local/share}/wrf-tc-webvis"
fi
ENV_DIR="${WRF_WEBVIS_SOURCE_ENV:-${BASE}/source-env}"
MARKER="$ENV_DIR/.wrf-webvis-source-env"
if [ ! -e "$ENV_DIR" ]; then
  "$ROOT/scripts/install-source.sh"
elif [ ! -f "$MARKER" ] || [ "$(cat "$MARKER")" != "wrf-tc-webvis" ]; then
  echo "Refusing to start an environment not marked for WRF-TC-WebVis: $ENV_DIR" >&2
  exit 1
fi
if [ -x "$ENV_DIR/bin/python" ]; then PY="$ENV_DIR/bin/python"; else PY="$ENV_DIR/bin/python3"; fi
exec "$PY" -m wrf_webvis.app.main "$@"
