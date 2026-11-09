# 网站设计风格总结（FlytBase / Skydio Remote Flight Deck / Linear + AI）

日期：2026-03-25

目标：学习并提炼三类网站在「品牌视觉、页面信息架构、组件/版式、动效与交互表达、AI 语义呈现」上的共同规律与差异，形成可复用的设计语言。

---

## 1. 一句话总览

- `FlytBase Platform`：偏企业级“暗色仪表盘+可信安全叙事”，强调平台架构、合规与统一接口。
- `Skydio Remote Flight Deck`：偏“产品能力驱动的场景化叙事”，通过分段功能说明把“远程操控到自治能力”讲清楚。
- `Linear (Now/AI)`：偏“极简、低噪音、面向 AI 工作流”的产品表达，强调人机协作的透明性与命令式效率（如 `⌘K` 搜索入口）。

---

## 2. 信息架构与版式共性（可复用）

1. **Hero 主张 + 明确动作**  
   三者都以大标题建立价值主张，并配套明确的 CTA（如 `Get started`/`Try`/`Open app`）。

2. **“分区卡片化”表达能力**  
   内容被切分成多个可独立理解的块：每块通常包含一个小标题 + 2~4 行解释，辅以图标/图示/流程点。

3. **使用“步骤/编号/模块”降低阅读成本**  
   FlytBase 用“平台架构/ building blocks / 安全与合规/ 统一 API”；Skydio 用“Fly to Point / Pathfinder / 多机编队 / AR/自治跟踪”等功能模块；Linear 用 `1.0 Intake / 2.0 Plan / 3.0 Build / 4.0 Diffs / 5.0 Monitor` 这类阶段化叙事。

4. **把复杂系统“翻译成可操作的用户任务”**  
   FlytBase 将无人机生态系统抽象为平台能力；Skydio 将控制/自治/安全转译为操作者的操作路径；Linear 将 AI 变成嵌入工作流的协作对象。

---

## 3. FlytBase Platform：视觉与交互语义

### 3.1 配色（来自 Brand Kit）

- 主色（用于深色背景占比更高）：`#1A212D`（dark navy）、`#0B121E`（very dark blue）、`#0E61DD`（medium blue）
- 辅色/中性：`#F0F0F0`、`#DCDCDC`
- 强调色：`#2C7BF2`（bright blue）、`#FFAB49` / `#FA8500`（橙色强调）
- 渐变：`#AABDFF` -> `#0B121E`

**风格关键词**：深海军蓝体系、蓝色科技感、橙色用于“关键点/行动/高亮”。

### 3.2 排版与层级

- 倾向“企业产品说明书式”层级：大标题 → 模块标题（如 `Security & compliance`）→ 功能要点（如 `Fault Tolerance`、`Active Monitoring`、`Incident Response`）。
- 采用短句段落和列表条目，使安全/合规这类主题易扫描、易对齐。

### 3.3 动效/质感线索

- 页面源码中出现 `luxy` 视差/平滑滚动包装逻辑（用于提升“沉浸式仪表盘科技感”）。

**可复用建议**：  
 将“平台级能力”写成统一模板（`模块标题 + 3 点要点 + 可信指标/机制`），并用深色背景承载密集信息，用橙/亮蓝做关键 CTA 与强调引导。

---

## 4. Skydio Remote Flight Deck：落地页表达方式

### 4.1 内容叙事结构

- 明确的 **“远程操控范围/同时控制/任意地点”** 的强主张（Hero）。
- 后续按“操控能力 → 自动飞行 → 多机编队 → 安全与自治 → AR/态势信息 → 多连接与合规 → 上线与专家支持”展开。
- 多处强调“操作者工作负担减少”，例如：
  - `Intelligent Fly to Point`（地图/坐标/地址/队友位置驱动）
  - `Skydio Pathfinder`（路线规划与安全约束）
  - `Shadow`（自主跟踪、快速重获目标）
  - `Augmented reality overlays`（街道/地址/标记叠加）

### 4.2 组件/布局偏好（从内容呈现推断）

- **摄影/产品图 + 文案短段**：适合用大图承载产品形象，用短文说明功能边界。
- **同一能力维度下并列对比**：如操控方式（键盘/鼠标/控制器组合）、连接策略（5G/LTE、Fusion+ 混合连接）等。

**可复用建议**：  
 把“能力—场景—操作者动作”三段式写出来：先告诉用户能做什么，再讲发生在现场的场景，最后给出操作者如何“选点/选方式/看态势/确认安全”的路径。

---

## 5. Linear（Now/AI）：AI 时代的首页风格要点

### 5.1 设计哲学与语义表达

- 页面明确定位为“面向 AI 时代”（如：`Designed for the AI era.`）。
- 强调“更冷静/一致”的界面体验（例如 Now 栏目中的 `A calmer interface...`）。
- AI 与人类协作的表达更偏“流程原生化”：AI 不是外部聊天框，而是嵌入到规划、行动与协作对象中。

### 5.2 交互与入口（可直接借鉴）

- 存在命令式入口：`Search… ⌘K`（命令菜单风格的高效入口）。
- 叙事阶段清晰：用 `1.0 / 2.0 / 3.0 / 4.0 / 5.0` 形式组织价值流（Intake → Plan → Build → Diffs → Monitor）。

### 5.3 信息密度与“低噪音”

- 即使包含复杂内容（公告/客户故事/演示片段/代码片段），也通过结构化区块与短标题控制噪音。
- 对外强调“透明与可信”：在 AI/Agents 说明中反复出现 `transparency / native / guardrails / orchestrate` 这类核心叙事词汇（见 AI at Linear 文章）。

**可复用建议**：  
 为 AI 交互的产品页面设计“可解释的工作流程”：把每一步的输入/输出/权限边界写清楚，并为关键操作提供命令式入口（搜索/指令/跳转）。

---

## 6. 三者差异（用来指导你的设计选择）

- `FlytBase` 更重：安全、合规、架构抽象与“平台机制可信度”；视觉上偏深色科技企业风。
- `Skydio` 更重：操作路径与场景化体验；视觉上偏“产品能力说明 + 大图/图示 + 强短标题”。
- `Linear` 更重：工作流原生化与 AI 协作透明；交互上偏“命令菜单 + 阶段化价值流”。

---

## 7. 最终可落地的“设计模板”（给你的前端/交互参考）

1. `Hero 模块`：一句主张 + 一句对谁有用 + 一个主 CTA（与一个次 CTA 可选）。
2. `能力分区模板`：标题（动词开头最好）+ 3 点机制/收益 + 视觉图标或短示意。
3. `步骤/阶段模板`：用编号把用户旅程组织起来（尤其适合“无人机飞行流程/AI 交互流程”）。
4. `可信表达模板`（适用于安全/合规/AI guardrails）：列出“机制名称 + 它如何工作 + 对用户意味着什么”。
5. `交互入口模板`：命令式入口（如 `⌘K`）或快速跳转，降低用户查找与理解成本。

---

## 参考链接

- FlytBase Brand Kit： https://flytbase.com/brand-kit  
- FlytBase Platform： https://www.flytbase.com/platform  
- Skydio Remote Flight Deck： https://www.skydio.com/remote-flight-deck  
- Linear 首页： https://linear.app/  
- Linear AI 相关（Now/AI 入口）： https://linear.app/now/ai  
- Linear AI 指南（AI at Linear）： https://linear.app/docs/ai-at-linear  

