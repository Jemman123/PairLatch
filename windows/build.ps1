$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    & $compiler /nologo /target:winexe /out:PairLatch.exe /win32icon:PairLatch.ico /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll PairLatch.cs Setup.cs
    if ($LASTEXITCODE -ne 0) { throw 'Build failed' }
    $test = Start-Process -FilePath (Join-Path $PSScriptRoot 'PairLatch.exe') -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
    if ($test.ExitCode -ne 0) { throw 'Consent checks failed' }
    Write-Output 'PairLatch native consent checks passed'
} finally {
    Pop-Location
}
