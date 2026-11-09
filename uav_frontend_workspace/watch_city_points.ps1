param(
    [string]$CondaEnv = "airsim_drl",
    [double]$Altitude = 80.0,
    [string]$Mode = "fly",
    [double]$Speed = 6.0
)

$ErrorActionPreference = "Stop"
$workspaceRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$locatorScript = Join-Path $workspaceRoot "locate_city_point.py"

conda run --no-capture-output -n $CondaEnv python $locatorScript `
  --watch-candidates `
  --altitude "$Altitude" `
  --mode "$Mode" `
  --speed "$Speed"
