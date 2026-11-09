# Project Handoff

Updated: 2026-03-14

## One-line Summary

This repo contains three parallel workstreams built around AirSim:

- DRL training for fixed-altitude UAV navigation
- A* fixed-altitude route planning and execution
- a planning foundation layer for future frontend + LLM mission generation

## What Is Working Today

- Best reproducible path: A* city navigation with fixed altitude, takeoff, route following, and landing
- DRL training pipeline: usable, but less stable than A*
- Shared planning contracts: usable for future frontend and LLM integration

## Canonical Deliverables

- Final DRL model:
  - `artifacts/models/stage4_380k.zip`
- Legacy DRL benchmark kept for comparison only:
  - `artifacts/models/stage3_260k.zip`
- Final model hashes and provenance:
  - `artifacts/models/MANIFEST.json`

## Directory Responsibilities

- `airsim_settings/`
  - AirSim template settings for dense map and city map
- `astar_stack/`
  - global planner, follower, local-policy hook, occupancy builders
- `drl_stack/`
  - organized DRL configs, scripts, and launch tools
- `planning_foundation/`
  - shared schemas, manifests, annotations, and helper tools
- `logs/`
  - historical run outputs, metrics, evaluation reports, and settings backups
- `CityEnviron/`
  - city simulator binary directory
- `SimpleAvoid/`
  - dense-obstacle simulator binary directory

## Main Entry Points

### DRL

- `run_train_stage.ps1`
  - run one curriculum stage, switch AirSim settings, restart simulator, wait RPC, launch training UI
- `run_curriculum_balanced.ps1`
  - chain dense pretraining and city fine-tuning stages
- `run_train_ui_200_250m.ps1`
  - direct city training launcher for the 200-250m setup
- `run_visual_eval.ps1`
  - visual DRL evaluation

### A*

- `run_astar_pipeline.ps1`
  - one-click city planning and execution
- `astar_stack/scripts/run_astar_pipeline.py`
  - main flight pipeline implementation
- `run_city_multilayer_scan.ps1`
  - build city occupancy slices at multiple altitudes
- `run_city_annotation.ps1`
  - launch click-based annotation UI

### Planning Foundation

- `planning_foundation/scripts/build_map_layer_manifest.py`
  - rebuild shared manifest from generated map assets
- `planning_foundation/scripts/build_height_composite.py`
  - build colorized multi-height obstacle raster
- `planning_foundation/scripts/annotate_map.py`
  - click-based semantic annotation editor
- `planning_foundation/scripts/validate_foundation_json.py`
  - validate JSON payloads and annotation files

## Implementation Notes

### DRL Track

- RL algorithm: SAC via Stable-Baselines3 fork
- training env: AirSim + `gym_env`
- runtime behavior is adjusted by `drl_stack/scripts/utils/runtime_overrides.py`
- implemented runtime features include:
  - fixed altitude override
  - constant altitude lock
  - max episode steps override
  - guarded goal sampling by distance / LOS / collision probe
- curriculum training switches between:
  - dense obstacle map (`SimpleAvoid.exe`)
  - city map (`CityEnviron.exe`)

### A* Track

- map source of truth is the depth-scan occupancy slice workflow
- planner is 2D A* on a fixed-altitude slice
- executor adds:
  - path densification
  - adaptive speed
  - obstacle inflation
  - anti-stuck replanning
  - goal braking
  - strict constant-altitude lock
  - takeoff and landing flow
- current validated city route altitude is `80m`

### Planning Foundation Track

- coordinate frame contract is defined in:
  - `planning_foundation/contracts/coordinate_contract.v1.json`
- city layer manifest is:
  - `planning_foundation/data/manifests/city_environ_layers.json`
- current collected city slices:
  - `40m`
  - `60m`
  - `80m`
  - `100m`
- height composite raster:
  - `planning_foundation/data/derived/city_environ_height_composite.png`
- annotation guide:
  - `planning_foundation/ANNOTATION_GUIDE.md`

## Required Environment

- OS:
  - Windows
- Python environment:
  - conda env name `airsim_project`
- package list:
  - `requirements_full.txt`
- simulator binaries:
  - `CityEnviron/WindowsNoEditor/CityEnviron.exe`
  - `SimpleAvoid/UE4 env output/WindowsNoEditor/SimpleAvoid.exe`
- AirSim runtime config target:
  - `%USERPROFILE%\\Documents\\AirSim\\settings.json`

## Important Python Dependencies

- `airsim`
- `gym_env`
- `stable_baselines3`
- `torch`
- `PyQt5`
- `pyqtgraph`
- `numpy`
- `matplotlib`
- `opencv-python`
- `opencv-contrib-python`
- `pandas`
- `wandb`

See `requirements_full.txt` for exact pinned versions and editable installs.

## Files Other Agents Should Read First

1. `CONTEXT_HANDOFF.md`
2. `PROJECT_HANDOFF.md`
3. `RUNBOOK.md`
4. `KNOWN_ISSUES.md`
5. `EXTERNAL_ASSETS.md`
6. `SMOKE_TEST.md`
7. `astar_stack/README_ASTAR.md`
8. `planning_foundation/README_FOUNDATION.md`
9. `drl_stack/README_DRL.md`
10. `run_astar_pipeline.ps1`
11. `run_train_stage.ps1`

## Important Operational Notes

- `ClockSpeed` is currently real-time (`1`) in both AirSim template files.
- City mesh extraction via `simGetMeshPositionVertexBuffers` is not safe in the current setup.
- Collision-only occupancy probing is unreliable on the city map; use depth-scan slices instead.
- Root-level legacy scripts still exist for backward compatibility.
- The organized copies under `drl_stack/` are the cleaner place to extend DRL work.
- Stable model references should point to `artifacts/models/`, not historical checkpoint zips inside `logs/`.

## Suggested Next Tasks

1. Finish semantic annotation of buildings, launch points, and landing points.
2. Build a frontend that reads `city_environ_layers.json` and emits `mission_request`.
3. Add a planner-service boundary so an LLM proposes mission intent, not low-level control.
4. If DRL continues, prefer hybrid planning plus learned local policy over pure end-to-end city avoidance.
