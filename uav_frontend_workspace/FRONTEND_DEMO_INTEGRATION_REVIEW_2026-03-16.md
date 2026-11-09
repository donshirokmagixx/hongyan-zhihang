# 前端演示集成审核稿（2026-03-16）

本文档是对 [FRONTEND_CODEX_BRIEF.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_CODEX_BRIEF.md) 的演示集成补充。

这版补充主要确认三件事：

1. 前端只需要做好两种飞行方式的完整启动、状态反馈和结果展示模块
2. `A*` 与 `RL` 不强行合并为同一运行逻辑，而是作为两种可切换的执行模式
3. `SimpleAvoid` 的强化学习展示作为一个次要、小型、独立的演示入口

## 1. 当前确认的展示原则

### 1.1 主展示目标

前端的主目标不是训练，而是完整展示以下闭环：

- 用户自然语言输入任务
- `LLM / Agent` 解析任务
- 任务优先级规划
- 用户或系统选择飞行策略
- 启动对应的飞行方式
- 展示飞行过程窗口、地图、状态、日志和结果
- 由 `LLM` 输出任务完成情况总结

### 1.2 不再考虑训练进程共存

在最终技术展示中，不保留训练进程。

这意味着：

- 可以安全地启动 `CityEnviron`
- 可以安全地切换 AirSim settings
- 可以安全地启动 `A* live` 运行脚本
- 可以安全地打开 `PyQt` 评估窗或浏览器结果页

因此，之前关于“可能影响训练环境”的限制，在**演示时段**可以转化为：

- 不与训练并行
- 仅进入专用演示链路

## 2. 两种飞行方式的最终定位

### 2.1 A* 模式

适合场景：

- 已知城市地图
- 中高空固定高度层
- 需要更稳定、可解释、可复现的飞行展示

当前建议：

- 主城市演示优先使用 `A*`
- 当前已验证最稳的高度层仍按现有配置使用，不强行改高度
- 如果当前 A* 运行基于 `80m` 层，就继续按 `80m` 展示

前端上体现为：

- `A* Flight` 启动按钮
- `mission_request` / `planning_response` 展示
- 规划图层选择
- 实时飞行状态
- 执行结果报告

### 2.2 RL 模式

适合场景：

- 需要体现实时感知决策
- 需要展示避障和自主导航能力
- 需要体现学习型方法与传统规划的区别

当前建议：

- 不修改已有高度配置
- 城市场景如果已有稳定模型，就按现有城市高度运行
- `SimpleAvoid` 单独作为 RL 的次要演示入口

前端上体现为：

- `RL Flight` 启动按钮
- 执行状态卡
- 轻量仪表盘
- 曲线/回放入口
- 任务完成总结

### 2.3 两种方式的关系

对外表述建议：

- `A*` 负责稳定、可解释的全局执行展示
- `RL` 负责体现无人机的实时感知、自主避障和学习能力

不要表述成“谁替代谁”，而要表述成：

**根据任务环境和展示目标，选择更合适的飞行方式。**

## 3. 城市场景的主展示建议

### 3.1 主城市演示

主展示页中，城市任务默认走：

- `LLM 任务输入`
- `Priority Agent` 做优先级规划
- 选择 `A*`
- 打开 `CityEnviron` 外部窗口
- 执行一次完整的 `A* live` 飞行任务
- 前端展示计划、路径、状态和结果

对应的典型使用场景：

- 已知城市地图
- 中高空固定高度层
- 点位任务
- 巡检 / 调度 / 物流式任务

### 3.2 城市 RL 展示

如果已经有稳定的城市 RL 模型，也可以保留一个 `RL` 选项卡，但默认不作为主方案。

建议定位：

- 辅助展示
- 对比展示
- 体现“学习型自主导航潜力”

而不是：

- 现场唯一城市主飞行方式

## 4. SimpleAvoid 的次要小展示接口

`SimpleAvoid` 不作为主控页主模式，而是作为一个次级、小型、独立的 RL 展示入口。

### 4.1 展示定位

用于展示：

- 初步训练收敛效果
- 一次“漂亮”的避障 + 自主导航流程
- 强化学习最直观的能力成果

### 4.2 推荐的前端形态

前端中给它一个次要入口，例如：

- `RL Showcase`
- `SimpleAvoid Demo`
- `Avoidance Demo`

展示内容应简洁：

- 启动按钮
- 当前状态卡
- 轻量轨迹图
- 成功/碰撞/超时结果
- 可选打开 `PyQt`

不要把它做成和主城市演示同级的大页面。

### 4.3 当前可参考的文件

#### 基础模型与配置

- [model_sb3.zip](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/model_sb3.zip)
- [train_config.ini](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/train_config.ini)
- [README_RUN.txt](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/README_RUN.txt)

#### 已评估的收敛结果

- [eval_30eps.json](E:/AUTMS/UAV_Navigation_DRL_AirSim/artifacts/models/simpleavoid_nocnn_origcfg_150k_20260224/eval_30eps.json)
- [model_sb3.zip](E:/AUTMS/UAV_Navigation_DRL_AirSim/artifacts/models/simpleavoid_nocnn_origcfg_150k_20260224/model_sb3.zip)
- [train_config.ini](E:/AUTMS/UAV_Navigation_DRL_AirSim/artifacts/models/simpleavoid_nocnn_origcfg_150k_20260224/train_config.ini)

#### 另一份归档模型（项目整理版）

- [stage4_380k.zip](E:/AUTMS/A_No_CNN%20150K/artifacts/models/stage4_380k.zip)

### 4.4 当前可确认的信息

从 [train_config.ini](E:/AUTMS/UAV_Navigation_DRL_AirSim/share/simpleavoid_nocnn_150k/train_config.ini) 可以确认：

- 环境是 `SimpleAvoid`
- 2D 导航
- 深度感知
- `No_CNN` 策略

从 [eval_30eps.json](E:/AUTMS/UAV_Navigation_DRL_AirSim/artifacts/models/simpleavoid_nocnn_origcfg_150k_20260224/eval_30eps.json) 可以确认：

- `episodes = 30`
- `success_rate = 0.8`
- `crash_rate = 0.2`
- `timeout_rate = 0.0`

这已经足以支持一个“RL 小展示模块”。

## 5. 前端最终演示模式划分

建议前端在主控页中把执行方式拆成下面三种：

### 5.1 A* Live

定位：

- 主城市演示模式
- 已知城市地图
- 中高空固定高度层
- 稳定、可解释

启动后展示：

- `CityEnviron` 外部窗口
- 地图路径
- 任务计划
- 实时状态
- 执行结果
- `LLM` 结果总结

### 5.2 RL Live / RL Eval

定位：

- 主页面中的辅助模式
- 展示实时感知决策
- 展示自主避障

启动后展示：

- 外部飞行窗口
- 轻量状态监控
- 可选 `PyQt`
- 任务结果总结

### 5.3 SimpleAvoid Showcase

定位：

- 次要小展示接口
- 专门展示 RL 在障碍环境中的初步收敛效果
- 强调“一次漂亮的避障和自主导航”

展示内容：

- 一键启动
- 小型地图/轨迹占位
- 轻量状态卡
- 成功率说明
- 结果总结

## 6. 前端要展示的完整技术链条

这是当前确认后的最终链条，前端必须围绕它组织。

### 6.1 输入与理解层

```text
用户文本/语音输入
→ Interaction Agent
→ Planning Agent
→ Priority Agent
→ 结构化任务计划
```

前端应展示：

- 原始自然语言任务
- 任务拆解结果
- 优先级排序
- 原因说明

### 6.2 策略选择层

```text
结构化任务计划
→ 用户/系统选择飞行方式
→ A* / RL / SimpleAvoid Showcase
```

前端应展示：

- 当前选择的飞行方式
- 为什么选这个方式
- 当前适用场景提示

推荐文案：

- 已知城市地图、中高空固定高度层：优先 `A*`
- 需要实时感知和避障能力展示：优先 `RL`
- 需要展示初步训练收敛效果：`SimpleAvoid Showcase`

### 6.3 执行准备层

#### A* 模式

```text
任务计划
→ mission_request
→ planning_response
→ A* live 执行
```

前端应展示：

- `mission_request`
- `planning_response`
- 地图图层
- 起终点和路径

#### RL 模式

```text
任务计划
→ RL 任务配置
→ 模型执行
```

前端应展示：

- 当前模型
- 当前地图
- 当前固定高度
- 执行状态

### 6.4 运行展示层

```text
执行开始
→ 外部飞行窗口
→ 前端接收状态/日志/轨迹
→ 前端显示轻量仪表盘
```

前端应展示：

- 外部窗口状态
- 地图/轨迹
- 当前坐标
- 当前速度
- 当前偏航率
- 目标距离
- 避障事件
- 任务进度

### 6.5 结果总结层

```text
执行完成
→ 结构化结果
→ Report Agent
→ LLM 任务完成情况反馈
```

前端应展示两层：

#### 事实层

- 是否成功
- 耗时
- 到点情况
- 碰撞/超时情况
- 轨迹
- 执行指标

#### LLM 总结层

- 任务是否完成
- 哪一步完成了
- 为什么成功/失败
- 下次建议

## 7. 主控页的最终模块调整

主控页建议按以下主次关系组织：

### 一级核心

- 左侧：`LLM / 语音任务助手`
- 中间：`地图 / 路径 / 飞行过程`
- 右侧：`策略选择 / 启动控制 / 任务计划 / 日志`

### 二级辅助

- 底部：`轻量仪表盘`
- 右侧卡片：`A* / RL / SimpleAvoid Showcase` 模式说明
- 底部或抽屉：`任务完成总结`

### 次级入口

- `SimpleAvoid Showcase`

这个入口不抢主页面核心视觉位置，只作为一个明显但次级的“成果展示按钮”或小模块。

## 8. 对新 Codex 的额外约束

新的前端实现者在接到本补充文档后，应遵守以下额外要求：

1. 不要删掉或弱化左侧 `LLM` 任务交互区
2. 不要把主控页做成纯 A* 地图页面
3. 不要把 `SimpleAvoid` 做成主城市演示的并列主模式
4. `A*` 和 `RL` 可以有不同的运行配置文件和展示字段
5. 前端必须保留“用户先输入任务、再选策略、最后看飞行和总结”的完整链路

## 9. 当前建议的审核结论

建议确认以下内容：

1. 城市场景主演示使用 `A* Live`
2. `RL` 作为辅助/对比执行模式保留在主控页
3. `SimpleAvoid` 作为次要小展示接口单独存在
4. 演示时不保留训练进程，因此 `Live` 运行链路可行
5. 高度不做强行统一，按各自已有稳定配置展示

---

如本补充方案确认，可在后续将其合并回主文档：

- [FRONTEND_CODEX_BRIEF.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_CODEX_BRIEF.md)
