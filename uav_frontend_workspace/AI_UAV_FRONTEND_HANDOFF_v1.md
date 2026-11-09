# 《人工智能赋能无人机导航系统——前端集成项目移交文档》

版本：v1.0  
日期：2026-03-16  
维护位置：`E:\AUTMS\uav_frontend_workspace\AI_UAV_FRONTEND_HANDOFF_v1.md`

---

## 1. 项目背景与项目目标

### 1.1 项目背景

当前主项目位于：

- `E:\AUTMS\UAV_Navigation_DRL_AirSim`

系统已经具备的核心能力：

- 基于 `AirSim + Gym + Stable-Baselines3` 的无人机强化学习自主导航训练能力
- 无人机基于深度相机和自身状态信息进行感知
- 策略网络直接输出速度与偏航率，实现避障与目标到达
- 已在 `SimpleAvoid` 中完成强化学习初步收敛与评估
- 已在 `CityEnviron` 中完成城市环境迁移与泛化训练
- 小组另有一条 `A*` 城市地图全局规划链路，成功率更稳定，位于：
  - `E:\AUTMS\A_No_CNN 150K`

### 1.2 项目目标

本项目最终希望形成一个完整的“任务级智能无人机系统”：

1. 用户通过自然语言输入任务
2. `LLM / Agent` 理解任务、拆解任务、进行优先级规划
3. 系统根据场景选择执行方式：`A* / RL / Hybrid`
4. 无人机在 AirSim 中完成任务执行
5. 前端展示任务输入、解析、地图、飞行状态、日志、结果、总结
6. 架构上预留从 `Simulation` 到 `HITL / Real-Ready` 的迁移潜力

---

## 2. 当前阶段目标与非目标

### 2.1 当前阶段目标

当前阶段聚焦于“前端展示层和演示闭环”，不是训练改造。

本阶段目标：

- 建立独立前端工程
- 实现主控页 `Mission Control`
- 实现结果页 `Mission Report`
- 搭建路由、页面骨架、组件树和 mock 数据
- 把 `LLM / Agent` 的任务输入、解析、优先级规划、结果总结流程展示出来
- 把 `A* Live / RL Live / SimpleAvoid Showcase` 三种演示入口统一纳入前端
- 预留语音入口，但第一阶段不做真实联调
- 预留 `Simulation / HITL / Real-Ready` 展示卡与接口壳

### 2.2 当前阶段非目标

当前阶段不做：

- 不修改训练代码
- 不修改训练配置、奖励函数、网络结构、算法参数
- 不修改 AirSim 环境逻辑
- 不改动当前 Python / CUDA / PyTorch / SB3 环境
- 不接真实训练进程
- 不接真实 LLM 在线接口
- 不接真实语音识别接口
- 不接 `PX4 / QGC / MAVLink / RK3576` 真实链路
- 不做浏览器内嵌 `UE4` 视频流
- 不把浏览器做成第二个 `PyQt`

---

## 3. 用户角色与使用场景

### 3.1 主要用户角色

#### 角色 A：答辩演示者

需求：

- 快速输入任务
- 看到 `LLM` 解析和优先级规划
- 选择飞行方式
- 启动外部飞行窗口
- 展示地图、轨迹、状态、日志、结果

#### 角色 B：评委/观众

需求：

- 理解系统完整链条
- 理解为什么是 `A*` 或 `RL`
- 看到任务级智能而不是单点算法
- 看到可解释性、完整性和实机迁移潜力

#### 角色 C：开发者/后续协作者

需求：

- 明确前后端边界
- 明确数据对象
- 明确真实链路未来如何接入
- 不误伤训练工程

### 3.2 使用场景

#### 场景 1：城市任务主展示

- 用户输入自然语言任务
- `LLM` 解析任务并排序
- 用户选择 `A*`
- 启动 `CityEnviron`
- 展示路径规划与飞行过程

#### 场景 2：城市强化学习辅助展示

- 用户输入任务
- 选择 `RL`
- 展示城市中实时感知决策和避障能力

#### 场景 3：SimpleAvoid 小展示

- 作为次级入口单独触发
- 演示 RL 在障碍环境中的避障和自主导航效果

---

## 4. 核心功能总览

前端核心功能分 6 层：

### 4.1 任务输入层

- 文本任务输入
- 语音按钮与占位流程
- 对话历史

### 4.2 任务理解层

- 任务拆解
- 优先级规划
- POI 选择与解释

### 4.3 策略选择层

- `A*`
- `RL`
- `SimpleAvoid Showcase`
- `Hybrid`（仅按钮与架构占位，当前不执行）

### 4.4 执行展示层

- 地图
- 路径
- 轨迹
- 外部窗口状态
- 日志
- 轻量仪表盘

### 4.5 结果反馈层

- 结构化执行结果
- `Report Agent` 自然语言总结

### 4.6 扩展展示层

- `Simulation / HITL / Real-Ready`
- `PX4 / QGC / MAVLink / RK3576`

---

## 5. 前端页面架构图（文字版）

```text
App
├─ Layout
│  ├─ TopStatusBar
│  ├─ Sidebar / Nav
│  └─ RouterView
│
├─ MissionControlPage
│  ├─ LlmAssistantPanel
│  ├─ MapPanel
│  ├─ ExecutionControlPanel
│  ├─ MissionPlanPanel
│  ├─ EventTimeline
│  ├─ TelemetryStrip
│  └─ HardwareReadinessCard
│
├─ MissionReportPage
│  ├─ MissionSummaryCard
│  ├─ RouteReplayPanel
│  ├─ MetricsPanel
│  ├─ ResultTimeline
│  └─ LlmReportPanel
│
├─ ProjectOverviewPage (后续)
│  ├─ SystemArchitecture
│  ├─ AgentRoles
│  ├─ StrategyArchitecture
│  └─ DeploymentRoadmap
│
└─ StrategyComparePage (后续)
   ├─ AStarCard
   ├─ RlCard
   ├─ HybridCard
   └─ ComparisonMetrics
```

---

## 6. 页面详细设计

## 6.1 主控页 Mission Control

### 6.1.1 页面目标

作为答辩主演示页，完整讲清：

- 任务输入
- LLM 解析
- 优先级规划
- 策略选择
- 飞行启动
- 飞行展示
- 结果反馈

### 6.1.2 页面模块

#### A. 顶部状态栏 TopStatusBar

字段：

- `scene`: `CityEnviron | SimpleAvoid`
- `strategy`: `A* | RL | SimpleAvoid Showcase | Hybrid`
- `deployMode`: `Simulation | HITL | Real-Ready`
- `taskStatus`: `idle | parsing | planned | running | completed | failed`
- `windowStatus`: `ue4Open | pyqtOpen`

#### B. 左侧任务助手 LlmAssistantPanel

模块：

- 文本输入框
- 语音按钮
- 对话历史
- 任务澄清卡片
- 解析结果预览
- 优先级排序卡片
- “解析任务”按钮
- “确认执行”按钮

状态：

- `idle`
- `listening`
- `parsing`
- `clarification_needed`
- `planned`

交互：

- 输入任务
- 查看解析结果
- 确认或修改策略

扩展：

- 第二阶段接入真实 LLM
- 第二阶段接入真实 ASR

#### C. 地图主视图 MapPanel

模块：

- 城市底图
- POI 图层
- 起点和终点
- A* 路径图层
- 实际轨迹图层
- 当前无人机位置
- SimpleAvoid 小地图模式

状态：

- `city`
- `simpleavoid`
- `astar_path_visible`
- `trace_visible`

交互：

- 缩放/拖拽
- 切换图层
- 查看点位详情

扩展：

- 后续支持路径回放
- 后续支持更多语义图层

#### D. 执行控制区 ExecutionControlPanel

模块：

- 策略切换
- 启动任务
- 停止任务
- 重置任务
- 打开 `UE4`
- 打开 `PyQt`
- SimpleAvoid 启动按钮

状态：

- `selectedStrategy`
- `ue4Requested`
- `pyqtRequested`

交互：

- 选择执行方式
- 打开对应演示链路

#### E. 任务计划区 MissionPlanPanel

模块：

- 原始任务文本
- 拆解任务列表
- 优先级排序
- POI 列表
- 任务顺序解释

字段：

- `taskId`
- `title`
- `priority`
- `poiId`
- `coord`
- `reason`
- `status`

#### F. 事件日志区 EventTimeline

模块：

- 任务解析完成
- 优先级规划完成
- 选定策略
- 打开环境
- 开始执行
- 避障事件
- 到达目标
- 任务结束
- 报告生成完成

#### G. 底部轻量仪表盘 TelemetryStrip

字段：

- `v_xy`
- `yaw_rate`
- `goal_distance`
- `heading_error`
- `nearest_obstacle_m`
- `mission_progress`

要求：

- 简洁
- 用卡片和微型趋势线
- 不做重型调试曲线

#### H. 硬件能力卡 HardwareReadinessCard

字段：

- `deployTarget`
- `px4Status`
- `qgcStatus`
- `mavlinkStatus`
- `rk3576Status`
- `adapterStatus`

### 6.1.3 数据来源

第一阶段：

- 纯 mock
- 引用已有日志和说明作为假数据来源

第二阶段：

- 接 `MODEL_DEMO_BRIEF.md` 的 RL run 结果
- 接 `A_No_CNN 150K` 的 A* 路线和 metrics

---

## 6.2 结果页 Mission Report

### 6.2.1 页面目标

展示一次任务结束后的完整结果：

- 任务是否完成
- 飞行过程是否平稳
- 关键事件是什么
- LLM 如何解释这次结果

### 6.2.2 页面模块

#### A. 任务摘要 MissionSummaryCard

字段：

- `missionId`
- `scene`
- `strategy`
- `success`
- `durationSec`
- `completedTargets`
- `failedTargets`

#### B. 路径回放 RouteReplayPanel

展示：

- 规划路径
- 实际轨迹
- 起点和目标点

扩展：

- 后续支持播放控件

#### C. 指标面板 MetricsPanel

A* 重点字段：

- `planned_length_m`
- `runtime_sec`
- `min_obstacle_distance_m`
- `replans`

RL 重点字段：

- `episode_reward`
- `success_rate`
- `crash_rate`
- `step_count`

#### D. 事件时间线 ResultTimeline

展示任务中的关键事件摘要。

#### E. LLM 总结面板 LlmReportPanel

展示两层：

- 事实层
- 自然语言总结层

---

## 6.3 项目介绍页 Project Overview（后续）

### 模块

- 项目简介
- 系统架构图
- Agent 角色图
- A* / RL / Hybrid 分层关系
- 仿真到实机迁移路线
- 创新点与商业价值

---

## 6.4 策略对比页 Strategy Compare（后续）

### 模块

- `A*`：已知地图、稳定规划、可解释
- `RL`：感知驱动、局部决策、避障能力
- `Hybrid`：未来融合架构，仅做前端占位和 PPT 说明
- 成功率、适用场景、复杂度、可解释性对比

---

## 7. 组件拆分建议

建议至少拆分为以下组件：

- `TopStatusBar`
- `LlmAssistantPanel`
- `VoiceInputButton`
- `TaskInputBox`
- `MissionPlanList`
- `PriorityQueueCard`
- `MapPanel`
- `PoiLayer`
- `PathLayer`
- `TraceLayer`
- `ExecutionControlPanel`
- `EventTimeline`
- `TelemetryStrip`
- `HardwareReadinessCard`
- `MissionSummaryCard`
- `RouteReplayPanel`
- `MetricsPanel`
- `LlmReportPanel`

公共能力建议：

- `MockAdapter`
- `MissionStore`
- `BridgeStore`
- `VoiceStore`
- `UiThemeProvider`

---

## 8. mock 数据与接口字段草案

## 8.1 核心数据对象

### TaskInput

```json
{
  "text": "请从固定起点出发，先巡检道路观察点，再飞往交接点。",
  "voiceText": "",
  "scene": "CityEnviron",
  "constraints": {
    "preferStableRoute": true,
    "needObstacleAvoidanceDemo": false
  }
}
```

### ParsedMission

```json
{
  "missionId": "mission_demo_001",
  "intent": "巡检任务",
  "tasks": [
    {
      "id": "task_1",
      "title": "前往道路观察点",
      "priority": 1,
      "poiId": "poi_road_west_01",
      "coord": [220, -140, 80],
      "reason": "距离较近且适合交通巡检"
    },
    {
      "id": "task_2",
      "title": "前往交接点",
      "priority": 2,
      "poiId": "handoff_pad_b",
      "coord": [260, 120, 80],
      "reason": "作为后续任务交接点"
    }
  ],
  "clarificationNeeded": false
}
```

### MissionRuntime

```json
{
  "missionId": "mission_demo_001",
  "strategy": "A*",
  "scene": "CityEnviron",
  "status": "running",
  "position": {"x": 120.3, "y": -88.1, "z": 80.0},
  "velocity": {"vxy": 4.2, "vz": 0.0},
  "yawRate": 8.4,
  "goalDistance": 63.1,
  "nearestObstacleM": 18.5,
  "progress": 0.42
}
```

### PoiTarget

```json
{
  "id": "poi_road_west_01",
  "featureId": "observation_road_west_01",
  "name": "西侧道路观察点",
  "aliases": ["西侧路口", "道路西口"],
  "featureType": "observation_point",
  "coord": [220, -140],
  "altitudeProfiles": {
    "astar": 80,
    "rl": 90
  },
  "safeRadius": 8,
  "priorityHint": 2,
  "preferredStrategy": "A*",
  "allowedMissionTypes": ["inspection", "traffic"],
  "verificationStatus": "sim_verified",
  "riskLevel": "low",
  "description": "适合交通巡检任务"
}
```

### MissionReport

```json
{
  "missionId": "mission_demo_001",
  "success": true,
  "strategy": "A*",
  "durationSec": 84.2,
  "completedTargets": 2,
  "failedTargets": 0,
  "metrics": {
    "plannedLengthM": 268.4,
    "minObstacleDistanceM": 9.8,
    "replans": 0
  },
  "llmSummary": "本次任务成功完成，系统优先执行了距离较近且适合巡检的目标点，整体飞行过程稳定。"
}
```

### BridgeStatus

```json
{
  "deployTarget": "Simulation",
  "px4Status": "reserved",
  "qgcStatus": "reserved",
  "mavlinkStatus": "reserved",
  "rk3576Status": "reserved",
  "adapterStatus": "mock"
}
```

## 8.2 接口草案

### LLM / 任务相关

- `POST /api/task/parse`
- `POST /api/task/clarify`

### 任务执行相关

- `POST /api/mission/create`
- `POST /api/mission/start`
- `POST /api/mission/stop`

### 状态与桥接相关

- `GET /api/mission/current`
- `GET /api/vehicle/state`
- `GET /api/bridge/status`
- `WS /ws/mission/:id`

### 结果相关

- `GET /api/mission/:id/report`
- `POST /api/report/summary`

### 语音相关（后续）

- `POST /api/voice/upload`
- `POST /api/voice/transcribe`
- `POST /api/voice/speak`

---

## 9. 技术栈建议

推荐：

- `React`
- `TypeScript`
- `Vite`
- `Zustand`
- `TanStack Query`
- `React Router`
- `ECharts`
- `Canvas / SVG / Konva`
- `WebSocket`

推荐理由：

- 适合主控台型页面
- 状态多、组件多、后续扩展强
- 便于 mock -> 真数据渐进迁移

### 9.1 轻量网页曲线与历史指标

第一阶段不替代 `PyQt`，但网页应支持轻量卡片和小趋势线。

当前项目里已经有两类现成来源：

- `watch_metrics.ps1`
  - 已读取 TensorBoard 中的：
    - `rollout/success_rate`
    - `rollout/crash_rate`
    - `rollout/ep_rew_mean`
    - `time/fps`
- `monitor_nocnn_*.log`
  - 已持续输出 JSON 行，字段包括：
    - `fps`
    - `ep_rew_mean`
    - `ep_len_mean`
    - `success_rate`
    - `crash_rate`
    - `step`

因此网页建议：

- `RL` 侧显示：
  - `success_rate`
  - `crash_rate`
  - `reward`
  - `fps`
- `A*` 侧显示：
  - `runtime_sec`
  - `planned_length_m`
  - `min_obstacle_distance_m`
  - `replans`
- 不要求 `A*` 和 `RL` 的网页曲线完全同构
- 详细实时曲线仍以 `PyQt` 为主

---

## 10. 工程目录建议

建议在独立前端目录中实现，例如：

```text
frontend_app/
├─ src/
│  ├─ app/
│  ├─ pages/
│  │  ├─ MissionControl/
│  │  ├─ MissionReport/
│  │  ├─ ProjectOverview/      # 后续
│  │  └─ StrategyCompare/      # 后续
│  ├─ components/
│  │  ├─ llm/
│  │  ├─ map/
│  │  ├─ telemetry/
│  │  ├─ mission/
│  │  ├─ hardware/
│  │  └─ common/
│  ├─ stores/
│  ├─ mocks/
│  ├─ adapters/
│  ├─ services/
│  ├─ types/
│  ├─ routes/
│  └─ styles/
├─ public/
└─ package.json
```

---

## 11. 与后端 / 训练模块 / LLM 的关系边界

### 11.1 与训练模块的边界

前端不改训练代码，不直接读训练进程。

前端只允许：

- 只读分析已有模型、配置、日志、结果
- 启动专用演示链路

### 11.2 与 A* 的边界

前端不重写 A* 逻辑，只做：

- 路径展示
- 状态展示
- 运行入口
- 结果展示

### 11.3 与 RL 的边界

前端不改 RL 模型本体，只做：

- 城市 `RL Live` 展示入口
- SimpleAvoid 小展示入口
- 评估结果展示

### 11.4 与 LLM 的边界

第一阶段：

- 前端只做 `LLM` 交互壳和 mock

第二阶段：

- 接真实任务解析
- 接真实报告总结

### 11.5 与语音的边界

第一阶段：

- 前端只保留按钮与状态

后续：

- 通过后端代理调用火山引擎 ASR / TTS
- 推荐直接复用：
  - `E:\AUTMS\airsim_agent-main\5-user_app\recognition_module.py`
  - `E:\AUTMS\airsim_agent-main\5-user_app\voice_module.py`
  - 课程资料中的 `APP ID / Access Token / token.json`

---

## 12. 当前进展

当前已完成的文档化工作：

- 主前端 brief：
  - [FRONTEND_CODEX_BRIEF.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_CODEX_BRIEF.md)
- SimpleAvoid 集成说明：
  - [SIMPLEAVOID_SHOWCASE_INTEGRATION.md](E:/AUTMS/uav_frontend_workspace/SIMPLEAVOID_SHOWCASE_INTEGRATION.md)
- UI 风格说明：
  - [UI_STYLE_BRIEF.md](E:/AUTMS/uav_frontend_workspace/UI_STYLE_BRIEF.md)
- 城市 RL live 说明：
  - [MODEL_DEMO_BRIEF.md](E:/AUTMS/uav_frontend_workspace/MODEL_DEMO_BRIEF.md)

已明确的演示链：

- `A* Live`
- `RL Live`
- `SimpleAvoid Showcase`

---

## 13. 未完成内容

- 还未创建实际前端项目
- 还未搭建路由和页面骨架
- 还未实现 mock 适配层
- 还未把 `MODEL_DEMO_BRIEF.md` 的 RL live 入口写成前端状态机
- 还未实现主控页和结果页真实 UI
- 还未把语音入口做成前端占位按钮

---

## 14. 下一步建议

### 第一阶段

- 新建前端工程
- 搭建 `Mission Control` 和 `Mission Report`
- 接 mock 数据
- 做三种展示入口卡：`A* / RL / SimpleAvoid`

### 第二阶段

- 接入真实演示链文档中的字段和状态
- 接入 A* / RL / SimpleAvoid 的启动配置说明
- 接入 `MODEL_DEMO_BRIEF.md` 中的 RL live 数据结构

### 第三阶段

- 接真实 LLM
- 接真实语音
- 接更完整的回放 / 结果展示

---

## 15. 风险点、假设、待确认项

### 15.1 风险点

- `A* Live` 运行会切 AirSim settings，不应与训练并行
- 城市 `RL Live` 需要严格按演示配置运行，不应误用训练配置
- `SimpleAvoid Showcase` 依赖 `PyQt` 和外部地图窗口
- 语音后续接入需要火山引擎凭证和对象存储链路

### 15.2 假设

- 最终演示时不保留训练进程
- 城市 `A*` 与城市 `RL` 分别按各自稳定高度展示
- 第一阶段不接真实在线 API

### 15.3 待确认项

- 前端实际工程目录名是否定为 `frontend_app`
- 第一阶段是否需要同时做深色与浅色主题（当前默认不做）
- 第二阶段语音是否真接火山引擎，还是先上浏览器占位录音
- 结果页是否在第一阶段加入轨迹回放动画（当前建议先不做）

---

## 16. POI 统一语义目标层实现说明

### 16.1 POI 的职责

POI 不是普通地图标点，而是“自然语言任务目标”和“可执行坐标目标”之间的统一桥接层。

它同时服务于：

- `LLM / Agent` 的任务解析与优先级规划
- `A*` 的目标点选择与全局规划
- `RL` 的固定起点到固定终点演示
- 前端地图、任务计划和结果解释

### 16.2 当前已有基础

当前 `A*` 侧已经有两类关键基础：

- 平面深度图层：
  - `planning_foundation/data/manifests/city_environ_layers.json`
- 种子点标注：
  - `planning_foundation/data/annotations/city_environ_sites.seed.json`

其中 seed 点位目前至少有：

- `launch_pad_a`
- `handoff_pad_b`

说明现在缺的不是地图层，而是更完整的“带自然语言标签的语义点位层”。

### 16.3 推荐实现方式

不要另外发明一套独立 POI 文件格式，直接沿用 `planning_foundation` 的 annotation 结构。

推荐做法：

1. 继续维护 `site_annotations`
2. 对点位继续使用既有 `feature_type`
   - `launch_point`
   - `landing_point`
   - `handoff_point`
   - `observation_point`
   - `poi`
3. 在 `properties` 中补足前端与 LLM 需要的语义字段
4. 前端或 adapter 层把 annotation 转成统一 `PoiTarget`

推荐新增或明确使用的 `properties`：

- `display_name`
- `aliases`
- `preferred_altitude_m`
- `allowed_mission_types`
- `verification_status`
- `priority`
- `risk_level`
- `preferred_strategy`
- `notes`
- `source`

### 16.4 为什么 A* 和 RL 要共用一套目标数据

两种执行方式应共享同一套自然语言目标数据。

原则：

- 上层只维护一个 `target_id`
- `LLM` 输出 `poiId` 或语义点名，不输出自由坐标
- `A*` 和 `RL` 复用同一批点
- 如需区分高度，在 `altitudeProfiles` 或 demo 配置中区分

这样可以保证：

- 任务说明一致
- 地图标注一致
- 结果解释一致
- 后续 `A* / RL / Hybrid` 切换时不分裂数据体系

### 16.5 推荐实施顺序

1. 先把 `city_environ_sites.seed.json` 里的 seed 点转换成前端统一 `PoiTarget`
2. 继续补 observation / inspection / handoff / road 类型点位
3. 补 `aliases / display_name / allowed_mission_types / preferred_strategy`
4. 形成第一版 `city_poi_catalog`
5. 让 LLM 只输出 `poiId`，不输出自由坐标

---

## 17. 给下一位 Codex 的实施顺序

### P0

1. 在独立目录创建前端项目
2. 搭建 `Mission Control`
3. 搭建 `Mission Report`
4. 定义类型、mock 数据、路由
5. 先把 `LLM -> 策略选择 -> 执行入口 -> 结果总结` 主链跑通

### P1

6. 把 `A* / RL / SimpleAvoid Showcase` 三类入口卡做完整
7. 做地图图层与技术信息展示
8. 做底部轻量仪表盘
9. 做硬件能力卡

### P2

10. 补 `Project Overview`
11. 补 `Strategy Compare`
12. 补语音第二阶段接口壳
13. 补更多结果回放和动态效果

---

## 17. 一句话给下一位 Codex

不要把这个项目做成普通后台。  
它是一个以 `LLM / Agent` 为主入口、统一纳入 `A* Live / RL Live / SimpleAvoid Showcase` 的无人机任务控制台。第一阶段先把主控页和结果页用 mock 做精，严格不要破坏现有训练环境。
