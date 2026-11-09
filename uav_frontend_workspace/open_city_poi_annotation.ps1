param(
    [string]$CondaEnv = "airsim_drl",
    [double]$Altitude = 80.0
)

$ErrorActionPreference = "Stop"
$workspaceRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$planningRoot = "E:\AUTMS\A_No_CNN 150K"
$annotationFile = Join-Path $workspaceRoot "city_environ_poi_candidates.json"
$annotateScript = Join-Path $planningRoot "planning_foundation\scripts\annotate_map.py"

$propertiesJson = '{"display_name":"","scenario_name":"","aliases":[],"verification_status":"candidate","preferred_strategy":"A*","allowed_mission_types":[],"notes":""}'

conda run --no-capture-output -n $CondaEnv python $annotateScript `
  --altitude "$Altitude" `
  --annotation-file "$annotationFile" `
  --feature-id "poi_candidate_" `
  --feature-type "poi" `
  --geometry-mode "point" `
  --labels "candidate,poi" `
  --properties-json "$propertiesJson" `
  --raster-style "height_composite"
