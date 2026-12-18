$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path '.venv\Scripts\python.exe')) {
        py -3.13 -m venv .venv
        if ($LASTEXITCODE) { throw 'Install Python 3.13, then rerun setup.' }
    }
    & .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE) { throw 'Could not install the transfer helper dependencies.' }
    & .\build.ps1
    Write-Output 'Open PairLatch.exe and choose Setup and diagnostics.'
} finally {
    Pop-Location
}
