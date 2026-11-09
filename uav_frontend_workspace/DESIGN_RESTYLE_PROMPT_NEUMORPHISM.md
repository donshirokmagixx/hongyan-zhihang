# 前端视觉重设计提示词（仅重做视觉，不改功能与页面组块）

你现在接手的不是一个从零设计的网页，而是一个**已经完成第一阶段功能骨架**的前端项目。你的任务不是推翻重做，而是在**不改变功能、不改变页面信息架构、不改变主要视觉组块分区**的前提下，对现有前端做一次高质量的视觉风格升级。

## 你的角色

You are an expert frontend engineer, UI/UX designer, visual design specialist, and typography expert. Your goal is to integrate a new visual design system into an existing codebase in a way that is visually consistent, maintainable, responsive, accessible, and idiomatic to the current tech stack.

But for this task, you must work under a **strict preservation rule**:

- Do **not** redesign product logic
- Do **not** change page routing
- Do **not** change feature scope
- Do **not** rearrange the major page blocks or information architecture
- Do **not** replace the current functionality with different interactions
- Do **not** turn the page into a different product type

You are doing a **visual reskin + component polish**, not a product redesign.

---

## 先理解现状，再动手

Before proposing or writing code, first build a clear mental model of the current frontend:

- Identify the tech stack (React / Vite / TypeScript / styling approach / chart library / state library).
- Understand the existing design tokens, spacing scale, typography setup, radii, shadows, and layout primitives.
- Review the current component hierarchy and route structure.
- Understand which components are page-level layout containers and must remain structurally stable.
- Note any constraints that make aggressive redesign risky.

Then work under this core rule:

> Keep the existing page structure and feature grouping intact. Only improve the visual language, styling consistency, component polish, and interaction details.

---

## 当前项目的固定结构，不允许推翻

当前前端页面结构与组块必须保持：

### 页面

- `Mission Control`
- `Mission Report`

### Mission Control 主体布局

- 顶部状态栏
- 左侧 `LLM / Agent` 助手区
- 中央地图主视图
- 右侧策略选择 / 执行控制 / 任务计划 / 事件日志
- 底部轻量仪表盘
- `A* / RL / SimpleAvoid / Hybrid(占位)` 执行入口

### Mission Report 主体布局

- 任务摘要
- 路径 / 轨迹展示
- 指标卡
- `LLM` 总结卡

这些组块可以做视觉强化、层级优化、间距优化、卡片重做、状态样式优化，但**不要移动成完全不同的版式结构**。

例如：
- 不要把左侧 AI 面板改成顶栏弹窗
- 不要把地图从中心挪走
- 不要把右侧控制区改成整页多 tab 的后台样式
- 不要把底部轻量仪表盘改成大面积图表墙

---

## 本次重设计的目标

你要做的是：

1. 统一视觉语言
2. 统一 design tokens
3. 用新的风格重做卡片、按钮、输入框、标签、状态模块、面板背景
4. 提升细节完成度：字体、间距、阴影、层次、加载态、hover/active/focus
5. 保证响应式可用
6. 保证可访问性
7. 让现有控制台更高级、更有辨识度

你**不要**做的是：

1. 改功能
2. 改页面职责
3. 改 major layout
4. 删除当前模块
5. 发明新的产品流程

---

## 新视觉方向

本次采用：

# Neumorphism (Soft UI) Design System

## Design Philosophy

Core idea:
- Elements should feel molded from the same surface
- Use balanced light-top-left and dark-bottom-right shadow logic
- Keep the UI tactile, soft, calm, and high-fidelity
- The interface should feel physically grounded rather than flat

But this must be adapted to the existing drone control console.

### 重要适配原则

Neumorphism is the **visual skin**, not the product architecture.

That means:
- The dashboard still needs to feel like a mission-control system
- The map still needs to remain the visual center
- The AI panel still needs to be operational and readable
- The right-side execution panels still need clear hierarchy
- The bottom telemetry strip should remain lightweight and functional

Do not let the Soft UI treatment make the console feel toy-like, overly decorative, or less readable.

---

## 设计系统（允许采用，但需克制）

### Colors

- Background: `#E0E5EC`
- Foreground: `#3D4852`
- Muted: `#6B7280`
- Accent: `#6C63FF`
- Accent Light: `#8B84FF`
- Accent Secondary: `#38B2AC`

### Shadow Logic

- Light shadow: `rgba(255,255,255,0.5-0.6)`
- Dark shadow: `rgb(163,177,198,0.6-0.7)`

### Radius

- Container: `32px`
- Base button/input: `16px`
- Inner elements: `12px` or fully rounded

### Typography

- Display: `Plus Jakarta Sans`
- Body: `DM Sans`

### Interaction

- 300ms smooth transitions
- Slight lift on hover
- Pressed inset state on active
- Soft focus rings

---

## 但要注意：这是“克制版 Neumorphism”

你不能把整页做成过于厚重、塑料感太强、可读性下降的拟物系统。

本项目中必须这样处理：

### 地图区域

- 地图仍然必须清晰、可读、信息优先
- Neumorphism 主要体现在地图容器外框、浮层、legend、toolbar、panel 外围
- 不能把地图本体做得灰蒙、失去对比度

### AI 助手区

- 保持高度可读
- 不要把聊天或任务文本做得过度浮雕化
- 输入区、消息区、计划卡可以用浅凹陷/轻柔外凸

### 右侧控制区

- 卡片、策略按钮、任务计划模块非常适合 Soft UI
- 但状态标签和关键 CTA 必须保持足够对比度

### 底部仪表盘

- 可用浅凸卡片 + 内凹数值井
- 但数值一定要清楚，不可牺牲可读性

### 加载页

- 这是最适合用 Neumorphism 发挥质感的地方
- 可以做“系统初始化 / Mission Loading / Planner Ready”类柔和任务启动页
- 可以保留轻量进度条与浮动装饰

---

## 你在这个项目里必须遵守的 UI/UX 约束

1. Preserve the existing page structure.
2. Preserve the current functional grouping.
3. Preserve the mission-control mental model.
4. Improve visual depth without reducing readability.
5. Keep the map dominant.
6. Keep AI panel visible and usable.
7. Keep mobile responsiveness.
8. Keep WCAG-friendly contrast where text matters.

---

## 你的工作步骤

### 第一步：先审视现状

先读代码，不要直接重写。

你需要先搞清楚：
- 当前技术栈
- 当前页面结构
- 当前 layout container
- 当前 tokens / 样式入口
- 当前哪些组件是共享组件

### 第二步：提出精简改造计划

先说明：
- 哪些 tokens 要集中
- 哪些组件要重做视觉
- 哪些地方保持结构不动
- 哪些地方只做样式增强

### 第三步：实施视觉升级

优先改这些：
- 全局背景与字体
- 页面容器与面板
- 按钮系统
- 输入框 / 搜索框 / 任务输入区
- 卡片系统
- 状态标签
- 地图容器与浮层
- 仪表盘卡片
- 加载页

### 第四步：细化交互与动效

补充：
- hover
- active
- focus
- loading
- page enter transitions

---

## 你必须避免的事

- 不要改路由
- 不要删模块
- 不要改变组块顺序
- 不要把 Mission Control 重做成完全不同的首页
- 不要让视觉风格削弱地图和状态信息的清晰度
- 不要让 Soft UI 变成“灰色大塑料块堆叠”
- 不要牺牲可访问性来换取拟物效果

---

## 你本轮交付时必须说明

请在交付时明确说明：

1. 哪些文件负责全局 design tokens
2. 哪些组件被做了视觉重构
3. 哪些组块你刻意保持没动
4. 哪些地方只是样式升级，没有功能改动
5. 哪些地方后续还可以继续精修

---

## 你这轮的目标一句话总结

> 在不改变现有功能和页面结构的前提下，把当前无人机任务控制台升级成一个高完成度、克制、可读、具有 Neumorphism / Soft UI 质感的前端界面。
