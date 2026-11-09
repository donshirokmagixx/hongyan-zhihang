# P1.11B 采集进程中断与账本恢复实测

2026-10-30（Asia/Shanghai）。最新运行：`run-20261030T033946Z`，15项核对全部通过。

本项使用真实 Windows Python 父进程、真实 `MotionCaptureSession` 和 `MotionCaptureLedger`，模拟运行时在采集中意外退出。采集子进程是本脚本提供的只读假worker；它持有真实 `capture.lock`，接到一个请求后写入42字节残缺工件，并等待父进程管道EOF。没有调用AirSim，不覆盖完整Runtime HTTP和真实图像采集的验收。

实测流程：worker身份先持久化 → requestId与请求成本先持久化 → 假worker收到请求并写残缺文件 → 使用保留的精确Popen句柄终止测试父进程 → worker因stdin EOF正常退出 → 新owner重新打开同一个临时数据目录并核对。

核对结果：请求成本保持1次；残缺工件计42字节；采用观测0；结果保留`unconfirmed`、恢复状态`reconciled`；真实进程退出与独立锁释放均确认后清理采集占用。重复核对不追加事件、不重复扣账，state与journal逐字节相同。原journal、marker及临时目录快照均保存。两个测试进程最终退出得到确认，没有按进程名操作其他进程。

文件：

- `run-20261030T033946Z/result.json`：15项检查、真实PID／创建标识、成本和退出确认。
- `run-20261030T033946Z/temporary_snapshot/`：原始事件、状态、worker收到请求与EOF记录、残缺工件。
- `run-20261030T033946Z/before_interruption.json`、`after_recovery.json`、`repeat_recovery.json`：三次状态快照。
- `evidence_summary.json`：最新证据路径、脚本及被测模块哈希。

独立复验命令（工作目录`E:/AUTMS`）：

```powershell
& 'C:/Users/35128/AppData/Local/Programs/Python/Python311/python.exe' 'research/forefly_beenav_fusion_20261024/validation_p1_11b_20261030/interruption/verify_interruption.py'
```

每次生成新的UTC时间目录。临时数据目录仅在本验证目录下创建，清理前核对绝对路径归属；主运行数据、主服务和维护标记均不修改。此前`run-20261030T033844Z`首次运行同样通过，保留原件。
