# SimpleAvoid Showcase 集成说明

本文档专门说明如何把 `SimpleAvoid` 作为一个次要、小型、稳定的 RL 成果展示入口接入前端。

## 1. 集成目标

`SimpleAvoid Showcase` 不承担城市主任务展示，它的定位是：

- 展示强化学习的初步收敛成果
- 展示一次清晰的避障与自主导航过程
- 作为 `RL` 能力的轻量入口

建议在前端中作为：

- `RL Showcase`
- `SimpleAvoid Demo`
- `Avoidance Demo`

中的一种命名出现。

## 2. 已确认的现成资产

### 2.1 地图环境

- [SimpleAvoid.exe](E:/AUTMS/UAV_Navigation_DRL_AirSim/third_party_envs/SimpleAvoid/UE4%20env%20output/WindowsNoEditor/SimpleAvoid.exe)

### 2.2 推荐 run 目录

- [2026_02_23_22_02_Multirotor_No_CNN_SAC](E:/AUTMS/UAV_Navigation_DRL_AirSim/logs/SimpleAvoid/2026_02_23_22_02_Multirotor_No_CNN_SAC)

这个 run 目录中已经完整包含：

- [config.ini](E:/AUTMS/UAV_Navigation_DRL_AirSim/logs/SimpleAvoid/2026_02_23_22_02_Multirotor_No_CNN_SAC/config/config.ini)
- [model_sb3.zip](E:/AUTMS/UAV_Navigation_DRL_AirSim/logs/SimpleAvoid/2026_02_23_22_02_Multirotor_No_CNN_SAC/models/model_sb3.zip)
- 多个 checkpoint

### 2.3 共享打包模型

- [model_sb3.zip](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/model_sb3.zip)
- [train_config.ini](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/train_config.ini)
- [README_RUN.txt](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/README_RUN.txt)

### 2.4 结果摘要

- [eval_30eps.json](E:/AUTMS/UAV_Navigation_DRL_AirSim/artifacts/models/simpleavoid_nocnn_origcfg_150k_20260224/eval_30eps.json)

已确认的核心指标：

- `episodes = 30`
- `success_rate = 0.8`
- `crash_rate = 0.2`
- `timeout_rate = 0.0`

## 3. 现成启动方式

## 3.1 最小验证

参考：

- [README_RUN.txt](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/README_RUN.txt)

这是“能跑一小段”的最低配验证方式，适合确认模型可用，但不适合做完整展示界面。

## 3.2 推荐展示方式

推荐直接复用现有可视化评估脚本：

- [start_evaluate_with_plot.py](E:/AUTMS/UAV_Navigation_DRL_AirSim/scripts/start_evaluate_with_plot.py)

它要求：

- `-model_path`
- `-eval_eps`

推荐启动命令：

```powershell
python scripts/start_evaluate_with_plot.py `
  -model_path "E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\SimpleAvoid\2026_02_23_22_02_Multirotor_No_CNN_SAC" `
  -eval_eps 1
```

说明：

- 会自动读取：
  - `config/config.ini`
  - `models/model_sb3.zip`
- 会打开 `PyQt` 可视化窗口
- 会在评估过程中显示动作、状态、奖励、轨迹

## 3.3 一个需要记住的小坑

[README_RUN.txt](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/README_RUN.txt) 里的可视化说明是旧口径，写成直接运行：

```powershell
python scripts/start_evaluate_with_plot.py
```

但当前脚本已经要求参数。以后前端若要包装启动按钮，应以脚本实际参数为准，而不是以旧说明为准。

## 4. PyQt 中现成可展示的内容

由以下文件支撑：

- [ui_train.py](E:/AUTMS/UAV_Navigation_DRL_AirSim/scripts/utils/ui_train.py)
- [thread_evaluation.py](E:/AUTMS/UAV_Navigation_DRL_AirSim/scripts/utils/thread_evaluation.py)

已确认会显示：

- 动作曲线：`v_xy / v_z / yaw_rate`
- 状态曲线：`distance_xy / distance_z / relative yaw`
- 姿态曲线
- 奖励曲线
- 轨迹图

`SimpleAvoid` 还带有专用背景图：

- [simple_world_light.png](E:/AUTMS/UAV_Navigation_DRL_AirSim/resources/env_maps/simple_world_light.png)

## 5. 前端中的推荐形态

建议只做一个小型入口，不做成主页面。

推荐布局：

- 主控页右侧策略区中的一张小卡
- 或主控页中的一个 secondary demo tile

卡片内容建议：

- 标题：`SimpleAvoid Showcase`
- 模型：`No_CNN SAC 150k`
- 感知：`Depth`
- 结果基线：`success_rate 0.8`
- 按钮：
  - `打开地图`
  - `启动展示`
  - `打开 PyQt`

## 6. 前端要展示的技术信息

前端可以显示以下结构化信息：

```json
{
  "env": "SimpleAvoid",
  "algo": "SAC",
  "policy": "No_CNN",
  "perception": "depth",
  "navigation_mode": "2D",
  "model_tag": "simpleavoid_nocnn_150k",
  "summary": {
    "episodes": 30,
    "success_rate": 0.8,
    "crash_rate": 0.2,
    "timeout_rate": 0.0
  }
}
```

## 7. 与主控页的关系

`SimpleAvoid Showcase` 在主控页里应满足：

- 可见
- 易点开
- 明确说明它是 RL 成果展示

但不应：

- 抢走 `LLM` 主交互区
- 取代城市主展示
- 与 `A* Live` 同级竞争主视觉

## 8. 推荐口径

建议对外这样描述：

> `SimpleAvoid Showcase` 用于展示强化学习模型在障碍环境中的初步收敛效果，重点体现无人机基于深度感知实现避障和自主导航的能力。它作为 RL 的轻量成果入口，和城市主展示中的 A* 稳定规划形成互补。

## 9. 当前不需要做的事

- 不需要修改训练代码
- 不需要重训模型
- 不需要修改 `SimpleAvoid` 环境逻辑
- 不需要把浏览器做成完整替代 `PyQt`

当前只需要：

- 在前端把这个入口设计出来
- 明确它依赖哪些现有资产
- 给后续启动逻辑留出按钮和状态卡

## 10. 后续可选增强

后续如果想把它做得更完整，可以增加：

- 浏览器里的简化轨迹回放
- 运行前后截图
- 结构化 episode 摘要
- 和城市 RL 的对比卡

但这些都不是第一阶段必需项。
