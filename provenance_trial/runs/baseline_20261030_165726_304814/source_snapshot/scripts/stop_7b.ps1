$ErrorActionPreference = 'Stop'
$sourceRoot = Split-Path -Parent $PSScriptRoot
$launchPath = Join-Path $sourceRoot 'service/launch.json'
$launch = Get-Content -LiteralPath $launchPath -Raw | ConvertFrom-Json
$taskProcess = Get-Process -Id $launch.pid -ErrorAction SilentlyContinue
if ($null -eq $taskProcess) { Write-Output 'Server is already stopped.'; return }
if ($taskProcess.Path -ne $launch.executable) { throw 'PID now belongs to a different executable; refusing to stop it.' }
Stop-Process -Id $launch.pid
Write-Output "Stopped MemRevoke server PID $($launch.pid)"
