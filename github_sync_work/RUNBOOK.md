# Runbook

Updated: 2026-03-14

## Purpose

This is the shortest path for a new agent to get the project running.

Read in this order:

1. `PROJECT_HANDOFF.md`
2. `CONTEXT_HANDOFF.md`
3. `KNOWN_ISSUES.md`
4. this file

## Environment Setup

Primary environment file:

- `environment.handoff.yml`

Create the environment:

```powershell
conda env create -f .\environment.handoff.yml
conda activate airsim_project
```

Fallback if the solver or editable git installs fail:

```powershell
conda create -n airsim_project python=3.8.20 -y
conda activate airsim_project
pip install -r requirements_full.txt
```

## External Prerequisites

Before running anything, confirm:

- `CityEnviron/WindowsNoEditor/CityEnviron.exe` exists
- `SimpleAvoid/UE4 env output/WindowsNoEditor/SimpleAvoid.exe` exists
- `%USERPROFILE%\\Documents\\AirSim\\settings.json` is writable
- the machine can open GUI windows for PyQt and matplotlib

See `EXTERNAL_ASSETS.md` for the full list.

## Common Commands

### 1. DRL single-stage training

```powershell
powershell -ExecutionPolicy Bypass -File .\run_train_stage.ps1 `
  -StageConfig train_config_city_s2.ini `
  -MapProfile city
```

### 2. DRL four-stage curriculum

```powershell
powershell -ExecutionPolicy Bypass -File .\run_curriculum_balanced.ps1
```

### 3. DRL visual evaluation

```powershell
powershell -ExecutionPolicy Bypass -File .\run_visual_eval.ps1 `
  -EvalPath logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC `
  -ModelFile artifacts/models/stage4_380k.zip
```

### 4. A* route planning and execution

Interactive point selection:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_astar_pipeline.ps1 -SelectPoints
```

Direct start/goal:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_astar_pipeline.ps1 `
  -StartX 260 -StartY -196 -GoalX -204 -GoalY -124
```

### 5. Multi-height city occupancy scan

```powershell
powershell -ExecutionPolicy Bypass -File .\run_city_multilayer_scan.ps1 `
  -Altitudes 40,60,100
```

### 6. Annotation UI

```powershell
powershell -ExecutionPolicy Bypass -File .\run_city_annotation.ps1 `
  -Altitude 80 `
  -AnnotationFile planning_foundation/data/annotations/city_environ_semantics.seed.json `
  -RasterStyle height_composite
```

## Canonical Models and Artifacts

Default final DRL model:

- `artifacts/models/stage4_380k.zip`

Legacy baseline kept for comparison:

- `artifacts/models/stage3_260k.zip`

Canonical city planning manifest:

- `planning_foundation/data/manifests/city_environ_layers.json`

Canonical colorized annotation raster:

- `planning_foundation/data/derived/city_environ_height_composite.png`

## Recommended Validation Order

1. Run the smoke tests in `SMOKE_TEST.md`
2. Confirm A* short route works
3. Confirm annotation UI opens
4. Only then attempt DRL training/evaluation

## Notes

- The most reliable workflow today is A* plus planning foundation tooling.
- DRL exists and is usable, but it is the less stable branch.
- Stable model references should point to `artifacts/models/`, not old checkpoints under `logs/`.
