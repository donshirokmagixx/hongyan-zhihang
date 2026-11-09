# A* Stack (City low-altitude planning at fixed 80m)

This module provides:

- automatic occupancy-grid sampling at fixed altitude
- global A* planning
- path following (Pure Pursuit + velocity control)
- strict constant-altitude cruise lock during path following
- local policy plugin hook for short-horizon intervention

## Layout

- `core/`: grid map + A* planner
- `controllers/`: path follower
- `local_policy/`: plugin interface and default rule policy
- `scripts/build_occupancy_grid.py`: build grid from AirSim probing
- `scripts/run_astar_pipeline.py`: end-to-end planning + execution
- `tests/test_astar_core.py`: planner unit tests

## Quick start

From repo root:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_astar_pipeline.ps1
```

It will:

1. switch AirSim settings to city profile
2. start `CityEnviron` if needed
3. wait RPC readiness
4. run A* pipeline (default fixed altitude 80m, strict constant-altitude lock enabled)

## Manual usage

Build grid:

```powershell
conda run -n airsim_project python astar_stack/scripts/build_occupancy_grid.py `
  --z 80 --resolution 2 --inflate 3 `
  --x-min -320 --x-max 320 --y-min -320 --y-max 320 `
  --output-npz astar_stack/maps/generated/city_z80_res2.npz
```

Depth-scan grid (recommended when collision/LOS sampling misses buildings):

```powershell
conda run -n airsim_project python astar_stack/scripts/build_occupancy_grid_depthscan.py `
  --z 80 --resolution 4 --inflate 3 `
  --x-min 40 --x-max 320 --y-min 0 --y-max 240 `
  --scan-step 16 --yaw-step-deg 45 `
  --output-npz astar_stack/maps/generated/city_depthscan_z80_res4.npz
```

Run pipeline:

```powershell
conda run -n airsim_project python astar_stack/scripts/run_astar_pipeline.py `
  --z 80 --reuse-grid --grid-path astar_stack/maps/generated/city_z80_res2.npz `
  --strict-altitude-lock --altitude-lock-mode clamp `
  --altitude-tolerance 0.05 --altitude-vz-kp 4.0 --altitude-vz-max 3.0 `
  --adaptive-speed --min-speed-mps 1.8 --path-densify-step-m 6.0
```

## Local learning hook

`local_policy/base.py` defines the plugin interface.

- current default: `RuleBasedLocalPolicy`
- current runtime default in `run_astar_pipeline.py`: `none`
- placeholder for future model: `ModelLocalPolicyAdapter`

You can change mode via:

- `--local-policy rule`
- `--local-policy model_stub`
- `--local-policy none`

## Outputs

Each run writes into `logs/astar_runs/<timestamp>/`:

- `planned_path.csv`
- `trajectory.csv`
- `metrics.json`

## Troubleshooting

- If grid building or pipeline throws `occupied_ratio=0`, the current map/profile is not exposing usable obstacle occupancy to the sampler.
- In this case, A* cannot avoid buildings reliably and may generate through-building paths.
- Keep `--allow-empty-occupancy` / `--allow-empty-grid` disabled for normal runs; only use them for debugging.
