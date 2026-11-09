import {
  getAstarDemoStatus,
  openDemoUe4,
  startAstarDemo,
  stopAstarDemo,
} from '@/services/demoApi'
import { findFormalPoiById } from '@/services/poiCatalog'
import { assertContractExecutable } from '@/domain/missionContract'
import { recordRuntimeRun } from '@/services/missionAudit'
import type {
  DemoAstarResult,
  DemoAstarStatusResponse,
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

function mapUe4State(state: DemoAstarStatusResponse['ue4']['state']): WindowSurfaceState {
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

function mapAstarLifecycle(
  state: DemoAstarStatusResponse['astar']['state'],
  result: DemoAstarResult | null,
): TaskLifecycle {
  switch (state) {
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
      return 'planned'
    case 'running':
      return 'running'
    case 'completed':
      return result?.success ? 'completed' : 'failed'
    case 'failed':
      return 'failed'
    case 'stopped':
    case 'idle':
    default:
      return 'idle'
  }
}

function mapAstarPhase(
  state: DemoAstarStatusResponse['astar']['state'],
): RuntimePhase {
  switch (state) {
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
      return 'planned'
    case 'running':
      return 'monitoring'
    case 'completed':
      return 'completed'
    case 'failed':
    case 'stopped':
    case 'idle':
    default:
      return 'route_locked'
  }
}

function mapAstarStreamStatus(
  state: DemoAstarStatusResponse['astar']['state'],
): PhaseThreeStreamStatus {
  switch (state) {
    case 'starting':
    case 'opening_scene':
    case 'waiting_rpc':
      return 'connecting'
    case 'running':
      return 'streaming'
    case 'completed':
      return 'completed'
    case 'stopped':
    case 'failed':
      return 'paused'
    case 'idle':
    default:
      return 'idle'
  }
}

function statusProgress(
  state: DemoAstarStatusResponse['astar']['state'],
  currentProgress: number,
) {
  switch (state) {
    case 'starting':
      return Math.max(currentProgress, 0.08)
    case 'opening_scene':
      return Math.max(currentProgress, 0.16)
    case 'waiting_rpc':
      return Math.max(currentProgress, 0.24)
    case 'running':
      return Math.max(currentProgress, 0.55)
    case 'completed':
      return 1
    case 'failed':
    case 'stopped':
      return Math.max(currentProgress, 0.12)
    case 'idle':
    default:
      return currentProgress
  }
}

function buildAstarNote(status: DemoAstarStatusResponse) {
  if (status.astar.note.trim()) {
    return status.astar.note.trim()
  }

  if (status.ue4.note.trim()) {
    return status.ue4.note.trim()
  }

  return '城市任务执行链已同步到当前展示界面。'
}

function buildControlActions(
  controls: ControlAction[],
  status: DemoAstarStatusResponse,
) {
  const sceneLive = status.ue4.state === 'live'
  const astarState = status.astar.state
  const isRunning =
    astarState === 'starting' ||
    astarState === 'opening_scene' ||
    astarState === 'waiting_rpc' ||
    astarState === 'running'

  return controls.map((action) => {
    if (action.id === 'astar-open-scene') {
      return {
        ...action,
        label: sceneLive ? '场景已就绪' : '打开场景',
        hint: sceneLive ? '城市任务环境已打开' : '启动城市任务环境',
        state: sceneLive ? ('muted' as const) : ('secondary' as const),
      }
    }

    if (action.id === 'astar-start') {
      if (isRunning) {
        return {
          ...action,
          label: '执行中',
          hint: '当前 A* 演示正在运行',
          state: 'disabled' as const,
        }
      }

      if (astarState === 'completed') {
        return {
          ...action,
          label: '重新开始',
          hint: '再次执行当前 A* 演示',
          state: 'primary' as const,
        }
      }

      if (astarState === 'failed' || astarState === 'stopped') {
        return {
          ...action,
          label: '重新启动',
          hint: '重新执行当前 A* 演示',
          state: 'primary' as const,
        }
      }

      return {
        ...action,
        label: '开始任务',
        hint: sceneLive ? '执行当前 A* 演示' : '必要时自动打开场景并启动任务',
        state: 'primary' as const,
      }
    }

    if (action.id === 'astar-stop') {
      return {
        ...action,
        label: '停止任务',
        hint: isRunning ? '结束当前执行' : '当前没有正在执行的任务',
        state: isRunning ? ('secondary' as const) : ('muted' as const),
      }
    }

    if (action.id === 'astar-reset') {
      return {
        ...action,
        hint: isRunning ? '任务执行中暂不可重置' : '恢复当前展示状态',
        state: isRunning ? ('disabled' as const) : ('muted' as const),
      }
    }

    return action
  })
}

function buildRuntimeEvent(
  status: DemoAstarStatusResponse,
  note: string,
): MissionEvent {
  const stateTitleMap: Record<DemoAstarStatusResponse['astar']['state'], string> = {
    idle: '演示待命',
    starting: 'A* 演示准备中',
    opening_scene: '城市任务场景启动中',
    waiting_rpc: '任务环境校准中',
    running: 'A* 演示执行中',
    completed: 'A* 演示已完成',
    failed: 'A* 演示未完成',
    stopped: 'A* 演示已停止',
  }

  return {
    id: 'astar-demo-runtime',
    title: stateTitleMap[status.astar.state],
    detail: note,
    timestamp: nowTimeLabel(),
    severity:
      status.astar.state === 'completed'
        ? 'success'
        : status.astar.state === 'failed'
          ? 'warning'
          : 'info',
    status:
      status.astar.state === 'completed'
        ? 'completed'
        : status.astar.state === 'failed'
          ? 'pending'
          : 'active',
  }
}

function buildRuntimeMessage(
  status: DemoAstarStatusResponse,
  note: string,
): AssistantMessage {
  return {
    id: 'astar-demo-message',
    role: 'system',
    title:
      status.astar.state === 'completed'
        ? '任务演示已完成'
        : status.astar.state === 'failed'
          ? '任务演示未完成'
          : status.astar.state === 'running'
            ? '任务演示执行中'
            : '任务演示状态已更新',
    body: note,
    timestamp: nowTimeLabel(),
    tone:
      status.astar.state === 'completed'
        ? 'highlight'
        : status.astar.state === 'failed'
          ? 'warning'
          : 'neutral',
  }
}

function buildResultMetrics(result: DemoAstarResult): MissionReportMetric[] {
  return [
    {
      label: '总耗时',
      value: formatSeconds(result.runtimeSec),
      note: '真实 A* 执行结果',
      trend: flatTrend(Number(result.runtimeSec.toFixed(1))),
    },
    {
      label: '任务路径',
      value: formatMeters(result.plannedLengthM),
      note: '规划路径长度',
      trend: flatTrend(Number(result.plannedLengthM.toFixed(1))),
    },
    {
      label: '安全余量',
      value: formatMeters(result.minObstacleDistanceM),
      note: '关键路段最小间距',
      trend: flatTrend(Number(result.minObstacleDistanceM.toFixed(1))),
    },
    {
      label: '路径调整次数',
      value: String(result.replans),
      note: '执行过程中的重规划次数',
      trend: flatTrend(result.replans),
    },
  ]
}

function applyResultOverlay(
  scenario: MissionScenario,
  status: DemoAstarStatusResponse,
  note: string,
) {
  const result = status.astar.latestResult

  if (!result) {
    return scenario
  }

  const next = cloneScenario(scenario)
  const goalPoi = status.astar.goalPoiId ? findFormalPoiById(status.astar.goalPoiId) : null
  const currentTaskTitle =
    status.astar.currentTaskTitle ??
    goalPoi?.displayName ??
    next.parsedMission.tasks.find((task) => task.status === 'active')?.title ??
    next.parsedMission.intent

  next.route = {
    ...next.route,
    planned: result.plannedPath?.points ?? next.route.planned,
    actual: result.actualPath?.points ?? next.route.actual,
    live: result.livePoint ?? next.route.live,
    start: result.plannedPath?.points[0] ?? next.route.start,
    goal:
      result.plannedPath?.points[result.plannedPath.points.length - 1] ?? next.route.goal,
    altitudeBand: Math.round(result.cruiseAltitudeM),
  }

  next.runtime = {
    ...next.runtime,
    status: result.success ? 'completed' : 'failed',
    executionPhase: 'completed',
    position: result.livePoint ?? next.runtime.position,
    goalDistance: result.finalDistanceToGoalM,
    nearestObstacleM: result.minObstacleDistanceM,
    progress: 1,
    windowState: {
      ...next.runtime.windowState,
      ue4: 'live',
    },
    autoFlowNote: note,
  }

  next.historyMetrics = [
    {
      label: '本次执行耗时',
      value: formatSeconds(result.runtimeSec),
      helper: result.runId,
      trend: flatTrend(Number(result.runtimeSec.toFixed(1))),
    },
    {
      label: '任务路径',
      value: formatMeters(result.plannedLengthM),
      helper: '真实 A* 路径',
      trend: flatTrend(Number(result.plannedLengthM.toFixed(1))),
    },
    {
      label: '安全余量',
      value: formatMeters(result.minObstacleDistanceM),
      helper: result.success ? '任务完成' : '任务收尾未完成',
      trend: flatTrend(Number(result.minObstacleDistanceM.toFixed(1))),
    },
  ]

  next.report = {
    ...next.report,
    success: result.success,
    durationSec: result.runtimeSec,
    completedTargets: result.success ? 1 : 0,
    failedTargets: result.success ? 0 : 1,
    highlights: [
      `${currentTaskTitle} 已完成真实 A* 执行，系统已同步本次任务结果。`,
      `任务路径 ${formatMeters(result.plannedLengthM)}，关键路段安全余量 ${formatMeters(result.minObstacleDistanceM)}。`,
      result.success
        ? '外部城市场景与结果页已形成完整闭环，可直接用于评委演示。'
        : '本次执行已结束，系统已保留结果并等待进一步复核。',
    ],
    metrics: buildResultMetrics(result),
    factSummary: [
      { label: '当前策略', value: scenario.label },
      { label: '当前任务', value: currentTaskTitle },
      { label: '执行结果', value: result.success ? '任务完成' : '任务未完成' },
      { label: '结果批次', value: result.runId },
    ],
    llmSummary:
      result.success
        ? `系统已完成 ${currentTaskTitle} 的真实 A* 执行，并同步本次任务的路径结果、执行时长与关键安全指标。`
        : `系统已结束 ${currentTaskTitle} 的真实 A* 执行，并保留当前任务的结果记录与关键指标。`,
    nextStep: '可前往 Mission Report 查看本次真实执行结果汇总。',
    aiSummary: undefined,
  }

  next.events = upsertEvent(
    upsertEvent(next.events, buildRuntimeEvent(status, note)),
    {
      id: 'astar-demo-result',
      title: result.success ? '真实结果已写入报告' : '真实结果已保留',
      detail: `${currentTaskTitle} 的执行结果已经同步到 Mission Report。`,
      timestamp: nowTimeLabel(),
      severity: result.success ? 'success' : 'warning',
      status: 'completed',
    },
  )

  next.assistantMessages = upsertAssistantMessage(
    next.assistantMessages,
    {
      id: 'astar-demo-result-message',
      role: 'system',
      title: result.success ? '任务报告已更新' : '任务结果已更新',
      body: `${currentTaskTitle} 的真实执行结果已同步，可直接查看 Mission Report。`,
      timestamp: nowTimeLabel(),
      tone: result.success ? 'highlight' : 'warning',
    },
  )

  return next
}

export function applyAstarDemoStatusToScenario(
  scenario: MissionScenario,
  status: DemoAstarStatusResponse,
) {
  const note = buildAstarNote(status)
  const next = cloneScenario(scenario)

  next.runtime.windowState.ue4 = mapUe4State(status.ue4.state)
  next.runtime.autoFlowNote = note
  next.runtime.executionPhase = mapAstarPhase(status.astar.state)

  if (status.astar.state !== 'idle') {
    next.runtime.status = mapAstarLifecycle(status.astar.state, status.astar.latestResult)
    next.runtime.progress = statusProgress(status.astar.state, next.runtime.progress)
  }

  next.controls = buildControlActions(next.controls, status)
  next.events = upsertEvent(next.events, buildRuntimeEvent(status, note))
  next.assistantMessages = upsertAssistantMessage(
    next.assistantMessages,
    buildRuntimeMessage(status, note),
  )

  if (status.astar.state === 'completed' || status.astar.state === 'failed') {
    return applyResultOverlay(next, status, note)
  }

  return next
}

export function mapAstarDemoStatusToStreamStatus(
  status: DemoAstarStatusResponse,
) {
  return mapAstarStreamStatus(status.astar.state)
}

export function openUe4ForAstarDemo() {
  return openDemoUe4({
    sceneId: 'CityEnviron',
  })
}

export async function startRealAstarDemo(scenario: MissionScenario) {
  assertContractExecutable(scenario.parsedMission.contract)
  const activeTask =
    scenario.parsedMission.tasks.find((task) => task.status === 'active') ??
    scenario.parsedMission.tasks[0]
  const executableTasks = scenario.parsedMission.tasks.filter((task) => task.poiId)
  const segmentIndex =
    scenario.parsedMission.tasks.filter(
      (task) => task.status === 'completed' || task.status === 'failed',
    ).length + 1
  const explicitStartPoi =
    segmentIndex <= 1 && scenario.parsedMission.startPoiId
      ? findFormalPoiById(scenario.parsedMission.startPoiId)
      : null
  const explicitStartPoint = explicitStartPoi
    ? {
        x: explicitStartPoi.coordXyM[0],
        y: explicitStartPoi.coordXyM[1],
        z: scenario.route.altitudeBand,
      }
    : null
  const startPoint =
    explicitStartPoint ??
    scenario.route.live ??
    scenario.runtime.position ??
    scenario.route.start

  if (!activeTask?.poiId) {
    throw new Error('当前任务尚未锁定正式目标点，暂时无法启动 A* 演示。')
  }

  const continueInFlight =
    segmentIndex > 1 &&
    Number.isFinite(startPoint?.z) &&
    Number(startPoint?.z ?? 0) >= scenario.route.altitudeBand * 0.5
  const isFinalSegment = segmentIndex >= executableTasks.length

  return startAstarDemo({
    missionId: scenario.parsedMission.missionId,
    sceneId: scenario.scene,
    currentTaskTitle: activeTask.title,
    goalPoiId: activeTask.poiId,
    startPoint,
    useExplicitStartPoint: Boolean(explicitStartPoint),
    continueInFlight,
    isFinalSegment,
    requestedAltitudeM: scenario.route.altitudeBand,
    segmentIndex,
  })
}

export async function fetchRealAstarDemoStatus() {
  const status = await getAstarDemoStatus()
  if (status.astar.reportReady) void recordRuntimeRun(status.astar.missionId, 'astar', status.astar.latestResult?.runId)
  return status
}

export function stopRealAstarDemo() {
  return stopAstarDemo()
}
