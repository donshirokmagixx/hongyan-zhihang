# 系统架构

## 最新架构交接

2026-11-09全面审计见[交接手册](../handoff/README.md)。P2.1C新增semantic_grouping/semantic_diagnostics与离线pipeline/ORB：分组、诊断和检查工件存在，最终closeout仍缺；这些不进入控制循环，不产在线完成证据。新目标架构、BFF生产化、Agent/视点评分与用户流程均在手册中按已有/待实现区分。

## AUTMS 主线与演示入口

**后续范围更新（2026-11-09）**：[原生独立实验决定](../../research/competition_focus_20260923/鸿雁智航_原生独立实验与范围调整_20261109.md) 取消跨项目同回合接管和联合调度。平台统一实验管理，各后端保留自身动力学、观测和控制；通用适配仍为待实现设计。该决定不改变下列当前运行架构和单一控制所有权。

**已核实（源码 / 配置）**：

| 层 | 路径与职责 |
| --- | --- |
| 浏览器 | React、TypeScript、Vite。总控 `/mission-control`、报告 `/mission-report`、研究运行 `/research`。路由和共享选中运行支持按来源呈现历史、诊断和有限观察任务。 [路由](../../uav_frontend_workspace/frontend_app/src/routes/router.tsx) |
| Vite BFF | 同源接口与本地服务代理，研究模式隔离旧 A*/RL 控制入口。旧页面在 `/legacy-demo/control` 与 `/legacy-demo/report`。 [Vite 配置](../../uav_frontend_workspace/frontend_app/vite.config.ts) · [运行时代理](../../uav_frontend_workspace/frontend_app/bff/viteRuntimePlugin.ts) |
| 任务运行时 | Python 3.11。独立 HTTP 接口持久保存普通任务、状态、事件及证据，管理采集、预算和恢复。统一有限观察任务有独立契约、请求身份、精确 run 绑定、报告和核对。 [HTTP 入口](../../autms_runtime/server.py) · [观察任务](../../autms_runtime/observation_tasks.py) |
| AirSim 执行器 | Python 3.8。专用执行服务独占控制，预检、准入、心跳、中断与释放有状态记录。只读采集 worker 与运动控制线程分开。 [执行入口](../../autms_runtime/executor_server.py) · [运动观察](../../autms_runtime/motion_observation.py) |
| 感知与研究 | 独立 Python 3.11 感知进程提供 OpenCLIP、Grounding DINO 和证据相关功能。前瞻建议、几何核验和感知分数属于辅助证据。 [感知入口](../../autms_runtime/perception_server.py) · [前瞻模块](../../autms_runtime/foresight.py) |

数据流为网页 → BFF → 独立运行时 → 只读采集或受控执行器 → AirSim。运行时与感知服务交换观察及模型结果，网页读取各自对应的运行、事件与原始工件。

普通任务记录位于 `research/mainline_20261020/runtime_data/`，包括 SQLite 与任务工件。有限观察契约位于同目录的 `observation_tasks/`，飞行证据、RGBD 和核对信息按对应 run 保存。冻结配置、场景、机体估计、相机位姿及任务身份需要分开解释。旧演示使用原有 POI 和 A*/RL 路径，与研究任务分别记录。

**已核实（源码 / 工件，2026-11-06，P2.0 / 0.4.17）**：`task_evidence.py` 提供有界条件图、历史/当前证据核验、顺序/证据依赖和局部重核范围。`task_verification.py` 从精确普通任务或有限观察任务读取合同、事件及工件，生成独立冻结快照。`runtime_data/task_verifications/` 不作为原任务结果或训练标签的权威来源。POST仅接请求身份、来源及可选前份快照，GET不写入；无动作选择或控制调用。报告面板显式保存和查看逐项依据；校准语义证据生产器仍待接入。[协议](../../research/execution_verification_20261106/P2.0_任务证据与依赖核验协议.md) · [术语](../../GLOSSARY.md)

**已核实（源码 / 工件，2026-11-06，P2.1A）**：新增独立`semantic_dataset.py`，仅供离线全清单/标签/分组/校准冻结与评测，不被Runtime导入、不产任务完成证据。数据包在`research/semantic_verification_20261106/dataset_v1/`，与旧`dataset.py`未审核特征导出和P2.0快照分别保存。原始传感器metadata与运行时事件补充字段各保留来源；先审核数据与适用范围，后续P2.2才接可信生产链。[协议](../../research/semantic_verification_20261106/P2.1_标签与离线核验协议.md)

主线后续架构见 [完整方案第 5—9 节](../../research/competition_focus_20260923/鸿雁智航_完整方案与主线续接计划_v1.0_20261106.md)。其中 DeepSeek 通用语言分工已获接受；语义核验生产器、恢复建议 / 回合协议、自训练组件及扩展适配均为待实现内容。P2.0 快照继续独立保存，不成为动作下发或训练标签的权威来源。

**已核实（P2.1B，2026-11-08）**：`semantic_review.py`纯函数核对父包/目标/原图/标准、理由、声明和ROI，生成新目标规范及离线标签；`workspace.py`审计原父包后原子保存新版本，并以请求内容及父包重建比较保证重复不改字节。本地审核页自包含原图，不依赖BFF/Runtime；`review_versions/`与旧数据隔离。标准修订时不继承旧批准，分组/划分不变；助手草稿不成真值，人工身份为本地明确声明而非账号认证。[审核工作流](../../research/semantic_review_20261106/审核使用与验收说明.md)

## FPV Lab 与 TrustRace Lab

**已核实（源码 / 配置）**：FPV 页面 `/fpv` 通过 Vite 的 `/api/fpv` 访问独立 Python 实验服务。实验比较相同观测输入下的直接更新和时间戳回放，可导入参考与估计轨迹。结果、输入和摘要按 run 保存于 `fpv_lab/runs/`。该链路可独立于 AirSim 运行。[FPV 页面](../../uav_frontend_workspace/frontend_app/src/pages/FpvLabPage.tsx) · [服务](../../fpv_lab/server.py) · [契约](../../fpv_lab/CONTRACT.md)

**历史记录（规划）**：TrustRace 先分别验证四角点位姿与官方 G&CNet 状态反馈；满足两项前置后，再做有限场景的角点观测闭环。Windows 桌面安装包有单独验收标准。FPV Lab v0.1 可提供回放、报告与工件组织参考。[TrustRace Lab v3.0](../../research/fpv_trustrace_20261103/TrustRaceLab_本科工程复现总体方案_v3.0.md)
