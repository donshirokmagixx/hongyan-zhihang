param(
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

function Get-LatestTrainingRunDir {
    param(
        [datetime]$NotBefore,
        [string]$ExcludePath
    )

    $runRoot = Join-Path $repoRoot "logs\SimpleAvoid"
    if (-not (Test-Path $runRoot)) {
        throw "Training run root not found: $runRoot"
    }

    $candidates = Get-ChildItem -Path $runRoot -Directory | Where-Object {
        $_.LastWriteTime -ge $NotBefore.AddSeconds(-5)
    }

    if ($ExcludePath) {
        $excludeResolved = Resolve-Path -Path $ExcludePath -ErrorAction SilentlyContinue
        if ($excludeResolved) {
            $excludeValue = $excludeResolved.Path
            $candidates = $candidates | Where-Object {
                (Resolve-Path -Path $_.FullName -ErrorAction SilentlyContinue).Path -ne $excludeValue
            }
        }
    }

    if (-not $candidates) {
        $candidates = Get-ChildItem -Path $runRoot -Directory
        if ($ExcludePath) {
            $excludeResolved = Resolve-Path -Path $ExcludePath -ErrorAction SilentlyContinue
            if ($excludeResolved) {
                $excludeValue = $excludeResolved.Path
                $candidates = $candidates | Where-Object {
                    (Resolve-Path -Path $_.FullName -ErrorAction SilentlyContinue).Path -ne $excludeValue
                }
            }
        }
    }

    if (-not $candidates) {
        throw "No training run directory found under $runRoot"
    }

    return ($candidates | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}

$curriculumId = Get-Date -Format "yyyyMMdd_HHmmss"
$curriculumRoot = Join-Path $repoRoot ("logs\curriculum_runs\" + $curriculumId)
$runtimeConfigDir = Join-Path $curriculumRoot "runtime_configs"
$manifestPath = Join-Path $curriculumRoot "manifest.json"
New-Item -ItemType Directory -Path $runtimeConfigDir -Force | Out-Null

$stages = @(
    [pscustomobject]@{
        Name = "A1"
        BaseConfig = "train_config_dense_s1.ini"
        MapProfile = "dense"
        NeedsResume = $false
    },
    [pscustomobject]@{
        Name = "A2"
        BaseConfig = "train_config_dense_s2.ini"
        MapProfile = "dense"
        NeedsResume = $true
    },
    [pscustomobject]@{
        Name = "B1"
        BaseConfig = "train_config_city_s1.ini"
        MapProfile = "city"
        NeedsResume = $true
    },
    [pscustomobject]@{
        Name = "B2"
        BaseConfig = "train_config_city_s2.ini"
        MapProfile = "city"
        NeedsResume = $true
    }
)

$manifestStages = @()
$lastRunDir = $null
$lastCheckpointPath = $null
$lastCompletedSteps = 0

foreach ($stage in $stages) {
    Write-Host "==============================="
    Write-Host "Stage $($stage.Name) | map=$($stage.MapProfile) | base_config=$($stage.BaseConfig)"
    Write-Host "==============================="

    if (-not (Test-Path $stage.BaseConfig)) {
        throw "Stage base config not found: $($stage.BaseConfig)"
    }

    $stageConfigToUse = $stage.BaseConfig
    if ($stage.NeedsResume) {
        if (-not $lastCheckpointPath) {
            throw "Stage $($stage.Name) requires resume but no previous checkpoint was found."
        }

        $runtimeConfigPath = Join-Path $runtimeConfigDir ("{0}_runtime.ini" -f $stage.Name)
        Write-Host "Building runtime resume config: $runtimeConfigPath"
        conda run -n $CondaEnv python scripts/build_resume_config.py `
            --base-config $stage.BaseConfig `
            --output-config $runtimeConfigPath `
            --checkpoint-path $lastCheckpointPath `
            --completed-timesteps $lastCompletedSteps
        $stageConfigToUse = $runtimeConfigPath
    }

    $stageStartedAt = Get-Date
    & "$repoRoot\run_train_stage.ps1" `
        -StageConfig $stageConfigToUse `
        -MapProfile $stage.MapProfile `
        -CondaEnv $CondaEnv `
        -RestartSimulator:$($RestartSimulator.IsPresent) `
        -RpcWaitTimeoutSec $RpcWaitTimeoutSec `
        -ResX $ResX `
        -ResY $ResY `
        -WinX $WinX `
        -WinY $WinY
    $stageEndedAt = Get-Date

    $latestRunDir = Get-LatestTrainingRunDir -NotBefore $stageStartedAt -ExcludePath $lastRunDir
    $checkpointMetaPath = Join-Path $curriculumRoot ("{0}_latest_checkpoint.json" -f $stage.Name)
    conda run -n $CondaEnv python scripts/find_latest_checkpoint.py `
        --run-dir $latestRunDir `
        --json `
        --json-output $checkpointMetaPath | Out-Host

    $checkpointMeta = Get-Content -Path $checkpointMetaPath -Raw | ConvertFrom-Json
    $completedSteps = 0
    if ($null -ne $checkpointMeta.completed_timesteps) {
        $completedSteps = [int]$checkpointMeta.completed_timesteps
    }

    $manifestStages += [pscustomobject]@{
        stage = $stage.Name
        map_profile = $stage.MapProfile
        base_config = (Resolve-Path $stage.BaseConfig).Path
        runtime_config = (Resolve-Path $stageConfigToUse).Path
        run_dir = $latestRunDir
        checkpoint_path = $checkpointMeta.checkpoint_path
        completed_timesteps = $completedSteps
        checkpoint_source = $checkpointMeta.source
        started_at = $stageStartedAt.ToString("o")
        ended_at = $stageEndedAt.ToString("o")
    }

    $manifestObject = [ordered]@{
        curriculum_id = $curriculumId
        created_at = (Get-Date).ToString("o")
        run_root = $curriculumRoot
        stages = $manifestStages
    }
    $manifestObject | ConvertTo-Json -Depth 8 | Set-Content -Path $manifestPath -Encoding UTF8

    $lastRunDir = $latestRunDir
    $lastCheckpointPath = $checkpointMeta.checkpoint_path
    $lastCompletedSteps = $completedSteps
}

Write-Host "Curriculum completed."
Write-Host "Manifest: $manifestPath"
