# AUTMS 运行核查与实施前交接

核查日期：2026-09-10。范围：当前代码、启动脚本、配置、环境、运行产物与本项目历史聊天。用户要求先检查，等待后续实施命令；本轮未启动 AirSim、训练、飞行或在线模型调用，未修改业务代码、依赖、模型与用户 AirSim 配置。

## 1 核查结论和证据强度

已掌握当前系统从前端、BFF、场景启动到 A*/RL 执行和结果回流的主要路径，并找出旧文档与本机实际情况的差异。本轮完成静态核查、包版本读取与核心模块导入验证；历史成功日志用于证明历史运行，不等于今天已重新完成端到端试飞。

证据优先级：当前代码和实存配置/产物 → 对应历史执行输出 → 历史聊天结论 → 旧 README。历史对话中的阶段限制按当时上下文理解，不能把“第一阶段不联调”当成当前永远不能接接口；当前仍以用户本轮“只检查，等待实施命令”为边界。

## 2 本机实际环境

| 项目 | 本轮实查结果 |
|---|---|
| 正式前端 | `E:\AUTMS\uav_frontend_workspace\frontend_app` |
| A* 工程 | `E:\AUTMS\A_No_CNN 150K` |
| 城市 RL 工程 | `E:\AUTMS\UAV_Navigation_DRL_AirSim` |
| Conda 可执行文件 | `E:\anaconda\Scripts\conda.exe` 存在，但当前工具终端 PATH 无 conda |
| 演示 Python | `E:\anaconda\envs\airsim_drl\python.exe`，Python 3.8.20 |
| 不可盲用的默认 Python | 当前 PATH 指向 Python311，不是演示环境 |
| airsim_project | 当前 Conda 环境列表中不存在；旧启动器默认值不能直接沿用 |
| Python 包版本 | AirSim 1.8.1；Gym 0.21.0；SB3 1.4.1a0；Torch 1.10.1；NumPy 1.24.3；msgpack-rpc-python 0.4.1；Tornado 4.5.3；PyQt5 5.15.6 |
| 本地源码安装 | SB3 实际从 RL 工程的 `stable-baselines3` 加载；gym_env 也从该工程加载 |
| 导入验证 | 加入项目根与 scripts 后，airsim/gym/torch/stable_baselines3/gym_env/utils 均成功导入；没有创建飞行环境 |
| Node/npm | Node v24.13.1，npm 11.8.0；前端 node_modules 与 dist 存在 |
| 本地配置 | `.env.local` 中 ASTAR_CONDA_ENV=airsim_drl；文本模型配置非空，语音配置为空；未读取输出密钥，未验证外部模型有效性 |
| 检查时进程与端口 | 未检测到 CityEnviron/SimpleAvoid/Python 仿真进程；41451、5173、5174、4173 无监听 |

`github_sync_work` 是另一个同步目录，不作为本轮主运行根。不能误在副本修代码后期待正式前端变化。`airsim_drl_gpu` 等其他环境虽存在，本轮没有将其作为已验证替代环境。

## 3 AirSim 的正确启动认识

### 3.1 使用打包场景，不默认要求编辑器 Play

已确认两个城市入口存在：

- A* 默认：`E:\AUTMS\A_No_CNN 150K\CityEnviron\WindowsNoEditor\CityEnviron.exe`。
- RL 优先：`E:\AUTMS\UAV_Navigation_DRL_AirSim\third_party_envs\AirSimOfficial\CityEnviron\CityEnviron\WindowsNoEditor\CityEnviron.exe`；不存在时代码回退到 A* 场景路径。

它们是打包版。历史 4 月 9 日记录明确：启动打包版后 RPC 就绪，无需进入 Unreal Editor 点 Play。只有另行使用编辑器工程时，才检查编辑器 Play 状态。不能把窗口/进程存在等同于 RPC 就绪。

正确就绪检查是用演示 Python 执行已有只读 ping 等待脚本：

```powershell
& 'E:\anaconda\envs\airsim_drl\python.exe' 'E:\AUTMS\A_No_CNN 150K\scripts\wait_airsim_ready.py' --host 127.0.0.1 --port 41451 --timeout-sec 30
```

该命令只等待 RPC，不启动地图、不控制飞行。当前场景未启动，本轮未执行这项等待。

### 3.2 配置先于场景启动，场景与控制进程保持唯一

当前用户配置为 `C:\Users\35128\Documents\AirSim\settings.json`：Multirotor、FlyWithMe、ClockSpeed=1，Scene RGB 256×144，ImageType 3 为 100×80；未显式指定 ApiServerPort，项目客户端使用 41451。

重要差别：

- A* PowerShell 每次运行会从 city 模板覆盖用户 settings，并在 `A_No_CNN 150K\logs\settings_backups` 备份。
- A* 前端启动第一段前会按名称结束 CityEnviron 进程树，然后由启动器重开，以加载配置并减少残留场景干扰。这个按钮不是无副作用的状态查看，不能与训练并行。
- 多段 A* 后续段保留场景；脚本仍写配置，因此不能在段间偷偷切换模板并以为运行中的场景已经加载新配置。
- RL 的 ensureSettings 只在文件缺失、无法解析或 SimMode 非 Multirotor 时复制模板，**不会完整校正一个已有 Multirotor 配置**。切链前要核对 ClockSpeed、相机规格和车辆配置。
- RL 与 A* 的进程检测主要依赖 CityEnviron 名称，不保证识别了正确副本；运行前还要看进程路径与端口所有者。

首次手动启动应先准备正确配置，再启动一个场景，等 ping 成功，再启动一个控制链。不能一边训练一边演示，不能让 A*、RL、手写 AirSim 控制脚本同时发命令。本轮没有结束任何现有进程。

## 4 前端完整启动方式

以下是下轮实施/联调时使用的命令，本轮未启动服务。当前终端缺 conda，因此要让 Vite 及其子进程继承正确 PATH；仅在命令中指定 Python 路径不能解决 BFF 内部 `spawn('conda')`。

```powershell
Set-Location -LiteralPath 'E:\AUTMS\uav_frontend_workspace\frontend_app'
$env:Path = 'E:\anaconda\Scripts;E:\anaconda\condabin;' + $env:Path
$env:ASTAR_CONDA_ENV = 'airsim_drl'
$env:RL_CONDA_ENV = 'airsim_drl'
Get-Command conda
npm.cmd run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

只影响当前终端及其子进程，不修改系统 PATH。使用 npm.cmd 避免 npm.ps1 执行策略造成额外障碍；保持服务进程存活。端口占用时应识别占用者或选新端口，不重复堆多个前端服务。

页面入口：`http://127.0.0.1:5174/mission-control`、`http://127.0.0.1:5174/mission-report`。地址以本次启动输出为准；历史 4173/5173/5174 都曾使用，不能把旧链接当固定活服务。

`npm run dev` 会先执行 prepare:demo 生成本地数据快照，再启动 Vite。四个 BFF 插件同时接在 Vite 的 dev 和 preview 服务上，因此本项目 `npm run preview` 不只是纯静态服务；但把 dist 丢给任意静态 HTTP 服务不会获得这些本地执行 API。构建成功也不代表 AirSim 运行成功。

### 4.1 A* 主链

```text
输入任务 → 解析/本地回退 → 正式 POI 与优先级
→ missionStore 队列 → demoBridge → /api/demo/astar/start
→ viteDemoExecutionPlugin → run_astar_pipeline.ps1
→ settings 备份/切换 → CityEnviron → RPC ping
→ 复用占据图 → A* + 跟踪执行 → run 目录
→ 状态轮询 → 单段结果合并 → 下一段 → 任务报告/AI 总结
```

当前 A* 串行队列已在代码实现，不要再按旧接手文档推断“尚无队列”。中间段可传 NoLanding，续段传 NoTakeoff；最终段与显式起点的行为由请求字段控制。队列推进在浏览器 store 与定时轮询中，关页/刷新可能破坏自动续段状态；后续持久化编排可改进，但本轮不改。

默认采用 seed 起飞点 `launch_pad_a=(288,136)`、高度 80m，而非任意展示位置。seed 的 labels 有 sim_verified，但 properties.verification_status 仍是 needs_human_review；现有 BFF 读 labels。应称“历史成功路线使用的起点”，不能据此声称所有场景均已审核。

显式起点会传 NoTakeoff、PlanningExtraInflateM=0，不能与默认起飞路径混为同一验证条件。默认占据图：`astar_stack/maps/generated/city_depthscan_full_z80_res4.npz`；已确认存在。不要复用与高度/城市不匹配的图，也不要用 allow-empty-grid 掩盖空图。

历史成功短路线等价命令（仅在无其他控制进程、正确场景配置条件下运行）：

```powershell
Set-Location -LiteralPath 'E:\AUTMS\A_No_CNN 150K'
$env:Path = 'E:\anaconda\Scripts;E:\anaconda\condabin;' + $env:Path
powershell.exe -ExecutionPolicy Bypass -File '.\run_astar_pipeline.ps1' -CondaEnv airsim_drl -StartX 288 -StartY 136 -GoalX 223.055705786912 -GoalY 109.291508923743 -Z 80
```

这是执行命令，会改 settings、打开场景并控制飞行，不是检查命令。手动调用不会享有 BFF 第一段的场景重置逻辑；若场景已开且配置不一致，应先有序结束对应任务并重开。带空格路径必须加引号；不带坐标会进入交互选点，自动化不可误以为脚本卡死。

默认启动器使用 strict-altitude-lock + clamp，是已存在的仿真演示辅助行为。后续科学评测单列正常动力学条件，不能将 clamp 结果写为自然控制飞行证明。

### 4.2 城市 RL 辅助链

```text
选择 RL → 当前单任务/目标 → /api/demo/rl/start
→ viteRlExecutionPlugin → settings 检查/城市场景
→ conda run -n airsim_drl → bff/rl_demo_runner.py
→ 独立 run 配置/模型链接 → reset/起飞/90m 巡航
→ 可选脚本降落 → 状态/轨迹/摘要 → 前端报告
```

当前默认模型：`UAV_Navigation_DRL_AirSim\saved_models\city_ckpt_best_530000_steps_20260314_2156.zip`，已确认存在；不是旧 A_No_CNN 的 stage4_380k。模板：`config_City_Multirotor_2D_nocnn_resume_from_150k_origlike_h110.ini`，文件名 h110 不能当作实际高度，其当前起终点/hold 高度是 90m。

runner 为本次任务写独立 config，固定 min=max 坐标、rect 采样、地面初始高度 0.5m，保持巡航高度；不直接改训练模板。BFF 设置 CUDA_VISIBLE_DEVICES=-1；模板的 device=cuda 字段不能据此说明前端演示一定在 GPU 跑。

run 目录：`UAV_Navigation_DRL_AirSim\logs\City\DEMO_FRONTEND\<runId>`，关注 runner.stdout.log、runner.stderr.log、frontend_status.json、frontend_summary.json 和 eval 子目录。模型可能用硬链接，不能原地编辑 demo 模型文件以免影响源文件。

历史确认 RL 能接入真实运行与状态回流，但稳定性不及 A*。本轮检查到该目录有 7 份 summary，最近 4 份均 success=false；这只是现存样本，不是受控成功率实验。A* 的多段编排不能自动推定 RL 同样支持连续任务。脚本降落失败也可能保留巡航成功，结项需分别解释。

### 4.3 SimpleAvoid 与 PyQt

SimpleAvoid 是独立辅助展示，不是城市主链。已确认打包入口及模型存在；前端没有与 A*/RL 对等的专用真实 SimpleAvoid 执行 BFF，不能因为有卡片就说按钮已实现外部控制。

需要实际展示时，先有序停城市控制与场景、准备 SimpleAvoid 配置并启动正确场景，等 RPC 就绪；再从 RL 工程运行可视化评估。其参数必须包含 run 目录与 episode 数：

```powershell
Set-Location -LiteralPath 'E:\AUTMS\UAV_Navigation_DRL_AirSim'
& 'E:\anaconda\envs\airsim_drl\python.exe' 'scripts\start_evaluate_with_plot.py' -model_path 'E:\AUTMS\UAV_Navigation_DRL_AirSim\logs\SimpleAvoid\2026_02_23_22_02_Multirotor_No_CNN_SAC' -eval_eps 1
```

该脚本从目录读取 config/config.ini 和 models/model_sb3.zip；不要把单个 zip 当成 model_path。代码已有 Qt 插件路径处理；出现依赖问题先核对原环境，不能顺手升级 Gym/SB3/Torch。该命令会控制飞行，不在本轮执行。

## 5 历史易错点及后续处理原则

| 历史问题/误读 | 已核实原因或处理 |
|---|---|
| 默认 airsim_project 找不到 | 本机用 airsim_drl；启动 Vite 的环境还必须找到 conda |
| 地图开了还要求点 Play | 本项目打包版可直接运行；用 RPC ping 判断，编辑器是另一种场景 |
| 地图窗口正常，页面却打不开 | Vite 可能已停止或换端口；先查监听和本次 Local 地址 |
| 多个 CityEnviron 残留 | 可能导致配置/控制混乱；确认唯一场景及对应路径，不一刀切杀所有 Python |
| takeoff 到不了 80m、设姿偏差 | 历史与不稳定起点相关；复用已记录路线起点，核实任务的地面/空中起始语义 |
| 起点终点相同 | 曾导致 goal_distance=0；启动前检查任务映射与非零有效路线 |
| configparser 首行异常 | 历史新写 INI 带 UTF-8 BOM；新配置用无 BOM，不能把错误归为模型坏 |
| SAC.load 缺 utils | 序列化对象依赖项目 scripts 路径；使用原 runner 或正确 sys.path/PYTHONPATH |
| Torch 启动内存/页面文件失败 | 历史存在大量残留相机 Python；先查相关 PID/归属/退出，不直接重装 Torch |
| simGetImages bad cast/无画面 | 分别检查 RPC、图像请求、相机配置与场景状态；旧 runbook 的重启建议不是所有情况的通解 |
| 只检查 SimMode 即判配置正确 | RL 代码只做部分校验，仍需核对图像尺寸、ClockSpeed 等 |
| 前端显示 live 就算场景就绪 | 部分状态基于进程存在；必须区分进程、RPC、传感器和实际执行 |
| 普通 reset/stop 等于紧急悬停 | 某些前端分支仅重置/暂停本地流；真实 stop 杀执行子进程不等于已验证悬停，不能作为飞行保障 |
| 一份 success 证明完整创新闭环 | 现有 A* 日志 local_policy_hits=0，不能证明 Hybrid；视觉、任务、降落应独立验收 |

本轮未改上述行为，只登记后续实施需要保持或修正的边界。新增感知模块不得重复制造相机进程；关闭服务/页面时要验证订阅和子进程生命周期。

## 6 已核查的历史依据

应用最近任务列表没有列出相关旧任务，随后对本机任务索引做只读筛选，仅检索 AUTMS 相关聊天，没有遍历无关内容。

- 前端主开发历史：任务 `019d24a0-2095-7822-b61b-b222e107fca9`，本地会话覆盖 3 月至 5 月；重点读取 3 月 31 日环境/起点修复、4 月 RL 和前端启动记录、5 月创新 mock 与录屏核查。
- RL 训练/演示历史：任务 `019c74a8-c9ce-7ed2-8614-4f5dbb62a916`；重点读取 4 月 9 日打包场景、BOM、utils、相机残留的记录。
- 项目接手历史：任务 `019d63c1-6278-7370-8776-ad7a095b2526`；确认旧接手对队列的推断曾被当前代码纠正。
- [A* 历史成功日志 20260331_013747](<E:/AUTMS/A_No_CNN 150K/logs/astar_runs/20260331_013747/metrics.json>)：success=true，约 62.39 秒，路径约 69.86m，local_policy_hits=0。
- [A* 后续日志 20260519_165917](<E:/AUTMS/A_No_CNN 150K/logs/astar_runs/20260519_165917/metrics.json>)：success=true，约 77.52 秒，路径约 249.32m，local_policy_hits=0。
- [A* 启动器](<E:/AUTMS/A_No_CNN 150K/run_astar_pipeline.ps1>)、[前端 A* BFF](E:/AUTMS/uav_frontend_workspace/frontend_app/bff/viteDemoExecutionPlugin.ts)、[RL BFF](E:/AUTMS/uav_frontend_workspace/frontend_app/bff/viteRlExecutionPlugin.ts)、[RL runner](E:/AUTMS/uav_frontend_workspace/frontend_app/bff/rl_demo_runner.py)、[任务 store](E:/AUTMS/uav_frontend_workspace/frontend_app/src/stores/missionStore.ts)。

本轮没有重新测量飞行稳定性、模型 API 可用性、当前页面视觉和构建结果，也没有重跑完整多任务队列。下一轮实施启动时应先恢复已知 A* 短路线作为可回退基线，再逐步接入创新模块。

## 7 比赛结项的分层成果要求

依据用户本轮补充，**纳入全部有价值的概念，不要求全部先完成闭环才允许进入结项**。后续采用两条并行工作线：核心能力逐步实跑；扩展能力完成可审阅的设计或最小接口。这里的并行指研发安排，不表示本轮启动了子代理或开发。

| 成熟度 | 最低交付 | 结项推荐表达 |
|---|---|---|
| 已实跑验证 | 配置、运行 ID、日志/视频、实际结果 | 已实现并在所列条件下验证 |
| 已实现待联调 | 模块/API、输入输出样例、离线验证或检查记录、缺失依赖 | 已完成模块实现，待接入飞行验证 |
| 接口/演示原型 | 类型契约、模拟输入输出、可交互流程、接入位置 | 已建立原型，当前为模拟或回放数据 |
| 概念方案 | 问题、架构/流程、借鉴来源、预期价值、验证计划 | 提出该融合方向，尚未实现 |

建议维护统一能力台账：每个概念对应成熟度、源码/方案路径、演示方式、证据 ID、待完成项。主闭环优先兑现任务契约、视觉确认和日志；按需调度/恢复按里程碑推进；多高度、形式化控制、视觉定位、双机、VLA 等保留方案或最小接口，不为“都提到了”投入全部训练。

结项可以展示设计创新、系统集成创新和探索性原型，但原型不填伪造成功率，概念不表述为学术首创。现有创新 mock 面板适合做概念展示，后续增加明确状态和证据来源，不必先删除所有尚未落地的思路。

当前交接状态：**运行方式与主要历史问题已核查；等待用户下达创新融合实施命令。**
