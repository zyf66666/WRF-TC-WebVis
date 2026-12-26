$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw 'Install uv first: https://docs.astral.sh/uv/getting-started/installation/'
}
$Base = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'WRF-TC-WebVis' } else { Join-Path $HOME 'AppData/Local/WRF-TC-WebVis' }
$EnvDir = if ($env:WRF_WEBVIS_SOURCE_ENV) { $env:WRF_WEBVIS_SOURCE_ENV } else { Join-Path $Base 'source-env' }
$Marker = Join-Path $EnvDir '.wrf-webvis-source-env'
if (Test-Path -LiteralPath $EnvDir) {
    if (-not (Test-Path -LiteralPath $Marker) -or (Get-Content -LiteralPath $Marker -Raw).Trim() -ne 'wrf-tc-webvis') {
        throw "Refusing to modify an existing environment that is not marked for WRF-TC-WebVis: $EnvDir"
    }
} else {
    uv venv --python 3.11 $EnvDir
    if ($LASTEXITCODE -ne 0) { throw "uv venv failed with exit code $LASTEXITCODE" }
    Set-Content -LiteralPath $Marker -Value 'wrf-tc-webvis' -NoNewline
}
$Python = Join-Path $EnvDir 'Scripts/python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw "Marked source environment has no Python interpreter: $EnvDir" }
uv pip install --python $Python $Root
if ($LASTEXITCODE -ne 0) { throw "uv pip install failed with exit code $LASTEXITCODE" }
Write-Host "Installed source environment: $EnvDir"
