import type {
  FactItem,
  MissionEvent,
  MissionReportMetric,
  MissionScenario,
} from '@/types/mission'

interface JudgeSummaryFact {
  label: string
  value: string
}

interface JudgeSummaryModel {
  statusLabel: string
  title: string
  summary: string
  facts: JudgeSummaryFact[]
  highlights: string[]
  taskResults: JudgeTaskResultModel[]
}

interface JudgeInsightModel {
  facts: FactItem[]
  narrative: string
  recommendation: string
}

interface JudgeHeroModel {
  eyebrow: string
  summary: string
  statusLabel: string
  currentTaskTitle: string
}

interface JudgeTaskResultModel {
  id: string
  orderLabel: string
  title: string
  statusLabel: string
  summary: string
}

export interface JudgeReportViewModel {
  hero: JudgeHeroModel
  summary: JudgeSummaryModel
  metrics: MissionReportMetric[]
  insight: JudgeInsightModel
  events: MissionEvent[]
}

const engineeringPattern =
  /(mock|adapter|bridge|fallback|emulator|phase|\/api\/|poi\s*catalog|catalog|local|eval|results\.npy|traj_eval|planned_path|trajectory|ue4|pyqt|websocket|ws\/|source path|已接入|预留|规划中|formal poi|更新时间|航高度带|成功率|崩溃率|超时率|本地代理|本地模拟|接口|调试|命令行|脚本)/i

const hiddenMetricPattern =
  /(success rate|crash rate|成功率|崩溃率|超时率|航高度带|poi 数量|卡片数量|adapter|bridge|catalog|来源|更新时间|phase|接口|调试|脚本)/i

const eventTitleMap: Array<[RegExp, string]> = [
  [/ground_ready/i, '起飞准备完成'],
  [/takeoff/i, '起飞阶段推进'],
  [/climb_to_cruise/i, '爬升至巡航高度'],
  [/rl_cruise/i, '自主巡航执行中'],
  [/goal_reached/i, '主体任务已到达目标'],
  [/scripted_landing/i, '收尾阶段状态已记录'],
  [/route_locked/i, '任务路径已确认'],
  [/监测|monitoring/i, '执行监测进行中'],
  [/showcase/i, '展示链路已启动'],
  [/mission report/i, '结果整理中'],
  [/poi/i, '任务目标已确认'],
]

function formatSeconds(value: number) {
  return `${value.toFixed(1)}s`
}

function flatTrend(value: number) {
  return Array.from({ length: 5 }, () => value)
}

function getCurrentTaskTitle(scenario: MissionScenario) {
  const lastTaskResult = scenario.report.taskResults?.[scenario.report.taskResults.length - 1]

  return (
    scenario.parsedMission.tasks.find((task) => task.status === 'active')?.title ??
    scenario.report.queueProgress?.currentTaskTitle ??
    lastTaskResult?.title ??
    scenario.parsedMission.tasks[0]?.title ??
    scenario.parsedMission.intent
  )
}

function getStatusLabel(scenario: MissionScenario) {
  if (scenario.id === 'rl') {
    return scenario.report.success ? '主体任务完成' : '增强演示回放'
  }

  const totalTasks = Math.max(scenario.parsedMission.tasks.length, 1)
  if (
    scenario.id === 'astar' &&
    scenario.report.failedTargets > 0 &&
    scenario.report.completedTargets + scenario.report.failedTargets >= totalTasks
  ) {
    return '部分任务未完成'
  }

  return scenario.report.success ? '任务完成' : '结果回放'
}

function sanitizePresentationText(value: string, fallbackText: string) {
  const normalized = value.replace(/\s+/g, ' ').trim()

  if (!normalized || engineeringPattern.test(normalized)) {
    return fallbackText
  }

  return normalized
}

function findMetric(scenario: MissionScenario, patterns: RegExp[]) {
  return scenario.report.metrics.find((metric) =>
    patterns.some((pattern) => pattern.test(metric.label)),
  )
}

function getFallbackSummary(scenario: MissionScenario, currentTaskTitle: string) {
  const fallbackMap: Record<
    MissionScenario['id'],
    {
      heroSummary: string
      executiveSummary: string
      llmSummary: string
      recommendation: string
      highlights: string[]
    }
  > = {
    astar: {
      heroSummary: `系统已完成 ${currentTaskTitle} 的结果汇总，报告聚焦任务完成情况、路径表现与执行结论。`,
      executiveSummary: '本次任务以稳定路径规划为主线，形成从任务理解、顺序编排到结果汇总的闭环记录。',
      llmSummary:
        '当前任务按照既定顺序完成主要巡检目标，执行节奏清晰，路径表现稳定，可作为本轮城市巡检任务的综合结论。',
      recommendation: '后续可结合任务顺序、路径长度与安全余量，说明系统在多目标巡检中的稳定执行能力。',
      highlights: [
        '任务理解、顺序编排、路径执行与结果汇总已形成闭环记录。',
        '关键路径结果清晰，可支撑地图回放与任务复盘。',
        '报告重点呈现目标完成情况、路径表现与系统结论。',
      ],
    },
    rl: {
      heroSummary: `系统已整理 ${currentTaskTitle} 的增强演示结果，报告重点展示实时响应、目标接近与阶段结论。`,
      executiveSummary:
        '本次 RL Live 作为智能增强演示链，围绕短路线展示动态避障、实时响应与目标接近能力。',
      llmSummary: scenario.report.success
        ? '当前结果表明 RL 增强演示已完成主体任务，系统已保留收尾阶段状态与关键轨迹结果，可用于说明智能执行能力。'
        : '当前结果表明 RL 增强演示已经完成实时阶段记录，系统保留了当前轨迹、阶段状态与关键指标，适合用作对比与增强说明。',
      recommendation:
        '后续可将智能增强链作为对比说明，突出实时响应和动态避障能力，并与稳定主链形成互补。',
      highlights: [
        'RL Live 当前用于展示短路线下的智能执行能力。',
        '主体任务结果、阶段推进与轨迹状态已可回放。',
        '适合与 A* 主链形成稳定闭环与智能增强的对比叙事。',
      ],
    },
    simpleavoid: {
      heroSummary: `系统已汇总 ${currentTaskTitle} 的结果摘要，页面用于快速展示避障表现与任务结论。`,
      executiveSummary: '本次任务聚焦轻量避障展示，重点呈现任务结果、稳定性与简洁结论。',
      llmSummary:
        '当前结果适合作为补充展示页，用于辅助说明避障场景下的任务完成表现和系统响应能力。',
      recommendation: '可将这部分作为补充案例，重点呈现避障表现、路径变化和结果摘要。',
      highlights: [
        '展示定位清晰，不喧宾夺主。',
        '结果摘要简洁，便于快速讲解。',
        '适合作为城市主展示之外的补充案例。',
      ],
    },
    hybrid: {
      heroSummary: `系统已整理 ${currentTaskTitle} 的展示摘要，用于统一查看任务说明、结果框架与后续方向。`,
      executiveSummary: '本页用于呈现融合策略的展示框架，重点说明任务目标、结果结构与整体方向。',
      llmSummary:
        '当前页面主要承担能力展望与结果框架说明，适合作为未来整合方向的讲解入口。',
      recommendation: '可将该模式作为融合策略的展望入口，说明后续多策略协同的演进方向。',
      highlights: [
        '用于承接未来融合能力讲解。',
        '聚焦结果框架与整体方向。',
        '适合作为展示链路中的能力展望页面。',
      ],
    },
  }

  return fallbackMap[scenario.id]
}

function getSummaryContent(scenario: MissionScenario, currentTaskTitle: string) {
  const fallback = getFallbackSummary(scenario, currentTaskTitle)
  const aiSummary = scenario.report.aiSummary

  if (!aiSummary) {
    return fallback
  }

  const sanitizedHighlights = aiSummary.highlights
    .map((highlight) => sanitizePresentationText(highlight, ''))
    .filter(Boolean)
    .slice(0, 3)

  return {
    heroSummary: sanitizePresentationText(aiSummary.heroSummary, fallback.heroSummary),
    executiveSummary: sanitizePresentationText(
      aiSummary.executiveSummary,
      fallback.executiveSummary,
    ),
    llmSummary: sanitizePresentationText(aiSummary.llmSummary, fallback.llmSummary),
    recommendation: sanitizePresentationText(
      aiSummary.recommendation,
      fallback.recommendation,
    ),
    highlights: sanitizedHighlights.length > 0 ? sanitizedHighlights : fallback.highlights,
  }
}

function createMetric(
  label: string,
  value: string,
  note: string,
  trend: number[],
): MissionReportMetric {
  return { label, value, note, trend }
}

function formatMeters(value: number) {
  return `${value.toFixed(1)}m`
}

function getAstarAggregateResult(scenario: MissionScenario) {
  const taskResults = scenario.report.taskResults ?? []

  if (!taskResults.length) {
    return null
  }

  return {
    durationSec: taskResults.reduce((sum, task) => sum + task.durationSec, 0),
    pathLengthM: taskResults.reduce((sum, task) => sum + task.pathLengthM, 0),
    minObstacleDistanceM: taskResults.reduce(
      (minDistance, task) => Math.min(minDistance, task.minObstacleDistanceM),
      Number.POSITIVE_INFINITY,
    ),
    replans: taskResults.reduce((sum, task) => sum + task.replans, 0),
  }
}

function getJudgeMetrics(scenario: MissionScenario) {
  const totalTargets = Math.max(
    scenario.parsedMission.tasks.length,
    scenario.report.completedTargets + scenario.report.failedTargets,
    1,
  )
  const pathMetric = findMetric(scenario, [/路径长度/, /规划路径长度/, /任务路径/])
  const durationMetric = findMetric(scenario, [/运行耗时/, /最新运行耗时/, /总耗时/, /求解耗时/])
  const safetyMetric = findMetric(scenario, [/最小障碍距离/, /最小障碍间距/, /安全余量/])
  const replanMetric = findMetric(scenario, [/重规划次数/, /路径调整次数/])
  const rewardMetric = findMetric(scenario, [/reward/i, /综合表现/])
  const stepMetric = findMetric(scenario, [/平均成功步数/, /^步数$/, /关键响应步数/])
  const astarAggregate = scenario.id === 'astar' ? getAstarAggregateResult(scenario) : null

  if (scenario.id === 'astar') {
    return [
      createMetric(
        '总耗时',
        astarAggregate ? formatSeconds(astarAggregate.durationSec) : (durationMetric?.value ?? formatSeconds(scenario.report.durationSec)),
        scenario.report.taskResults?.length && scenario.report.taskResults.length > 1 ? '累计任务用时' : '本次任务全程用时',
        durationMetric?.trend ?? flatTrend(astarAggregate?.durationSec ?? scenario.report.durationSec),
      ),
      createMetric(
        '路径长度',
        astarAggregate ? formatMeters(astarAggregate.pathLengthM) : (pathMetric?.value ?? '已生成'),
        scenario.report.taskResults?.length && scenario.report.taskResults.length > 1 ? '累计规划路径' : '本次规划结果',
        pathMetric?.trend ?? flatTrend(astarAggregate?.pathLengthM ?? 0),
      ),
      createMetric(
        '最小障碍距离',
        astarAggregate
          ? formatMeters(Number.isFinite(astarAggregate.minObstacleDistanceM) ? astarAggregate.minObstacleDistanceM : scenario.runtime.nearestObstacleM)
          : (safetyMetric?.value ?? `${scenario.runtime.nearestObstacleM.toFixed(1)}m`),
        scenario.report.taskResults?.length && scenario.report.taskResults.length > 1 ? '全程最小安全余量' : '关键路段安全余量',
        safetyMetric?.trend ?? flatTrend(
          astarAggregate && Number.isFinite(astarAggregate.minObstacleDistanceM)
            ? astarAggregate.minObstacleDistanceM
            : scenario.runtime.nearestObstacleM,
        ),
      ),
      createMetric(
        '路径调整次数',
        astarAggregate ? String(astarAggregate.replans) : (replanMetric?.value ?? '0'),
        '执行过程中的动态修正',
        replanMetric?.trend ?? flatTrend(astarAggregate?.replans ?? 0),
      ),
    ]
  }

  if (scenario.id === 'rl') {
    const statusValue = scenario.report.success ? '主体任务完成' : '轨迹与状态已记录'

    return [
      createMetric(
        '总耗时',
        durationMetric?.value ?? formatSeconds(scenario.report.durationSec),
        '增强演示全程用时',
        durationMetric?.trend ?? flatTrend(scenario.report.durationSec),
      ),
      createMetric(
        '主体任务结果',
        statusValue,
        scenario.report.success ? '目标接近结果已确认' : '当前结果可用于回放说明',
        flatTrend(scenario.report.success ? 1 : 0),
      ),
      createMetric(
        '最小障碍距离',
        safetyMetric?.value ?? `${scenario.runtime.nearestObstacleM.toFixed(1)}m`,
        '实时巡航安全余量',
        safetyMetric?.trend ?? flatTrend(scenario.runtime.nearestObstacleM),
      ),
      createMetric(
        '关键响应步数',
        stepMetric?.value ?? rewardMetric?.value ?? String(totalTargets),
        stepMetric ? '目标推进节奏' : '增强演示结果摘要',
        stepMetric?.trend ?? rewardMetric?.trend ?? flatTrend(totalTargets),
      ),
    ]
  }

  const metrics: MissionReportMetric[] = [
    createMetric(
      '总耗时',
      durationMetric?.value ?? formatSeconds(scenario.report.durationSec),
      '任务全程用时',
      durationMetric?.trend ?? flatTrend(scenario.report.durationSec),
    ),
    createMetric(
      '任务完成度',
      `${scenario.report.completedTargets}/${totalTargets}`,
      '当前完成目标',
      flatTrend(scenario.report.completedTargets),
    ),
  ]

  if (pathMetric && !hiddenMetricPattern.test(pathMetric.label)) {
    metrics.push(createMetric('路径长度', pathMetric.value, '本次规划结果', pathMetric.trend))
  }

  if (safetyMetric && !hiddenMetricPattern.test(safetyMetric.label)) {
    metrics.push(createMetric('安全余量', safetyMetric.value, '关键路段表现', safetyMetric.trend))
  }

  return metrics.slice(0, 4)
}

function humanizeEventTitle(title: string) {
  const normalized = title.trim()

  for (const [pattern, mapped] of eventTitleMap) {
    if (pattern.test(normalized)) {
      return mapped
    }
  }

  return normalized
}

function humanizeEventDetail(detail: string) {
  const normalized = detail.replace(/\s+/g, ' ').trim()

  if (!normalized || engineeringPattern.test(normalized)) {
    return '系统已记录当前阶段结果，并将其纳入任务汇报。'
  }

  return normalized
}

function getJudgeEvents(scenario: MissionScenario) {
  return scenario.events
    .map((event) => ({
      ...event,
      title: humanizeEventTitle(event.title),
      detail: humanizeEventDetail(event.detail),
    }))
    .filter((event) => !engineeringPattern.test(`${event.title} ${event.detail}`))
    .slice(0, 4)
}

function getInsightFacts(
  scenario: MissionScenario,
  currentTaskTitle: string,
): FactItem[] {
  if (scenario.id === 'astar') {
    return [
      { label: '策略', value: scenario.label },
      { label: '定位', value: '稳定主执行链' },
      { label: '当前任务', value: currentTaskTitle },
      { label: '任务状态', value: getStatusLabel(scenario) },
    ]
  }

  if (scenario.id === 'rl') {
    return [
      { label: '策略', value: scenario.label },
      { label: '定位', value: '智能增强演示' },
      { label: '当前任务', value: currentTaskTitle },
      { label: '任务状态', value: getStatusLabel(scenario) },
    ]
  }

  return [
    { label: '策略', value: scenario.label },
    { label: '当前任务', value: currentTaskTitle },
    { label: '任务状态', value: getStatusLabel(scenario) },
    { label: '总耗时', value: formatSeconds(scenario.report.durationSec) },
  ]
}

function getJudgeTaskResults(scenario: MissionScenario): JudgeTaskResultModel[] {
  const taskResults = scenario.report.taskResults ?? []
  const totalTasks = scenario.report.queueProgress?.totalTasks ?? taskResults.length

  return taskResults.map((taskResult, index) => ({
    id: `${taskResult.taskId}-${taskResult.runId}-${index}`,
    orderLabel: `第 ${Math.min(index + 1, totalTasks)}/${Math.max(totalTasks, 1)} 项`,
    title: taskResult.title,
    statusLabel: taskResult.status === 'completed' ? '已完成' : '未完成',
    summary: sanitizePresentationText(
      taskResult.summary,
      taskResult.status === 'completed'
        ? `${taskResult.title} 已顺利完成，并已写入当前任务汇报。`
        : `${taskResult.title} 未完整完成，系统已保留本段轨迹与状态结果。`,
    ),
  }))
}

export function buildJudgeReportViewModel(
  scenario: MissionScenario,
): JudgeReportViewModel {
  const currentTaskTitle = getCurrentTaskTitle(scenario)
  if (scenario.parsedMission.contract && !scenario.report.taskResults?.length && scenario.report.durationSec === 0) {
    const statusLabel = scenario.parsedMission.contract.executionReadiness === 'blocked' ? '任务条件待接通' : '尚无执行结果'
    const summary = '本次任务尚未产生可验证的执行结果，历史演示指标不计入本次任务。'
    return {
      hero: { eyebrow: '任务执行报告', summary, statusLabel, currentTaskTitle },
      summary: { statusLabel, title: scenario.label, summary, facts: [], highlights: [], taskResults: [] },
      metrics: [], insight: { facts: [], narrative: summary, recommendation: '先核对任务条件与执行状态。' },
      events: getJudgeEvents(scenario),
    }
  }
  const summaryContent = getSummaryContent(scenario, currentTaskTitle)

  return {
    hero: {
      eyebrow: '任务执行报告',
      summary: summaryContent.heroSummary,
      statusLabel: getStatusLabel(scenario),
      currentTaskTitle,
    },
    summary: {
      statusLabel: getStatusLabel(scenario),
      title: scenario.label,
      summary: summaryContent.executiveSummary,
      facts:
        scenario.id === 'astar' && scenario.report.queueProgress
          ? [
              { label: '总任务数', value: String(scenario.report.queueProgress.totalTasks) },
              { label: '已完成', value: String(scenario.report.queueProgress.completedTasks) },
              { label: '未完成', value: String(scenario.report.queueProgress.failedTasks) },
              {
                label: '当前进度',
                value: `第 ${Math.min(
                  scenario.report.queueProgress.currentTaskIndex,
                  scenario.report.queueProgress.totalTasks,
                )}/${scenario.report.queueProgress.totalTasks} 项`,
              },
            ]
          : [
              { label: '总耗时', value: formatSeconds(scenario.report.durationSec) },
              { label: '完成目标', value: String(scenario.report.completedTargets) },
              { label: '未完成目标', value: String(scenario.report.failedTargets) },
            ],
      highlights: summaryContent.highlights,
      taskResults: getJudgeTaskResults(scenario),
    },
    metrics: getJudgeMetrics(scenario),
    insight: {
      facts: getInsightFacts(scenario, currentTaskTitle),
      narrative: summaryContent.llmSummary,
      recommendation: summaryContent.recommendation,
    },
    events: getJudgeEvents(scenario),
  }
}
