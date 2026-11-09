# FPV Lab v0.1：独立实验协议

2026-10-27。独立于 AUTMS 巡检运行时；HTTP 默认 127.0.0.1:8790，网页 /fpv，通过 Vite /api/fpv 代理。

## 首版可执行范围

可复现的状态估计延迟/丢测实验、失败片段回放、同条件算法比较和实验包导出。内置合成运动与位置/加速度观测属于传感器级教学实验，不称为 VIO、真实飞行或闭环竞速；OpenVINS 实际图像/IMU 实验另列阶段。所有来源在 UI、报告和 manifest 中标明。

## API

- GET /api/fpv/health → {service:'fpv-lab',version:'0.1.0',ready:true}
- GET /api/fpv/catalog → {templates:[{id,name,description,sourceKind}],algorithms:[{id,name,description}],limits:{},datasets:[]}
- GET /api/fpv/runs → {runs: RunSummary[]}
- POST /api/fpv/runs，body 为 Config → RunSummary（202），有界后台 worker，不在 Vite 内做计算。
- GET /api/fpv/runs/{id} → RunDetail
- POST /api/fpv/runs/{id}/cancel → RunSummary
- POST /api/fpv/runs/{id}/repeat → RunSummary，同 config 重跑。
- GET /api/fpv/runs/{id}/export → ZIP，包括 config、manifest、完整 samples.csv、metrics、failure_windows、report.md。

Config：
```json
{"templateId":"slalom","algorithm":"naive","durationS":30,"seed":42,"delayMs":180,"dropoutRate":0.15,"positionNoiseM":0.15,"accelNoiseMps2":0.15,"accelBiasMps2":0.08,"failureThresholdM":1.0,"blackout":false}
```
范围：durationS 10..90，seed 整数 0..2147483647，delayMs 0..600，dropoutRate 0..0.7，positionNoiseM 0..2，accelNoiseMps2 0..1，accelBiasMps2 0..0.5，failureThresholdM 0.1..10。templateId slalom/figure8，algorithm naive/timestamp_replay。不接受 bool 当数字、NaN、Infinity 或未定义字段。

RunSummary：{id,state:'queued'|'running'|'completed'|'failed'|'cancelled',createdAt,updatedAt,config,progress:0..1,error:null|string,sourceKind:'synthetic_sensor_replay',metrics?:Metrics}。

RunDetail：RunSummary + {result?:Result}。completed 才有完整 result。

Result：{sourceKind,sourceLabel,limitations:string[],metrics,samples:Sample[],failureWindows:FailureWindow[],observationDigest,engineVersion:'0.1.0'}。

Sample：{t:number,reference:[x,y,z],estimate:[x,y,z],errorM:number,speedMps:number,measurementAgeMs:number|null,observed:boolean}。时间单位秒，位置米，局部右手系 z 向上。前端可按现有数组顺序播放，不增造数据。

Metrics：{rmseM,p95ErrorM,maxErrorM,failureDurationS,failureRate,recoveryTimeS:number|null,meanComputeMs,p95ComputeMs,measurementCount,droppedCount,trajectoryLengthM}。

FailureWindow：{startS,endS,peakErrorM,label}。label 使用“位置误差超过阈值”，不自动推定物理原因。

回放采样默认 50Hz。图表通过 SVG 或原生 canvas 实现，无新大型可视化依赖。指标由后端完整数据计算，前端不得从下采样结果重新推导正式指标。

同 template/seed/扰动配置的 observationDigest 必须相同，与算法选择无关。算法接口只接收测量及时间，不接收 reference。计算耗时来自墙钟测量，不参与科学结果确定性断言。
