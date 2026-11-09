# City Demo Runbook (Latest Model)

## 1) Latest model + config (as of 2026-03-16)

- **Model (locked)**
  - `E:\AUTMS\UAV_Navigation_DRL_AirSim\saved_models\city_ckpt_best_530000_steps_20260314_2156.zip`

- **Training config (current)**
  - `E:\AUTMS\UAV_Navigation_DRL_AirSim\configs\config_City_Multirotor_2D_nocnn_resume_from_150k_origlike_h110.ini`

- **Key params (demo relevant)**
  - `env_name = City`
  - `dynamic_name = Multirotor`
  - `perception = depth`
  - `policy_name = No_CNN`
  - `algo = SAC`
  - `city_start_z = 90`
  - `city_goal_z = 90`
  - `hold_altitude_z = 90`
  - `city_random_route = True`
  - `city_sampling_mode = radial`
  - `accept_radius = 6`
  - `city_max_episode_steps = 1600`
  - `action_scale_xy = 0.8`
  - `action_noise_sigma = 0.015`

---

## 2) Demo goal: fixed start + fixed goal (one mission)

**We do not change code.** We only use a dedicated demo config file so training config stays untouched.

### 2.1 Create a demo config file (copy and edit)

Copy the training config to a demo config file:

```powershell
Copy-Item \
  E:\AUTMS\UAV_Navigation_DRL_AirSim\configs\config_City_Multirotor_2D_nocnn_resume_from_150k_origlike_h110.ini \
  E:\AUTMS\UAV_Navigation_DRL_AirSim\configs\config_City_Demo_FixedGoal.ini
```

Edit the demo config **only** (do not touch training config). In the demo config, set start/goal to fixed values (min = max) and keep `city_random_route=True` so the reset logic uses them.

Example (put in `[environment]`):

```
city_start_x_min = 40
city_start_x_max = 40
city_start_y_min = -30
city_start_y_max = -30

city_goal_x_min = 180
city_goal_x_max = 180
city_goal_y_min = -220
city_goal_y_max = -220

# keep these:
city_random_route = True
city_sampling_mode = radial
```

This forces a single mission: fixed start and fixed goal.

---

## 3) Takeoff from ground + climb to 90m (demo only)

If you want a visible takeoff (start on ground) but still fly at 90m:

In the demo config set:

```
city_start_z = 0.5
reset_min_z = 0.5
hold_altitude_z = 90
```

Effect:
- Drone spawns on ground (0.5m)
- Reset takes off and climbs to 90m

No code change required.

---

## 4) Landing at goal (feasible, but not automatic yet)

### What is possible without code changes
- After the episode finishes (success), manually run a small AirSim command to descend/land.

Example (manual landing command after success):
```powershell
python -c "import airsim; c=airsim.MultirotorClient(); c.confirmConnection(); c.moveToZAsync(-2,1).join(); c.landAsync().join()"
```

### If you want automatic landing in the demo
This requires a small **code change** in evaluation logic (e.g. `thread_evaluation.py`) to call `landAsync()` after success. You asked not to change code now, so I have not done this.

---

## 5) Demo execution (UI + fixed mission)

### 5.1 Start City map
- Launch `CityEnviron.exe`
- Enter **Play** in UE (required for RPC)

### 5.2 Run demo evaluation with UI

We need an **eval path** folder structure so the evaluation UI can load model + config.

Create a demo eval folder:

```
E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\City\DEMO_FIXED\
  config\config.ini
  models\model_sb3.zip
```

Commands:
```powershell
mkdir E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\City\DEMO_FIXED\config
mkdir E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\City\DEMO_FIXED\models

copy E:\AUTMS\UAV_Navigation_DRL_AirSim\configs\config_City_Demo_FixedGoal.ini \
  E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\City\DEMO_FIXED\config\config.ini

copy E:\AUTMS\UAV_Navigation_DRL_AirSim\saved_models\city_ckpt_best_530000_steps_20260314_2156.zip \
  E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\City\DEMO_FIXED\models\model_sb3.zip
```

Run evaluation UI:
```powershell
cd /d E:\AUTMS\UAV_Navigation_DRL_AirSim
E:\anaconda\envs\airsim_drl\python.exe scripts\start_evaluate_with_plot.py -model_path logs\City\DEMO_FIXED -eval_eps 1
```

This will show the PyQt UI and fly a **single fixed mission**.

---

## 6) Frontend integration pointers

For a frontend demo, you can capture:
- **Trajectory**: evaluation saves `traj_eval.npy` in the eval folder
- **Actions**: `action_eval.npy`
- **State**: `state_eval.npy`

These files are created under:
```
logs\City\DEMO_FIXED\eval_1_City_Multirotor\
```

You can visualize them in your frontend or convert to JSON.

---

## 7) Dependencies checklist

- **Conda env:** `airsim_drl` (Python 3.8)
- **AirSim client:** `airsim==1.8.1`
- **Gym:** `gym==0.21.0`
- **SB3:** `stable_baselines3` (editable install)
- **UE map:** `CityEnviron.exe`
- **Settings:** `C:\Users\35128\Documents\AirSim\settings.json`
  - `SimMode: Multirotor`
  - `ViewMode: FlyWithMe`
  - `ApiServerPort: 41451`

---

## 8) Quick troubleshooting

- **UI opens but no motion**: AirSim not in Play or RPC not ready.
- **simGetImages bad cast**: restart CityEnviron + Play, then retry.
- **Goal appears wrong**: check demo config has fixed min=max.

---

If you want me to provide a one-click PowerShell launcher for demo mode, tell me.
