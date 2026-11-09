# External Assets

Updated: 2026-03-14

## Purpose

These dependencies are required for the repo to run correctly, but are not just normal Python source files.

## Required Simulator Binaries

### City map

- Path:
  - `CityEnviron/WindowsNoEditor/CityEnviron.exe`
- Used by:
  - A* planning
  - city DRL training
  - city evaluation
  - map scanning
  - annotation verification

### Dense obstacle map

- Path:
  - `SimpleAvoid/UE4 env output/WindowsNoEditor/SimpleAvoid.exe`
- Used by:
  - dense-map DRL pretraining stages

## Required Runtime Config

### AirSim global settings

- Path:
  - `%USERPROFILE%\\Documents\\AirSim\\settings.json`
- Behavior:
  - overwritten from templates by launcher scripts
  - backed up into `logs/settings_backups/`

### AirSim template files in repo

- Paths:
  - `airsim_settings/settings_city_multirotor.json`
  - `airsim_settings/settings_dense_multirotor.json`
- Behavior:
  - treated as source-of-truth templates for launcher scripts

## Required Python Environment

- Conda env name:
  - `airsim_project`
- Seed file:
  - `environment.handoff.yml`
- Full pinned reference:
  - `requirements_full.txt`

## Model Artifacts

### Final handoff model

- Path:
  - `artifacts/models/stage4_380k.zip`

### Legacy comparison model

- Path:
  - `artifacts/models/stage3_260k.zip`

### Provenance and checksums

- Path:
  - `artifacts/models/MANIFEST.json`

## Generated Data That Is Useful To Keep

These are large/generated, but useful for handoff:

- `planning_foundation/data/manifests/city_environ_layers.json`
- `planning_foundation/data/derived/city_environ_height_composite.png`
- `astar_stack/maps/generated/city_depthscan_full_z40_res4.npz`
- `astar_stack/maps/generated/city_depthscan_full_z60_res4.npz`
- `astar_stack/maps/generated/city_depthscan_full_z80_res4.npz`
- `astar_stack/maps/generated/city_depthscan_full_z100_res4.npz`

## Optional But Helpful

- `logs/astar_runs/`
  - useful for validated metrics and example trajectories
- `logs/model_comparison/`
  - useful for historical DRL comparison reports
- `planning_foundation/data/annotations/`
  - important once semantic annotation work begins
