# AUTMS 项目记忆

从 [根目录协议](../../AGENTS.md) 开始。初始化日期为 2026-11-05，日期按北京时间记录。

## 最新全面交接

2026-11-09 已完成[最终交接索引](../handoff/README.md)和[完整合订本](../PROJECT_HANDOFF_COMPLETE.md)，覆盖定位、真实模块、未完事项、UI/UX、研究参考、开发区域与智能体工作包。原v2.1保留讨论沿革，当前技术交接优先本套手册；P2.1C离线结果及最终收尾缺口已核查。

## 阅读顺序

| 文件 | 用途 |
| --- | --- |
| [PROJECT](PROJECT.md) | 项目目标、工作线及范围 |
| [PROGRESS](PROGRESS.md) | 最近状态、阶段里程碑和证据边界 |
| [NEXT_STEPS](NEXT_STEPS.md) | 按工作线排列的续接步骤与前置条件 |
| [ARCHITECTURE](ARCHITECTURE.md) | 服务关系、入口和数据归属 |
| [ENVIRONMENT](ENVIRONMENT.md) | 依赖、端口、运行与核验入口 |
| [DECISIONS](DECISIONS.md) | 重要选择、原因、替代方案及验证 |
| [ISSUES](ISSUES.md) | 历史问题、处理方法与待核事项 |
| [初始化日志](LOGS/2026-11-05-memory-initialization.md) | 本次盘点、取证范围与恢复验证 |
| [P1.12 收尾日志](LOGS/2026-11-06-p112-closeout.md) | 结束核对、三页验收与后续边界 |
| [P2.0 核验底座](LOGS/2026-11-06-p20-evidence-foundation.md) | 条件图、独立快照、真实来源与网页验收 |
| [P2.0 后主线交接](../../research/execution_verification_20261106/P2.0之后_主线续接交接_20261106.md) | 原计划承接裁决、已确认更改和下一工作包；链接完整方案 |
| [P2.1A 离线准备](LOGS/2026-11-06-p21-offline-preparation.md) | 标签、全清单分组、数据缺口与定向验证 |
| [P2.1B 审核工作流](LOGS/2026-11-08-p21b-review-workflow.md) | 本地看图、明确审核导出、新版本与验收 |
| [原生独立实验与范围调整](../../research/competition_focus_20260923/鸿雁智航_原生独立实验与范围调整_20261109.md) | 2026-11-09 用户取消跨项目联合任务，保留主线自身核验与恢复 |
| [当前方案整理稿 v2.1](../PROJECT_PLAN.md) | 2026-11-09 强化大模型闭环与任务条件驱动的主动观察导航；新算法组合为建议，工程仍续接 P2.1 |

常规新会话先读前三页。定位代码、运行、改设计或排故时，再读对应主题。具体数据、失败现场和长篇方案按链接回查。

## 证据标签

- **已核实（源码 / 配置 / 工件）**：本次确认文件中的实现、声明或持久状态。源码存在和工件记录分别陈述。
- **历史记录**：现有文档或工件所载的过去决定、测试、运行或结论。引用时保留日期、版本和范围。
- **推测**：从已有证据推导的解释或建议，注明依据及验证条件。
- **待确认**：缺少当前现场、最终验收、用户决策或其他证据。

同一功能分别核对源码版本、部署版本、当前进程和任务结果。遇到冲突时，先比对时间、身份和证据范围，更新现状并保留历史出处。

## 原文入口

- 产品与设计取舍见 [PRODUCT](../../PRODUCT.md)、[DESIGN](../../DESIGN.md)。
- 主线续接见 [实施进度](../../research/mainline_20261020/实施进度.md) 与 [P1.12 验证进度](../../research/forefly_beenav_fusion_20261024/validation_p1_12_20261031/progress.json)。
- 演示操作见 [演示启动说明](../../演示启动说明.md)、[运行时手册](../../autms_runtime/README.md)；路由和版本用当前代码校对。
- FPV 实验见 [FPV Lab 手册](../../fpv_lab/README.md)。竞速复现规划见 [TrustRace Lab v3.0](../../research/fpv_trustrace_20261103/TrustRaceLab_本科工程复现总体方案_v3.0.md)。
- 历史 A*、DRL、规划基础见 [历史交接](../../github_sync_work/PROJECT_HANDOFF.md) 与 [历史运行手册](../../github_sync_work/RUNBOOK.md)。

## Obsidian 与迁移

在 Obsidian 选择「打开文件夹作为仓库」，选 AUTMS 项目根，当前是 `E:\AUTMS`。打开 `docs/memory/README.md`。该范围可以保留指向项目根协议、源码和研究原文的相对链接。

更换 AI 客户端时保留目录结构。支持本地文件的客户端以 AUTMS 根为工作目录，把 `AGENTS.md` 配为项目指令或在第一条消息显式要求读取。只有 API 或聊天界面时，把 `AGENTS.md`、本索引和三页核心记忆作为上下文，按任务追加相关主题或已脱敏证据。客户端没有写权限时，请模型返回针对原文件的补丁，由本地人工应用。项目记忆的读写由客户端或调用方负责。
