# 智能无人机项目前端交接说明

本文档用于把“智能无人机系统前端设计与实现”任务交给新的 Codex 或其他协作开发者。

这是一个可持续更新的活文档。后续如果页面结构、技术方案、接口设计或演示重点发生变化，应直接修改本文件，而不是口头补充。

## 1. 项目背景

当前主项目位于：

- `E:\AUTMS\UAV_Navigation_DRL_AirSim`

项目核心能力：

- 基于 `AirSim + Gym + SB3` 的强化学习无人机自主导航训练
- 无人机通过深度相机和自身状态进行感知
- 策略网络输出速度和偏航率，实现避障和目标到达
- 已在 `SimpleAvoid` 场景中验证强化学习导航能力
- 已在 `CityEnviron` 类城市环境中进行泛化训练
- 小组另一部分成员已在地图上实现 `A*` 路径规划，效果稳定、成功率较高LLM_AGENT_FRONTEND_FLOW.md


项目下一步目标：

- 用户通过自然语言输入任务
- `LLM / Agent` 解析任务、做优先级规划、输出任务顺序与目标点
- 调度器将任务交给执行策略
- 前端展示任务输入、任务解析、地图、执行过程、日志、结果
- 后续体现从仿真到 `HITL / 实机就绪` 的迁移潜力

## 2. 当前前端任务的边界

本轮任务只做“前端和展示层”，不进入训练代码修改和真实联调。

### 允许做的事

- 新建独立前端工程
- 设计并实现页面、组件、交互流程
- 设计 mock 数据、前端状态模型、接口占位
- 设计 `LLM / Agent` 的展示层与接口壳
- 设计 `A* / RL / Hybrid` 的统一展示逻辑
- 设计 `PX4 / QGC / MAVLink / RK3576` 的展示卡片和适配层接口
- 读取项目中的现有图、日志、结果结构用于参考

### 绝对不能做的事

- 不修改训练相关代码
- 不修改 `train.py`、奖励函数、网络结构、算法配置
- 不修改 `AirSim` 训练环境代码
- 不改动现有依赖、Python 环境、包版本、CUDA、PyTorch、SB3
- 不删除、移动、覆盖 `checkpoint / logs / runs / weights / 模型输出`
- 不擅自运行可能影响当前训练过程的命令
- 不接入真实模型推理链路，除非用户后续明确授权
- 不在未确认前修改任何可能影响训练的文件

## 3. 项目整体产品定位

前端不是普通管理后台，而是一个：

**面向城市低空任务演示的智能无人机任务控制台**

它需要同时体现以下创新点：

- `LLM / Agent` 自然语言任务理解
- 任务优先级规划
- `A* / RL / Hybrid` 多策略展示
- `CityEnviron` 城市任务地图与执行过程可视化
- `SimpleAvoid` 中强化学习避障成果展示
- 从 `Simulation` 向 `HITL / Real-Ready` 的迁移潜力

## 4. 已确认的核心方案

以下方案已经讨论并基本确认：

1. 城市场景以 `CityEnviron` 为主展示场景
2. `LLM` 不直接输出任意自由坐标
3. 需要建立 `POI` 点位库，`LLM` 选择语义点位，再映射为安全坐标
4. 多目标任务按顺序执行
5. `语音` 是可选加分项，不是主入口
6. `UE4` 画面保留外部独立窗口，不嵌入浏览器
7. `PyQt` 曲线先保留为可选详细监控窗
8. 浏览器只做轻量仪表盘和主控台，不做重型替代式调参界面
9. 前端需体现 `Agent` 特征，不只是一个聊天框
10. `A* / RL / Hybrid` 采用统一展示方案，但 `Hybrid` 当前只做按钮与架构占位
11. `A* 全局 + RL 局部` 作为后续融合方向写入 PPT 和架构页，不作为当前可执行链路
12. 前端需要体现 `PX4 / QGC / MAVLink / RK3576` 的硬件迁移潜力
13. 当前阶段不需要安装 `PX4 / QGC / 虚拟机 / HITL`，先做 UI 和接口壳

## 5. 页面结构

建议至少实现以下 4 个页面：

### 5.1 主控页 Mission Control

这是核心页面，用于答辩和系统演示。

应展示：

- 顶部状态栏
- 左侧任务助手区
- 中央地图主视图
- 右侧执行控制、任务计划、事件日志
- 底部轻量仪表盘
- 硬件与部署能力卡

### 5.2 结果页 Mission Report

应展示：

- 任务完成情况
- 到点情况
- 总耗时
- 轨迹图
- 关键事件
- 策略结果对比
- `LLM` 总结

### 5.3 项目介绍页 Project Overview

应展示：

- 系统架构图
- `Agent` 角色说明
- `A* / RL / Hybrid` 分工
- 仿真到实机的迁移路线
- 创新点总结

### 5.4 策略对比页 Strategy Compare

应展示：

- `A*`
- `RL`
- `Hybrid`

三种模式的定位、轨迹、适用场景、优缺点、对比指标

## 6. 主控页详细模块

### 6.1 顶部全局状态栏

展示：

- 场景：`CityEnviron / SimpleAvoid`
- 策略：`A* / RL / Hybrid`
- 部署模式：`Simulation / HITL / Real-Ready`
- 任务状态：`待解析 / 待执行 / 执行中 / 已完成`
- 外部窗口状态：`UE4 / PyQt`

### 6.2 左侧任务助手区

展示：

- 文本任务输入框
- 语音按钮
- 对话历史
- 任务澄清消息
- 任务解析预览
- “解析任务”按钮
- “确认执行”按钮

建议分成两个 Tab：

- `任务助手`
- `结果问答`

### 6.3 中央地图主视图

展示：

- `CityEnviron` 底图
- 固定起点
- `POI` 点位
- 任务顺序编号
- `A*` 全局路径
- 实际飞行轨迹
- 当前无人机位置
- 当前目标点
- 已完成点 / 未完成点

`SimpleAvoid` 模式可切换为简化轨迹图，用来体现强化学习避障。

### 6.4 右上执行控制区

展示：

- 策略切换：`A* / RL / Hybrid`
- 开始任务
- 停止任务
- 重置任务
- 是否打开 `UE4`
- 是否打开 `PyQt`
- 是否启用语音播报

### 6.5 右中任务计划区

展示：

- 原始任务
- 任务拆解
- 优先级
- 执行顺序
- `POI` 名称
- 目标坐标
- 当前执行项高亮
- 排序原因

### 6.6 右下事件日志区

展示：

- 任务解析完成
- 优先级规划完成
- `POI` 映射完成
- 调度开始
- 路径生成完成
- 开始执行
- 避障事件
- 到达目标点
- 任务结束
- 报告生成完成

### 6.7 底部轻量仪表盘区

展示：

- 当前速度
- 偏航率
- 目标距离
- 相对航向误差
- 最小障碍距离
- 任务完成度
- 奖励或阶段评分
- 小型趋势图

注意：

- 浏览器不要一开始做成第二个 `PyQt`
- 完整曲线保留为详情抽屉或外部窗口

### 6.8 硬件与部署能力区

展示：

- `Deployment Target`: `Simulation / HITL / Real-Ready`
- `Flight Controller`: `PX4`
- `Ground Station`: `QGC`
- `Protocol`: `MAVLink`
- `Companion`: `RK3576`
- `Adapter`: `Mission Bridge / MAVSDK Adapter`
- 当前状态：`Mock / Reserved / Connected`

## 7. 系统工作链路

### 7.1 任务输入与解析链路

```text
用户输入文本/语音
→ Interaction Agent
→ Planning Agent
→ Priority Agent
→ POI Resolver
→ 结构化任务计划
→ 用户确认
```

### 7.2 执行链路

```text
用户确认计划
→ Mission Orchestrator
→ 根据策略模式调用 A* / RL / Hybrid
→ AirSim 执行
→ 状态 / 日志 / 轨迹回传
```

### 7.3 结果链路

```text
执行结束
→ 结构化飞行报告
→ Report Agent
→ 自然语言总结
→ 前端展示
```

### 7.4 未来迁移链路

```text
当前: AirSim Adapter
后续: Vehicle Adapter
→ Simulation / HITL / Real-Ready
→ PX4 / QGC / MAVLink / RK3576
```

## 8. Agent 角色设计

建议先按 4 个角色设计：

### 8.1 Interaction Agent

职责：

- 接收文本/语音输入
- 与用户交互
- 触发澄清

### 8.2 Planning Agent

职责：

- 识别任务意图
- 拆分任务
- 选择候选 `POI`
- 整理约束

### 8.3 Priority Agent

职责：

- 对任务点做优先级排序
- 输出执行顺序
- 给出排序解释

### 8.4 Report Agent

职责：

- 基于结构化飞行报告输出自然语言总结
- 回答“为什么失败”“为什么先去这个点”等追问

## 9. A* / RL / Hybrid 的呈现方式

### 9.1 A*

定位：

- `CityEnviron` 的主展示算法
- 强调全局规划稳定性和成功率

前端表现：

- 全局路径
- 点位顺序
- 路径长度
- 成功率卡片

### 9.2 RL

定位：

- `SimpleAvoid` 中的强化学习成果展示
- 强调端到端避障和自主性

前端表现：

- 动态轨迹
- 状态卡片
- 避障事件
- 简洁曲线

### 9.3 Hybrid

定位：

- 作为系统融合与未来方向
- `A*` 全局规划 + `RL` 局部避障

前端表现：

- 仅保留 `Hybrid` 按钮、说明卡片和架构说明
- 可显示预期链路图，但不触发真实执行
- 明确标记为 `Planned / Future`

## 10. POI 点位库要求

`LLM` 不允许自由输出坐标。

必须建立 `POI` 点位库，由 `LLM` 选择语义点位，再映射成具体安全坐标。

### 10.1 POI 到底是做什么的

POI 不是普通前端 marker，而是统一的“语义任务目标层”。

它负责把：

- 用户自然语言里的地点
- LLM 解析出的任务目标
- A* 规划器使用的目标点
- RL 单次演示使用的固定目标点

统一成同一套可解释、可执行、可展示的目标数据。

### 10.2 当前已经有什么基础

`A*` 侧已经不是从零开始：

- `planning_foundation/data/manifests/city_environ_layers.json`
  - 已有 `40 / 60 / 80 / 100m` 平面 depth-scan 图层
- `planning_foundation/data/annotations/city_environ_sites.seed.json`
  - 已有 `launch_pad_a`、`handoff_pad_b` 两个 seed 点
- `planning_foundation/ANNOTATION_GUIDE.md`
  - 已定义 `feature_type / labels / properties` 的 annotation 规范

所以现在缺的是完整语义标注，而不是地图层。

### 10.3 具体实现方式

不要单独新发明一套 POI 文件格式，直接在现有 `planning_foundation` annotation 结构上往前扩。

推荐做法：

1. 继续维护 `site_annotations`
2. 对点位继续使用：
   - `launch_point`
   - `landing_point`
   - `handoff_point`
   - `observation_point`
   - `poi`
3. 在 `properties` 中补足：
   - `display_name`
   - `aliases`
   - `preferred_altitude_m`
   - `allowed_mission_types`
   - `verification_status`
   - `priority`
   - `risk_level`
   - `preferred_strategy`
4. 由前端 adapter 或小脚本把 annotation 转成统一 `PoiTarget`

推荐字段：

```json
{
  "id": "poi_road_west_01",
  "name": "西侧道路观察点",
  "aliases": ["西侧路口", "道路西口"],
  "category": "road",
  "coord": [220, -140],
  "altitudeProfiles": {
    "astar": 80,
    "rl": 90
  },
  "safeRadius": 8,
  "region": "west_corridor",
  "priorityHint": 2,
  "preferredStrategy": "A*",
  "allowedMissionTypes": ["inspection", "traffic"],
  "verificationStatus": "sim_verified",
  "description": "适合交通巡检任务",
  "enabled": true
}
```

### 10.4 为什么 A* 和 RL 要共用同一套目标数据

两种执行方式应复用同一套 `PoiTarget`。

原则：

- LLM 只输出 `poiId` 或语义点名
- 不输出自由坐标
- `A*` 与 `RL` 使用同一批目标点
- 如需区分高度，在 `altitudeProfiles` 或 demo 配置中区分

这样可以保证：

- 任务解释一致
- 地图标注一致
- 后续切换策略时不分裂数据体系

### 10.5 后续 `POI` 获取顺序

1. 整理 `City` 静态边界和已有飞行走廊
2. 确认本地 `City` 评估轨迹是否可直接利用
3. 把现有 seed 点转换成统一 `PoiTarget`
4. 扩充 observation / inspection / handoff / road 类型点位
5. 设计场景对象采集方式
6. 形成第一版 `city_poi_catalog`

## 11. 推荐技术栈

推荐：

- `React`
- `TypeScript`
- `Vite`
- `Zustand`
- `TanStack Query`
- `ECharts`
- `Canvas / SVG / Konva`
- `WebSocket`

原因：

- 适合仪表盘式、模块化前端
- 适合实时状态展示
- 适合中长期继续扩展

当前不建议优先做：

- 3D 地图
- 浏览器内嵌 `UE4` 视频流
- 真实 `PX4 / QGC / HITL` 联调
- 替代 `PyQt` 的重型浏览器调参界面

### 11.1 轻量网页曲线与历史指标

第一阶段保留 `PyQt`，网页只做轻量曲线和指标卡。

已有现成依据：

- `watch_metrics.ps1`
  - 读取：
    - `rollout/success_rate`
    - `rollout/crash_rate`
    - `rollout/ep_rew_mean`
    - `time/fps`
- `monitor_nocnn_*.log`
  - 已输出 JSON 历史字段：
    - `fps`
    - `ep_rew_mean`
    - `ep_len_mean`
    - `success_rate`
    - `crash_rate`
    - `step`

网页建议：

- `RL`：用卡片和 sparkline 展示 `success_rate / crash_rate / reward / fps`
- `A*`：用卡片展示 `runtime_sec / planned_length_m / min_obstacle_distance_m / replans`
- 不强行让两种方式用同一种曲线表达

## 12. 接口设计要求

当前阶段先全部做 mock，不接真实执行器。

建议至少定义以下接口：

- `POST /api/task/parse`
- `POST /api/task/clarify`
- `POST /api/mission/create`
- `POST /api/mission/start`
- `POST /api/mission/stop`
- `GET /api/mission/current`
- `GET /api/vehicle/state`
- `GET /api/bridge/status`
- `GET /api/mission/:id/report`
- `POST /api/report/summary`
- `WS /ws/mission/:id`

其中：

### 12.1 `GET /api/vehicle/state`

用于统一承载：

- `Simulation`
- `HITL`
- `Real-Ready`

### 12.2 `GET /api/bridge/status`

用于统一承载：

- `PX4`
- `QGC`
- `MAVLink`
- `RK3576`

## 13. 语音功能要求

语音是可选项，不是主链路。

推荐分阶段实现：

### 第一阶段

- 只提供语音按钮 UI
- 或只保留“语音输入占位”

### 第二阶段

- 接入语音识别，将语音转成文字后回填文本输入框
- 推荐直接复用：
  - `E:\AUTMS\airsim_agent-main\5-user_app\recognition_module.py`
  - `E:\AUTMS\airsim_agent-main\5-user_app\voice_module.py`
  - 课程资料中的 `APP ID / Access Token / token.json`
- 前端不要直接持有凭证，走后端代理

### 第三阶段

- 可选接入结果语音播报

原则：

- 语音不应直接触发任务执行
- 应先转文本，再由用户确认

## 14. 硬件迁移潜力表达

前端中应明确体现：

- 当前已完成的是 `Simulation`
- 已预留 `HITL`
- 已按 `Real-Ready` 的接口方式设计

目前不要求：

- 安装 `PX4`
- 安装 `QGC`
- 启动虚拟机
- 跑 `HITL`

只需要在 UI 和接口层把这些概念设计好。

## 15. 推荐实现顺序

### 第一阶段：前端骨架

- 建立前端工程
- 实现页面结构
- 实现主控页布局
- 做 mock 数据

### 第二阶段：可演示原型

- 做地图与策略展示
- 做任务助手区
- 做结果页和介绍页
- 做硬件能力卡

### 第三阶段：接口壳

- 统一数据对象
- 接口层抽象
- `WebSocket` 状态流 mock

### 第四阶段：真实数据接入

- 接已有结果结构
- 接现有轨迹/状态/报告字段

### 第五阶段：LLM / Agent 接入

- 接真实文本解析
- 接优先级规划
- 接报告总结

## 16. 新 Codex 的工作要求

新的 Codex 在开始工作前，应遵守以下规则：

1. 默认只在独立前端工程目录中工作
2. 不修改训练相关目录和文件
3. 若要读取现有项目内容，仅做只读分析
4. 先搭页面结构和 mock，不直接接真实模型
5. 语音和硬件能力先做 UI 和接口壳，不做重联调
6. 如果需要改动 `E:\AUTMS\UAV_Navigation_DRL_AirSim` 中的任意训练相关文件，必须先获得明确授权

## 17. 重要参考资料

### 当前主项目

- `E:\AUTMS\UAV_Navigation_DRL_AirSim`
- [ui_train.py](E:/AUTMS/UAV_Navigation_DRL_AirSim/scripts/utils/ui_train.py)
- [thread_evaluation.py](E:/AUTMS/UAV_Navigation_DRL_AirSim/scripts/utils/thread_evaluation.py)
- [city.png](E:/AUTMS/UAV_Navigation_DRL_AirSim/resources/env_maps/city.png)

### 语音 / Agent 思路参考

- `E:\AUTMS\airsim_agent-main`
- [recognition_module.py](E:/AUTMS/airsim_agent-main/5-user_app/recognition_module.py)
- [voice_module.py](E:/AUTMS/airsim_agent-main/5-user_app/voice_module.py)

### HITL / 硬件迁移参考

- [使用说明06.pdf](E:/AUTMS/wrj_env_ytjy/使用说明06.pdf)
- [云图极影收藏夹.html](E:/AUTMS/wrj_env_ytjy/附加/云图极影收藏夹.html)
- [硬件仿真](E:/AUTMS/wrj_env_ytjy/硬件仿真)

## 18. 当前最小交付目标

新 Codex 第一轮最小交付应包括：

1. 独立前端工程目录
2. 可运行的首页/主控页
3. 结果页、介绍页、策略对比页
4. mock 数据驱动的任务解析、任务计划、地图、日志、状态展示
5. `A* / RL / Hybrid` 三模式切换展示
6. `Simulation / HITL / Real-Ready` 部署能力卡
7. 统一接口层封装

---

如果后续方案有变更，请直接修改本文件并记录新的确认结论。
