# Smoke Test

Updated: 2026-03-14

## Goal

A new agent should be able to verify the environment in about 5 to 10 minutes.

## 1. Python Environment

```powershell
conda run -n airsim_project python --version
```

Expected:

- Python `3.8.20`

## 2. Final Model Artifacts

```powershell
Get-ChildItem .\artifacts\models
```

Expected:

- `stage4_380k.zip`
- `stage3_260k.zip`
- `MANIFEST.json`

## 3. City DRL Smoketest

```powershell
powershell -ExecutionPolicy Bypass -File .\run_smoketest.ps1
```

Expected:

- starts `CityEnviron` if needed
- loads `artifacts/models/stage4_380k.zip`
- prints `smoketest_done`

## 4. A* Short Route Test

```powershell
powershell -ExecutionPolicy Bypass -File .\run_astar_pipeline.ps1 `
  -StartX 288 -StartY 136 -GoalX 260 -GoalY 120
```

Expected:

- simulator connects
- route executes
- takeoff and landing are performed
- a new folder appears under `logs/astar_runs/`

## 5. Annotation UI Opens

```powershell
powershell -ExecutionPolicy Bypass -File .\run_city_annotation.ps1 `
  -Altitude 80 `
  -RasterStyle height_composite
```

Expected:

- a matplotlib window opens
- preset selector works with keyboard `p`

## 6. Optional DRL Visual Eval

```powershell
powershell -ExecutionPolicy Bypass -File .\run_visual_eval.ps1 `
  -EvalPath logs/SimpleAvoid/2026_03_05_18_24_Multirotor_No_CNN_SAC `
  -ModelFile artifacts/models/stage4_380k.zip `
  -EvalEpisodes 2 `
  -AutoExit
```

Expected:

- CityEnviron opens if needed
- PyQt dashboard opens
- evaluation episodes run and then close

## Failure Triage

If step 3 fails:

- check `model_sb3.zip` usage in the root legacy workflow
- check `PYTHONPATH=scripts`

If step 4 fails:

- confirm `CityEnviron.exe` exists
- confirm `%USERPROFILE%\\Documents\\AirSim\\settings.json` was written
- confirm RPC is reachable

If step 5 fails:

- confirm GUI windows are allowed on the machine
- confirm matplotlib backend is available
