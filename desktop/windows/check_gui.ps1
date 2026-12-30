param([Parameter(Mandatory)][string]$Root)

$ErrorActionPreference = 'Stop'
$program = Join-Path $Root 'console\build\workshop-release\maafgo_enhanced.exe'
$python = Join-Path $Root 'python\python.exe'
$hostFile = Join-Path $Root 'console\stdio_host.py'
# No manifest or ADB arguments. Wait for the Flutter app to start its own
# installed MCP child, even on runners without an interactive desktop.
$app = Start-Process -FilePath $program -WorkingDirectory $Root -PassThru
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    while ([DateTime]::UtcNow -lt $deadline) {
        if ($app.HasExited) { throw "Console exited early with code $($app.ExitCode)" }
        $child = Get-CimInstance Win32_Process -Filter "ParentProcessId = $($app.Id) AND Name = 'python.exe'" |
            Where-Object { $_.ExecutablePath -eq $python -and $_.CommandLine.Contains($hostFile) }
        if ($child) {
            Write-Output 'Native Flutter started the installed Python host.'
            return
        }
        Start-Sleep -Milliseconds 500
    }
    throw 'Flutter did not start the installed stdio host'
} finally {
    if (-not $app.HasExited) {
        $null = $app.CloseMainWindow()
        if (-not $app.WaitForExit(10000)) { $app.Kill($true) }
    }
    $app.Dispose()
}
