# 后端、运行链路与真实能力审计

日期：2026-11-09，America/New_York。证据基线为本次交接时的源码、已提交的阶段记录和原运行目录留存工件。本篇未启动服务、模型、仿真、飞行或采集，未重跑运行测试；下面的历史测试数明确保留原日期和范围。

## 1. 必须先建立的判断

1. 已有相当完整的运行身份、观测、控制隔离、工件和核验底座；完整智能取证导航业务尚未跑通。
2. 普通自然语言任务目前只开放 `shadow` 只读采集。`Store.start()` 显式拒绝一般 `flight` 模式。
3. 固定观察任务是另一条已单独验证的有限运动链：NED 固定 +X 0.4m、停稳单组 640×360 RGBD、返回原 home 并降落、释放控制。它不代表普通语言任务已能任意导航。
4. `health` 中 `flight=False`、`visualCompletion=False` 与 `boundedObservationTasks=True` 同时存在是目前刻意表达的能力边界，不应为了让页面显示“可飞”而改成全 True。
5. `E:\AUTMS-source` 是 Git 主源码目录；`E:\AUTMS` 仍保存现有环境、原场景、模型和历史数据库。两者的完整运行迁移尚未验收；不能同时启动各自执行器控制同一个 AirSim。
6. SQLite 权威记录、原始传感器文件、独立核验快照、离线人工标签是不同对象，不可互相覆盖或借用身份。

依据：[版本](../../autms_runtime/__init__.py)、[服务能力](../../autms_runtime/server.py)、[任务启动约束](../../autms_runtime/store.py)、[有限观察契约](../../autms_runtime/observation_tasks.py)、[源码导入检查](../source_import_checks.json)。

## 2. 当前真实技术架构

```text
React/TypeScript 页面
    │ 同源 HTTP，前端读取运行投影
Vite BFF（5174，研究/旧演示分别隔离）
    │
任务运行时（5180，Python 3.11 设计环境）
    ├─ SQLite + JSON/JSONL/图像/深度工件
    ├─ 持续只读采集子进程（旧 Python 3.8 SDK）
    ├─ 独立感知服务（5181，Python 3.11，当前 CPU）
    └─ 专用执行服务（5182，Python 3.8，单控制写入者）
           └─ AirSim RPC（41451）→ CityEnviron

独立 FPV 服务（8790）← /api/fpv ← FPV 页面（入口 5175）
```

### 2.1 不是当前实现的技术栈

- 当前服务用 Python 标准库 `ThreadingHTTPServer`，不是 FastAPI、Django、Flask、ROS 服务或消息总线。
- 数据库存储是 SQLite/WAL，核心业务记录大量放在 JSON 文本列中；没有 PostgreSQL、Redis、分布式队列、用户租户系统。
- FPV 服务是独立的数值实验与轨迹分析服务，不是已完成的全视觉竞速仿真器。
- Electron 桌面壳、可安装运行时包、多仿真原生适配、RAG 恢复记忆、真正执行修复动作的 Agent 均为后续工作。

协调审计在本轮只读核对本机：默认 Python 3.11.9、旧 AirSim 环境 Python 3.8.20、原感知环境 Python 3.11.9，约 15.73 GiB RAM、RTX 5060 Laptop 8151 MiB 显存。这是当前机器事实，不追认先前未记录解释器版本的测试，也不意味着已验证 GPU 感知或完整训练吞吐。

### 2.2 分层中值得保留的设计

- Web/BFF 不直接发飞控 RPC，关闭浏览器不应等价于终止或重发运行任务。
- AirSim SDK 与 CPU 感知分别隔离环境，避免旧训练依赖和新推理依赖互相破坏。
- 数据占用锁与飞行控制锁分离。进程退出、任务结算、控制释放分别判断。
- 模型结果必须关联精确观测和来源，不能在页面上把“最新返回”附着到另一帧。
- 新核验结果保存为独立快照，不改原任务的语义结果或成本。

## 3. 核心模块地图：接手应该从哪里看

以下路径均相对于源码仓库根；本篇链接可以直接进入对应模块。

| 模块 | 当前核心逻辑 | 能力与边界 |
| --- | --- | --- |
| [server.py](../../autms_runtime/server.py) | 本地 HTTP 路由、健康、任务、报告、观察任务、核验与诊断 API | 本地服务入口；不直接决定运动 |
| [engine.py](../../autms_runtime/engine.py) | `Runtime` 组合 Store、采集会话、观察任务、核验、几何调查；任务线程与预算 | 编排职责集中，是后续拆分重点 |
| [store.py](../../autms_runtime/store.py) | SQLite 事务、任务状态、事件、单运行槽、JSONL 导出与恢复 | 数据权威；保留已有事件语义 |
| [semantics.py](../../autms_runtime/semantics.py) | 关键词/中文双字切片检索、离线解析、在线结构化 LLM 解析、候选 POI 校验 | 保留否定、顺序、数值与参照；没有完成目标定位闭环 |
| [configuration.py](../../autms_runtime/configuration.py) | 注册配置、规范化摘要、任务/观测版本绑定 | 当前配置是只读影子范围，不是运动许可 |
| [capture_session.py](../../autms_runtime/capture_session.py)与[capture_worker.py](../../autms_runtime/capture_worker.py) | 每任务持续只读采集子进程、激活握手、请求身份、有界响应队列 | 一个 outstanding RPC；不能与飞行控制线程混用同一 SDK 客户端 |
| [capture_recovery.py](../../autms_runtime/capture_recovery.py)、[budgets.py](../../autms_runtime/budgets.py) | 请求/存储预算、退出核对、残缺工件与费用结算 | 超时不等于任务未发出；幂等恢复必须保留 |
| [executor_server.py](../../autms_runtime/executor_server.py)、[executor.py](../../autms_runtime/executor.py) | 专用执行服务、单控制线程、心跳与状态机 | 旧 Python 3.8 环境，单一控制所有权 |
| [flight_adapter.py](../../autms_runtime/flight_adapter.py)、[control_lock.py](../../autms_runtime/control_lock.py) | SDK 适配和工作区控制锁 | 控制锁路径随工作区变化；两根目录不会天然共享一把锁 |
| [vertical_trial.py](../../autms_runtime/vertical_trial.py)、[vertical_trial_service.py](../../autms_runtime/vertical_trial_service.py) | 有界起降/横移状态机、保存档案、准入与终止 | 历史诊断演进形成，尚不是任意路径控制器 |
| [observation_tasks.py](../../autms_runtime/observation_tasks.py) | 持久化有限观察合同、请求身份、精确 native run 绑定、启动/取消/核对/报告 | 仅支持 `checkpoint_rgbd_return_v1`；无任意路线、暂停、空中交接 |
| [motion_observation.py](../../autms_runtime/motion_observation.py)、[motion_capture_ledger.py](../../autms_runtime/motion_capture_ledger.py) | 停稳窗口触发单组 RGBD，运动与采集账本衔接 | 不延长已审核窗口，不把“收到图片”当语义完成 |
| [perception_server.py](../../autms_runtime/perception_server.py)、[perception.py](../../autms_runtime/perception.py) | 冻结模型清单、工件哈希、OpenCLIP、Grounding DINO 与几何分析 | 当前 CPU、单请求、一次驻留一个大模型；尚未校准语义完成 |
| [geometry.py](../../autms_runtime/geometry.py)、[regions.py](../../autms_runtime/regions.py)、[voxel_geometry.py](../../autms_runtime/voxel_geometry.py) | 深度反投影、区域体积、路径扫掠与未知空间判断 | `check_path` 明确 `executionEligible=False`，仅 shadow 几何诊断 |
| [surveys.py](../../autms_runtime/surveys.py)、[survey_worker.py](../../autms_runtime/survey_worker.py) | 区域几何调查和报告、版本和证据关联 | 几何证据不是目标语义标签 |
| [vehicle_components.py](../../autms_runtime/vehicle_components.py)、[vehicle_asset_geometry.py](../../autms_runtime/vehicle_asset_geometry.py)、[vehicle_envelope.py](../../autms_runtime/vehicle_envelope.py) | 机体组件/网格/包络、坐标和误差依据 | 诊断与包络审核职责，不能直接当产品主操作 |
| [contact_evidence.py](../../autms_runtime/contact_evidence.py)、[environment_evidence.py](../../autms_runtime/environment_evidence.py) | 场景/接触证据来源、快照与核对 | 用于排除错误前提，不等于碰撞规避策略 |
| [base_admission.py](../../autms_runtime/base_admission.py)、[horizontal_admission.py](../../autms_runtime/horizontal_admission.py)、[vertical_preflight.py](../../autms_runtime/vertical_preflight.py) | 真实环境前提、审核来源、一次性准入与时效检查 | 不允许换 run 后重用旧准入 |
| [ground_recovery.py](../../autms_runtime/ground_recovery.py)、[scene_retirement.py](../../autms_runtime/scene_retirement.py) | 中断后接地/控制释放证据核对及场景结束归档 | 不能用删除锁或重置场景代替成功恢复 |
| [task_evidence.py](../../autms_runtime/task_evidence.py) | 纯条件图、历史/当前证据、依赖与局部重核范围 | 无动作选择和飞控调用 |
| [task_verification.py](../../autms_runtime/task_verification.py) | 普通任务与有限观察任务来源适配、前缀一致性、快照保存和幂等 | 快照不是原结果或训练标签权威 |
| [semantic_dataset.py](../../autms_runtime/semantic_dataset.py)、[semantic_grouping.py](../../autms_runtime/semantic_grouping.py) | 离线清单、分组、审核、校准冻结及评价基础 | 不被当前 Runtime 接入作为在线语义完成 |
| [semantic_diagnostics.py](../../autms_runtime/semantic_diagnostics.py)与[P2.1C 编排入口](../../research/semantic_diagnostics_20261108/pipeline.py) | 保守参考隔离、实际 ORB 全图比较、严格诊断报告校验 | 已有 P2.1C 工件与检查；最终保全收尾缺失，仍不是语义完成判据 |
| [semantic_review.py](../../autms_runtime/semantic_review.py)与[审核工作区工具](../../research/semantic_review_20261106/workspace.py) | 父包/图像/标准绑定、明确人工声明、新审核版本与重复导入核验 | 工具已完成，数据覆盖仍不足 |
| [foresight.py](../../autms_runtime/foresight.py) | 预测截止时刻、版本、兑现匹配与误差记账 | 没有已训练预测网络；不是 ForeFly 完整复现 |
| [dataset.py](../../autms_runtime/dataset.py) | 从完整性检查后的 OpenCLIP 工件导出旧特征行 | 与新充分性标签数据协议分别说明，不能混为同一真值集 |
| [demo_launcher.py](../../scripts/demo_launcher.py)、[fpv_launcher.py](../../scripts/fpv_launcher.py) | Node、解释器、场景、服务身份检查、启动/恢复入口 | 有硬编码与跨工作区迁移债务 |

## 4. HTTP API 和数据归属

### 4.1 主要 API 家族

正常前端经同源 BFF 访问，不要绕过运行时从页面拼接飞控请求。下表是源码中的当前家族，详细字段以服务和专项契约为准，不能从中文按钮名猜请求体。

| 服务 | 路由家族 | 用途 |
| --- | --- | --- |
| Runtime 5180 | `GET /api/runtime/health` | 工作区、版本、实例、能力、未决作业与运行占用 |
| Runtime | `/api/runtime/configurations`、`/regions` | 注册只读配置与候选几何资料 |
| Runtime | `/api/runtime/missions`、`/{id}/start`、`/{id}/commands`、`/{id}/report` | 创建/运行只读任务、命令与报告 |
| Runtime | `/missions/{id}/analyze`、`/check-path`、`/surveys` | 感知、几何与调查；成功响应不代表导航完成 |
| Runtime | `/missions/{id}/reconcile-capture` | 只读采集中断账本核对 |
| Runtime | `/api/runtime/observation-tasks`、`/{id}/start`、`/abort`、`/reconcile`、`/report` | 固定观察任务独立身份空间 |
| Runtime | `/api/runtime/task-verifications`、`/{id}` | 显式保存核验快照、列举与读取 |
| Runtime | `/base-admissions`、`/horizontal-admissions`、`/vertical-trials`、`/horizontal-trials`、`/horizontal-observation-trials` | 受限运动前置与专项状态，不作为通用规划 API |
| Runtime | `/executor`、`/executor/diagnostics`、`/camera-collections`、`/contact-evidence`、`/environment-evidence` | 高级工程诊断与环境证据 |
| Executor 5182 | `/api/executor/health`、`/vertical-trial`、`/horizontal-trial` 及各自 POST 受控入口 | 执行器内部协议；实例、控制与准入检查 |
| Perception 5181 | `GET /api/perception/health`、`POST /api/perception/analyze` | 模型就绪和分析，无飞行控制 |

核验列表查询绑定 `kind/sourceId/runId`；普通 `mission-…`、有限 `observation-task-…` 与原生 `vertical-…` 不是可互换字符串。读历史记录不得隐式恢复运动或重新计费。

### 4.2 存储实情

原运行目录默认数据根：`E:\AUTMS\research\mainline_20261020\runtime_data`。

- `runtime.sqlite3`：`missions`、`events`、`control_lease`、`execution_diagnostics`、`camera_jobs` 表；SQLite 开启 WAL。任务主体目前是 JSON 文本，不是完整规范化关系模型。
- `missions/<mission-id>/events.jsonl`：可从 SQLite 导出的事件副本，采用临时文件替换。不要单独改 JSONL 然后宣称权威状态已更新。
- `missions/<mission-id>/observations/`：图像、深度、metadata 与采集工件。按所属 run、请求和哈希验证。
- `observation_tasks/`：固定观察任务的持久合同和请求/运行关联。
- `task_verifications/`：独立核验快照；历史/当前有效性在快照中分别判断。
- 各原生诊断归档、`*_unresolved.json`、worker/控制锁：记录尚未被证明结清的执行与采集状态，不是可随意清理的缓存。
- 研究 `dataset_v1`、`review_versions`：清单和审核版本，原始工件保留原处；版本生成不回写旧标签。

完整数据和部分嵌入图片审核页面没有进入源码仓库。[外置资源清单](../external_resources.json)和[源码仓库说明](../../README.md)解释了新克隆的边界。`Store` 初始化会建目录和数据库，因此用它做所谓“只读检查”前要确认目标，避免在错误根目录造出一套空状态。

### 4.3 身份、时钟和版本

需要保留 `missionId/runId/observationId`、任务/计划/命令版本、场景/地图/传感器/home 版本、配置摘要、worker 代际与时钟会话。仅比较任务 ID 或文件名不够。

仿真传感器时间、进程单调时钟和持久化 UTC 时间承担不同职责。跨进程重启不能拿旧单调时钟做新鲜度保证。历史图像可用于离线诊断，但不能自动成为“当前新鲜”证据。

## 5. 已跑通与尚未跑通的业务清单

### 5.1 已有实现和原阶段验证

- 自然语言结构化解析入口、离线保守解析、澄清与未知 POI 拒绝。
- 独立任务服务、事件和预算、持久只读采集、精确来源回放。
- 冻结 OpenCLIP / DINO / 几何分析接口，模型版本及图像哈希关联。
- 有界起降、机体/接触/环境/路径诊断与控制隔离；能力分别看专项记录。
- P1.12 固定观察任务三页链路和有限实际运动；运动、采集与语义分开结论。
- P2.0 条件、依赖、时效和独立核验快照。
- P2.1A/B 数据清单、审核工具、实际首批人审和新版本保存。
- P2.1C 已有保守分组、参考隔离、真实 12 对全图 ORB 与离线报告检查；最终保全/阶段收尾证据缺失，详见下节，不能仍笼统称整个 P2.1C 未做，也不能宣布最终验收。
- FPV Lab 合成状态估计、轨迹导入、比较、回放与导出。

### 5.2 目前没有闭环的关键部分

| 缺口 | 当前容易误解的东西 | 真正还需完成 |
| --- | --- | --- |
| 可靠语义完成 | DINO 框、CLIP 分数或成功采图 | 任务条件标签、独立校准/测试、可信语义生产器 |
| 语言目标导航 | 已输出候选 POI/路径点 | 目标候选与视觉反馈更新、可执行路径及控制验收 |
| 主动观察 | `policy.decide()` 的影子俯仰建议 | 缺项识别、合法候选动作、执行后新增证据与效果判定 |
| 局部恢复 Agent | P2.0 的“局部重核范围” | 选择修复动作、预算、身份和执行回合、结果更新 |
| 自训练决策组件 | 预训练权重或模型文件下载 | 自有恢复数据、MLP 训练、独立效果和实际动作影响 |
| 前瞻能力 | ForecastLedger 能接收预测向量 | 因果数据、训练预测头、兑现测试与业务增益 |
| 基地视觉归巢 | Bee-Nav 技术方案 | 原生算法/数据复现及适用区实验；不要求接管主线 |
| 视觉竞速 | FPV 轨迹图或理想 PnP | 真角点数据、官方 G&CNet、角点闭环和风险控制分别验收 |
| 桌面软件 | `.cmd` 一键启动和网页 | Electron 壳、运行时/资源配置、进程生命周期、安装/升级/卸载 |
| 多后端平台 | 可以写多个脚本 | 标准实验描述、环境检查、启动取消、工件和各任务评价适配 |

## 6. 数据与语义核验的真实瓶颈

当前施工路口标准是“道路汇合核心、最近斑马线、相邻路缘结构清楚可辨”。不额外要求识别施工设备或文字。

历史清单包含 74 帧、32 份 RGBD、14 个 run 候选组、222 项条件。2026-11-08 已登记用户实际七图审核：六图符合，第三图只有楼体侧面、必要区域不满足；共 18 项支持、1 项违反、203 项仍未知。第三图目标身份与目标取证画质保持未知，不能推导成不存在目标或图片质量差。

**本轮从其他主线聊天及实际工件恢复的增量：P2.1C 已推进，但未最终收尾。** [P2.1C 说明](../../research/semantic_diagnostics_20261108/P2.1C_分组隔离与离线基线.md)、[进度](../../research/semantic_diagnostics_20261108/progress.json)、[分组审计](../../research/semantic_diagnostics_20261108/analysis_v1/group_audit.json)和[开发报告](../../research/semantic_diagnostics_20261108/analysis_v1/development_report.json)已存在。14 个采集分量保守合并成 13 个风险分量，参考/查询关联组含 8 帧；原 71 unassigned/3 reference 的角色保持。4 张预选查询 × 3 张参考产生 12 对全图 ORB，侧面不足图三对均为 0；其他图得到不同内点数，但没有选择阈值。

两解释器各 94 项相关检查和真实报告 11 项检查有通过工件，ORB completion 为 completed；开发报告明确 `development_diagnostic_only`。然而 progress 仍为 `group_audit_and_development_diagnostics_in_progress`，说明中引用的 `validation/closeout.json` 在原运行目录和源码目录均不存在。因而必须先补核原始保全/收尾，不能重写旧文件声称那份 209 源保全已在当时完成，也不要重新执行已经完成的 CV 匹配来替代缺失的收尾事实。

必须继续处理：

1. 沿用 P2.1C 已形成的 13 个保守风险分量，继续审核其余空间、路线、模板族与近邻独立性；缺少关联不证明相互独立。
2. 补独立正反例及难例，参考与相近路线整体隔离，增强后代跟随父样本分组。
3. 固定目标条件和标签协议，再在校准集选阈值，独立测试集只做最终评价。
4. 使用实际当前任务对应的基线分数。已有三帧同地面 run 的 OpenCLIP 特征、单帧 tree/building 检测不是施工路口充分性模型。
5. 12 份早期深度缺原哈希、9 份 metadata 与事件有补充字段差异，保留来源，不补写旧历史来制造完整性。
6. 在线生产器输出只支持它已经校准覆盖的条件，超出范围返回未知。

**不要再要求用户重复填写已完成的七图审核。** 可以新增独立数据和新条件，但不能把过去的人工声明重置为待做。

依据：[数据缺口](../../research/semantic_verification_20261106/首批审核入口与数据缺口.md)、[已完成人审](../../research/semantic_review_20261106/human_review_20261108/审核记录与续接.md)、[P2.1 协议](../../research/semantic_verification_20261106/P2.1_标签与离线核验协议.md)。新源码克隆中相对链接的原图可能未随仓库分发，实际原件留在 `E:\AUTMS`。

## 7. 需要正视的架构债务

### 7.1 集中编排与状态机过长

本轮通过 AST 静态统计，源码未改：

| 文件/函数 | 规模 | 具体风险与重构方向 |
| --- | --- | --- |
| `vertical_trial.py` | 914 行；`tick()` 175 行 | 起飞、位移、采集窗口、返航、降落、异常处理集中；提取明确阶段及纯状态转移，保留原事件与终止事实 |
| `executor.py` | 415 行；`tick()` 207 行 | 控制推进集中；分离 SDK 动作适配、心跳、阶段判断与归档 |
| `engine.py` | 679 行；`_run()` 145 行 | 组合过多诊断服务与业务入口；把任务应用服务、查询服务、恢复与预算编排拆开 |
| `server.py` | 298 行；`dispatch()` 231 行 | 大型条件分支路由、请求校验和投影混合；提取按领域路由与统一错误协议 |
| `ground_recovery.py` | 404 行；`_validate_archive()` 191 行 | 各类归档校验集中；提取带类型的来源校验器，不能删减证据检查 |
| `base_admission.py` | 377 行；`build_profile()` 146 行 | 准入事实和配置装配混合；分离输入事实、规则判断、持久化 |
| `scripts/demo_launcher.py` | 382 行；`main()` 302 行 | 检查、场景、进程、网页与升级顺序耦合；提取资源解析、健康检查、进程监督 |

规模是维护风险的证据，不代表这些文件功能都错误。应先锁定契约和特征测试，再按职责拆分；不能在缺少真实运行回归时同时换框架、换状态机、改协议和重做 UI。

### 7.2 当前结构的其他债务

- 业务配置和工具源码分散在按日期命名的 `research` 目录，实际运行依赖文档研究区域；重构时要先整理依赖清单再移动，不能整目录忽略。
- 跨 Python/TypeScript 重复声明协议；需要明确版本化 schema 与兼容策略，逐步校验或生成类型，避免两侧自己猜字段。
- SQLite JSON 列便于初期演进，但字段迁移、索引查询与并发语义依赖 Python。需要先定义版本迁移和只读历史兼容，再决定是否规范化表结构。
- `Runtime.operations`、Store 锁、进程锁和执行器锁各有职责；未来拆服务必须核对锁顺序与网络调用范围，不能只减少代码行数。
- 模型 `ready()` 的 configured/loaded 状态与真正文件可用、推理可用不同；资源管理应区分已配置、已下载、哈希通过、已加载和推理失败。
- HTTP 主要面向单机 loopback，没有多租户权限、远程 worker 授权、配额调度及持久队列。当前桌面定位可以接受，不能直接绑定公网地址就当成熟多人平台。
- 暂无统一实验注册表和进程生命周期管理。多后端先做一个作者原生样例，避免一次性抽象整个机器人栈。
- 部分服务设置、场景路径、模型本机路径、Python 解释器仍绑定原电脑。当前感知 venv 还复用系统包，并非完整可搬运环境。
- 历史手册按阶段累积，含旧版本和已被替代状态。应保留原证据，给新接手者一个当前入口，不大规模重写历史来造成“始终一致”的假象。

## 8. 正确运行方式与迁移约束

### 8.1 先区分三个操作目标

- 查看已有记录：不需要为了看报告重启场景或重飞。
- 启动完整演示环境：只代表环境可用，还需新任务与相应动作前提。
- 验收新动作：必须有精确运行身份、新请求、新证据和独立结束核对。

### 8.2 当前已知入口

以下从**原运行目录**执行。首次接手先读[环境页](../memory/ENVIRONMENT.md)和[运行手册](../../autms_runtime/README.md)，不要在缺资源的新目录直接尝试完整演示。

```powershell
Set-Location -LiteralPath 'E:\AUTMS'
.\START_RESEARCH.cmd --check-only
# 确认资源与状态后，启动研究链：
.\START_RESEARCH.cmd --no-browser
```

`--check-only` 不启动网页或仿真，但会写启动检查日志。正常研究入口可打开 `/research`；总控和报告分别为 `/mission-control`、`/mission-report`。旧 A*/RL 演示用 `START_DEMO.cmd`，FPV 用 `START_FPV.cmd`、`STOP_FPV.cmd`。

存在旧版且满足空闲等条件时，现有升级入口是：

```powershell
.\START_RESEARCH.cmd --upgrade-idle --no-browser
```

升级器会检查工作区、进程创建身份、任务空闲、接地、释放和未决标记；不是强制杀进程命令，不能与 `--check-only` 合用。

可用只读健康接口核对当前事实：

```powershell
Invoke-RestMethod 'http://127.0.0.1:5180/api/runtime/health'
Invoke-RestMethod 'http://127.0.0.1:5182/api/executor/health'
Invoke-RestMethod 'http://127.0.0.1:5181/api/perception/health'
```

比较服务名、版本、workspace、实例、能力和 pending 状态。端口有响应或 HTTP 200 不等于属于当前工作区。本篇未请求健康接口；根协调审计本轮核查 5174/5175/5180/5181/5182/8790/41451 均无监听，不应继续写“网页现在已启动”。后续接手仍须重新检查，旧健康记录只作历史。

### 8.3 新源码目录要补的迁移工作

1. 启动器硬编码 `E:\anaconda\envs\airsim_drl\python.exe` 与 `E:\anaconda`；`capture_session.py` 等也有旧解释器路径。集中到本机环境配置，同时保持 Python 3.8/3.11 分离。
2. 场景当前按 `ROOT/A_No_CNN 150K/CityEnviron/.../CityEnviron.exe` 定位，新源码目录没有该场景。改为显式外部资源映射，不能把缺场景当 SDK 无法工作。
3. 模型清单包含本机路径，应与固定模型版本/摘要分开；新目录重建或配置感知解释器，不能直接复制 venv。
4. Node 依赖按锁文件恢复；定制 SB3 固定在来源版本，不换成 pip 最新版。
5. 先保持旧服务及任务状态可追溯，合法停止和释放，再切换新服务。不能复制旧锁/PID/一次性准入来继承执行权。
6. 验收顺序：配置/导入/构建 → 只读服务与真实取图 → 原有限运动专项。每层结论单独记录。

## 9. 已踩过的坑与必须保留的经验

| 问题/失败现象 | 教训与正确处理 |
| --- | --- |
| 当前打包 CityEnviron 忽略 `-settings=` | 启动器用独立工作目录中的 `settings.json` 加载研究 RGBD 配置，并核对实际尺寸及生效设置。不要反复往命令行塞参数或覆盖用户全局设置 |
| 已有场景相机配置与研究任务不符 | 明确报告不符，按身份关闭/重开对应场景；不能把不同尺寸图像当同一传感器版本 |
| 旧 Python 3.8 Conda `_sqlite3.pyd` 找不到 sqlite3.dll | 执行服务已用局部 `os.add_dll_directory` 解析既有 Conda DLL，仅导入时使用；不乱复制 DLL 或永久改 PATH |
| AirSim Future `.join()` 没呈现已保存 RPC 错误 | 旧 M1 记录要求读取 `.get()` 并核对遥测。命令返回不等于已到达或合法释放 |
| `reviewed_source_expired` 导致有限观察中断 | 热修要求采集路线准入时来源至少余 45 秒；后来成功运行与失败运行分别保存。不要重用过期审核 |
| 运动结束但任务没有核对 | P1.12 已在 2026-11-06 显式 reconcile；原运动/采集档案保留，语义仍未知。不要重发同一启动去“补成功” |
| 相机位置被误当机体路径 | 图像响应 pose 是相机位姿；机体来自 `getMultirotorState.kinematics_estimated` 且异步，不自动生成标定外参或地面真值 |
| 前视楼体图片没见到取证区域 | 只能说明当前取证不足，不能证明目标不存在；这是主动观察问题的真实来源 |
| ORB 内点、CLIP 相似度被当可靠语义阈值 | 仅为诊断；要按任务标签、校准及独立测试建立判据 |
| 旧网格提取崩溃、仅碰撞占用栅格漏障 | 历史 A* 应检查深度扫描与地图范围；旧二维固定高度演示及 clamp 辅助不能外推成可靠三维导航 |
| 存在锁/未决标记就手动删除 | 先验证 worker 创建身份、退出和档案，再按 reconcile 流程处理；标记是事实待核对，不是坏缓存 |
| 根据 HTTP JSON 键顺序或动画首帧断言失败 | 2026-11-06 核验脚本修正比较/等待逻辑，未修改生产事实；不要为了测试通过重复保存或改原任务 |
| 一次测试通过就称全系统完成 | 临时数据、模拟 SDK、浏览器 mock、真实读图与实际运动是不同证据层，不可互相替代 |
| 记忆页停在 P2.1B，其他聊天和代码已经有 P2.1C | 同时核对源码、实际报告与最后聊天；本轮找到了已做的离线诊断，也发现文字引用的 closeout 工件不存在。接手先核收尾，避免重做或错误宣布完成 |

另外，AirSim 使用 NED：x 北、y 东、z 向下；固定 NED +X 不是机头前方。世界、机体、相机、mesh-local 坐标不能混用；没有确定参照时先保留未知或澄清。

## 10. 下一任应如何继续：具体工作包与验收

### 工作包 A：数据和可信语义生产（接续 P2.1）

先核 P2.1C 缺失的最终保全/阶段收尾，再承接已有审核版本、13 风险分量、清单、图像原件和标准；继续完成独立覆盖后固定校准与测试。交付收尾缺口处理记录、数据卡、分组/标签版本、校准配置和独立错误分析。不要重复首批七图人审或已完成的 12 对 CV 匹配，也不复用这些相近资料生成漂亮准确率。

### 工作包 B：软件恢复回合（P2.2）

先把“缺失条件 → 允许候选 → 新请求/新观测 → 新核验”贯通。LLM 可提供结构化建议，执行器只接受通过检查的现有动作。每回合记录任务/计划/观测/版本、预算和结果。故障用例包含迟到建议、重复请求、丢回复、服务重启、数据写入失败和观察过期。

### 工作包 C：视向与有限短步（P2.3/P2.4）

依相机配置与现有机体结构验证停稳视向，核查候选点的路径扫掠体积、机体包络、定位误差和制动。先单点，再有限多点；姿态与动作参数经实际证据确定。业务上验证是否补齐指定取证条件，物理上独立验运动、控制释放与结束。

### 工作包 D：自训练恢复评分（P2.5）

用户已选择首个训练目标为恢复评分。以真实执行的动作/结果训练小 MLP，输入缺项、可见性、几何、历史和候选成本，输出动作效果评分。先规则基线积累数据，再离线、影子、受限闭环。没有执行过的动作不能随意补成“最优”标签，API 生成示例不是必需依赖。

### 工作包 E：维护性与桌面基础

并行整理本机资源配置、版本化接口、领域服务和实验适配契约。优先拆 launcher/路由/Runtime 应用服务，不改变已验证状态机的行为。桌面包装只在本机资源检查、服务生命周期和只读演示通过后推进。多原生后端依次独立验收，不恢复已取消的联合飞行任务。

## 11. 不应推倒或擅改的区域

- 已验收的控制所有权、准入、版本/时效、worker 注册、预算和幂等核对不能为了页面顺畅而绕过。
- 已结束运行、原始图片/深度、历史事件、原准入和失败档案不回写；新行为用新任务和新版本。
- 不把所有 `unknown` 映射为失败或成功；产品应帮助用户理解它，而不是抹去它。
- P2.0 底座和首批人审无需重做。真正优先级是补可靠语义、有效观察和恢复闭环。
- 旧 A*/RL 和新研究链路不得混用控制入口；多执行器同时接一个 AirSim 不因各自运行在不同工作区就变得安全。
- 废弃联合任务、课堂定位和 MonoRace 作为全平台首套实验的方向不应因读到旧方案再次恢复。

## 12. 验证记录应怎样理解

| 日期/范围 | 原记录 | 结论限制 |
| --- | --- | --- |
| 2026-11-06 P2.0 | Python 3.11 全套 1004 项无失败/1 权限跳过；Python 3.8 专项 531 通过；网页 34 项 | 核验底座、真实来源读取与保全，不是新飞行或语义效果 |
| 2026-11-08 P2.1B 工具 | 双解释器各 57、浏览器 27、本机 Edge 文件模式 6 项通过 | 人审工作流与导入工具，不是分类器准确率 |
| P2.1C 已有工件，本轮恢复 | 双解释器各 94 项、真实报告 11 项、ORB 12 对 completion 存在 | 开发诊断；progress 仍 in_progress，说明中最终 closeout 工件缺失，未判最终验收 |
| 2026-11-09 源码导入 | 编译、39 项证据、22 项审核、前端 build/test:p0 通过 | 新源码目录纯软件检查；命令 `python` 的版本未在导入检查摘要中记录，不能据此宣称再次验证双解释器 |
| 本轮交接审计 | 源码、配置、文档与 AST 规模静态核查 | 未启动服务/仿真，未调用模型或飞行，运行测试未运行 |

原阶段证据优先查 [P2.0 验收](../../research/execution_verification_20261106/P2.0_阶段验收与续接.md)、[人审记录](../../research/semantic_review_20261106/human_review_20261108/审核记录与续接.md)和[导入检查](../source_import_checks.json)。历史截图、测试数量或旧 PID 不代表接手时的实时部署状态。
