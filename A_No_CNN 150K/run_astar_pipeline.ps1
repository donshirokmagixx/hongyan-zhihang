param(
    [string]$CondaEnv = "airsim_project",
    [int]$ResX = 960,
    [int]$ResY = 540,
    [int]$WinX = 40,
    [int]$WinY = 40,
    [switch]$ReuseGrid = $true,
    [double]$Z = 80.0,
    [string]$GridPath = "astar_stack/maps/generated/city_depthscan_full_z80_res4.npz",
    [switch]$SelectPoints = $false,
    [string]$SelectionOutput = "logs/astar_runs/selected_points.json",
    # Start and goal coordinates (optional)
    [double]$StartX = [double]::NaN,
    [double]$StartY = [double]::NaN,
    [double]$GoalX = [double]::NaN,
    [double]$GoalY = [double]::NaN,
    # Takeoff and landing options
    [switch]$Takeoff = $true,
    [switch]$NoTakeoff = $false,
    [double]$TakeoffSpeed = 3.0,
    [switch]$Landing = $true,
    [switch]$NoLanding = $false,
    [double]$LandingSpeed = 2.0,
    [double]$PlanningExtraInflateM = 4.0
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

if ($NoTakeoff) {
    $Takeoff = $false
}

if ($NoLanding) {
    $Landing = $false
}

$targetSettings = Join-Path $env:USERPROFILE "Documents\AirSim\settings.json"
$template = Join-Path $repoRoot "airsim_settings\settings_city_multirotor.json"
$backupDir = Join-Path $repoRoot "logs\settings_backups"

Write-Host "Switching AirSim settings..."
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

Write-Host "Waiting AirSim RPC..."
conda run -n $CondaEnv python scripts/wait_airsim_ready.py --timeout-sec 180

$env:PYTHONPATH = $repoRoot
$env:KMP_DUPLICATE_LIB_OK = "TRUE"

$hasStartX = -not [double]::IsNaN($StartX)
$hasStartY = -not [double]::IsNaN($StartY)
$hasGoalX = -not [double]::IsNaN($GoalX)
$hasGoalY = -not [double]::IsNaN($GoalY)

if ($hasStartX -ne $hasStartY) {
    throw "StartX and StartY must be provided together."
}
if ($hasGoalX -ne $hasGoalY) {
    throw "GoalX and GoalY must be provided together."
}

# Use the recommended grid path from CONTEXT_HANDOFF.md
$astarArgs = @(
    "astar_stack/scripts/run_astar_pipeline.py",
    "--z", "$Z",
    "--grid-path", $GridPath,
    "--strict-altitude-lock",
    "--altitude-lock-mode", "clamp",
    "--altitude-tolerance", "0.05",
    "--altitude-vz-kp", "4.0",
    "--altitude-vz-max", "3.0",
    "--yaw-mode", "hold",
    "--adaptive-speed",
    "--min-speed-mps", "1.8",
    "--planning-extra-inflate-m", "$PlanningExtraInflateM",
    "--turn-slowdown-angle-deg", "35.0",
    "--turn-slowdown-min-speed-mps", "1.2",
    "--max-accel-mps2", "2.2",
    "--goal-brake-radius-m", "35.0",
    "--goal-brake-speed-mps", "1.0",
    "--path-densify-step-m", "6.0",
    "--stuck-replan-sec", "8.0",
    "--progress-epsilon-m", "2.0",
    "--plot-start-goal",
    "--plot-path",
    "--takeoff-speed", "$TakeoffSpeed",
    "--landing-speed", "$LandingSpeed"
)

if ($ReuseGrid) {
    $astarArgs += "--reuse-grid"
}

$shouldSelectPoints = $SelectPoints -or (-not $hasStartX -and -not $hasGoalX)

if ($shouldSelectPoints) {
    if ($SelectPoints) {
        Write-Host "Launching interactive start/goal selector..."
    }
    else {
        Write-Host "No start/goal coordinates provided. Launching interactive start/goal selector..."
    }

    conda run --no-capture-output -n $CondaEnv python `
        astar_stack/scripts/visualize_map.py `
        --grid-path $GridPath `
        --output $SelectionOutput

    if (-not (Test-Path $SelectionOutput)) {
        throw "Selection output not found: $SelectionOutput"
    }

    $selection = Get-Content $SelectionOutput -Raw | ConvertFrom-Json
    $StartX = [double]$selection.start.x
    $StartY = [double]$selection.start.y
    $GoalX = [double]$selection.goal.x
    $GoalY = [double]$selection.goal.y
    $hasStartX = $true
    $hasStartY = $true
    $hasGoalX = $true
    $hasGoalY = $true
    Write-Host "Selected start position: ($StartX, $StartY)"
    Write-Host "Selected goal position: ($GoalX, $GoalY)"
}

# Add start coordinates if provided
if ($hasStartX) {
    $astarArgs += @("--start-x", "$StartX", "--start-y", "$StartY")
    Write-Host "Using start position: ($StartX, $StartY)"
}

# Add goal coordinates if provided
if ($hasGoalX) {
    $astarArgs += @("--goal-x", "$GoalX", "--goal-y", "$GoalY")
    Write-Host "Using goal position: ($GoalX, $GoalY)"
}

# Handle takeoff/landing switches
if (-not $Takeoff) {
    $astarArgs += "--no-takeoff"
}
if (-not $Landing) {
    $astarArgs += "--no-landing"
}

Write-Host "Running A* pipeline..."
Write-Host "Grid: $GridPath"
Write-Host "Takeoff: $Takeoff, Landing: $Landing"
conda run --no-capture-output -n $CondaEnv python -u @astarArgs
