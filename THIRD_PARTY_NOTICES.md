# 第三方来源与许可说明

本私有源码仓库包含自主实现、历史定制和第三方代码快照。当前未为整个仓库声明统一的开源许可。后续公开发布须逐项核对源码、场景、数据和模型许可。

| 路径 | 来源与版本 | 说明 |
| --- | --- | --- |
| `UAV_Navigation_DRL_AirSim` | [heleidsn/UAV_Navigation_DRL_AirSim](https://github.com/heleidsn/UAV_Navigation_DRL_AirSim)，原 HEAD `389e5220595361dc26a0b84c75bc4e6cde3a3112` | 包含本地定制源码；根目录未发现统一 LICENSE，不据此推定可自由公开分发 |
| `UAV_Navigation_DRL_AirSim/stable-baselines3` | [heleidsn/stable-baselines3](https://github.com/heleidsn/stable-baselines3)，HEAD `012c9772fc813043e63e867f5c9ca1cc570fc266` | 定制兼容版本，原 LICENSE / NOTICE 保留；不能用最新版 SB3 直接替代 |
| `A_No_CNN 150K` | 原本地 HEAD `0c565e93929c7f59031c425122030db9816d25bc`，没有配置 remote | 包含现有本地修改；不直接认定全部为自主版权 |
| `github_sync_work` 交接文档 | [zzz1324/simpleavoid_nocnn_150k](https://github.com/zzz1324/simpleavoid_nocnn_150k) | 只保留必要历史交接文档，原 Git 历史继续留在运行工作区 |
| 感知与研究模型 | 参见 `models/perception/manifest.json`、`docs/PROJECT_PLAN.md` 与各原生项目资料 | 模型权重、场景和大数据未纳入 Git；使用与分发条件分别检查 |

上述嵌套仓库在新源码目录中按普通文件保存，原 `.git` 元数据未复制。原运行目录的历史和未提交修改均保持不动，来源提交号不是对所有本地定制文件的精确内容声明。导出文件的内容摘要记录于 `docs/source_snapshot_manifest.json`。
