# 真实数据与算法接入记录

2026-10-27。首版真实来源为 UZH-FPV 的两个公开参考轨迹区间；没有下载整段相机/IMU数据，没有运行或声称运行 OpenVINS。

## 已可用的真实来源

OpenVINS 官方文档把 UZH-FPV 列为支持数据集并链接官方整理的参考轨迹。当前文档部分目录名已旧，实际从固定提交 `69488123ed9362dd44b6f28e7f4680abbff1442b` 获取：

- `ov_data/uzhfpv_indoor/indoor_forward_5_snapdragon_with_gt.txt`
- `ov_data/uzhfpv_outdoor/outdoor_forward_5_snapdragon_with_gt.txt`

对应本地文件位于 `fpv_lab/data/uzh_fpv/`。manifest 保存源URL、版本、SHA256、采样与覆盖区间。两文件合计约 1.51 MB。Indoor 5 文件有 9650 点、约19.298秒参考区间；Outdoor 5 有8800点、约17.598秒参考区间。不能将这些区间时长等同于整段传感器录制长度。

格式为 `timestamp(s) tx ty tz qx qy qz qw`（头部还列有可选协方差字段）。本模块读取前四列，只评价位置，保留来源坐标与时钟；没有在未核实的情况下把数据标成ENU或NED，也不把两份文件的时间域强行统一。

来源：

- 数据集主页与非商业许可：[UZH-FPV](https://fpv.ifi.uzh.ch/)。数据标注 CC BY-NC-SA 3.0。
- [官方格式与数据列表](https://fpv.ifi.uzh.ch/datasets/)。
- [OpenVINS 支持数据说明](https://docs.openvins.com/gs-datasets.html)。该文档提醒 UZH-FPV 原有姿态真值限制，建议位置 ATE；本版不评价姿态误差。
- [固定源提交](https://github.com/rpng/open_vins/tree/69488123ed9362dd44b6f28e7f4680abbff1442b/ov_data)。OpenVINS 源码仓库为 GPL-3.0；数据自身许可单独保留。

本次没有已执行VIO产生的estimate，所以真实数据入口首先只能提供来源核实与轨迹预览。用户导入真正的估计轨迹后才能评价；不通过真值加噪声制造“OpenVINS结果”。

## 本机 OpenVINS 可行性

检测到 VS2022 C++、MinGW、CMake；没有已安装 WSL Linux发行版、没有Docker命令；缺少 Ceres、Eigen、OpenCV C++ 开发依赖。Python OpenCV不等于C++开发依赖。

官方 [ROS-free安装说明](https://docs.openvins.com/gs-installing.html) 支持无ROS构建，但说明维护支持有限，图像/IMU运行还需正确组织相机标定、缓冲与输入。故没有为本版安装整套系统或更改旧 AirSim 环境。下一阶段应在独立Linux环境验证一个官方序列和固定参数，再接到现有实验服务。

## 导入与评价

`trajectory.py` 提供：

- `parse_trajectory(text)`：TUM空格文本；或表头含 t/timestamp/timestamp_s/timestamp_ns 及 x/y/z、tx/ty/tz、px/py/pz 的CSV。
- `trajectory_overview(rows)`：真实采样数、时间范围与轨迹长度。
- `evaluate_trajectories(reference_rows, estimate_rows, max_diff_s=0.02, alignment='none', threshold_m=1.0, max_gap_s=0.2)`：一对一时间关联、位置误差、可选刚体SE3对齐（不缩放）。

输入行结构为 `{t: 秒, position: [x,y,z]}`。严格拒绝非有限值、重复/倒序时间与超量输入。算法输出必须与参考具有相同物理坐标含义和时间域；相机原点/IMU原点差异应由外部正确变换。

返回Result兼容工作台基本字段，额外 `association` 报告参考/估计数量、匹配数、双方覆盖率、时间容差、有效评价时长、缺口、各自原始及匹配首末时间和对齐变换。每个sample的 `gapBefore` 表示两侧任一时间序列发生缺口，前端应断开绘图。无匹配区间不算作成功，缺口不填充；没有任何有效相邻评价区间时，failureDurationS和failureRate为null。恢复时间为已恢复超差片段持续时长的平均值，未恢复/被缺口截断片段不计入。参考速度由对应参考位置和参考时间差计算。导入轨迹没有实测计算耗时和传感器丢测统计，相关指标为null。导入结果不是本机算法重跑，也不是视觉闭环。

## 获取与验证

```powershell
python -m fpv_lab.download_reference
python -m unittest fpv_lab.tests.test_trajectory -v
```

下载工具只取两份固定版本的小轨迹，每份上限4MiB，并保留已有文件。测试覆盖已知平移误差、无尺度SE3、时间关联缺口与覆盖、异常输入。

初次调查通过稀疏Git检出时意外连带下载较大的数据与文档，已停止后续下载并收窄检出；它们没有进入平台示例数据。保留的调查源码缓存 `fpv_lab/data/open_vins_source` 不应作为产品分发内容。尝试删除该临时目录的自动审批被拒绝，未绕过限制；采用更小的Git稀疏检出减小工作树。
