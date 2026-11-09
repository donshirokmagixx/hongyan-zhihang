import {
  getRlDemoStatus,
  openDemoUe4,
  startRlDemo,
  stopRlDemo,
  subscribeRlDemoStatus,
} from '@/services/demoApi'
import { findFormalPoiById } from '@/services/poiCatalog'
import { assertContractExecutable } from '@/domain/missionContract'
import { recordRuntimeRun } from '@/services/missionAudit'
import type {
  DemoRlResult,
  DemoRlStatusResponse,
} from '@/types/demoExecution'
import type {
  AssistantMessage,
  ControlAction,
  MissionEvent,
  MissionReportMetric,
  MissionScenario,
  RuntimePhase,
  TaskLifecycle,
  WindowSurfaceState,
} from '@/types/mission'
import type { PhaseThreeStreamStatus } from '@/types/phaseThree'

function cloneScenario(scenario: MissionScenario) {
  return structuredClone(scenario)
}

function nowTimeLabel() {
  return new Date().toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatSeconds(value: number) {
  return `${value.toFixed(1)}s`
}

function formatMeters(value: number) {
  return `${value.toFixed(1)}m`
}

function flatTrend(value: number) {
  return Array.from({ length: 5 }, () => value)
}

function upsertEvent(events: MissionEvent[], nextEvent: MissionEvent) {
  const remaining = events.filter((event) => event.id !== nextEvent.id)
  return [nextEvent, ...remaining].slice(0, 6)
}

function upsertAssistantMessage(
  messages: AssistantMessage[],
  nextMessage: AssistantMessage,
) {
  const remaining = messages.filter((message) => message.id !== nextMessage.id)
  return [nextMessage, ...remaining].slice(0, 4)
}

function mapUe4State(state: DemoRlStatusResponse['ue4']['state']): WindowSurfaceState {
  switch (state) {
    case 'launching':
      return 'requested'
    case 'live':
      return 'live'
    case 'error':
      return 'hidden'
    case 'closed':
    default:
      return 'optional'
  }
}

function isRlPrimaryObjectiveComplete(
  state: DemoRlStatusResponse['rl']['state'],
  result: DemoRlResult | null,
) {
  return Boolean(
    result?.success ||
      result?.landingNote ||
      state === 'goal_reached' ||
      state === 'scripted_landing',
  )
}

function isRlWrapUpPending(
  state: DemoRlStatusResponse['rl']['state'],
  result: DemoRlResult | null,
) {
  return isRlPrimaryObjectiveComplete(state, result) && !result?.success
}

function mapRlLifecycle(
  state: DemoRlStatusResponse['rl']['state'],
  result: DemoRlResult | null,
): TaskLifecycle {
  switch (state) {
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
    case 'ground_ready':
    case 'takeoff':
    case 'climb_to_cruise':
      return 'planned'
    case 'rl_cruise':
    case 'goal_reached':
    case 'scripted_landing':
      return 'running'
    case 'completed':
    case 'failed':
      return isRlPrimaryObjectiveComplete(state, result) ? 'completed' : 'failed'
    case 'stopped':
    case 'idle':
    default:
      return 'idle'
  }
}

function mapRlPhase(
  state: DemoRlStatusResponse['rl']['state'],
): RuntimePhase {
  switch (state) {
    case 'ground_ready':
    case 'takeoff':
    case 'climb_to_cruise':
    case 'rl_cruise':
    case 'goal_reached':
    case 'scripted_landing':
      return state
    case 'completed':
      return 'completed'
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
      return 'planned'
    case 'failed':
    case 'stopped':
    case 'idle':
    default:
      return 'planned'
  }
}

function mapRlStreamStatus(
  state: DemoRlStatusResponse['rl']['state'],
): PhaseThreeStreamStatus {
  switch (state) {
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
      return 'connecting'
    case 'ground_ready':
    case 'takeoff':
    case 'climb_to_cruise':
    case 'rl_cruise':
    case 'goal_reached':
    case 'scripted_landing':
      return 'streaming'
    case 'completed':
      return 'completed'
    case 'failed':
    case 'stopped':
      return 'paused'
    case 'idle':
    default:
      return 'idle'
  }
}

function buildRlNote(status: DemoRlStatusResponse) {
  if (status.rl.note.trim()) {
    return status.rl.note.trim()
  }

  if (status.ue4.note.trim()) {
    return status.ue4.note.trim()
  }

  return '系统已同步当前 RL 增强演示状态。'
}

function buildControlActions(
  controls: ControlAction[],
  status: DemoRlStatusResponse,
) {
  const sceneLive = status.ue4.state === 'live'
  const rlState = status.rl.state
  const isRunning =
    rlState === 'starting' ||
    rlState === 'opening_scene' ||
    rlState === 'waiting_rpc' ||
    rlState === 'ground_ready' ||
    rlState === 'takeoff' ||
    rlState === 'climb_to_cruise' ||
    rlState === 'rl_cruise' ||
    rlState === 'goal_reached' ||
    rlState === 'scripted_landing'

  return controls.map((action) => {
    if (action.id === 'rl-open-scene') {
      return {
        ...action,
        label: sceneLive ? '场景已就绪' : '打开场景',
        hint: sceneLive ? '城市场景已可直接配合增强演示' : '启动城市演示环境',
        state: sceneLive ? ('muted' as const) : ('secondary' as const),
      }
    }

    if (action.id === 'rl-start') {
      if (isRunning) {
        return {
          ...action,
          label: '执行中',
          hint: '当前 RL 增强演示正在运行',
          state: 'disabled' as const,
        }
      }

      if (rlState === 'completed') {
        return {
          ...action,
          label: '重新开始',
          hint: '再次执行当前 RL 增强演示',
          state: 'primary' as const,
        }
      }

      if (rlState === 'failed' || rlState === 'stopped') {
        return {
          ...action,
          label: '重新启动',
          hint: '重新执行当前 RL 增强演示',
          state: 'primary' as const,
        }
      }

      return {
        ...action,
        label: '开始任务',
        hint: sceneLive ? '执行当前 RL 增强演示' : '必要时自动打开场景并启动增强演示',
        state: 'primary' as const,
      }
    }

    if (action.id === 'rl-stop') {
      return {
        ...action,
        label: '停止任务',
        hint: isRunning ? '结束当前增强演示' : '当前没有正在执行的任务',
        state: isRunning ? ('secondary' as const) : ('muted' as const),
      }
    }

    if (action.id === 'rl-reset') {
      return {
        ...action,
        hint: isRunning ? '任务执行中暂不可重置' : '恢复当前展示状态',
        state: isRunning ? ('disabled' as const) : ('muted' as const),
      }
    }

    return action
  })
}

function phaseTitle(state: DemoRlStatusResponse['rl']['state']) {
  const titles: Record<DemoRlStatusResponse['rl']['state'], string> = {
    idle: '演示待命',
    starting: 'RL 演示准备中',
    opening_scene: '城市场景启动中',
    waiting_rpc: '任务环境校准中',
    ground_ready: '起飞准备完成',
    takeoff: '起飞阶段推进',
    climb_to_cruise: '爬升至巡航高度',
    rl_cruise: '自主巡航执行中',
    goal_reached: '主体任务已到达目标',
    scripted_landing: '收尾阶段同步中',
    completed: 'RL 增强演示已完成',
    failed: '本次执行未完整结束',
    stopped: 'RL 演示已停止',
  }

  return titles[state]
}

function buildRuntimeEvent(
  status: DemoRlStatusResponse,
  note: string,
): MissionEvent {
  const primaryObjectiveReached = isRlPrimaryObjectiveComplete(
    status.rl.state,
    status.rl.latestResult,
  )

  return {
    id: 'rl-demo-runtime',
    title:
      status.rl.state === 'failed' && primaryObjectiveReached
        ? '主体任务已完成'
        : phaseTitle(status.rl.state),
    detail: note,
    timestamp: nowTimeLabel(),
    severity:
      status.rl.state === 'completed'
        ? 'success'
        : status.rl.state === 'failed' && !primaryObjectiveReached
          ? 'warning'
          : primaryObjectiveReached
            ? 'success'
            : 'info',
    status:
      status.rl.state === 'completed'
        ? 'completed'
        : status.rl.state === 'failed' && !primaryObjectiveReached
          ? 'pending'
          : primaryObjectiveReached
            ? 'completed'
            : 'active',
  }
}

function buildRuntimeMessage(
  status: DemoRlStatusResponse,
  note: string,
): AssistantMessage {
  const primaryObjectiveReached = isRlPrimaryObjectiveComplete(
    status.rl.state,
    status.rl.latestResult,
  )

  return {
    id: 'rl-demo-message',
    role: 'system',
    title:
      status.rl.state === 'completed'
        ? '任务报告已更新'
        : status.rl.state === 'failed' && primaryObjectiveReached
          ? '主体任务结果已记录'
          : status.rl.state === 'failed'
            ? '轨迹与状态已保留'
            : phaseTitle(status.rl.state),
    body: note,
    timestamp: nowTimeLabel(),
    tone:
      status.rl.state === 'completed'
        ? 'highlight'
        : status.rl.state === 'failed' && !primaryObjectiveReached
          ? 'warning'
          : primaryObjectiveReached
            ? 'highlight'
            : 'neutral',
  }
}

function segmentLength(points: MissionScenario['route']['actual']) {
  if (points.length < 2) {
    return 0
  }

  let total = 0
  for (let index = 1; index < points.length; index += 1) {
    const previous = points[index - 1]
    const current = points[index]
    total += Math.hypot(current.x - previous.x, current.y - previous.y)
  }
  return total
}

function buildResultMetrics(
  result: DemoRlResult,
  pathLengthM: number,
  primaryObjectiveReached: boolean,
): MissionReportMetric[] {
  return [
    {
      label: '总耗时',
      value: formatSeconds(result.runtimeSec),
      note: '本次增强演示全程用时',
      trend: flatTrend(Number(result.runtimeSec.toFixed(1))),
    },
    {
      label: '轨迹长度',
      value: formatMeters(pathLengthM),
      note: '本次轨迹结果',
      trend: flatTrend(Number(pathLengthM.toFixed(1))),
    },
    {
      label: '最小障碍距离',
      value: formatMeters(result.minObstacleDistanceM),
      note: '关键路段安全余量',
      trend: flatTrend(Number(result.minObstacleDistanceM.toFixed(1))),
    },
    {
      label: '关键响应步数',
      value: String(result.stepCount),
      note: primaryObjectiveReached ? '主体任务推进节奏' : '当前增强演示结果摘要',
      trend: flatTrend(result.stepCount),
    },
  ]
}

function applyResultOverlay(
  scenario: MissionScenario,
  status: DemoRlStatusResponse,
) {
  const result = status.rl.latestResult

  if (!result) {
    return scenario
  }

  const next = cloneScenario(scenario)
  const goalPoi = status.rl.goalPoiId ? findFormalPoiById(status.rl.goalPoiId) : null
  const currentTaskTitle =
    status.rl.currentTaskTitle ??
    goalPoi?.displayName ??
    next.parsedMission.tasks.find((task) => task.status === 'active')?.title ??
    next.parsedMission.intent
  const actualPath = result.actualPath?.points ?? next.route.actual
  const pathLengthM = segmentLength(actualPath)
  const primaryObjectiveReached = isRlPrimaryObjectiveComplete(status.rl.state, result)
  const wrapUpPending = isRlWrapUpPending(status.rl.state, result)
  const resultLabel = primaryObjectiveReached
    ? wrapUpPending
      ? '主体任务完成，收尾状态已记录'
      : '主体任务完成'
    : '本次执行未完整结束'
  const resultNarrative = primaryObjectiveReached
    ? wrapUpPending
      ? `${currentTaskTitle} 已完成目标接近，系统已记录收尾阶段状态与关键轨迹结果。`
      : `${currentTaskTitle} 已完成真实 RL 增强演示，系统已同步本次任务结果。`
    : `${currentTaskTitle} 本次执行未完整结束，系统已保留当前轨迹、阶段状态与关键指标。`

  next.route = {
    ...next.route,
    planned: result.plannedPath?.points ?? next.route.planned,
    actual: actualPath,
    live: result.livePoint ?? next.route.live,
    start: result.startPoint ?? next.route.start,
    goal: result.goalPoint ?? next.route.goal,
    altitudeBand: Math.round(result.cruiseAltitudeM),
  }

  next.runtime = {
    ...next.runtime,
    status: primaryObjectiveReached ? 'completed' : 'failed',
    executionPhase: 'completed',
    position: result.livePoint ?? next.runtime.position,
    goalDistance: result.finalDistanceToGoalM,
    nearestObstacleM: result.minObstacleDistanceM,
    progress: 1,
    signal: 'adaptive',
    windowState: {
      ...next.runtime.windowState,
      ue4: 'live',
    },
    autoFlowNote: resultNarrative,
  }

  next.historyMetrics = [
    {
      label: '本次执行耗时',
      value: formatSeconds(result.runtimeSec),
      helper: primaryObjectiveReached ? '增强演示结果已同步' : '当前结果已保留',
      trend: flatTrend(Number(result.runtimeSec.toFixed(1))),
    },
    {
      label: '轨迹结果',
      value: formatMeters(pathLengthM),
      helper: '真实 RL 轨迹',
      trend: flatTrend(Number(pathLengthM.toFixed(1))),
    },
    {
      label: '当前状态',
      value: primaryObjectiveReached ? '主体任务完成' : '轨迹与状态已记录',
      helper: wrapUpPending ? '收尾阶段已单独记录' : '可用于继续回放说明',
      trend: flatTrend(primaryObjectiveReached ? 1 : 0),
    },
  ]

  next.report = {
    ...next.report,
    success: primaryObjectiveReached,
    durationSec: result.runtimeSec,
    completedTargets: primaryObjectiveReached ? 1 : 0,
    failedTargets: primaryObjectiveReached ? 0 : 1,
    highlights: [
      resultNarrative,
      `本次轨迹长度 ${formatMeters(pathLengthM)}，关键路段安全余量 ${formatMeters(result.minObstacleDistanceM)}。`,
      primaryObjectiveReached
        ? '当前结果适合用于说明 RL 的实时响应、动态避障与目标接近能力。'
        : '即使本次执行未完整结束，系统也已保留轨迹、阶段状态与关键指标，便于继续讲解。',
    ],
    metrics: buildResultMetrics(result, pathLengthM, primaryObjectiveReached),
    factSummary: [
      { label: '策略', value: scenario.label },
      { label: '定位', value: '智能增强演示' },
      { label: '当前任务', value: currentTaskTitle },
      { label: '执行结果', value: resultLabel },
    ],
    llmSummary: primaryObjectiveReached
      ? wrapUpPending
        ? `系统已完成 ${currentTaskTitle} 的主体任务，并同步记录收尾阶段状态。当前结果更适合用于说明 RL 的目标接近能力与实时响应过程。`
        : `系统已完成 ${currentTaskTitle} 的真实 RL 增强演示，并同步了本次任务的轨迹结果、执行时长与关键安全指标。`
      : `系统已结束 ${currentTaskTitle} 的真实 RL 执行，并保留当前轨迹、阶段状态与关键指标，便于继续查看 Mission Report。`,
    nextStep: primaryObjectiveReached
      ? '可前往 Mission Report 查看本次增强演示的完整结果汇总。'
      : '可前往 Mission Report 查看当前增强演示的轨迹与状态记录。',
    aiSummary: undefined,
  }

  next.events = upsertEvent(
    upsertEvent(next.events, buildRuntimeEvent(status, resultNarrative)),
    {
      id: 'rl-demo-result',
      title: primaryObjectiveReached ? '增强演示结果已写入报告' : '轨迹与状态已写入报告',
      detail: `${currentTaskTitle} 的执行结果已同步到 Mission Report。`,
      timestamp: nowTimeLabel(),
      severity: primaryObjectiveReached ? 'success' : 'warning',
      status: 'completed',
    },
  )

  next.assistantMessages = upsertAssistantMessage(next.assistantMessages, {
    id: 'rl-demo-result-message',
    role: 'system',
    title: primaryObjectiveReached ? '增强演示结果已更新' : '轨迹与状态已更新',
    body: `${currentTaskTitle} 的执行结果已同步，可直接查看 Mission Report。`,
    timestamp: nowTimeLabel(),
    tone: primaryObjectiveReached ? 'highlight' : 'warning',
  })

  return next
}

export function applyRlDemoStatusToScenario(
  scenario: MissionScenario,
  status: DemoRlStatusResponse,
) {
  const note = buildRlNote(status)
  const next = cloneScenario(scenario)
  const livePoint = status.rl.livePoint ?? next.route.live
  const previewPoints =
    status.rl.trajectoryPreview.length > 0 ? status.rl.trajectoryPreview : next.route.actual

  next.runtime.windowState.ue4 = mapUe4State(status.ue4.state)
  next.runtime.autoFlowNote = note
  next.runtime.executionPhase = mapRlPhase(status.rl.state)

  if (status.rl.state !== 'idle') {
    next.runtime.status = mapRlLifecycle(status.rl.state, status.rl.latestResult)
    next.runtime.progress = Math.max(next.runtime.progress, status.rl.progress)
    next.runtime.position = livePoint
    next.route.live = livePoint
    next.route.actual = previewPoints
  }

  next.controls = buildControlActions(next.controls, status)
  next.events = upsertEvent(next.events, buildRuntimeEvent(status, note))
  next.assistantMessages = upsertAssistantMessage(
    next.assistantMessages,
    buildRuntimeMessage(status, note),
  )

  if (status.rl.latestResult) {
    next.route.planned = status.rl.latestResult.plannedPath.points
    next.route.start = status.rl.latestResult.startPoint
    next.route.goal = status.rl.latestResult.goalPoint
    next.runtime.goalDistance = status.rl.latestResult.finalDistanceToGoalM
    next.runtime.nearestObstacleM = status.rl.latestResult.minObstacleDistanceM
  }

  if (status.rl.state === 'completed' || status.rl.state === 'failed') {
    return applyResultOverlay(next, status)
  }

  return next
}

export function mapRlDemoStatusToStreamStatus(
  status: DemoRlStatusResponse,
) {
  return mapRlStreamStatus(status.rl.state)
}

export async function openUe4ForRlDemo() {
  await openDemoUe4({
    sceneId: 'CityEnviron',
  })

  return getRlDemoStatus()
}

export async function startRealRlDemo(scenario: MissionScenario) {
  assertContractExecutable(scenario.parsedMission.contract)
  const activeTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]
  const startPoint = scenario.route.start ?? scenario.runtime.position ?? scenario.route.live

  if (!activeTask?.poiId) {
    throw new Error('当前任务尚未锁定正式目标点，暂时无法启动 RL 演示。')
  }

  return startRlDemo({
    missionId: scenario.parsedMission.missionId,
    sceneId: scenario.scene,
    currentTaskTitle: activeTask.title,
    goalPoiId: activeTask.poiId,
    startPoint,
    requestedAltitudeM: scenario.route.altitudeBand,
  })
}

export async function fetchRealRlDemoStatus() {
  const status = await getRlDemoStatus()
  if (status.rl.reportReady) void recordRuntimeRun(status.rl.missionId, 'rl', status.rl.latestResult?.runId)
  return status
}

export function stopRealRlDemo() {
  return stopRlDemo()
}

export function subscribeRealRlDemoStatus(
  onMessage: (status: DemoRlStatusResponse) => void,
  onLifecycle?: {
    onOpen?: () => void
    onClose?: () => void
    onError?: () => void
  },
) {
  return subscribeRlDemoStatus((status) => {
    if (status.rl.reportReady) void recordRuntimeRun(status.rl.missionId, 'rl', status.rl.latestResult?.runId)
    onMessage(status)
  }, onLifecycle)
}
