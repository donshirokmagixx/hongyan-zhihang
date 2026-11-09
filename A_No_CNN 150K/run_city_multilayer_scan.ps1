param(
    [string]$CondaEnv = "airsim_project",
    [int]$ResX = 960,
    [int]$ResY = 540,
    [int]$WinX = 40,
    [int]$WinY = 40,
    [string[]]$Altitudes = @("40", "60", "100"),
    [string]$ProfilePath = "planning_foundation/profiles/city_environ_scan_profile.json",
    [double]$RpcWaitTimeoutSec = 180
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

$targetSettings = Join-Path $env:USERPROFILE "Documents\AirSim\settings.json"
$template = Join-Path $repoRoot "airsim_settings\settings_city_multirotor.json"
$backupDir = Join-Path $repoRoot "logs\settings_backups"

Write-Host "Switching AirSim settings for city scan..."
conda run -n $CondaEnv python scripts/switch_airsim_settings.py `
    --template $template `
    --target $targetSettings `
    --backup-dir $backupDir

$cityExe = Join-Path $repoRoot "CityEnviron\WindowsNoEditor\CityEnviron.exe"
if (-not (Get-Process -Name CityEnviron -ErrorAction SilentlyContinue)) {
    Write-Host "Starting CityEnviron..."
    Start-Process -FilePath $cityExe -ArgumentList "-windowed -ResX=$ResX -ResY=$ResY -WinX=$WinX -WinY=$WinY" | Out-Null
    Start-Sleep -Seconds 5
}
else {
    Write-Host "CityEnviron already running."
}

Write-Host "Waiting AirSim RPC..."
conda run -n $CondaEnv python scripts/wait_airsim_ready.py --timeout-sec $RpcWaitTimeoutSec

$normalizedAltitudes = @()
foreach ($item in $Altitudes) {
    if ($null -eq $item) {
        continue
    }
    $parts = "$item".Split(",", [System.StringSplitOptions]::RemoveEmptyEntries)
    foreach ($part in $parts) {
        $trimmed = $part.Trim()
        if (-not [string]::IsNullOrWhiteSpace($trimmed)) {
            $normalizedAltitudes += $trimmed
        }
    }
}

if ($normalizedAltitudes.Count -eq 0) {
    throw "At least one altitude must be provided."
}

$scanArgs = @(
    "planning_foundation/scripts/run_profile_depthscan.py",
    "--profile", $ProfilePath,
    "--conda-env", $CondaEnv
)

if ($normalizedAltitudes -and $normalizedAltitudes.Count -gt 0) {
    $scanArgs += "--altitudes"
    foreach ($alt in $normalizedAltitudes) {
        $scanArgs += "$alt"
    }
}

Write-Host "Running multi-layer scan..."
conda run --no-capture-output -n $CondaEnv python @scanArgs
