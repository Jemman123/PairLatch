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
$runtime = Join-Path $target 'runtime\python.exe'
$uninstall = Join-Path $target 'unins000.exe'
function Invoke-PackageProcess($Path, $Arguments) {
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -Wait -PassThru -WindowStyle Hidden
    if ($process.ExitCode) { throw ('Package process exited with ' + $process.ExitCode) }
}
$install = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="' + $target + '"'
$previous = Join-Path $tempRoot 'RC2.exe'
Invoke-WebRequest -Uri 'https://github.com/Jemman123/PairLatch/releases/download/v1.0.0-rc.2/PairLatch-Windows-x64-Setup.exe' -OutFile $previous
if ((Get-FileHash -LiteralPath $previous -Algorithm SHA256).Hash -ne '5b9d6aeea62bc4a1f4b1b2c044830d0ce2e912dccad76151b4676fc6b6fd3ec8') {
    throw 'RC2 installer checksum mismatch.'
}
Invoke-PackageProcess $previous $install
Invoke-PackageProcess $app '--self-test'
$pairing = Join-Path $exchange '.pairlatch'
New-Item -ItemType Directory -Path $pairing | Out-Null
$pin = Join-Path $pairing 'connection.json'
Set-Content -LiteralPath $pin -Value '{"host":"synthetic.local","user":"fixture"}'
$pinHash = (Get-FileHash -LiteralPath $pin).Hash
Invoke-PackageProcess $setup $install
Invoke-PackageProcess $app '--self-test'
if ((Get-Item -LiteralPath $app).VersionInfo.FileVersion -ne '1.0.0.7') {
    throw 'The RC3 installer did not replace RC2.'
}
& $runtime -B -I (Join-Path $target 'update.py') --help
if ($LASTEXITCODE -or (Get-FileHash -LiteralPath $pin).Hash -ne $pinHash) {
    throw 'The updater failed to start or the upgrade changed the pairing fixture.'
}
Invoke-PackageProcess $uninstall '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
if ((Test-Path -LiteralPath $app) -or (Get-Content -LiteralPath $sentinel) -ne 'synthetic') {
    throw 'Uninstall failed to preserve the synthetic exchange or remove the app.'
}
Write-Output 'Windows RC2-to-RC3 upgrade, updater startup, pairing preservation and uninstall checks passed.'
