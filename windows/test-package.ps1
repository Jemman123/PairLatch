$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP) {
    throw 'Run the installer smoke test on an isolated GitHub Actions runner.'
}
$tempRoot = Join-Path $env:RUNNER_TEMP ('PairLatch-' + [Guid]::NewGuid().ToString('N'))
$target = Join-Path $tempRoot 'Programs\PairLatch'
$exchange = Join-Path $tempRoot 'PairLatch Exchange'
New-Item -ItemType Directory -Path $exchange | Out-Null
$sentinel = Join-Path $exchange 'preserve.txt'
Set-Content -LiteralPath $sentinel -Value 'synthetic'
$setup = Join-Path $PSScriptRoot 'build\PairLatch-Windows-x64-Setup.exe'
$app = Join-Path $target 'PairLatch.exe'
$uninstall = Join-Path $target 'unins000.exe'
function Invoke-PackageProcess($Path, $Arguments) {
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden
    if ($process.ExitCode) { throw ('Package process exited with ' + $process.ExitCode) }
}
$install = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="' + $target + '"'
Invoke-PackageProcess $setup $install
Invoke-PackageProcess $app '--self-test'
Invoke-PackageProcess $setup $install
Invoke-PackageProcess $app '--self-test'
Invoke-PackageProcess $uninstall '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
if ((Test-Path -LiteralPath $app) -or (Get-Content -LiteralPath $sentinel) -ne 'synthetic') {
    throw 'Uninstall failed to preserve the synthetic exchange or remove the app.'
}
Write-Output 'Windows clean install, same-version repair, and uninstall checks passed.'
