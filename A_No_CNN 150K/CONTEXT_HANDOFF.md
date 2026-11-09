# Context Handoff

Updated: 2026-03-14

## Project Scope

This repo currently has two main tracks:

- DRL training track: AirSim + SAC curriculum training across two maps.
- A* planning track: fixed-altitude city navigation using occupancy slices plus global planning.

A third layer now exists for future integration work:

- Planning foundation track: shared contracts for coordinates, map layers, annotations, and mission payloads.

The more stable and reproducible path today is the A* track. The DRL track has substantial engineering work but is still less reliable on long urban routes.

## Directory Guide

- `airsim_settings/`
  - AirSim template configs for map switching.
  - `settings_city_multirotor.json`: city profile, currently `ClockSpeed=1`.
  - `settings_dense_multirotor.json`: dense-obstacle profile, currently `ClockSpeed=1`.

- `astar_stack/`
  - Main A* planning code.
  - `core/`: `GridMap` and A* planner.
  - `controllers/`: path follower.
  - `local_policy/`: local policy hook, including rule-based and model stub.
  - `scripts/build_occupancy_grid.py`: collision/LOS based occupancy builder.
  - `scripts/build_occupancy_grid_depthscan.py`: depth-camera slice builder.
  - `scripts/run_astar_pipeline.py`: end-to-end planner and flight executor.
  - `maps/generated/`: generated occupancy grids and previews.

- `drl_stack/`
  - Organized DRL workspace copy.
  - `configs/`: curriculum and evaluation `.ini` files.
  - `scripts/`: training, evaluation, resume, settings switching, waiting for RPC.
  - `tools/`: PowerShell entrypoints.
  - This is an organized copy; root-level legacy scripts still exist and still work.

- `scripts/`
  - Root/original script directory.
  - Root PowerShell launchers still depend on this directory.

- `artifacts/models/`
  - Local archive of curated DRL checkpoints.
  - `stage4_380k.zip` is the canonical final model for handoff/evaluation.
  - `stage3_260k.zip` is retained only as a legacy comparison baseline.
  - `MANIFEST.json` records source paths and sha256 hashes.

- `planning_foundation/`
  - Shared contracts for future frontend + planner + LLM integration.
  - `contracts/`: coordinate and frame contract.
  - `profiles/`: map scan profile defaults.
  - `schemas/`: JSON contracts for maps, annotations, and missions.
  - `data/`: actual manifest and seed annotation files.
  - `scripts/`: helper tools for emitting scan commands, building manifests, and validating payloads.

- `logs/`
  - A* run logs, DRL training logs, and AirSim settings backups.
  - Intermediate DRL checkpoint zips have been pruned; keep using `artifacts/models/` for stable model references.

- `CityEnviron/` and `SimpleAvoid/`
  - UE/AirSim simulator binaries.

## Implemented Functionality

### DRL Track

- Two-map curriculum training flow is implemented.
  - Single-stage launcher: [run_train_stage.ps1](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/run_train_stage.ps1)
  - Four-stage curriculum launcher: [run_curriculum_balanced.ps1](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/run_curriculum_balanced.ps1)

- AirSim settings switching is implemented.
  - Training stage launchers overwrite `Documents/AirSim/settings.json` from a template.
  - Every switch creates a backup under `logs/settings_backups/`.

- Resume flow is implemented.
  - `find_latest_checkpoint.py` selects the latest checkpoint from a run directory.
  - `build_resume_config.py` creates the next stage runtime `.ini`.

- Runtime training overrides are implemented in [runtime_overrides.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/drl_stack/scripts/utils/runtime_overrides.py).
  - Fixed-altitude override.
  - Constant-altitude lock.
  - Goal sampling guard.

- Goal sampling guard can:
  - enforce distance ranges,
  - enforce line-of-sight probabilistically,
  - probe candidate goals for collision,
  - expand XY workspace when needed.

### A* Track

- Fixed-altitude occupancy map generation is implemented.
  - Collision/LOS builder: [build_occupancy_grid.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/scripts/build_occupancy_grid.py)
  - Depth-scan builder: [build_occupancy_grid_depthscan.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/scripts/build_occupancy_grid_depthscan.py)

- End-to-end A* flight is implemented in [run_astar_pipeline.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/scripts/run_astar_pipeline.py).
  - Occupancy loading/building.
  - Global A* planning.
  - Path densification.
  - Velocity-based path following.
  - Strict constant-altitude cruise.
  - Adaptive speed reduction.
  - Goal-region braking.
  - Anti-stuck replanning.
  - Run logging to CSV and JSON.

- Strict constant-altitude cruise is active in the A* flow.
  - Altitude target remains fixed through the route.
  - Control uses direct altitude clamp plus vertical velocity correction.
  - Current city default is `z=80m`.

- Terminal behavior has been improved.
  - Default yaw mode is `hold` to avoid spinning.
  - Speed reduces near obstacles and near the goal.
  - Goal braking reduces overshoot and large late corrections.

### Planning Foundation Track

- Shared contract scaffolding is implemented under [planning_foundation/](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation).
  - coordinate contract: [coordinate_contract.v1.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/contracts/coordinate_contract.v1.json)
  - annotation conventions: [ANNOTATION_GUIDE.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/ANNOTATION_GUIDE.md)
  - scan profile: [city_environ_scan_profile.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/profiles/city_environ_scan_profile.json)
  - map manifest builder: [build_map_layer_manifest.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/scripts/build_map_layer_manifest.py)
  - height composite builder: [build_height_composite.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/scripts/build_height_composite.py)
  - depth-scan command emitter: [emit_depthscan_commands.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/scripts/emit_depthscan_commands.py)
  - JSON payload validator: [validate_foundation_json.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/scripts/validate_foundation_json.py)
  - interactive annotation UI: [annotate_map.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/scripts/annotate_map.py)
  - annotation launcher: [run_city_annotation.ps1](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/run_city_annotation.ps1)

- The first shared city manifest now has a place to record:
  - multi-altitude occupancy slices,
  - future bird-view rasters,
  - future semantic layers,
  - seed site annotations.

## Current Default Settings

### DRL Curriculum

- `train_config_dense_s1.ini`
  - Dense map pretraining.
  - Fixed altitude `5m`.
  - Goal range `80-100m`.
  - `max_episode_steps_override=500`.

- `train_config_dense_s2.ini`
  - Dense map stage 2.
  - Fixed altitude `5m`.
  - Goal range `120-180m`.
  - `max_episode_steps_override=1600`.

- `train_config_city_s1.ini`
  - City fine-tune stage 1.
  - Fixed altitude `80m`.
  - Goal range `120-200m`.

- `train_config_city_s2.ini`
  - City fine-tune stage 2.
  - Fixed altitude `80m`.
  - Goal range `200-250m`.

### A* Launcher

- Main launcher: [run_astar_pipeline.ps1](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/run_astar_pipeline.ps1)
- Current default behavior:
  - switch to city AirSim template,
  - start `CityEnviron.exe` if needed,
  - wait for AirSim RPC,
  - run `run_astar_pipeline.py`,
  - enable strict altitude lock,
  - enable yaw hold,
  - enable adaptive speed,
  - enable goal braking.

## Validated Artifacts and Runs

- Recommended full-city occupancy grid:
  - [city_depthscan_full_z80_res4.npz](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/maps/generated/city_depthscan_full_z80_res4.npz)
  - [city_depthscan_full_z80_res4.meta.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/maps/generated/city_depthscan_full_z80_res4.meta.json)
  - `occupied_ratio_final=0.1816`

- Shared planning manifest:
  - [city_environ_layers.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/data/manifests/city_environ_layers.json)
  - available altitude slices: `40m`, `60m`, `80m`, `100m`
  - all expected profile layers are now collected
  - occupancy preview rasters are also exposed for frontend consumption via `raster_layers`
  - the derived height composite raster is also registered in `raster_layers`

- Recommended fast demo grid:
  - [city_depthscan_demo_z80_res4.npz](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/maps/generated/city_depthscan_demo_z80_res4.npz)
  - [city_depthscan_demo_z80_res4.meta.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/maps/generated/city_depthscan_demo_z80_res4.meta.json)
  - `occupied_ratio_final=0.2531`

- Validated 500m-class A* run:
  - [20260306_194243](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/logs/astar_runs/20260306_194243)
  - `planned_length_m=505.56`
  - `success=True`
  - `final_distance_to_goal_m=4.34`
  - `max_altitude_error_m=0.259`

- Validated short recording test:
  - [20260306_193733](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/logs/astar_runs/20260306_193733)
  - `success=True`
  - terminal speed reduced to about `1 m/s`

- Archived DRL models:
  - [stage3_260k.zip](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/artifacts/models/stage3_260k.zip)
  - [stage4_380k.zip](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/artifacts/models/stage4_380k.zip)
  - [MANIFEST.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/artifacts/models/MANIFEST.json)
  - use `stage4_380k.zip` as the default final model in any new workflow

## Known Issues and Important Notes

- Do not rely on `build_occupancy_grid.py` on the current city map.
  - Collision/LOS probing often produces `occupied_ratio=0`.
  - An empty grid causes through-building paths.

- Do not call `simGetMeshPositionVertexBuffers`.
  - It crashes `CityEnviron` in the current setup with a UE array out-of-bounds assertion.

- `ClockSpeed` is currently set to `1`.
  - This was done to make recording easier.
  - Training and testing will both run at real time unless changed back.

- The A* track is 2D fixed-altitude planning, not 3D planning.
  - Current logic assumes a horizontal slice at `z=80m`.
  - Variable-altitude obstacle avoidance would require a different map and control design.

- DRL and A* are not integrated into one framework.
  - `drl_stack` and `astar_stack` are parallel workstreams.
  - A hybrid planner + learned local policy is a likely next step, but not yet implemented.

- Root scripts and `drl_stack/` scripts overlap.
  - This is intentional for backward compatibility.
  - Any new agent should confirm whether it is modifying the root workflow or the organized copy.

## Suggested Next Work

- First priority:
  - add building polygons / heights and verified launch-landing annotations into `planning_foundation/data/annotations/`.

- Second priority:
  - make frontend read the shared map manifest and emit `mission_request` payloads instead of calling planner code directly.

- Third priority:
  - wire semantic annotation editing into a lightweight map UI instead of manual CLI-only entry.

- Fourth priority:
  - if DRL continues, consider a hybrid design: A* global plan plus learned local policy, instead of pure end-to-end urban avoidance.

## Recommended Reading Order

1. [CONTEXT_HANDOFF.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/CONTEXT_HANDOFF.md)
2. [PROJECT_HANDOFF.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/PROJECT_HANDOFF.md)
3. [RUNBOOK.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/RUNBOOK.md)
4. [KNOWN_ISSUES.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/KNOWN_ISSUES.md)
5. [EXTERNAL_ASSETS.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/EXTERNAL_ASSETS.md)
6. [SMOKE_TEST.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/SMOKE_TEST.md)
7. [astar_stack/README_ASTAR.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/README_ASTAR.md)
8. [run_astar_pipeline.ps1](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/run_astar_pipeline.ps1)
9. [run_astar_pipeline.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/scripts/run_astar_pipeline.py)
10. [build_occupancy_grid_depthscan.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/astar_stack/scripts/build_occupancy_grid_depthscan.py)
11. [planning_foundation/README_FOUNDATION.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/README_FOUNDATION.md)
12. [planning_foundation/data/manifests/city_environ_layers.json](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/planning_foundation/data/manifests/city_environ_layers.json)
13. [README_DRL.md](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/drl_stack/README_DRL.md)
14. [runtime_overrides.py](C:/Users/zzz13/Desktop/simpleavoid_nocnn_150k/drl_stack/scripts/utils/runtime_overrides.py)
