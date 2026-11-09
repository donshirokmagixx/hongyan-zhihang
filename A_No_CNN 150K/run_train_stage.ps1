param(
    [Parameter(Mandatory = $true)]
    [string]$StageConfig,
    [Parameter(Mandatory = $true)]
    [ValidateSet("dense", "city")]
    [string]$MapProfile,
    [string]$CondaEnv = "airsim_project",
    [switch]$RestartSimulator = $true,
    [int]$RpcWaitTimeoutSec = 180,
    [int]$ResX = 960,
    [int]$ResY = 540,
    [int]$WinX = 40,
    [int]$WinY = 40
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

if (-not (Test-Path $StageConfig)) {
    throw "Stage config not found: $StageConfig"
}

$settingsTarget = Join-Path $env:USERPROFILE "Documents\AirSim\settings.json"
$settingsBackupDir = Join-Path $repoRoot "logs\settings_backups"

switch ($MapProfile) {
    "dense" {
        $simExe = Join-Path $repoRoot "SimpleAvoid\UE4 env output\WindowsNoEditor\SimpleAvoid.exe"
        $settingsTemplate = Join-Path $repoRoot "airsim_settings\settings_dense_multirotor.json"
        $procNames = @("SimpleAvoid", "testenv")
    }
    "city" {
        $simExe = Join-Path $repoRoot "CityEnviron\WindowsNoEditor\CityEnviron.exe"
        $settingsTemplate = Join-Path $repoRoot "airsim_settings\settings_city_multirotor.json"
        $procNames = @("CityEnviron")
    }
    default {
        throw "Unsupported map profile: $MapProfile"
    }
}

if (-not (Test-Path $simExe)) {
    throw "Simulator executable not found: $simExe"
}
if (-not (Test-Path $settingsTemplate)) {
    throw "Settings template not found: $settingsTemplate"
}

Write-Host "Switching AirSim settings from template: $settingsTemplate"
conda run -n $CondaEnv python scripts/switch_airsim_settings.py `
    --template $settingsTemplate `
    --target $settingsTarget `
    --backup-dir $settingsBackupDir

$runningProcs = Get-Process -Name $procNames -ErrorAction SilentlyContinue
if ($RestartSimulator -and $runningProcs) {
    Write-Host "Stopping existing simulator processes: $($procNames -join ',')"
    $runningProcs | Stop-Process -Force
    Start-Sleep -Seconds 2
}

$runningCount = (Get-Process -Name $procNames -ErrorAction SilentlyContinue | Measure-Object).Count
if ($runningCount -eq 0) {
    $simArgs = "-windowed -ResX=$ResX -ResY=$ResY -WinX=$WinX -WinY=$WinY"
    Write-Host "Starting simulator: $simExe $simArgs"
    Start-Process -FilePath $simExe -ArgumentList $simArgs | Out-Null
    Start-Sleep -Seconds 5
}
else {
    Write-Host "Simulator already running for profile '$MapProfile'."
}

$env:PYTHONPATH = "scripts"
$env:KMP_DUPLICATE_LIB_OK = "TRUE"

Write-Host "Waiting for AirSim RPC readiness..."
conda run -n $CondaEnv python scripts/wait_airsim_ready.py --timeout-sec $RpcWaitTimeoutSec

Write-Host "Launching training UI with config: $StageConfig"
conda run -n $CondaEnv python scripts/start_train_ui_with_config.py --config $StageConfig
