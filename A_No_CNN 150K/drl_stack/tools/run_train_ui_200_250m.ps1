param(
    [string]$Config = "train_config.ini",
    [string]$CondaEnv = "airsim_project",
    [switch]$RestartSimulator = $true,
    [int]$RpcWaitTimeoutSec = 120
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

if (-not (Test-Path $Config)) {
    throw "Config file not found: $Config"
}

$cityExe = Join-Path $repoRoot "CityEnviron\WindowsNoEditor\CityEnviron.exe"
if (-not (Test-Path $cityExe)) {
    throw "CityEnviron.exe not found: $cityExe"
}

# Start simulator if not running.
$cityProc = Get-Process CityEnviron -ErrorAction SilentlyContinue
if ($RestartSimulator -and $cityProc) {
    $cityProc | Stop-Process -Force
    Start-Sleep -Seconds 2
    $cityProc = $null
}
if (-not $cityProc) {
    Start-Process -FilePath $cityExe -ArgumentList "-windowed -ResX=960 -ResY=540 -WinX=40 -WinY=40" | Out-Null
    Start-Sleep -Seconds 5
}

$env:PYTHONPATH = "scripts"
$env:KMP_DUPLICATE_LIB_OK = "TRUE"

Write-Host "Waiting for AirSim RPC readiness..."
conda run -n $CondaEnv python scripts/wait_airsim_ready.py --timeout-sec $RpcWaitTimeoutSec

Write-Host "Launching training UI with config: $Config"
conda run -n $CondaEnv python scripts/start_train_ui_with_config.py --config $Config
