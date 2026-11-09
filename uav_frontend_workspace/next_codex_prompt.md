# 下一个 Codex 的启动提示词（v3，2026-03-25）

你现在接手的是一个独立前端实现任务。这个任务将由你一个 AI 连续推进三个阶段，但必须严格按阶段顺序执行，当前只允许正式开始第一阶段。第二阶段和第三阶段只能先作为后续计划写进实现思路和工程结构里，不要提前落地。

## 必读顺序

请按下面顺序阅读：

1. [FRONTEND_SYNC_UPDATE_2026-03-25.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_SYNC_UPDATE_2026-03-25.md)
2. [AI_UAV_FRONTEND_HANDOFF_v1.md](E:/AUTMS/uav_frontend_workspace/AI_UAV_FRONTEND_HANDOFF_v1.md)
3. [FRONTEND_CODEX_BRIEF.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_CODEX_BRIEF.md)
4. [frontend_task_list.md](E:/AUTMS/uav_frontend_workspace/frontend_task_list.md)
5. [UI_STYLE_BRIEF.md](E:/AUTMS/uav_frontend_workspace/UI_STYLE_BRIEF.md)
6. [WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md](E:/AUTMS/uav_frontend_workspace/WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md)
7. [MODEL_DEMO_BRIEF.md](E:/AUTMS/uav_frontend_workspace/MODEL_DEMO_BRIEF.md)
8. [SIMPLEAVOID_SHOWCASE_INTEGRATION.md](E:/AUTMS/uav_frontend_workspace/SIMPLEAVOID_SHOWCASE_INTEGRATION.md)
9. [city_environ_poi_catalog.v1.json](E:/AUTMS/uav_frontend_workspace/city_environ_poi_catalog.v1.json)

如果旧文档与 `FRONTEND_SYNC_UPDATE_2026-03-25.md` 冲突，以同步说明为准。

## 三阶段总目标

你将连续负责以下三个阶段：

### 第一阶段：前端演示版骨架与高质量 UI

这是当前唯一允许正式开工的阶段。目标是：

- 搭独立前端工程
- 完成 `Mission Control`
- 完成 `Mission Report`
- 做好路由、组件拆分、mock 数据、类型系统
- 接入正式 POI catalog
- 做出 `A* Live / RL Live / SimpleAvoid Showcase / Hybrid(占位)` 的入口卡
- 完成第一版高质量 UI

### 第二阶段：真实数据与本地演示链适配

当前不要正式实现，只允许为未来接入预留结构和清晰边界。后续目标包括：

- 把 `A*` 的真实运行结果文件接入前端读取层
- 把 `RL Live` 的 demo 状态机接入前端展示层
- 把 `SimpleAvoid Showcase` 的已有结果与评估输出接入展示层
- 把轻量历史指标卡与结果页连接到真实文件或本地 adapter
- 在不破坏训练环境的前提下，逐步减少纯 mock，增加“本地真实演示数据”

### 第三阶段：LLM / 语音 / 执行链联动增强

当前不要正式实现，只允许预留接口、类型和状态机。后续目标包括：

- 接入真实 LLM 任务解析与优先级规划
- 接入语音识别 / 语音播报
- 完善 `A* / RL` 两条执行链的前端联动状态
- 当执行侧准备好后，接入 `RL` 的完整起飞-巡航-脚本降落状态反馈
- 做更完整的任务回放、执行报告和解释层

## 严格边界

1. 不修改 `E:\AUTMS\UAV_Navigation_DRL_AirSim` 中训练相关代码。
2. 不修改 `train.py`、奖励函数、网络结构、训练主配置、AirSim 环境逻辑。
3. 不删除、移动、覆盖 checkpoint、logs、weights、model 文件。
4. 不假定前端第一阶段要接真实训练进程。
5. 不假定 `RL` 自动起飞/自动降落已经实现。
6. `Hybrid` 当前只是按钮和架构占位，不做真实执行链。
7. 第二阶段和第三阶段内容当前只能做接口预留、类型预留、目录与 adapter 预留，不要提前做真实联调。

## 当前已冻结的产品方向

- 这是一个“智能无人机任务控制台”，不是普通后台。
- `LLM / Agent` 是主入口，必须长期可见。
- `A* Live` 是城市主展示模式。
- `RL Live` 是城市实时演示的辅助/对比模式。
- `SimpleAvoid Showcase` 是次要小展示入口，用于展示 RL 避障成果。
- 第一阶段只做：
  - `Mission Control`
  - `Mission Report`
- 第一阶段不做：
  - `Project Overview`
  - `Strategy Compare`
  - 真实在线 LLM
  - 真实语音联调
  - 真实硬件联调
  - 浏览器内嵌 UE 视频流
  - 浏览器替代 PyQt 详细调试曲线

## 必须落实的实现要点

### 1. 创建独立前端工程

建议：

- `React + TypeScript + Vite`
- `React Router`
- `Zustand`
- `TanStack Query`
- `ECharts`

### 2. Mission Control 页面

必须包括：

- 顶部状态栏
- 左侧 `LLM / Agent` 助手区
- 中央地图主视图
- 右侧策略选择 / 执行控制 / 任务计划 / 事件日志
- 底部轻量仪表盘
- 硬件能力卡
- 加载页 / 初始化进度条

### 3. Mission Report 页面

必须包括：

- 任务摘要
- 路径与轨迹展示
- 指标卡
- `LLM` 总结卡

### 4. 三类执行入口 + 一个占位入口

- `A* Live`
- `RL Live`
- `SimpleAvoid Showcase`
- `Hybrid`（只做 disabled / planned / future 占位卡）

### 5. 正式 POI 来源

请统一读取：

- [city_environ_poi_catalog.v1.json](E:/AUTMS/uav_frontend_workspace/city_environ_poi_catalog.v1.json)

不要直接消费：

- `city_environ_poi_candidates.json`

### 6. RL 状态机边界

前端需要为 RL Live 预留状态机，但不要假装执行侧已经全部落地。请在类型和 mock 中预留：

- `ground_ready`
- `takeoff`
- `climb_to_cruise`
- `rl_cruise`
- `goal_reached`
- `scripted_landing`
- `completed`

说明：
- 当前 execution-side 计划是“地面起飞 -> 自动爬升到 90m -> RL 巡航 -> scripted landing”
- 这条链仍在执行侧完善中
- 前端第一阶段只需要正确表达和占位，不负责实现真实起降控制

## 视觉要求

请严格参考：

- `FlytBase Platform`
- `Skydio Remote Flight Deck`
- `Linear Homepage`
- [WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md](E:/AUTMS/uav_frontend_workspace/WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md)

必须满足：

- 简约、成熟、克制
- 控制台式结构
- 地图是视觉中心
- 左侧 AI 助手长期可见
- 允许轻量科技感
- 加载页带系统初始化 / 游戏式进度条体验

禁止：

- 普通后台风
- 紫色赛博朋克风
- 卡片堆满页面
- 地图太小
- 聊天框喧宾夺主

## 工作方式

1. 先搭结构和 mock，不要先接真实链路。
2. 先完成页面骨架和设计系统，再补细节。
3. 每次改动后，说明你做了什么、当前状态、下一步建议。
4. 如果遇到需要动训练相关文件，必须停下来，不要自行修改。

## 每阶段交付要求

### 第一阶段必须交付

- 一个可运行的前端工程
- `Mission Control`
- `Mission Report`
- 基础路由
- mock 数据
- `A* / RL / SimpleAvoid / Hybrid` 入口卡
- 正式 POI catalog 读取
- 第一版高质量 UI

### 第二阶段先做什么准备，不要真正联调

- 预留 adapter 目录和类型
- 预留真实数据读取接口结构
- 预留 RL 状态机字段和组件占位
- 预留 A* 结果读取和回放组件边界

### 第三阶段先做什么准备，不要真正联调

- 预留 LLM service / voice service 的调用层
- 预留 prompt response、ASR transcript、TTS playback 的状态模型
- 预留任务确认、任务反馈、结果解释的 UI 状态

## 工作策略

1. 先完成第一阶段，不要因为第二、三阶段的信息而过度设计。
2. 但目录结构、类型设计、service adapter 命名要考虑三阶段连续演进。
3. 每次汇报时按“第一阶段当前进展 / 第二阶段预留情况 / 第三阶段预留情况”三段说明。
