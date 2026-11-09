# 前端真实家底、体验缺口与渐进重构交接

日期：2026-11-09，America/New_York。对象：接手鸿雁智航前端、桌面交付与实验平台体验的智能体。

本篇是源码、既有验收与历史截图的交接审计，不是本轮重新运行完整平台后的可用性验收。只新增本文，未改 UI、运行服务或模型。适用源码根为 `E:\AUTMS-source`；原 `E:\AUTMS` 保留场景、原始运行工件、截图和完整演示资源。当前总体目标和已确认范围见 [总体方案](../PROJECT_PLAN.md)、[项目记忆](../memory/README.md)。本篇的方法与目录建议均需按后续任务实施，不代表已经具备这些新页面。

## 1. 先给接手者一个准确判断

当前前端已有真实运行投影、同一次运行的跨页身份、请求异常处理、原生对话框、主题变量和窄屏布局。不能据用户体验不满意，就推断为“全是 mock”“没有状态管理”或“必须重写 React”。

最需要解决的是**产品工作流与工程调试工作流没有充分分开**。普通用户要先知道研究页、任务种类、执行实例、准入材料和历史来源，才能理解如何建立与运行实验；多个后端和算法尚无统一的实验入口。主线状态严谨，但操作复杂度和研发过程的语言暴露过多。

优先顺序应为：清楚的实验入口与能力边界 → 用户可自助完成的配置/检查/运行 → 保留证据真实性的结果解释 → 组件和数据层拆分 → 视觉与性能精修。单纯更换颜色、组件库或加更多图表不能补上业务闭环。

## 2. 本次证据与验证范围

| 证据类型 | 本次情况 | 能支持的结论 |
| --- | --- | --- |
| 当前源码 | 已读路由、主壳、主线总控/报告、研究页、FPV、运行选择、数据投影、CSS、BFF 与关键 UI 组件 | 支持文件职责、静态结构、状态与来源边界分析 |
| 静态设计检查 | 使用本机 impeccable 的 `context` 一次；对研究页、runtime/layout 组件及主题执行一次 `detect --json`，返回 `[]` | 限定范围未被该检测器命中；不等于无 UX 缺陷、WCAG 通过或首屏性能优秀 |
| 浏览器与服务 | 检查时未见 5174/5175/5180 监听，本轮没有启动服务 | 没有本轮实时交互、长任务或断连恢复的浏览器实测结论 |
| 历史视觉 | 阅读原目录 `research/forefly_beenav_fusion_20261024/validation_p1_5_20261025/survey_panel.png` 与 `survey_mobile.png` | 支持“技术核查面板信息密、窄屏会形成长阅读流”的历史观察；不是当前全部页面截图 |
| 历史检查 | 源码纳管前已通过前端 `build` 与 `test:p0`；P2.0/P1.12 有浏览器与窄屏记录 | 每条只沿用原日期、对象和范围，不替代本轮全面体验审计 |

未测项目包括本轮实际对比度、屏幕阅读器、键盘全流程、200% 缩放、真实移动设备手势、长事件量性能、Web Vitals 和 Electron 安装后的渲染/服务生命周期。因此不发布假装全面测量过的健康总分。

技能 context 还提示 `PRODUCT.md` 的 Platform 字段是中文描述，未被其枚举识别，工具按 web 处理；本次保持原文件不动。正式 Windows 软件尚未实现，而当前实际渲染语言确实是 web。后续需要同步产品文档时，可将机器可读字段与中文说明分开，不能把这个提示当作强制更换技术栈的理由。

## 3. 当前所有路由和界面责任

路由事实来自 [router.tsx](../../uav_frontend_workspace/frontend_app/src/routes/router.tsx)。

| 路由/入口 | 当前作用与核心源码 | 面向用户的成熟程度 |
| --- | --- | --- |
| `/` | [IndexRedirect](../../uav_frontend_workspace/frontend_app/src/routes/IndexRedirect.tsx) 保留查询参数，跳到 `/mission-control` | 默认从已有运行进入；没有完整首次使用引导或实验目录 |
| `/mission-control` | [SelectedRunPage](../../uav_frontend_workspace/frontend_app/src/pages/SelectedRunPage.tsx) 按来源选择真实任务、有限观察、诊断或旧记录视图 | 已能查看对应真实记录；普通任务视图主要只读，创建/采集要转去研究页 |
| `/mission-report` | 同一个 SelectedRunPage 分发至报告；含事件前缀、原图、工件及证据核验快照 | 是有效资产；暂无通用多实验对比、统一成果导出和完整用户解释层 |
| `/research` | [ResearchRuntimePage](../../uav_frontend_workspace/frontend_app/src/pages/ResearchRuntimePage.tsx) 建任务、采集、感知、几何与环境诊断、有限观察创建、起降工具、事件 | 研发工作台；不宜原样作为所有用户的主要起点 |
| `/fpv` | [FpvLabPage](../../uav_frontend_workspace/frontend_app/src/pages/FpvLabPage.tsx) 独立壳、参数、合成实验、轨迹导入、回放、对比和导出 | 有完整独立实验流程，是通用实验 UX 的可借鉴部分；不是图像门框定位或已跑通竞速仿真 |
| `/legacy-demo` | [LegacyDemoShell](../../uav_frontend_workspace/frontend_app/src/components/layout/LegacyDemoShell.tsx)；默认跳 control | 旧导航演示隔离入口；研究运行模式有旧动作保护 |
| `/legacy-demo/control` | [MissionControlPage](../../uav_frontend_workspace/frontend_app/src/pages/MissionControlPage.tsx) 与旧 missionStore/bridge | 混合历史记录与展示设计，按标签解释；不可等同新主线任务 |
| `/legacy-demo/report` | [MissionReportPage](../../uav_frontend_workspace/frontend_app/src/pages/MissionReportPage.tsx) 和旧报告组件 | 历史示例、演示和旧结果复盘，不能混入新方法实测 |
| 人审核图 HTML | 原运行目录 `research/semantic_review_20261106/workspace_v2/index.html` 等 | 独立数据开发工具，不是新平台的通用业务页；资源没有全部随源码上传 |

当前路由没有明确的应用级 `errorElement` 或 404 产品页声明。路由意外错误和不存在的深链接，后续应有恢复到实验/运行列表的可理解入口；不应仅露出框架错误页。

顶栏只提供“任务总控 / 任务报告 / 研究运行”。“当前运行”选择器同时包含有限观察、普通任务、诊断、已核实旧导航、未核实旧展示和设计示例。它保住了来源边界，但随着任务量和后端增多，会变成很长的混合记录菜单，无法代替有搜索、筛选、说明和可运行性状态的实验目录。

品牌当前仍显示 “AUTMS 巡检工作台”，没有全面统一为已确认的“鸿雁智航智能无人机任务仿真平台”。正式品牌替换应覆盖顶栏、窗口标题、空状态、导出报告和安装包，同时保留 AUTMS 工程标识，不修改历史工件中的真实名称。

## 4. 已有前端机制：接手后要保留什么

### 4.1 运行身份与状态管理已经存在

- [RunSelectionProvider](../../uav_frontend_workspace/frontend_app/src/hooks/RunSelectionProvider.tsx) 使用 Context、URL 查询参数、localStorage 与异步请求状态。
- [runProjection](../../uav_frontend_workspace/frontend_app/src/services/runProjection.ts) 严格解析来源与 ID，拒绝跨来源、重复、空值和非法身份；URL 优先于本机保存选择。
- 页面共享同一 `RunRef`，再投影为 [MissionRunViewModel](../../uav_frontend_workspace/frontend_app/src/types/runView.ts)，没有因为换页就启动新任务。
- 普通服务列表约每 3 秒读取；实时所选记录约每 2 秒读取，事件按游标去重合并；`replay` 读取固定前缀，除重试/显式刷新外不持续轮询。
- 断连保留最后确认记录并标注状态；身份错误不会静默改选“相近”或“最新”任务。
- AbortController、选择身份 key 和 ref 在部分请求中隔离迟到响应，不能在拆组件时删掉这些保护。

因此，问题不是增加一个全局 Zustand 就会解决。真正要统一的是运行目录、服务器状态缓存、页面临时状态和动作生命周期的边界。

当前 React Query 已安装并通过 [AppProviders](../../uav_frontend_workspace/frontend_app/src/app/AppProviders.tsx) 提供，但真实主线主要使用手写轮询；旧 `useMissionDeck` 才使用 Query。旧 [missionStore](../../uav_frontend_workspace/frontend_app/src/stores/missionStore.ts) 是另一套 Zustand 状态，主线真实运行壳特意不挂载它。FPV 又有自己的局部状态、轮询和 localStorage。

### 4.2 已有组件与真实性约束值得保留

- [RuntimeMissionControl](../../uav_frontend_workspace/frontend_app/src/components/runtime/RuntimeMissionControl.tsx) 以任务条件、真实观测和当前状态组织三栏。
- [RuntimeMissionReport](../../uav_frontend_workspace/frontend_app/src/components/runtime/RuntimeMissionReport.tsx) 关联事件前缀与对应原图；明确最终结果来自整次运行，不让拖动事件改写历史结论。
- [TaskEvidenceVerificationPanel](../../uav_frontend_workspace/frontend_app/src/components/runtime/TaskEvidenceVerificationPanel.tsx) 支持独立核验快照、请求幂等、来源检查及详情。
- [RuntimeEvidence](../../uav_frontend_workspace/frontend_app/src/components/runtime/RuntimeEvidence.tsx) 根据观测与分析身份及哈希匹配，提供原图、详情和放大；不把不匹配分析强行叠到当前帧。
- [ObservationTaskView](../../uav_frontend_workspace/frontend_app/src/components/runtime/ObservationTaskView.tsx) 分开保存契约、明确启动、中止与结束核对；运动、采集、控制释放、语义分别结算。
- [DialogSurface](../../uav_frontend_workspace/frontend_app/src/components/ui/DialogSurface.tsx) 使用原生 `dialog.showModal()`、Escape、背景隔离、滚动锁、焦点恢复，且考虑减少动效与快速重开。
- [FeedbackButton](../../uav_frontend_workspace/frontend_app/src/components/ui/FeedbackButton.tsx)、骨架、空态、错误态、详情抽屉等已有复用基础。

这些不是需要“全部推倒重来”的部分。重构应先建立身份与投影测试，再改变页面组合。

## 5. 未满足需求和真实业务断点

### P0：新用户不能独立完成从安装到首次有效实验

现有入口仍依赖 Windows 启动脚本、指定 Conda/Python、独立感知进程和外置场景。页面没有完整统一环境检查与资源安装流程。用户看到“未连接”后，常需知道该启动哪套脚本、哪个工作目录、哪种模式和哪个解释器。

改进：实验配置页用可理解的检查项列出缺失资源、服务身份和可修复动作。软件端统一管理启动、可控停止及日志；模型与场景按需配置。界面应先发现实际能力，再显示可运行实验，不把所有未来模块画成已可点击的功能卡片。

### P1：任务“总控”与真正操作的位置不一致

普通任务的总控主要只读，启动、暂停、采集、感知操作放在 `/research`；有限观察任务却可在自己的总控视图中实际启动和中止。相同“总控”名称承担不同操作习惯。

改进：统一运行页的主要操作区和动作语义，由任务类型声明能力与限制。研发诊断从普通操作路径退出。用户不必在三个顶级页之间寻找本次实验的主按钮；原深链接继续兼容。

### P1：手输准入资料把研发协议变成产品表单

[ObservationTaskForm](../../uav_frontend_workspace/frontend_app/src/components/runtime/ObservationTaskForm.tsx) 要用户输入 `profileId`、64 位 SHA-256 和执行器实例 ID，且技术详情默认展开。这是当前有限观察链中最明确的使用障碍之一。

改进：后端提供可核查的当前审核资料发现/选择能力，前端展示名称、适用场景、有效性、来源和阻塞原因，内部绑定精确身份。实现时仍须原样保留新鲜性与实例检查，不能为了省表单自动套用旧资料或把这几个字段写死。该问题需要前后端共同改，不是给输入框换样式。

`no_landing` 可保存但当前不能启动的分支适合高级需求记录；普通用户应先看到当前可运行的结束方式和明确限制，避免保存后才发现必然阻塞。

### P1：研究页混合了太多不同责任

同页包括任务文本/解析器/预算、历史任务选择、运行操作、路径检查、410 行组件支撑的几何整理、相机采集、环境身份、接地证据、独立起降和原始事件。这些来自研发阶段的需要，但会让用户误判“做一次巡检必须先逐项操作这些面板”。

改进：任务配置与运行监控作为主工作流；环境/控制维护归资源与服务管理；几何/标定/模型单步诊断归高级工具；原始事件归详情与排障。保留必要的运行阻塞摘要，并给出直达对应工具的链接。

### P1：任务完成缺项仍偏通用提示，缺少任务特定的决策解释

当前普通总控根据五项结果状态显示“经校准的目标身份与可见性核验”等通用缺口。用户尚不能看到完整的“本条语言要求拆成哪些条件、哪一帧支持哪一项、缺项如何改变下一观察动作”。

改进：在可信生产链建立后，展示任务条件清单、证据缩略图、缺项及下一步建议。例如施工路口的汇合核心/斑马线/路缘三项各有状态和原图依据；动作建议显示合法候选、简短理由和动作后实测效果。前端只呈现真实输出，不预填模型信心、收益曲线或已经自主执行的动画。

P2.1B 人审工具与 P2.1C 离线诊断属于数据/研究进展，不能由其存在推出在线语义核验已可信。最新工件与验收状态由主线交接核实。

### P1：没有承接多原生实验的统一产品骨架

现有 `RunRef` 是六种来源的封闭联合：runtime、observation_task、diagnostic、legacy_verified、legacy_unverified、design_example。FPV 不在其中，未来 G&CNet、Bee-Nav、VisFly/CRL 也不在其中；当前配置、感知后端和算法模板多为固定集合。

改进：引入实验描述、后端能力、运行生命周期和类型化结果适配，继续保留任务专用指标及实际来源。统一目录/配置/运行/报告，不要求共同飞行、共同物理引擎或一张通用排行榜。

### P2：能力边界文字重复、技术词多，认知负担超过行动提示

历史截图显示长技术门槛列表和多个“未知/待核查”段落，当前源码也在控制、研究、报告、详情中重复限制说明。它们维护真实性有价值，但主页面应回答“当前能做什么、为什么停住、下一步是什么”。

改进：顶层一次说明实验能力，主要阻塞集中显示；完整协议和原始字段进入详情。未知结果继续真实保留，不通过缩短文字将未知美化为成功。

### P2：历史、演示和设计样例仍占普通运行选择器

已有来源标签，边界相对严谨，但用户进入后可能先看到并非自己实验的设计示例。改进为普通运行列表默认只显示真实实验；历史/未核实/设计样例放有明确说明的独立分组或高级入口，保留旧链接。

## 6. 代码耦合与技术债：具体到哪里

以下规模是本轮源码计数，不是按行数直接判定质量：

| 位置 | 当前规模/结构 | 处理建议 |
| --- | --- | --- |
| [index.css](../../uav_frontend_workspace/frontend_app/src/index.css) | 7426 行，26 处 `!important`，历史界面与全局规则累积 | 高优先级按壳/功能拆分与作用域隔离，保留研究 token；不全局换色试错 |
| [missionStore.ts](../../uav_frontend_workspace/frontend_app/src/stores/missionStore.ts) | 1656 行，旧演示多类型状态与动作集中 | 先封装为 legacy，不让新原生实验继续接入；之后按需要分领域拆分 |
| [demoBridge.ts](../../uav_frontend_workspace/frontend_app/src/services/demoBridge.ts)、localDemoBridge、phaseThreeBridge、phaseThreeLocalBridge、rlDemoBridge | 分别约 566、500、442、612、640 行，多套相近适配 | 区分传输、领域投影、文件解析和动作；保留固定回归，逐步抽公共部分 |
| [BFF 目录](../../uav_frontend_workspace/frontend_app/bff) | demo/phaseThree/RL 插件分别约 959/1155/1114 行 | 独立服务化与桌面进程管理是结构性欠缺；不能把 Vite dev server 直接视为成熟桌面后端 |
| [ResearchRuntimePage](../../uav_frontend_workspace/frontend_app/src/pages/ResearchRuntimePage.tsx) | 274 行但职责很多；大量紧凑 JSX | 按用户任务与高级工具拆，行数不是唯一标准 |
| [GeometrySurveyPanel](../../uav_frontend_workspace/frontend_app/src/components/runtime/GeometrySurveyPanel.tsx) | 410 行，研究协议与审核交互密集 | 抽取类型/校验、请求 hook、摘要和研发详情；保持原记录规则 |
| [RunSelectionProvider](../../uav_frontend_workspace/frontend_app/src/hooks/RunSelectionProvider.tsx) | 184 行，列表与当前运行分别轮询，多份相关状态 | 按服务资源与所选运行拆 hook；统一订阅/缓存，保留身份与取消逻辑 |
| [FpvLabPage](../../uav_frontend_workspace/frontend_app/src/pages/FpvLabPage.tsx) | 304 行，配置、轮询、导入、图表、回放及比较同文件 | 拆成实验配置、列表、可视化、指标与控制组件；保留抽样和时间关联逻辑 |
| [runView.ts](../../uav_frontend_workspace/frontend_app/src/types/runView.ts) | 245 行，部分状态/工件用开放字段，`actualRoute: never[]` | 给新增后端建立明确契约；航迹必须先有可核对的机体遥测来源再启用 |

Vite 配置在同一个开发服务器中挂多套 `configureServer` 插件，FPV 单独代理 8790；`preview` 仅声明 FPV 代理。`npm run build` 证明静态前端可构建，不证明打包后所有 runtime/A*/RL 接口自动存在。Electron 只包装 dist 无法完成当前平台服务链。建议将这些 API、进程和资源管理抽为可独立启动的本地 BFF/管理服务，Vite 仅保留开发代理；桌面主进程负责启动、身份核对、退出与日志，不把开发服务器当生产运行时。

`package.json` 的 build 会先运行 `prepare:demo`，生成 [localDemoSnapshot.ts](../../uav_frontend_workspace/frontend_app/src/generated/localDemoSnapshot.ts)。没有原运行日志时生成的演示内容会不同。接手者不得将这个生成数据的变化当作新算法运行，也不要让普通安装用户为编译主前端读取历史 A*/RL 日志。

## 7. 视觉风格、设计系统与组件策略

### 已确认、继续使用的方向

[DESIGN.md](../../DESIGN.md) 已确定深石墨、克制蓝色、实色表面、细分隔线、约 12px 面板圆角、系统 UI 字体和以观测为主舞台的专业工作台。主文本约 14px，窄屏表单 16px；不要擅自改成玻璃、霓虹、渐变大标题或大面积营销式数字卡片。

现有 [researchTheme.css](../../uav_frontend_workspace/frontend_app/src/styles/researchTheme.css) 提供 `--ui-bg/surface/border/control-border/text/muted/accent/focus/warning/danger/success`，且与旧演示样式隔离。这是现有可复用基础。

### 推荐的具体规范

1. 建立有明确范围的应用级 tokens：颜色、字号、行高、间距、圆角、控制高度与动效；FPV 的 `--fpv-*` 映射公共 token，保留实验特定绘图颜色。
2. 保留并扩展现有 Button、Field、Dialog/Drawer、ImageLightbox、StatusLabel，新增统一的 EmptyState、ErrorState、ServiceCheck、RunHeader、EvidenceItem 和 MetricValue；组件 API 区分未知、无数据、失败与不适用。
3. 主页面只突出一个当前主要行动；危险/中止与开始在位置和语义上分开，禁用操作提供可理解原因，避免单靠灰色与 hover 才知道为什么。
4. 采用语义化 HTML、可见标签和稳定 DOM 顺序；状态有文字与图标，不仅依赖红绿。数值显示单位、来源和缺失情况，不把缺失当 0。
5. 错误优先展示“发生什么、是否已执行、如何核对/重试”，完整错误码与原始响应进入详情。网络失败后不要自动重发飞行动作。
6. 保留原生对话框机制。若未来引入 Radix 等底层组件，只解决被证明的语义/行为缺口，先做兼容验证；当前不需要以整体替换 UI 库作为重构起点。
7. 桌面软件先保证任务工作台的高信息效率；窄屏可读与键盘可操作仍是要求，但不把手机实时操控作为未经确认的产品目标。

## 8. 可访问性与响应式具体缺口

主线已有跳转主要内容链接、可见 focus、44px 按钮/summary、label 与输入关联、dialog、断连状态提示及 reduced-motion。窄屏在约 1180px/760px 处切换主线三栏，顶栏也会换行。不能声称完全没有响应式。

仍需处理或实测：

- FPV CSS 中通用按钮与输入最低 40px、重置按钮 30px、部分链接 36px，与研究页 44px 规范不同。触控目标是否依靠外部容器扩大需浏览器核对；建议统一至少 44px 可点区域。
- FPV 误差图用 `svg onClick` 跳转时间，SVG 为 `role=img`，该快捷交互没有自身键盘机制；原生时间滑条可作替代，但应明确提示并确保能完成同样操作。
- 跨页换路由的标题/焦点与成功/错误通告需做键盘全流程验证。已有 `aria-live/status/alert` 不自动证明通告顺序理想。
- 原始事件与 JSON、长 ID、技术表格在 320/390px 宽和 200% 缩放下仍需检查可读性；不能只测没有水平溢出。
- 需要检查表单校验失败是否定位到具体字段、是否保留输入，禁用按钮原因是否可达，以及文件导入错误是否能纠正。
- 当前主要为暗色固定世界。可评估 Windows 高对比度和 `forced-colors`；明暗主题切换尚非用户明确前置，不为主题切换推迟业务闭环。

后续验收至少覆盖 1440×900、1280×720、390×844，以及键盘、200% 缩放和 reduced-motion；物理触控与屏幕阅读器未测就明确未测。

## 9. 性能、请求与加载的具体优化

### 已有优化

- FPV、研究页和旧演示使用路由懒加载；不能笼统说整站没有分包。
- FPV 图表对大样本采用保留端点/缺测边界的抽样，误差曲线保留局部极值；几何和曲线有 useMemo。
- 主线事件按游标增量请求，HTTP 取消在组件清理时执行；查看页面不启动任务或模型。

### 需要改进与验证

1. 全局元数据轮询即使看历史也继续请求 health、missions、perception、executor、legacy，选中运行另读 health。可按页面可见性、当前后端与活动状态降频/合并；无需预先改成 WebSocket。
2. FPV 活跃时约 1.2 秒、空闲约 8 秒刷新，回放每 100ms 更新游标。长列表/长样本时要测请求量和渲染，不凭 useMemo 就宣布无性能问题。
3. 未见主线事件列表的虚拟化或明确分页上限；累积数组和整页 rerender 在长任务中可能变贵。先录制 profile，再选择分页、虚拟列表或详情按需读取。
4. [main.tsx](../../uav_frontend_workspace/frontend_app/src/main.tsx) 全局导入 Manrope 与 Space Grotesk 多字重字体，但研究页使用系统字体。可把旧演示字体移到对应懒加载壳，减少无用字体交付。
5. 构建中存在约 2.77MB 城市 PNG，源于旧地图资产。需要按实际路由与网络请求判断是否进入首屏；不要只看 dist 总量就断言首屏慢。确认后再转换、分辨率适配或延迟加载。
6. 原图是证据，不能为缩略图展示而覆盖或有损修改原始工件。可生成显示缩略图，点击再加载原图，并保留来源/哈希。
7. 当前 React Query 全局 `staleTime/gcTime=Infinity` 是旧 deck 使用背景；给真实实验请求接入 Query 时必须按资源设策略，不直接继承无限保鲜或把状态全塞进一个对象。
8. Electron 性能需实测初始内存、启动时长、后台进程和窗口关闭后的服务生命周期；网页 build 通过不能代替这些验收。
9. `runtimeRequest` 使用 fetch 和调用方 AbortSignal，没有统一的请求期限；挂住的读取可能让依赖该请求的轮询长期等候。按读取/模型/动作设置期限，读可退避重试，写动作超时进入“结果待核对”，不能自动重发。TypeScript 的 `as T` 也不是响应校验，保留现有关键身份校验，并逐步集中补齐运行边界的结构验证。

## 10. 已确认的新信息架构与建议页面合同

用户已接受的工作流是：**实验目录 → 配置与环境检查 → 运行监控 → 结果与对比**，另设资源管理与高级工具。

| 页面/区域 | 用户要完成的事 | 应展示 | 不该占主位置 |
| --- | --- | --- | --- |
| 实验目录 | 理解并选择一个可运行实验 | 实验目标、输入/输出、算法/原生后端、资源要求、完成度与可用状态 | 研发阶段编号、假成功率、所有旧样例的混合下拉框 |
| 配置与检查 | 配好任务并知道能否开始 | 场景、模型、自然语言/模板、可调参数、资源与服务检查、预计操作边界 | 手填哈希、PID、API 原始 JSON |
| 运行监控 | 知道当前进展并控制本次运行 | 任务条件、实际观测、当前步骤、下一动作摘要、停止/中止及异常 | 环境标定全表、跨任务无关诊断 |
| 结果与对比 | 判断是否完成及为何失败 | 分项结果、证据、事件/轨迹、恢复效果、适用指标、相同条件对照和导出 | 不可比实验的合并排名、没有数据来源的指标卡 |
| 资源管理 | 管理本地模型/场景/解释器/服务 | 实际安装位置、版本、依赖、可用性、日志与可控停止 | 秘钥明文、未经核对的自动升级 |
| 高级工具 | 开发、标定与排障 | 语义数据审核、感知单步、几何、接地/环境核查、原始工件、历史示例 | 用途不明的装饰性研究面板 |

建议新路由可采用 `/experiments`、`/experiments/:experimentId/configure`、`/runs/:runId`、`/runs/:runId/report`、`/resources`、`/advanced`；这些路径是本篇实施建议，不是已存在路由。旧三页查询参数兼容映射必须保留精确来源，不能只靠新 URL 中一个通用 runId 猜任务。

原生专项可以打开作者原生可视化窗口，平台共用配置、状态与报告。第一版不强求每个渲染器嵌进网页，也不要求所有后端都有同一种视频流或控制按钮。

## 11. 建议模块边界与开发隔离

未来可按领域逐步组织，以下目录为建议而非现状：

```text
src/
  app/                  应用壳、路由、服务提供器
  components/ui/        已有通用组件，逐步补齐
  features/
    experiments/        实验目录与配置表单
    runs/               通用运行壳和生命周期展示
    evidence/           任务条件、图像、工件、核验
    resources/          环境、模型、场景及服务管理
    research-tools/     高级诊断与审核入口
    legacy/             旧演示封装与兼容入口
  platform/
    contracts/          稳定的实验/运行/工件接口
    adapters/           主线、FPV及原生专项的类型化适配
```

服务器资源状态、URL 所选身份和页面临时输入分别归属；一般不把 React Query 的服务器缓存再复制一份进 Zustand。对于动作，使用显式 pending/receipt/status/reconcile 状态及持久请求 ID；不能把 HTTP 200 直接变成任务成功。

给其他智能体分工时：页面/组件智能体不得绕过 BFF 直接飞行；数据契约智能体负责类型和投影；BFF/桌面智能体负责服务与资源；算法智能体提供真实条件、候选与动作结果。一次集成只接一种新来源，并有来源隔离与结果适用性测试。

不得顺手修改原 `E:\AUTMS` 的运行数据库、旧验收快照、控制锁、真实标签和大模型配置；也不要从新工作区启动一套服务接管同一个旧 AirSim。源码改动在新 Git 仓库开发，演示环境切换是单独工作包。

## 12. 渐进重构路线和每步验收

| 次序 | 工作包 | 交付与验收 |
| --- | --- | --- |
| UI-0 | 固定现状、来源与品牌 | 路由/能力清单、真实/历史/设计样例清楚、已确认品牌统一；原身份测试继续通过 |
| UI-1 | 实验目录与统一配置入口 | 一个实际主线实验和一个独立实验可选择；缺依赖有具体原因；未实现模块不能伪装可运行 |
| UI-2 | 运行页与高级工具分离 | 普通用户无需进入原始诊断即可完成支持的实验；禁用原因、请求回执和中止状态清楚 |
| UI-3 | 运行/后端适配与资源管理 | 保留现有 RunRef 兼容；接一项原生后端，能检查、启动、取消、查看日志和报告，错误可恢复 |
| UI-4 | 主线 AI 观察决策展示 | 可信生产链提供真实条件、缺项与候选动作；对比规则/模型；未知和失败继续真实保留 |
| UI-5 | CSS/缓存与交互精修 | 隔离旧全局样式、统一 token 与控制、测长事件量/窄屏/键盘；不改变原始结果语义 |
| UI-6 | Windows 安装与完整流程 | 安装→配置资源→启动→实验→报告→退出服务按支持范围完整通过；网页构建不代替安装验收 |

这些 UI 工作与 P2.1 数据、P2.2 可信生产和后续动作递进有依赖。可先做目录/配置/高级工具分离，但 AI 决策、连续航迹或算法收益界面必须等真实输出。

## 13. 需要保留的测试与新增验收用例

现有 [package.json](../../uav_frontend_workspace/frontend_app/package.json) 的 `test:p0` 覆盖运行身份/投影、旧只读模型、相机失败、路径/几何/相机投影、独立运行 API、有限观察和任务核验。重构中尤其保留：

- [test-run-projection.mjs](../../uav_frontend_workspace/frontend_app/scripts/test-run-projection.mjs)：跨页身份、来源隔离、迟到分析、未知结果与无虚构航迹。
- [test-observation-tasks.mjs](../../uav_frontend_workspace/frontend_app/scripts/test-observation-tasks.mjs)：有限观察身份、契约、请求与结果语义。
- [test-task-verification.mjs](../../uav_frontend_workspace/frontend_app/scripts/test-task-verification.mjs)：快照边界、事件归属和重试身份。

后续增加以用户结果为中心的浏览器验收，而不是给每个 JSX 写镜像测试：

1. 空安装/缺模型/错工作目录时，用户能找到缺项与下一步。
2. 首次建实验、保存、检查、开始、观察结果的路径不要求手输内部哈希。
3. 切任务/页面、刷新、返回、浏览器关闭重开时不串数据、不重复动作。
4. 网络返回丢失、中途断连、模型超时、服务重启和过期结果时，保留输入与最后确认状态，核对后才继续。
5. 每种来源都有适用结果与失败说明；真实实验、历史、设计示例不能混算。
6. 当前目标条件与选定原图相符，缺失、未确认、违反和不适用均能解释。
7. 同条件比较保留配置/随机种子/模型版本，指标不可比时直接说明。
8. 键盘能完成配置、错误纠正、弹窗开闭、回放定位及结束操作；窄屏与放大可读。
9. 原生窗口、平台窗口和后台进程的关闭/取消行为明确；回放不会启动仿真，重跑不会覆盖旧 run。

## 14. 给接手者的直接嘱托

不要通过更漂亮的假任务、假航迹、假置信度或已经规划但尚未连接的按钮，掩盖后端尚缺的能力。可以完整展示研究构想和接口，但必须区分可运行、部分验证和计划。

不要继续把所有新功能追加到 ResearchRuntimePage、missionStore 或 7426 行全局 CSS。也不要因为这些技术债就重写所有已验证代码。以明确用户流程切出一条可运行的垂直工作线，并用现有身份/工件约束守住真实性。

下一位前端智能体开始时应先读本篇、DESIGN、PROJECT_PLAN、真实源码和当前服务身份；第一轮交付应是可实际使用的实验入口与操作流，再做统一风格和性能。凡涉及新动作与飞行准入，转交对应执行工作包验证，前端不能代替它授权。

本篇未修改 UI，因此没有执行 UI 修改后的 detector/构建迭代；本次 detector 是上述限定源码审计，返回空数组。后续真正改动界面时，以一次桌面/窄屏批量检查、修复后一次确认的方式验收，并明确剩余未测范围。
