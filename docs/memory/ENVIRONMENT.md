# 开发环境与运行入口

以下是 Windows 工作区的声明和历史运行方法。本次文档初始化只读核对配置。

## 2026-11-09 源码与运行目录

`E:\AUTMS` 仍为现有运行及历史工件目录；新增 `E:\AUTMS-source` 是独立 Git 源码快照，main 分支，已上传至 `donshirokmagixx/hongyan-zhihang` 私有库（isPrivate=true，main远程与本地已核对）。新目录不包含场景、模型、虚拟环境、运行数据库或控制锁，完整 AirSim 链路尚未迁移验收；启动前先配置外部资源与解释器并核对旧服务释放。不要将新目录当作已可直接控制旧 AirSim 的部署。本机安装 Git 2.53.0、gh 2.86.0、Node 24.13.1、npm 11.8.0；gh 浏览器授权、私有建仓和首次推送均已完成，登录为 donshirokmagixx，连接器登录不等同于 CLI 登录。导出清单及来源在新目录 `docs/source_snapshot_manifest.json`、`docs/external_resources.json`、`THIRD_PARTY_NOTICES.md`。

## 2026-11-09本次只读现场

本轮核查默认Python3.11.9、原AirSim解释器3.8.20、原感知环境3.11.9、RAM15.73GiB和RTX5060Laptop8151MiB；所查5174/5175/5180/5181/5182/8790/41451端口当时未见监听。本轮不启动服务，仅记录采样；下次运行仍需新鲜身份检查。源码和运行迁移细则见[接手手册](../handoff/05_WORKSPACES_ROADMAP_AND_AGENT_RUNBOOK.md)。

## 原运行目录的启动方式

| 模式 | 启动入口 | 默认地址和依赖 |
| --- | --- | --- |
| 旧导航演示 | `START_DEMO.cmd` | `127.0.0.1:5174/legacy-demo/control`，Node、Vite、Conda `airsim_drl`（Python 3.8）、AirSim CityEnviron |
| 研究运行 | `START_RESEARCH.cmd` | `127.0.0.1:5174/research`，另需独立 Python 3.11 任务服务、Python 3.11 CPU 感知环境 `.venv-perception` |
| FPV 实验 | `START_FPV.cmd`、`STOP_FPV.cmd` | `127.0.0.1:5175/fpv`，本地 Python 3.11、NumPy 1.26.4、Node/Vite 与现有前端依赖 |

- **已核实（配置）**：旧演示和研究的网页及 BFF 为 5174，研究任务 5180、感知 5181、执行 5182，AirSim RPC 41451，FPV API 8790。旧演示和研究共用默认网页端口，启动时核对模式。
- **已核实（配置）**：两个 AirSim 启动入口引用本机 `E:\anaconda\envs\airsim_drl\python.exe`。研究服务可用 `AUTMS_RESEARCH_PYTHON` 定位独立解释器。前端依赖声明包括 React 19、TypeScript 5.9、Vite 8，Node 要求以所用 Vite 包的 `engines` 为准。感知依赖、权重和场景为本地资源，迁移时分别核实。
- **运行方法**：从项目根执行对应入口。演示和研究支持 `--check-only`（会写启动日志）与 `--no-browser`。研究入口使用独立 640×360 RGB/DepthPlanar 配置。研究或演示的在线语义解析需前端目录的本地 `.env.local` 与网络，研究页可显式选择离线规则。
- **核验方法**：启动历史见 `demo_logs/latest.json` 及单次目录，FPV 见 `fpv_lab/logs/launcher.json`。续接前比对实际服务健康、工作区、版本、实例、任务/run 和未决标记，旧启动日志仅作历史。需要现场控制或实采时按任务授权和原验收流程执行。

[启动器源码](../../scripts/demo_launcher.py) · [演示说明](../../演示启动说明.md) · [运行时手册](../../autms_runtime/README.md) · [前端依赖](../../uav_frontend_workspace/frontend_app/package.json) · [FPV 手册](../../fpv_lab/README.md)

## 2026-11-06 记录查看状态

**已核实（配置 / 工件，P2.0）**：当前本批启动Runtime0.4.17于5180及网页/BFF于5174，工作区、数据目录、实例与PID创建标识均核对。未启动5181感知、5182执行器或41451AirSim；只查看既有记录并保存独立核验快照，无新增飞行/采集/模型调用。重新进入时以新鲜health和进程身份为准。[当前查看服务](../../research/execution_verification_20261106/review_services.json)

**历史记录（同日较早，P1.12）**：收尾时仅启动Runtime0.4.16与网页/BFF，展示2026-10-31真实记录。[P1.12查看服务](../../research/forefly_beenav_fusion_20261024/validation_p1_12_20261106/review_services.json) 已由上述P2.0查看链路替代。查看模式不能替代完整仿真验收；完整仿真继续使用桌面研究入口并重新核对身份。

## 按任务验证

- **已核实（P2.1B，2026-11-08）**：审核页`research/semantic_review_20261106/workspace_v2/index.html`可在普通Edge/Chrome直接打开，原图与脚本内嵌、无需新服务。单独Edge文件模式及草稿存储已自动核验；完整交互另通过临时单页本机预览检查，预览现已按进程代际关闭。主Runtime健康在本批基线不可用，未启动仿真链；旧PID/部署记载只作历史。[使用入口](../../research/semantic_review_20261106/审核使用与验收说明.md)

- **已核实（P2.1A，2026-11-06）**：仅新增离线协议库和研究脚本，服务链保持0.4.17，无需为准备包重启服务。新上下文核对确认原Runtime/Web创建标识仍匹配、空闲，5181/5182/41451未运行。[本次核对](../../research/semantic_verification_20261106/context_audit.json) 运行离线审计可使用Python3.11执行`research/semantic_verification_20261106/audit_dataset.py --output 新报告路径`；输出路径须不存在。`dataset_v1`原包不覆盖，后续标签/划分使用新版本。

- 前端在 `uav_frontend_workspace/frontend_app` 使用 `npm run build`、`npm run test:p0` 及定向检查。
- 主线 Python 测试在根目录 `tests/`，按修改模块选测试；涉及原生执行或 AirSim 的变更应区分 Python 3.11 常规与 Python 3.8 原生路径。实际验证命令以运行时手册及对应阶段验收为准。
- FPV 在项目根按手册使用 `python -m pytest fpv_lab/tests -q`。复现实验时保留原输入与依赖版本，使用新的输出目录。
