# AUTMS 研究运行时

## 0.4.17：任务证据与依赖核验（2026-11-06）

新增独立证据核验快照；按既有任务、精确 run 和原始工件重建条件支持，区分历史事实、当前有效期、证据依赖与执行顺序。普通任务的目标、关系及硬约束需要校准核验器，目前保持未知。固定观察任务可核对到访、RGBD 保存、返回和控制释放，语义目标仍未知。快照不改原任务结果、成本或训练标签，也不执行恢复动作。

- `POST /api/runtime/task-verifications`：只接受 `requestId`、`source: {kind, id, runId}` 与可选 `previousVerificationId`；source.kind 为 `mission` 或 `observation_task`。同请求返回原快照，不刷新核验时刻。
- `GET /api/runtime/task-verifications?kind=…&sourceId=…&runId=…`：同来源列表；未启动任务的查询写 `runId=`（POST 的 source.runId 使用 JSON `null`）。
- `GET /api/runtime/task-verifications/{id}`：读取冻结快照。网页报告中的“保存证据核验快照”是显式写入入口，打开报告只读取。

快照存于 `runtime_data/task_verifications/`，与原任务记录分开。来源变化或不一致时拒绝保存；活动任务、未核对原生任务不接受新快照。有限配额为全局256份、同来源32份、单份2MiB。具体契约与本轮验收见 [P2.0 协议](../research/execution_verification_20261106/P2.0_任务证据与依赖核验协议.md)。实际服务版本仍以当前 health 和实例身份为准。

## 早期版本说明（以下保留原阶段范围）

独立于浏览器和 Vite 的本地任务服务。巡检任务仍只读采集；新增可以实际控制仿真飞机的独立原地起降诊断。研究巡检自动导航、已校准视觉完成和已训练预测模型尚未开放。

0.4.1 新增冻结运行配置和观测格式 3.0；0.4.2 接入复用采集进程和预算账本。最近真实起降验收仍为 0.4 的原地诊断。

2026-10-25 主任务服务与执行器已从 0.4.1 受控升级到 0.4.3，网页真实三帧采集、1 字节预算阻断及重复核对通过。新增数据目录/采集锁、worker 激活登记、请求身份和中断成本核对；没有新增飞行、目标完成判定或模型训练。以后仍以 health.version 判断实际运行版本。

同日已完成 0.4.3 → 0.4.4 空闲升级，新增低空区域与完整折线路径的只读几何核验。默认采集配置保持不变。新建任务时选择“低空候选区域与路径影子核验”，可展开“低空区域与路径预检查（只读）”；每行输入 NED 米坐标 x,y,z。假设起点必须明确选取；真实起点取已记录机体估计，不取相机位置。保存结果进入同任务事件、成本和报告事件游标。

同日已升级至 0.4.5。已结束采集且绑定区域快照的任务，可在“低空几何证据整理与复核（只读）”整理已保存 RGBD：独立 Python worker 只读深度，输出表面点、候选体积的观测支持和待补依据；表面点与空白区都不自动成为自由空间。完整证据可下载 JSON 或查看 X–Z 投影。复核仅接受“需要更多证据／不采纳”，绑定源工件摘要，不改区域、基地或飞行权限。

接口：`GET/POST /api/runtime/missions/{id}/surveys`，`GET .../surveys/{surveyId}`，`GET .../{surveyId}/artifact`，`POST .../{surveyId}/reviews`。创建只接受 `clientRequestId` 和可选 `observationIds`（1–6 个，默认最近三帧）；同请求身份与同输入不重复整理。独立账本每任务最多 12 份，每份工件上限 2 MiB、计算子进程最多 15 秒，保留失败/中断请求成本；不修改历史任务 usage。健康字段 `surveyPending` 阻止整理过程中升级；重启把未结束作业标为中断，不重放只读计算或采用未登记工件。worker 的处理路径只读取源数据并输出 stdout，不写任务文件、不调用控制或网络接口。

已用 0.4.4 的真实三帧生成首份证据包：三个来源只有一个相机位置/方向，六个候选体积保持 unknown。下一阶段先做地面多方向相机采集与恢复验证，再补低空通行依据。启动器仍会做既有相机健康探测；它不生成任务观测或进入证据包采集账本。

新增 `GET /api/runtime/regions` 与 `POST /api/runtime/missions/{id}/check-path`。POST 支持 `startSource`（hypothetical/recorded_body）、`waypoints`、`frame`（airsim_ned）、可选 `observationId`；拒绝客户端区域覆盖和动作字段。完整路径最多 64 点（真实机体模式至多 63 个后续点），坐标绝对值上限 1000000 米。新任务的 maxPathChecks 默认 20，可设 0–100；预算耗尽返回 400，沿用既有预算错误处理。

区域和机体裕量均未完成实测审核，未列出的空间保持未知；算法连续检查各线段的包络、障碍、禁入和自由空间覆盖。clear 仅表示该版本体积配置内几何可覆盖；所有结果均 executionEligible=false、controlApplied=false，不授予飞行或完成证据。当前基地附近候选配置没有已审核自由体积，预期返回 unknown；接地起点超出所声明空域时返回 blocked，这不等于检测到实际撞击。新增模块未调用飞行 RPC，最近真实起降仍为 10 月 23 日。

## 使用

双击桌面“启动 AUTMS 研究运行”，或 `E:\AUTMS\START_RESEARCH.cmd`。浏览器地址：http://127.0.0.1:5174/research 。

1. 选择在线语义解析，或明确选择离线规则检查。在线模式会调用现有 `.env.local` 中配置的模型；离线不会调用模型。
2. 输入完整指令，生成并保存任务。可先用“检查施工路口，不要降落”。
3. 核对提取的目标、约束与澄清提示；无阻塞项时点击“开始只读采集”。
4. 当前版本只在无人机现有位置采集，不自动导航到目标、不转动相机，也不会因采集了图像就宣布巡检成功。
5. 页面显示图像、事件与原始报告。刷新后恢复所选任务，关闭网页后独立服务继续执行。
6. 采集后可点击“提取视觉特征与排序”“开放词汇检测”或“检查图像下方采样点几何”。前两项当前需要英文候选描述，例如 `building, tree`；模型分数尚未校准，结果不自动变成完成证据。首次加载模型较慢，当前 CPU 只保留一个大模型，切换模型会重新加载。
7. 需要验证正常动力学时，先结束采集，在下方执行“原地起飞—悬停—降落诊断”。它是单独且允许降落的诊断，不沿用所选历史巡检任务，不宣布巡检成功。启动网页本身不会自动起飞。

任务运行支持暂停、继续和中止。中止在途只读采集时，会等待该次读操作结束才释放任务槽；结束后的任务不能重新 start，需建立新任务。澄清目前通过修改完整指令并新建任务实现，原契约留档。

预检查：`START_RESEARCH.cmd --check-only`。不打开浏览器：`START_RESEARCH.cmd --no-browser`。

已有旧版研究服务时使用 `START_RESEARCH.cmd --upgrade-idle --no-browser`。该模式先启用网页维护阻断，再核对空闲、接地、控制释放、未决标记和进程创建身份，只重启当前工作区的任务服务及执行器；AirSim 与感知服务保留。不能与 --check-only 合用。检查失败不强制接管；已经进入重启阶段但未完成时保留维护标记，由同一入口在核对状态后续接。

研究模式锁定旧 A*/RL 启动、停止和场景重开入口。不能同时以不同模式复用同一个 Vite；若已有另一模式服务，入口会报告模式冲突，保留原进程。旧演示入口是 `START_DEMO.cmd`。

研究入口现在默认使用独立 640×360 RGB/DepthPlanar 配置。现有 CityEnviron 打包版本忽略 `-settings=`，因此通过独立工作目录中的 `sensor_profiles/rgbd640/settings.json` 加载，启动后比较实际配置与 RGB/深度尺寸。不会覆盖 Documents/AirSim/settings.json。已打开的场景配置不符时会明确报错，需要先关闭该场景再运行研究入口；不会按进程名全局关闭。0.4.1 的默认新任务要求 640×360，低分辨率场景不能作为这个配置的新任务采集源；历史低分辨率记录仍可读取。

## 新任务配置与坐标记录

`GET /api/runtime/configurations` 返回注册配置。创建任务可传 `runConfigId`，省略时选择 `city_readonly_rgbd640_v1`。配置注册表在 `research/mainline_20261020/assets/run_configurations.json`；完整快照与规范化 JSON 的 SHA-256 写入契约。创建前先校验配置，再调用所选语义解析。此阶段只注册只读配置，不通过修改请求字段启用飞行。

新任务的 mapVersion 为 `city_unreviewed_v1`，homeVersion 为 `home_unregistered_v1`，表示未审核通行区域、未注册基地。它们是配置声明，不是已确认的真实场景身份或控制许可。旧 `city_z80_v1` 记录原样保存，不回写；缺少冻结配置的旧草稿需要新建任务。

观测 3.0 延续 `pose/orientation/poseSource=rgb_image_response` 作为相机响应位姿，另外保存 `bodyEstimateBefore/After` 的机体估计、时间与读取跨度。两个状态来自 `getMultirotorState.kinematics_estimated`，不是同步真值；不能把相机位置画成机体航迹，也不根据这些异步读取自动生成标定外参。缺少状态时明确 available=false，外参保持 unknown。

采集检查实测 RGB/深度尺寸和采集后读取的 FOV；不符时拒绝创建新观测。task/plan/scene/map/sensor/home、配置摘要、运行/命令/子任务身份随感知工件、影子建议和数据导出保留。建议的路径检查只接受新鲜机体估计作为起点；当前始终 shadow，不执行位移。0.4.2 复用采集与预算见下节，受限动作尚待接入。

## 复用采集与预算（0.4.2）

每个任务复用一个只读 Python 3.8 进程和 AirSim 客户端；请求按行关联 requestId，每次只有一个在途读取，结果队列容量 1。worker 等待请求，不自行无限采样；超时、协议冲突或退出后不自动重启。采集线程与执行线程分开，前端和感知请求不进入控制循环。当前仍为 RPC 吞吐加 0.5 秒等待的串行采样，尚未测飞行负载下的吞吐与干扰。

新任务独立记录 RGBD 请求、已存帧组、采用/未采用观测、失败请求、特征/DINO/LLM/几何请求以及观测工件字节。请求发出前持久扣账；暂停、中止或时间过期后返回的帧仍计请求和已写字节。子进程退出确认后才释放采集运行槽，退出不明确则保留占用。报告的 usage 反映这些请求，不将其写成实际识别准确率或飞行时长。

预算支持 `maxSensorFrames`、`maxSeconds`、`maxModelCalls`、`maxFeatureEncodes`、`maxDinoCalls`、`maxLlmCalls`、`maxGeometryCalls`、`maxArtifactBytes`。兼容字段 `maxObservations` 与 maxSensorFrames 等价，同时提供时必须一致。帧预算按 RGBD 请求扣账，因而一次未采用的帧会减少后续可请求次数。默认 6 次帧请求、120 秒、4 次总模型请求、特征/DINO各2次、LLM1次、几何10次、64MiB观测工件。

工件字节预算目前只覆盖观测 RGB、深度和 metadata.json；写入前核对确切总字节，超额不创建观测目录，退出后核对残留文件。SQLite、日志、模型结果文件及模型准备成本不属于这个字节上限。全景和实际主动动作预算待对应模块实现；创建失败的在线解析未形成任务账本，不宣称这些外部请求费用已汇总。

历史记录不初始化伪造账本；旧草稿缺少新预算时需新建，旧记录的额外历史诊断也不回填为新预算统计。要做只读实采可使用 `scripts/validate_capture_stream_live.py --output NEW_DIRECTORY`；验证复用进程可使用 `scripts/validate_persistent_capture_live.py --output NEW_DIRECTORY`，后者使用独立数据目录且核对主服务空闲/飞机接地。两者都会真实读取图像，不调用 LLM 或控制无人机。

## 服务与记录

- 网页/BFF：127.0.0.1:5174。
- 独立任务服务：127.0.0.1:5180。
- 独立 AirSim 执行服务：127.0.0.1:5182，使用旧 Python 3.8；单个线程调用控制 RPC，HTTP 和感知进程均不直接飞行。
- 独立感知服务：127.0.0.1:5181；本地 `.venv-perception`，Python 3.11、CPU。当前 venv 复用本机 Python 3.11 的已安装包，与旧 Python 3.8 AirSim 环境分离，但不是完全自包含环境。
- AirSim RPC：127.0.0.1:41451。
- 数据：`research/mainline_20261020/runtime_data/runtime.sqlite3` 与各任务的 `events.jsonl`、`observations`。
- 最新启动状态：`demo_logs/latest.json`；各次目录保存服务 stdout/stderr。
- 健康接口报告版本、工作区、实例与 PID，以及仍未开放的能力。当前只读采集使用旧 airsim_drl；任务服务使用独立 Python 3.11 进程和标准库，未改旧训练依赖。可用 `AUTMS_RESEARCH_PYTHON` 指定 Python 3.11。

SQLite 是权威记录，JSONL 可由数据库重新导出。重启后未完成任务变为 interrupted，不重发旧动作；必须确认采集进程退出、核对工件后才能释放占用。图像通过运行归属和 SHA256 校验读取。

## 采集中断恢复（0.4.3）

数据目录 runtime.lock 防止同一数据源被多个运行时占用，各运行 capture.lock 跟随采集进程持有，独立于飞行控制锁。worker 启动后先等待激活；父进程提交 PID/创建标识及 workerId 后才允许激活。每个采集请求在发送前保存 requestId，metadata 与返回结果关联该请求，避免重启后误接在途响应。

重启只恢复记录：进程仍存活、锁仍持有、身份无法核对或工件归属冲突时，usageRecovery 为 blocked，保留占用；允许重试 `POST /api/runtime/missions/{id}/reconcile-capture`。确认退出后检查本运行内完整与残缺工件，补计存储、保留已扣请求费用，重复核对不增加计费或事件。遗留帧不自动加入 observation_captured，也不成为完成证据。健康接口的 captureRecoveryPending 列出尚未完成的核对。

任务和报告新增 usageRecovery（pending/reconciled/blocked）。网页报告“成本、版本与原始记录”显示核对结果；研究页“采集预算”可设置 RGBD 请求次数和观测字节上限。旧完成记录不补造新账本；无法证明旧中断 worker 退出时保持阻塞，不猜测成功。不要删除锁文件或未决标记绕过占用。

## 控制所有权与起降诊断

执行服务持有共享 OS 文件锁 `research/mainline_20261020/control.lock`；重复执行进程及已接入的 A* pipeline / 前端 RL runner 无法同时控制。锁随进程退出释放，不能通过删除文件解除占用。研究模式 BFF 继续锁定旧飞行/场景入口；旧模式也检查独立执行服务，避免运行时失联时绕行。

控制开始前另写入 `runtime_data/execution_unresolved.json`。即使进程死亡导致 OS 锁释放，已接入的旧运行入口仍因该标记拒绝接管；只有执行器核对实际接地和控制释放后才清理。重启执行器可带着标记启动读状态恢复，不会据此重放动作；不要手工删除该标记绕行。

这是协作式仲裁，未改造的训练脚本、旧 tmp 实验和第三方原生 RPC 客户端仍可绕过；不能宣称 AirSim 服务端已强制封锁所有客户端。切回旧演示前须结束任务，并在执行器空闲、确认已降落且 API 控制释放后关闭该执行服务，再切换网页模式。不要在起降过程中直接结束执行服务。

任务运行时与执行服务之间使用私有内存令牌和 3 秒单调时钟租约，每 0.5 秒续租。令牌不进入健康接口、事件或报告。过期后不能续活；诊断占用保存在 SQLite，重启运行时不会清掉尚未确认结束的执行占用。关闭浏览器不会停止续租。任务运行时意外终止时，空中执行器停止当前动作、保持后执行已授权的原地降落；已在降落时继续收尾并记录失联原因。RPC 故障、遥测时间不前进或降落无法确认时锁定为 quarantined，不提前转交控制。

诊断采用默认 takeoff 后，通过正常 `moveToZAsync` 升至原起点上方约 3m 的设定高度，再悬停 5 秒和原地降落；不调用 simSetVehiclePose/reset/clamp。实测控制容差使最高相对高度约 2.6m，不把设定值写成达到值。正常流程记录 `enable→takeoff→climb→hover→land→disarm→release` 及真实遥测，单一写入口只执行这组有限动作。

本场景地面 NED z 约为 +1.61m，不能假定 z=0 就是地面。默认 takeoff 的实际高度与客户端说明有差异；原生 landed 标志也可能在接触地面后保持 Flying。仅在返回已确认的原起点地面（高度差<0.12m、水平差<0.2m、速度<0.1m/s、倾角<5°、有本次起飞后的新接触时间戳）并持续稳定≥1秒后，才允许停桨；之后仍必须读到原生 Landed 且确认 API 控制已释放，才结束诊断。原生状态始终未确认则继续隔离。这一判据不适用于未知屋顶、斜坡或异地降落。

执行器重启不会重放动作。`reconcile` 只读取已降落、静止且无 API 控制的状态，清理中断占用。`recover-ground` 是明确请求的接地恢复：重新核查原地面支撑，再停桨和核对原生状态，不重发起飞/下降。它不能用作任意空中恢复命令。独立执行进程自身被强杀后的持续停止保证尚未完成；本轮故障注入验证的是任务运行时失联。

新增路由：

- `GET /api/runtime/executor`：连接状态、实际遥测摘要及诊断历史。
- `POST /api/runtime/executor/diagnostics`，仅接受 `{"kind":"in_place_takeoff_hover_land_v1"}`。
- `POST /api/runtime/executor/diagnostics/{id}/abort`：请求受控恢复。
- `GET /api/runtime/executor/diagnostics/{id}/report`：分阶段遥测与控制记录。
- `POST /api/runtime/executor/reconcile`、`.../recover-ground`：以上两种明确区分的恢复操作。

诊断记录在 `runtime_data/diagnostics/<id>/events.jsonl` 和 status.json；SQLite `execution_diagnostics` 表保存权威状态。control_sent 表示 RPC 已发送，动作是否达到目的由后续遥测判断。诊断终态与巡检结果完全分开。

旧 airsim_drl 缺少独立 sqlite3.dll，本进程仅在导入 sqlite3 时临时解析已有 conda base 的 SQLite（实测 3.51.0），未升级/改写旧环境文件或全局 PATH。其余 AirSim 依赖仍用旧环境。此既有 DLL 来源和版本需要随部署记录，不应在新机器上假设同一路径一定存在。

模型与环境版本保存在 `models/perception/manifest.json`、`environment.json`。下载脚本固定两个仓库的 commit，并记录各文件 SHA256；推理校验本地文件且不自动下载。OpenCLIP 输出归一化 512 维特征及文本余弦排序；Grounding DINO 使用 Transformers 集成输出候选框。每份结果关联任务、运行、观测、版本、时钟与图像哈希，另存不可修改的 JSON 副本。并发推理仅允许一个请求，忙时拒绝，不积压队列。

新增接口：`GET /api/runtime/perception`；`POST /api/runtime/missions/{id}/analyze`。请求示例：`{"backend":"grounding_dino","mode":"historical","queries":["building","tree"]}`。可指定本任务的 `observationId`，否则使用最新观测；几何诊断可用 `{"backend":"geometry","pixel":[320,270]}`。历史诊断不会作为实时动作或完成判据。

## 检查命令

在 `E:\AUTMS`：

```powershell
.venv-perception/Scripts/python.exe -m unittest discover -s tests -p 'test_*.py' -v
.venv-perception/Scripts/python.exe scripts/validate_perception_live.py
.venv-perception/Scripts/python.exe -m autms_runtime.replay --data-root research/mainline_20261020/runtime_data --mission mission_REPLACE
```

第一项只用临时合成测试数据；第二项需已启动研究入口，会实际采集 3 次只读观测并运行两个本地冻结模型，不执行飞行或 LLM 请求；按任务编号保存进度、结果和未划分特征。第三项审计数据、决策前缀及 RGB/深度哈希，不重放控制命令。替换有效任务编号，不能使用示例字符串。旧 `validate_research_live.py` 仍可用于只读采集检查。

离线特征导出：

```powershell
.venv-perception/Scripts/python.exe -m autms_runtime.dataset --data-root research/mainline_20261020/runtime_data --mission mission_REPLACE --route-group GROUP_REPLACE --output output/features-unassigned.jsonl
```

默认 split=unassigned，未来事件/证据标签为 null、not_reviewed。没有隐式训练/测试拆分；显式划分时检查运行、路线簇和完全相同图像不跨集合。重叠路线簇仍需人工正确标注；导出检查不能自动识别所有空间重叠。历史帧离线编码保留真正的特征计算时间，不能把该时间伪装成当时已在线可用。没有训练预测模型。

在 `uav_frontend_workspace/frontend_app`：

```powershell
node scripts/test-research-api.mjs
npm.cmd run build
```

HTTP 测试验证临时独立服务、代理和旧入口锁定，测试结束关闭自己创建的服务，不影响实际运行服务。

显式飞行验证（会控制本地仿真，不是只读取图）：

```powershell
.venv-perception/Scripts/python.exe scripts/validate_executor_live.py --case normal
.venv-perception/Scripts/python.exe scripts/validate_executor_live.py --case heartbeat_loss
```

第二项会核对并终止本工作区的任务运行时，以验证失联恢复；不会终止 AirSim/执行进程。等恢复结束后重新运行 START_RESEARCH.cmd 恢复网页服务。每次独立保存 progress.json/result.json，失败记录保留，不自动当作通过。

## 后续接入

已验证原地低空起降和任务运行时失联恢复，尚需将完整路径检查、80m 非钳制 A*、相机动作、禁入区及任务约束接入执行进程，才能开放巡检飞行。冻结感知模型已接通；合法观察点、人工审核样本、视觉校准器、双预测头训练和预测推理仍待接入。当前规则建议与预测台账均不是已训练模型。新研究接口还未联调真实在线 LLM。

研究配置实测为 RGB/DepthPlanar 640×360。几何模块实现针孔投影/反投影、DepthPlanar 光轴深度与相机—NED 变换；输入检查要求 RGB/深度时间差≤20ms、位移≤2cm、姿态差≤0.2°。这些是诊断阈值，不是实测标定误差保证。投影往返只是数学一致性检查；尚需已知场景控制点验证、深度误差评估和完整标定。当前采集来自地面场景，不是独立飞行试验，也不构成识别准确率或巡检完成率。

来源：[AirSim 设置](https://microsoft.github.io/AirSim/settings/)、[图像 API](https://microsoft.github.io/AirSim/image_apis/)、[OpenCLIP](https://github.com/mlfoundations/open_clip)、[Transformers Grounding DINO](https://huggingface.co/docs/transformers/model_doc/grounding-dino)。固定权重模型卡声明许可：[OpenCLIP / MIT](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K/blob/1a25a446712ba5ee05982a381eed697ef9b435cf/README.md)、[Grounding DINO / Apache-2.0](https://huggingface.co/IDEA-Research/grounding-dino-tiny/blob/a2bb814dd30d776dcf7e30523b00659f4f141c71/README.md)。原始模型卡已随权重保存，模型自身不视为本项目创新。
