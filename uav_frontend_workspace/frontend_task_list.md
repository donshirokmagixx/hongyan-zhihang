# frontend_task_list.md

版本：v1.1  
日期：2026-03-25

## 先读说明

- 先读 [FRONTEND_SYNC_UPDATE_2026-03-25.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_SYNC_UPDATE_2026-03-25.md)
- 再读 [AI_UAV_FRONTEND_HANDOFF_v1.md](E:/AUTMS/uav_frontend_workspace/AI_UAV_FRONTEND_HANDOFF_v1.md)
- 再读 [FRONTEND_CODEX_BRIEF.md](E:/AUTMS/uav_frontend_workspace/FRONTEND_CODEX_BRIEF.md)
- 视觉风格必须参考 [WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md](E:/AUTMS/uav_frontend_workspace/WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md)
- 正式 POI 输入源固定为 [city_environ_poi_catalog.v1.json](E:/AUTMS/uav_frontend_workspace/city_environ_poi_catalog.v1.json)

如旧文档与 2026-03-25 同步说明冲突，以同步说明为准。

## P0

- 创建独立前端工程目录与基础脚手架
- 选择并初始化 `React + TypeScript + Vite`
- 搭建路由，仅保留：
  - `Mission Control`
  - `Mission Report`
- 建立基础目录结构：
  - `pages`
  - `components`
  - `stores`
  - `mocks`
  - `types`
  - `services`
- 实现主控页整体布局：
  - 顶部状态栏
  - 左侧 `LLM` 助手区
  - 中央地图主视图
  - 右侧执行与计划区
  - 底部轻量仪表盘
- 实现结果页基础布局：
  - 任务摘要
  - 路径展示
  - 指标卡
  - `LLM` 总结卡
- 定义核心 TypeScript 类型：
  - `TaskInput`
  - `ParsedMission`
  - `MissionRuntime`
  - `MissionReport`
  - `BridgeStatus`
- 建立 mock 数据：
  - A* 演示数据
  - RL 城市演示数据
  - SimpleAvoid 演示数据
- 接入正式 POI catalog 读取层：
  - 读取 `city_environ_poi_catalog.v1.json`
  - 不直接消费 `city_environ_poi_candidates.json`
- 做出三类演示入口：
  - `A* Live`
  - `RL Live`
  - `SimpleAvoid Showcase`
- 做出 `Hybrid` 入口卡，但仅为占位/未来规划，不做真实执行链
- 做出 `Simulation / HITL / Real-Ready` 硬件能力卡
- 做启动加载页：
  - 系统初始化文案
  - 轻量科技感进度条
  - 不要做成夸张游戏风

## P1

- 把 `LLM` 助手区做成真实任务规划样式，而不是普通聊天框
- 加入任务拆解卡片和优先级排序卡片
- 在地图中加入：
  - 起点
  - POI
  - A* 路径
  - 实际轨迹
  - 当前无人机位置
- 做事件时间线
- 做执行控制区按钮状态逻辑
- 做 SimpleAvoid 小展示卡的单独样式
- 为 `A* / RL / SimpleAvoid / Hybrid` 做差异化状态说明
- 做底部轻量仪表盘卡片：
  - 速度
  - 偏航率
  - 目标距离
  - 障碍距离
  - 任务进度
- 做轻量历史指标展示：
  - `success_rate`
  - `crash_rate`
  - `reward`
  - `fps`
  - `runtime_sec / planned_length_m / min_obstacle_distance_m` 的结果卡或小趋势块
- 预留语音按钮、录音中状态、转写占位提示
- 建立统一 mock adapter 层，屏蔽后续真实接口差异
- 为 RL Live 预留执行状态机字段：
  - `ground_ready`
  - `takeoff`
  - `climb_to_cruise`
  - `rl_cruise`
  - `goal_reached`
  - `scripted_landing`
  - `completed`

## P2

- 新增 `Project Overview`
- 新增 `Strategy Compare`
- 结果页增加路径回放交互
- 增加更多任务模板
- 增加 `Hybrid` 展示卡和架构说明
- 增加第二阶段语音接口壳：
  - `/api/voice/upload`
  - `/api/voice/transcribe`
  - `/api/voice/speak`
- 增加更细的动画与加载状态
- 增加更完整的错误态和空状态设计

## 非目标

- 不修改训练代码
- 不修改 AirSim 环境逻辑
- 不接真实训练进程
- 不接真实 PX4/QGC
- 不在第一阶段做浏览器内嵌 UE 视频流
- 不用浏览器替代 PyQt 详细调试界面
- 不把 `Hybrid` 当成已实现模式
- 不假装 RL 自动起飞/自动降落已经落地
