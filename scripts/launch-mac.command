#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ -x "$root/.venv-local/bin/wrf-tc-webvis" ]; then
  exec "$root/.venv-local/bin/wrf-tc-webvis" "$@"
fi
exec "$root/scripts/start-source.sh" "$@"
