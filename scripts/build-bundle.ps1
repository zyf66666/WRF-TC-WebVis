$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
python (Join-Path $Root 'packaging/build_bundle.py') @args
exit $LASTEXITCODE
