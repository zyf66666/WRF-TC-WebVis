$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Base = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'WRF-TC-WebVis' } else { Join-Path $HOME 'AppData/Local/WRF-TC-WebVis' }
$EnvDir = if ($env:WRF_WEBVIS_SOURCE_ENV) { $env:WRF_WEBVIS_SOURCE_ENV } else { Join-Path $Base 'source-env' }
$Python = Join-Path $EnvDir 'Scripts/python.exe'
if (-not (Test-Path -LiteralPath $EnvDir)) {
    & (Join-Path $PSScriptRoot 'install-source.ps1')
    if ($LASTEXITCODE -ne 0) { throw "Source installation failed with exit code $LASTEXITCODE" }
} else {
    $Marker = Join-Path $EnvDir '.wrf-webvis-source-env'
    if (-not (Test-Path -LiteralPath $Marker) -or (Get-Content -LiteralPath $Marker -Raw).Trim() -ne 'wrf-tc-webvis') {
        throw "Refusing to start an environment not marked for WRF-TC-WebVis: $EnvDir"
    }
}
if (-not (Test-Path -LiteralPath $Python)) { throw "Python was not found in the source environment: $EnvDir" }
& $Python -I -B (Join-Path $PSScriptRoot 'source_checkout.py') check
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $Python -I -B -m wrf_webvis.app.main @args
exit $LASTEXITCODE
