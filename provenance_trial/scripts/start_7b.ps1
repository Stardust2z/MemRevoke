param([int]$Port = 8765, [int]$Context = 4096, [int]$GpuLayers = 99)
$ErrorActionPreference = 'Stop'
$sourceRoot = Split-Path -Parent $PSScriptRoot
$projectRoot = Split-Path -Parent $sourceRoot
$runtimeManifest = Get-Content -LiteralPath (Join-Path $projectRoot 'runtime/manifest.json') -Raw | ConvertFrom-Json
$modelFolder = Join-Path $projectRoot 'models/Qwen2.5-7B-Instruct-GGUF'
$modelManifest = Get-Content -LiteralPath (Join-Path $modelFolder 'manifest.json') -Raw | ConvertFrom-Json
$modelFile = Join-Path $modelFolder ($modelManifest.files | Sort-Object name | Select-Object -First 1).name
$serverExe = Join-Path $projectRoot $runtimeManifest.executable
$serviceDir = Join-Path $sourceRoot 'service'
New-Item -ItemType Directory -Path $serviceDir -Force | Out-Null
$health = "http://127.0.0.1:$Port/health"
try {
    $existing = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/v1/models" -TimeoutSec 2
    if ($existing.data.id -contains 'memrevoke-qwen2.5-7b-q4_k_m') {
        Write-Output "Existing MemRevoke 7B server is ready on port $Port"
        return
    }
    throw "Port $Port already serves another model; choose a different port."
} catch {
    if ($_.Exception.Message -like 'Port *') { throw }
}
$taskArguments = @('-m', ('"' + $modelFile + '"'), '--host', '127.0.0.1', '--port', "$Port",
    '--alias', 'memrevoke-qwen2.5-7b-q4_k_m', '-c', "$Context", '-ngl', "$GpuLayers",
    '-np', '1', '-b', '256', '-ub', '128', '-t', '4', '--no-context-shift')
$process = Start-Process -FilePath $serverExe -ArgumentList $taskArguments -WorkingDirectory (Split-Path $serverExe) `
    -WindowStyle Hidden -RedirectStandardOutput (Join-Path $serviceDir 'server.stdout.log') `
    -RedirectStandardError (Join-Path $serviceDir 'server.stderr.log') -PassThru
$launch = @{pid=$process.Id; executable=$serverExe; port=$Port; context=$Context; gpu_layers=$GpuLayers;
    model_file=$modelFile; model_revision=$modelManifest.revision; runtime_release=$runtimeManifest.release}
$launch | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $serviceDir 'launch.json') -Encoding UTF8
for ($attempt = 0; $attempt -lt 90; $attempt++) {
    if ($process.HasExited) { throw '7B server exited. Inspect service/server.stderr.log.' }
    try {
        $ready = Invoke-RestMethod -Uri $health -TimeoutSec 2
        if ($ready.status -eq 'ok') {
            Write-Output "7B server ready: http://127.0.0.1:$Port/v1/chat/completions (PID $($process.Id))"
            return
        }
    } catch { }
    Start-Sleep -Seconds 1
}
throw '7B server readiness timeout. Inspect service/server.stderr.log before retrying.'
