# 历史问题与待核事项

## 主线续接

| 问题 | 处理与验证 |
| --- | --- |
| P2.1现有图像不等于可校准数据 | 七图人审已有19项批准（18支持/1违反，203项未知）；P2.1C将14采集分量合为13风险组、参考关联8帧，空间/模板独立性仍未审定，不能据此冻结正式测试。12份早期深度缺原哈希，9份metadata有事件补充字段差异，均保留来源，不补写旧记录；校准保持阻塞。[数据缺口](../../research/semantic_verification_20261106/首批审核入口与数据缺口.md) |
| P2.1C阶段说明引用的最终closeout缺失 | 2026-11-09核查原/source均无validation/closeout.json，progress仍in_progress；分组/ORB和相关检查已有工件，最终保全不能只凭说明追认。先核原始基线再收尾，不重做已完成匹配。[阶段说明](../../research/semantic_diagnostics_20261108/P2.1C_分组隔离与离线基线.md) |
| P1.12 首次固定观察因 `reviewed_source_expired` 中断 | 归档 `interrupted_scene_ended`。采集未确认，原生接地与 API 释放均无证据。热修要求采集路线准入时审核来源至少剩 45 秒，并做双解释器定向补测。后一次运行结果分开记录。 [验证进度](../../research/forefly_beenav_fusion_20261024/validation_p1_12_20261031/progress.json) |
| P1.12 后一次运动已结束但任务未核对（已解决，2026-11-06） | 核对精确 run、原生接地/释放、worker 代际已退出、锁空闲和账本后，经现有入口结算为 `reconciled`，标记解除；重复核对不改字节、事件或成本，未重发启动。原生/采集工件保持，语义仍未知。[25 项核对](../../research/forefly_beenav_fusion_20261024/validation_p1_12_20261106/reconciliation_checks.json) · [历史标记原件](../../research/forefly_beenav_fusion_20261024/validation_p1_12_20261106/marker_before.json) |
| 源码、手册和历史进度可能写着不同版本 | 2026-11-06 P2.0源码0.4.17，手册首节已补当前范围，后续保留各历史版本。判断部署需查健康接口的实际版本及实例；当前记录查看与完整仿真分开。 [版本声明](../../autms_runtime/__init__.py) · [运行时手册](../../autms_runtime/README.md) |
| 当前 CityEnviron 的设置加载有历史限制 | 运行手册记录该打包版忽略 `-settings=`。研究启动采用独立工作目录中的 RGBD 配置，并核对实际分辨率。旧启动说明的演示路由应按启动器校正。 [运行时手册](../../autms_runtime/README.md) · [启动器](../../scripts/demo_launcher.py) |

## 历史导航和视觉证据

- 2026-03 的交接记录了 CityEnviron 网格提取崩溃、仅碰撞占用栅格漏障、固定高度二维 A* 和 DRL 稳定性较弱。使用深度扫描切片的建议适用于该历史路径，当前研究三维几何见分段验收。旧脚本存在写全局 AirSim 配置的记录，使用前看实际脚本。 [历史问题](../../github_sync_work/KNOWN_ISSUES.md)
- 2026-09 的 M1 记录指出 AirSim Future 的 `join()` 可能无法呈现已存 RPC 错误，应取 `get()` 并核对遥测。局部单目标匹配不能外推成可靠完成阈值。 [M1 结果](../../research/vln_integration_20260910/m1_validation_confirmed/结果与续接.md)

## TrustRace 复现风险

- **历史记录**：总体方案发现官方演示与 M16 训练的门尺寸配置不同（0.65 与 0.55）。复现时记录模型、实际生效的配置和工作目录。真实门角点误差、坐标变换、控制延迟和安装包兼容性分别核对。 [TrustRace v3.0](../../research/fpv_trustrace_20261103/TrustRaceLab_本科工程复现总体方案_v3.0.md)
