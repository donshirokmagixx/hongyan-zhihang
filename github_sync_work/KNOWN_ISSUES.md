# Known Issues

Updated: 2026-03-14

## City Mesh Extraction Crash

- Calling `simGetMeshPositionVertexBuffers` on the current city map can crash `CityEnviron`.
- Do not use mesh extraction as a data source in the current setup.

## City Collision-Only Occupancy Is Unreliable

- `build_occupancy_grid.py` can report effectively empty occupancy on the city map.
- This leads to through-building routes.
- Use depth-scan slices instead.

## A* Is 2D Fixed-Altitude Planning

- Current A* planning is not 3D.
- It assumes a single horizontal slice and fixed cruise altitude.
- Current validated city default is `80m`.

## DRL Is Less Stable Than A*

- DRL training/evaluation works, but long urban navigation is still less reproducible than A*.
- Treat DRL as an experimental branch rather than the most production-ready path.

## AirSim Settings Are Overwritten By Launchers

- `run_train_stage.ps1`, `run_astar_pipeline.ps1`, and `run_city_multilayer_scan.ps1` overwrite `%USERPROFILE%\\Documents\\AirSim\\settings.json`.
- They do back up settings under `logs/settings_backups/`, but new agents should know this before running scripts.

## Windows-Centric Assumptions

- The repo assumes Windows PowerShell, Windows paths, and local UE executables.
- Some scripts will not run unmodified on Linux/macOS.

## Duplicate Root vs Organized DRL Paths

- Root-level legacy scripts still exist.
- `drl_stack/` is the cleaner organized copy for DRL work.
- New changes should avoid drifting the two copies further apart.

## GUI Dependence

- Visual evaluation, PyQt dashboards, and annotation tooling require a desktop session.
- Headless shells will not show the selection or annotation windows.

## Clock Speed Is Currently Real-Time

- Current AirSim templates use `ClockSpeed=1`.
- This is intentional for recording and debugging, but it slows training compared with prior fast settings.
