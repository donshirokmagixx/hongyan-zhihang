使用说明（SimpleAvoid No_CNN 150k 模型）

1) 必要文件：
- artifacts/models/stage4_380k.zip  (默认最终模型)
- train_config.ini (训练配置)

2) 运行前提：
- Python 3.8
- AirSim PythonClient 1.8.1
- gym==0.21.0
- msgpack-rpc-python==0.4.1 + msgpack==0.5.6 + tornado==4.5.3
- 项目代码与本仓库一致（gym_env 与脚本）
- 已能启动 SimpleAvoid UE4 地图并 RPC 连接正常

3) 简单验证（不训练，仅跑一小段）：
在仓库根目录执行：
python - <<'PY'
import gym, gym_env
from configparser import ConfigParser
from stable_baselines3 import SAC

cfg = ConfigParser()
cfg.read('train_config.ini')

# 创建环境
env = gym.make('airsim-env-v0')
env.set_config(cfg)

# 加载模型
model = SAC.load('artifacts/models/stage4_380k.zip', env=env, device='cpu')

obs = env.reset()
for _ in range(200):
    action, _ = model.predict(obs, deterministic=True)
    obs, reward, done, info = env.step(action)
    if done:
        obs = env.reset()
print('done')
PY

4) 如需可视化训练UI（仅展示曲线，依赖 PyQt）：
python scripts/start_evaluate_with_plot.py
(该脚本内部路径可能需要调整)

5) 当前目录已提供一键脚本（PowerShell）：
- run_smoketest.ps1
  - 自动启动 CityEnviron（若未启动）
  - 自动设置 `PYTHONPATH=.\scripts` 与 `KMP_DUPLICATE_LIB_OK=TRUE`
  - 在 `airsim_project` conda 环境中执行 200 步模型推理
- run_visual_eval.ps1
  - 自动启动 CityEnviron（若未启动）
  - 自动设置运行环境变量
  - 在 `airsim_project` conda 环境中执行 `scripts/start_evaluate_with_plot.py`

6) 训练时固定高度覆盖（仅运行时，不改 gym_env 源码）：
- 在 `train_config.ini` 的 `[training_runtime]` 段可配置：
  - `enable_fixed_altitude_override = true`
  - `fixed_altitude_m = 40.0`
  - `apply_env_name = SimpleAvoid`
  - `workspace_z_lower_bound_m = 0.0`
  - `workspace_z_upper_margin_m = 20.0`
  - `enable_constant_altitude_lock = true`
  - `altitude_correction_tolerance_m = 0.15`
  - `altitude_correction_speed_mps = 2.0`
- 生效条件：
  - `options.env_name == apply_env_name`
  - `options.dynamic_name == Multirotor`
  - `options.navigation_3d == False`
- 生效结果：
  - 起飞固定高度覆盖为 `fixed_altitude_m`
  - 目标高度同步为 `fixed_altitude_m`
  - 训练运行中持续锁定高度（`reset` + 每步动作后按阈值纠偏）
  - 状态/奖励/终止判断里的 z 统一按固定高度处理（不参与训练目标）
  - `work_space_z` 下界可按 `workspace_z_lower_bound_m` 覆盖（避免 reset 早期高度抖动导致立即越界）
  - `work_space_z` 上界至少提升到 `fixed_altitude_m + workspace_z_upper_margin_m`

7) 训练目标点随机采样合规约束（建议在改地图后开启）：
- 在 `train_config.ini` 的 `[goal_sampling]` 段可配置：
  - `enable_goal_sampling_guard = true`
  - `min_goal_distance_m / max_goal_distance_m`：目标点距离范围（当前 45~85m）
  - `goal_sampling_max_attempts`：单次 reset 目标采样最大重试次数
  - `goal_candidate_xy_margin_m`：距离边界安全余量
  - `require_line_of_sight = true`：起点到目标点需要视线可达
  - `require_collision_free_probe = true`：目标点需要碰撞探测通过
- 训练时会在 reset 采样目标点，失败会重试；超过最大重试将回退到原始策略并打印日志。

8) 目标点审计脚本（改地图后建议先跑）：
- 命令：
  - `conda run -n airsim_project python scripts/audit_goal_sampling.py --config train_config.ini --episodes 200`
- 输出：
  - 目标点碰撞拒绝次数、视线拒绝次数、距离分布（min/p50/p90/max/mean）
- 经验建议：
  - 低空经济场景训练可先用 45~85m（收敛和算力更平衡），稳定后再逐步扩到更远距离。

9) 关于训练时间流速（ClockSpeed）：
- 本项目当前不会自动读写 `C:\Users\zzz13\Documents\AirSim\settings.json`。
- AirSim 时间流速按你本机全局配置生效（当前若为 `ClockSpeed=20` 则保持不变）。
