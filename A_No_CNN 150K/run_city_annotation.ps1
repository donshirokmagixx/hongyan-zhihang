param(
    [string]$CondaEnv = "airsim_project",
    [double]$Altitude = 80.0,
    [string]$AnnotationFile = "planning_foundation/data/annotations/city_environ_semantics.seed.json",
    [string]$FeatureType = "building_footprint",
    [string]$GeometryMode = "polygon",
    [string]$RasterStyle = "height_composite",
    [switch]$UseDebugRaster = $false
)

$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoRoot

$argsList = @(
    "planning_foundation/scripts/annotate_map.py",
    "--altitude", "$Altitude",
    "--annotation-file", $AnnotationFile,
    "--feature-type", $FeatureType,
    "--geometry-mode", $GeometryMode,
    "--raster-style", $RasterStyle
)

if ($UseDebugRaster) {
    $argsList += "--use-debug-raster"
}

conda run --no-capture-output -n $CondaEnv python @argsList
