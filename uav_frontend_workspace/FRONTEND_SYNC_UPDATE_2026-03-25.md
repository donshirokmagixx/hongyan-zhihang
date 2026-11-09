# 前端集成同步说明（2026-03-25）

本文件用于覆盖和补充之前的前端交接文档。

优先级说明：

1. 先读本文件
2. 再读 `AI_UAV_FRONTEND_HANDOFF_v1.md`
3. 再读 `FRONTEND_CODEX_BRIEF.md`
4. 再读 `frontend_task_list.md`

如果旧文档和本文件冲突，以本文件为准。

---

## 1. 当前冻结的前端目标

当前前端第一阶段只做：

- `Mission Control` 主控页
- `Mission Report` 结果页
- 路由、组件树、mock 数据、统一状态模型
- `A* Live / RL Live / SimpleAvoid Showcase / Hybrid(占位)` 四种入口
- 统一读取正式 POI 目录

当前前端第一阶段不做：

- 项目介绍页
- 策略对比页
- 真实 LLM 在线联调
- 真实语音联调
- 浏览器内嵌 UE4 视频流
- 完整替代 PyQt 的网页实时曲线

---

## 2. 风格参考已更新

新增风格参考文档：

- `WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md`

前端实现必须显式参考这份风格总结。

### 视觉方向

前端风格不是普通后台，也不是赛博朋克炫技页，而是：

- FlytBase 的平台级稳定感
- Skydio Remote Flight Deck 的任务控制台感
- Linear 的简洁、低噪音、现代 AI 协作感

### 设计要求

- 深色为主
- 地图是视觉中心
- 左侧 LLM / Agent 面板长期可见
- 右侧任务计划、执行控制、日志分区明确
- 底部轻量仪表盘，不做厚重图表墙
- 允许有轻量“游戏式系统加载”体验
- 页面要成熟、克制、专业

禁止：

- 传统后台卡片堆砌风
- 紫色赛博风
- 过于花哨的发光边框
- 聊天气泡主导整页

---

## 3. 演示模式的最终定义

### 3.1 A* Live

定位：

- 城市主展示模式
- 已知地图
- 中高空固定高度层
- 强调全局规划、可解释性、稳定性

当前前端中：

- 作为主推荐执行方式
- 要有完整启动按钮、状态展示、结果展示

### 3.2 RL Live

定位：

- 城市实时演示模式
- 强调感知驱动、自主导航、避障能力

重要说明：

- RL 单次演示的“自动起飞 + 自动降落”目前还没有在现有代码里完全打通
- 但方案已经确定，不是未定义状态

已确定的技术路线：

1. 地面起飞
2. 自动爬升到 `90m`
3. RL 接管中段巡航与避障
4. 到达目标点后由脚本执行自动下降并落地

也就是说：

- 起飞和降落不是让 RL 自己学
- 而是演示执行链补齐完整闭环

前端如何处理这个状态：

- 第一阶段仍然保留 `RL Live` 入口
- 但不要在实现中假装“完整自动起降已经落地”
- UI 和状态机需要预留以下阶段字段：
  - `ground_ready`
  - `takeoff`
  - `climb_to_cruise`
  - `rl_cruise`
  - `goal_reached`
  - `scripted_landing`
  - `completed`

### 3.3 SimpleAvoid Showcase

定位：

- 次要小展示入口
- 只用于突出 RL 在简单障碍环境中的初步收敛成果

要求：

- 保留入口
- 保留 PyQt
- 不把它做成主模式

### 3.4 Hybrid

重要说明：

- 当前不实现
- 只做按钮、说明文案、架构占位
- 用于 PPT 与未来规划

下一个 AI 不应尝试实现真正的 Hybrid 执行链。

---

## 4. POI 的唯一正式输入源

前端、LLM 目标选择、A* / RL 目标映射，当前统一使用：

- `city_environ_poi_catalog.v1.json`

不要直接把：

- `city_environ_poi_candidates.json`

当作正式业务输入源。

原因：

- `city_environ_poi_candidates.json` 是工作文件
- 里面可能保留 raw candidate
- 正式 catalog 才是已经命名、整理、收口后的第一版业务目录

当前正式点位已收口为 8 个：

1. `poi_central_fountain_lawn_01`
2. `poi_international_tower_roof_01`
3. `poi_financial_center_perimeter_01`
4. `poi_construction_intersection_01`
5. `poi_new_town_community_01`
6. `poi_rooftop_solar_array_01`
7. `poi_task_dispatch_center_tower_01`
8. `poi_west_city_intersection_01`

另有：

- `poi_candidate_02`

保留在候选层，暂不纳入正式 catalog。

---

## 5. 前端对 RL 起降问题的正确处理方式

这个问题当前不是前端 blocker，但必须在实现和文档里写清楚。

### 当前真实情况

- RL 目标点固定化演示链已有清晰方案
- 但自动起飞和自动降落还未在执行侧真正完工

### 前端应该怎么做

前端第一阶段：

- 正常提供 `RL Live` 入口
- 正常展示它的任务状态机
- 正常为后续真实接入预留状态字段
- 不需要等待 RL 起降功能彻底落地后才开始做 UI

前端不应该：

- 硬编码假装“RL 已经能完整自动起降”
- 把未实现状态写成已完成功能

最稳的表述是：

- `RL Live`：当前支持固定目标实时演示
- `Auto takeoff / landing`: execution-side pending enhancement

---

## 6. 这次同步后，下一个 AI 的第一阶段任务

第一阶段只做：

1. 搭前端工程
2. 搭路由
3. 做主控页
4. 做结果页
5. 读 `city_environ_poi_catalog.v1.json`
6. 做 `A* / RL / SimpleAvoid / Hybrid` 四种入口
7. 做 mock 数据
8. 做统一 UI 组件和状态模型

不要做：

- 执行侧代码改造
- RL 自动起降逻辑
- 真正的 LLM / ASR / TTS 联调

---

## 7. 当前你要交给下一个 AI 的必读文件

1. `FRONTEND_SYNC_UPDATE_2026-03-25.md`
2. `AI_UAV_FRONTEND_HANDOFF_v1.md`
3. `FRONTEND_CODEX_BRIEF.md`
4. `frontend_task_list.md`
5. `UI_STYLE_BRIEF.md`
6. `WEBSITE_DESIGN_STYLE_SUMMARY_FLYT_SKYDIO_LINEAR.md`
7. `MODEL_DEMO_BRIEF.md`
8. `SIMPLEAVOID_SHOWCASE_INTEGRATION.md`
9. `city_environ_poi_catalog.v1.json`

---

## 8. 对你本人现在最重要的提醒

前端可以立刻开工。

RL 自动起飞/降落这件事：

- 当前不阻塞前端第一阶段
- 也不需要你现在立刻停下来先把它写完
- 它应该作为执行链增强项，由当前这个对话窗口继续推进

也就是：

- 下一个 AI 负责做前端
- 当前窗口继续负责推进执行链、A* / RL demo、POI 与真实运行问题
