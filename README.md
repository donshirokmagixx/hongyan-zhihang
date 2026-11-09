# 鸿雁智航 / Hongyan Zhihang

面向智能无人机的视觉语言导航与多任务仿真系统研究及实现。

本仓库是 2026-11-09 从 AUTMS 工作区整理的私有源码基线。主研究聚焦自然语言任务的执行核验、主动视觉观察和局部恢复；已核查P2.1C分组/离线ORB与检查工件，最终收尾仍缺closeout；新导航算法与多原生后端接入仍分阶段实施。

## 最新全面交接

其他模型/智能体接手请先读[最终交接索引](docs/handoff/README.md)，需要一次性转交时使用[完整交接合订本](docs/PROJECT_HANDOFF_COMPLETE.md)。内容覆盖定位、实际代码、未完模块、UI/UX、参考研究、目录隔离、工作包与踩坑；旧方案和原始证据继续保留。

## 项目入口

- [总体方案 v2.1](docs/PROJECT_PLAN.md)：已确认范围、AI/导航方法建议、场景、步骤和评价。
- [项目记忆](docs/memory/README.md)：背景、进度、下一步、架构与运行环境。
- [主线运行时](autms_runtime/README.md)与[演示启动说明](演示启动说明.md)。
- [FPV Lab](fpv_lab/README.md)：独立的状态估计与回放实验工作台。
- [第三方来源](THIRD_PARTY_NOTICES.md)、[源码快照清单](docs/source_snapshot_manifest.json)和[外部资源清单](docs/external_resources.json)。

## 源码与运行目录

本机源码快照位于 `E:\AUTMS-source`。原 `E:\AUTMS` 继续保存现有完整演示、历史运行数据、场景和模型；本轮不切换正在使用的运行环境或服务。

新克隆包含源码、必要配置、前端资源与部分历史研究记录。完整场景、模型、Python 环境、训练/运行数据不随 Git 上传。部分历史文档链接指向这些外置工件，原文件仍保留在原运行目录；缺少这些数据时，真实包审计及原演示不能仅凭克隆完整重现。历史记录中的路径和验收只适用于原环境，不能当作新目录的运行结果。

直接从新目录启动完整 AirSim 演示前，必须先处理启动器中的场景与解释器路径、模型清单的本机路径、感知环境与资源映射；核对旧任务和控制释放后再切换服务。不要复制运行数据库、PID、锁或一次性准入来接管旧服务。

## 源码结构

| 目录 | 内容 |
| --- | --- |
| `autms_runtime` | 任务解析、状态、采集、执行与证据核验 |
| `uav_frontend_workspace/frontend_app` | React / TypeScript / Vite 前端和 BFF |
| `scripts`、`tests` | 启动、验证及主线测试 |
| `research` | 研究工具、运行所需配置、方案与部分历史记录 |
| `fpv_lab` | 独立实验服务、算法、测试与说明 |
| `A_No_CNN 150K` | A* / DRL 定制源码与配置，场景及生成地图外置 |
| `UAV_Navigation_DRL_AirSim` | RL 定制源码与固定版本 SB3 源码 |

## 开发与检查

推荐以 Python 3.11 开展主线纯软件开发；AirSim 执行仍保留原 Python 3.8 环境，感知与训练依赖分别配置，勿直接用最新第三方包覆盖原兼容环境。

前端使用项目 npm 锁文件；Node.js 版本需满足当前 Vite 要求。本机导出时使用 Node 24.13.1。

```powershell
Set-Location 'E:\AUTMS-source\uav_frontend_workspace\frontend_app'
npm ci
npm run build
npm run test:p0
```

前端构建会运行本地演示快照生成器；外置旧演示数据缺失时与原运行目录的演示内容不同，生成数据不代表新实验已经执行。

主线单测可使用 `python -m unittest discover -s tests`；涉及真实研究数据、外部工具或环境的测试要先恢复对应依赖。运行时的控制准入与完整仿真验证分别执行。

## 日常 Git 使用

该源码基线完成上传后，先在本目录的开发分支修改与验证，再提交：

```powershell
git status
git switch -c feature/my-change
git add <已经检查的文件>
git diff --cached --stat
git commit -m "描述改动"
git push -u origin feature/my-change
```

API 密钥只放本机环境配置，使用 `.env.example` 了解字段。大型模型和场景通过外部资源清单管理。私有仓库不自动授予第三方代码、数据或模型的再分发权。
