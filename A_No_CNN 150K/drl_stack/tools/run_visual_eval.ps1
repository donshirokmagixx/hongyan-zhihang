param(
    [string]$EvalPath = "logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC",
    [string]$ModelFile = "",
    [int]$EvalEpisodes = 20,
    [switch]$AutoExit,
    [int]$ResX = 960,
    [int]$ResY = 540,
    [int]$WinX = 40,
    [int]$WinY = 40
)

$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$envExe = Join-Path $projectRoot "CityEnviron\WindowsNoEditor\CityEnviron.exe"

if (-not (Get-Process -Name CityEnviron -ErrorAction SilentlyContinue)) {
    if (-not (Test-Path $envExe)) {
        throw "CityEnviron executable not found: $envExe"
    }
    Start-Process -FilePath $envExe -ArgumentList "-windowed -ResX=$ResX -ResY=$ResY -WinX=$WinX -WinY=$WinY" | Out-Null
    Start-Sleep -Seconds 20
}

$env:PYTHONPATH = Join-Path $projectRoot "scripts"
$env:KMP_DUPLICATE_LIB_OK = "TRUE"

$args = @(
    "scripts/start_evaluate_with_plot.py",
    "--eval-path", $EvalPath,
    "--eval-episodes", $EvalEpisodes
)
if ($ModelFile -and $ModelFile.Trim().Length -gt 0) {
    $args += @("--model-file", $ModelFile)
}
if ($AutoExit) {
    $args += "--auto-exit"
}

conda run -n airsim_project python @args
