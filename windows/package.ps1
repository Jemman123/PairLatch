param(
    [string] $Python = 'python',
    [string] $Compiler,
    [switch] $PayloadOnly
)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    .\build.ps1
    $stage = Join-Path $PSScriptRoot ('build\payload-' + [Guid]::NewGuid().ToString('N'))
    $runtime = Join-Path $stage 'runtime'
    New-Item -ItemType Directory -Force -Path $runtime | Out-Null
    $archive = Join-Path $PSScriptRoot 'build\python-3.13.17-embed-amd64.zip'
    $checksum = '9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38'
    if (-not (Test-Path -LiteralPath $archive)) {
        Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip' -OutFile $archive
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $checksum) {
        throw 'Embedded Python SHA-256 did not match python.org.'
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $runtime
    Set-Content -LiteralPath (Join-Path $runtime 'python313._pth') -Encoding Ascii -Value @(
        'python313.zip', '.', 'packages'
    )
    $pip = @('-m','pip','--disable-pip-version-check','install','--no-cache-dir','--only-binary=:all:',
             '--platform','win_amd64','--python-version','3.13','--implementation','cp',
             '--no-compile','--target',(Join-Path $runtime 'packages'),'-r','requirements-runtime.txt')
    & $Python @pip
    if ($LASTEXITCODE) { throw 'Could not stage Python wheels.' }
    foreach ($file in @('PairLatch.exe', 'agent.py', 'automation.py', 'client.py', 'codex_bridge.py',
                       'consent.py', 'pair_mailbox.py', 'pairing.py', 'transport.py', 'update.py')) {
        Copy-Item -LiteralPath $file -Destination $stage
    }
    foreach ($file in @('LICENSE', 'SETUP.md', 'AGENTS_SETUP.md', 'INSTALL.md')) {
        Copy-Item -LiteralPath (Join-Path '..' $file) -Destination $stage
    }
    & (Join-Path $runtime 'python.exe') -B -I (Join-Path $stage 'agent.py') --help | Out-Null
    if ($LASTEXITCODE) { throw 'Packaged agent helper did not start.' }
    & (Join-Path $runtime 'python.exe') -B -I -c 'import paramiko, watchdog.observers, sqlite3'
    if ($LASTEXITCODE) { throw 'Packaged runtime imports failed.' }
    Write-Output 'Packaged runtime imports passed.'
    if (-not $PayloadOnly) {
        if (-not $Compiler) {
            $available = Get-Command ISCC.exe -ErrorAction SilentlyContinue
            if ($available) { $Compiler = $available.Source }
            else { $Compiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe' }
        }
        if (-not (Test-Path -LiteralPath $Compiler)) { throw 'Inno Setup 6 compiler unavailable.' }
        & $Compiler /Qp "/DPayloadDir=$stage" installer.iss
        if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    }
} finally {
    Pop-Location
}
