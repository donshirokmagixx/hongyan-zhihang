import { create } from 'zustand'
import {
  buildExecutionFrames,
  createPhaseThreeRuntimeState,
  emulateVoiceTranscription,
} from '@/services/phaseThreeLocalBridge'
import {
  runTaskParseWithFallback,
  summarizeReportWithFallback,
} from '@/services/phaseThreeBridge'
import {
  applyAstarDemoStatusToScenario,
  fetchRealAstarDemoStatus,
  mapAstarDemoStatusToStreamStatus,
  openUe4ForAstarDemo,
  startRealAstarDemo,
  stopRealAstarDemo,
} from '@/services/demoBridge'
import {
  applyRlDemoStatusToScenario,
  fetchRealRlDemoStatus,
  mapRlDemoStatusToStreamStatus,
  openUe4ForRlDemo,
  startRealRlDemo,
  stopRealRlDemo,
  subscribeRealRlDemoStatus,
} from '@/services/rlDemoBridge'
import type { DemoCameraFrame } from '@/types/demoCamera'
import type { DemoAstarStatusResponse } from '@/types/demoExecution'
import type {
  AssistantMessage,
  MissionScenario,
  MissionTask,
  MissionTaskResult,
  StrategyId,
} from '@/types/mission'
import type { PhaseThreeRuntimeState } from '@/types/phaseThree'

type ScenarioRecord = Partial<Record<StrategyId, MissionScenario>>
type RuntimeRecord = Partial<Record<StrategyId, PhaseThreeRuntimeState>>

const streamHandles: Partial<Record<StrategyId, number[]>> = {}
const socketHandles: Partial<Record<StrategyId, (() => void) | null>> = {}

function timestamp() {
  return new Date().toISOString()
}

function cloneScenario(scenario: MissionScenario) {
  return structuredClone(scenario)
}

function clearStreamTimers(scenarioId: StrategyId) {
  streamHandles[scenarioId]?.forEach((handle) => window.clearTimeout(handle))
  streamHandles[scenarioId] = []
}

function clearSocketHandle(scenarioId: StrategyId) {
  socketHandles[scenarioId]?.()
  socketHandles[scenarioId] = null
}

function clearScenarioRealtime(scenarioId: StrategyId) {
  clearStreamTimers(scenarioId)
  clearSocketHandle(scenarioId)
}

function selectRoutePoint(scenario: MissionScenario, progress: number) {
  const points = scenario.route.actual.length
    ? scenario.route.actual
    : scenario.route.planned

  if (!points.length) {
    return scenario.route.live
  }

  const index = Math.max(
    0,
    Math.min(points.length - 1, Math.round(progress * (points.length - 1))),
  )

  return points[index]
}

function syncControlStates(
  scenario: MissionScenario,
  streamStatus: PhaseThreeRuntimeState['streamStatus'],
) {
  if (scenario.id === 'astar' || scenario.id === 'rl') {
    return scenario
  }

  return {
    ...scenario,
    controls: scenario.controls.map((action) => {
      if (action.id.endsWith('-start')) {
        if (streamStatus === 'streaming' || streamStatus === 'connecting') {
          return {
            ...action,
            label: '运行中',
            hint: '本地 execution stream 已接管状态更新',
            state: 'disabled' as const,
          }
        }

        if (streamStatus === 'paused') {
          return {
            ...action,
            label: '继续任务',
            hint: '恢复本地 execution stream',
            state: 'primary' as const,
          }
        }

        if (streamStatus === 'completed') {
          return {
            ...action,
            label: '已完成',
            hint: '当前执行链已完成前端侧演示',
            state: 'muted' as const,
          }
        }
      }

      if (action.id.endsWith('-stop') || action.id.endsWith('-hold')) {
        return {
          ...action,
          state:
            streamStatus === 'streaming' || streamStatus === 'connecting'
              ? ('secondary' as const)
              : ('muted' as const),
        }
      }

      return action
    }),
  }
}

function buildConversationMessage(
  scenario: MissionScenario,
  role: AssistantMessage['role'],
  title: string,
  body: string,
  tone: AssistantMessage['tone'],
): AssistantMessage {
  return {
    id: `${scenario.id}-${role}-${title}-${Date.now()}-${Math.random().toString(16).slice(2, 7)}`,
    role,
    title,
    body,
    timestamp: new Date().toLocaleTimeString('zh-CN', {
      hour: '2-digit',
      minute: '2-digit',
    }),
    tone,
  }
}

function prependAssistantMessages(
  scenario: MissionScenario,
  messages: AssistantMessage[],
) {
  const dedupedExisting = scenario.assistantMessages.filter(
    (existing) =>
      !messages.some(
        (message) =>
          message.role === existing.role &&
          message.title === existing.title &&
          message.body === existing.body,
      ),
  )

  return {
    ...scenario,
    assistantMessages: [...messages].reverse().concat(dedupedExisting).slice(0, 10),
  }
}

function appendAssistantMessage(
  scenario: MissionScenario,
  title: string,
  body: string,
  tone: 'neutral' | 'highlight' | 'warning',
  role: AssistantMessage['role'] = 'agent',
) {
  return prependAssistantMessages(scenario, [
    buildConversationMessage(scenario, role, title, body, tone),
  ])
}

function buildTaskParseConversation(
  scenario: MissionScenario,
  draftText: string,
) {
  const next = cloneScenario(scenario)
  const taskTitles = next.parsedMission.tasks.map((task) => task.title)
  const currentTask =
    next.parsedMission.tasks.find((task) => task.status === 'active') ??
    next.parsedMission.tasks[0]
  const recommendedMode =
    next.id === 'astar'
      ? '稳定执行链'
      : next.id === 'rl'
        ? '智能增强链'
        : next.id === 'simpleavoid'
          ? '避障演示'
          : '融合方向'
  const messages: AssistantMessage[] = []

  next.taskInput.text = ''

  if (draftText.trim()) {
    messages.push(
      buildConversationMessage(next, 'user', '任务请求', draftText.trim(), 'neutral'),
    )
  }

  if (next.parsedMission.clarificationNeeded) {
    messages.push(
      buildConversationMessage(
        next,
        'agent',
        next.parsedMission.contract?.executionReadiness === 'blocked' ? '任务条件待接通' : '任务信息待补充',
        next.parsedMission.contract?.executionReadiness === 'blocked'
          ? '目标与原始条件已留档；当前执行链尚未接通这些条件，因此本次任务暂不启动。'
          : '我已完成初步理解，但还需要更明确的目标点或任务范围，才能继续生成稳定的执行顺序。',
        'warning',
      ),
    )

    return prependAssistantMessages(next, messages)
  }

  messages.push(
    buildConversationMessage(
      next,
      'agent',
      '任务理解已完成',
      `我已将本轮任务理解为“${next.parsedMission.intent}”，并识别出 ${taskTitles.length} 个目标点：${taskTitles.join('、')}。`,
      'highlight',
    ),
    buildConversationMessage(
      next,
      'agent',
      '任务顺序已整理',
      next.parsedMission.reasoningSummary ||
        '当前顺序优先兼顾目标价值、路径代价和展示稳定性，建议按已生成顺序推进。',
      'neutral',
    ),
    buildConversationMessage(
      next,
      'agent',
      '当前执行建议',
      currentTask
        ? `建议优先从“${currentTask.title}”开始，由${recommendedMode}承接本轮执行；系统会在完成后自动推进后续目标。`
        : `建议先确认目标顺序，再由${recommendedMode}承接本轮执行。`,
      'neutral',
    ),
  )

  return prependAssistantMessages(next, messages)
}

function buildReportConversation(scenario: MissionScenario) {
  const next = cloneScenario(scenario)
  const aiSummary = next.report.aiSummary
  const reportMessage = aiSummary?.executiveSummary || aiSummary?.llmSummary || next.report.llmSummary
  const recommendation = aiSummary?.recommendation || next.report.nextStep

  return prependAssistantMessages(next, [
    buildConversationMessage(
      next,
      'agent',
      '任务结论已生成',
      aiSummary?.heroSummary || '系统已整理本轮执行结果，可直接结合结果摘要讲解本次任务表现。',
      next.report.success ? 'highlight' : 'warning',
    ),
    buildConversationMessage(next, 'agent', '执行总结', reportMessage, 'neutral'),
    buildConversationMessage(next, 'agent', '后续建议', recommendation, 'neutral'),
  ])
}

function flatTrend(value: number) {
  const normalized = Number.isFinite(value) ? Number(value.toFixed(1)) : 0
  return Array.from({ length: 5 }, () => normalized)
}

function formatSeconds(value: number) {
  return `${value.toFixed(1)}s`
}

function formatMeters(value: number) {
  return `${value.toFixed(1)}m`
}

function prepareAstarExecutionQueue(scenario: MissionScenario) {
  if (scenario.id !== 'astar' || scenario.parsedMission.tasks.length === 0) {
    return scenario
  }

  const next = cloneScenario(scenario)
  next.parsedMission.tasks = next.parsedMission.tasks.map((task, index) => ({
    ...task,
    status: index === 0 ? 'active' : 'queued',
  }))

  const totalTasks = next.parsedMission.tasks.length
  const currentTaskTitle = next.parsedMission.tasks[0]?.title ?? next.parsedMission.intent

  next.runtime = {
    ...next.runtime,
    status: 'planned',
    progress: 0,
    autoFlowNote: `系统已整理 ${totalTasks} 项任务，将按顺序自动推进主任务执行。`,
  }

  next.report = {
    ...next.report,
    success: false,
    durationSec: 0,
    completedTargets: 0,
    failedTargets: 0,
    highlights: [
      `系统已整理 ${totalTasks} 项任务，当前将从第 1/${totalTasks} 项开始执行。`,
      'A* 稳定主执行链将自动按顺序推进当前任务队列。',
      `当前优先任务为 ${currentTaskTitle}。`,
    ],
    metrics: [
      {
        label: '总耗时',
        value: '0.0s',
        note: '累计任务用时',
        trend: flatTrend(0),
      },
      {
        label: '路径长度',
        value: '0.0m',
        note: '累计规划路径',
        trend: flatTrend(0),
      },
      {
        label: '最小障碍距离',
        value: '0.0m',
        note: '全程最小安全余量',
        trend: flatTrend(0),
      },
      {
        label: '路径调整次数',
        value: '0',
        note: '执行过程中的动态修正',
        trend: flatTrend(0),
      },
    ],
    factSummary: [
      { label: '策略', value: next.label },
      { label: '总任务数', value: String(totalTasks) },
      { label: '当前进度', value: `第 1/${totalTasks} 项` },
      { label: '当前任务', value: currentTaskTitle },
    ],
    llmSummary:
      '系统已完成多任务顺序编排，接下来将按既定优先级依次推进稳定主执行链，并持续汇总各任务结果。',
    nextStep: '系统将自动推进当前任务队列，并在 Mission Report 中汇总整条任务结果。',
    taskResults: [],
    queueProgress: {
      totalTasks,
      completedTasks: 0,
      failedTasks: 0,
      currentTaskIndex: 1,
      currentTaskTitle,
    },
    aiSummary: undefined,
  }

  return next
}

function buildAstarTaskResult(
  task: MissionTask,
  status: DemoAstarStatusResponse,
): MissionTaskResult {
  const result = status.astar.latestResult
  const taskSucceeded = Boolean(result?.success)

  return {
    taskId: task.id,
    title: task.title,
    status: taskSucceeded ? 'completed' : 'failed',
    runId: result?.runId ?? `${status.astar.missionId ?? 'astar'}-${task.id}`,
    durationSec: result?.runtimeSec ?? 0,
    pathLengthM: result?.plannedLengthM ?? 0,
    minObstacleDistanceM: result?.minObstacleDistanceM ?? 0,
    replans: result?.replans ?? 0,
    endReason: result?.endReason ?? status.astar.note ?? '任务已结束',
    summary: taskSucceeded
      ? `${task.title} 已顺利完成，路径结果与关键指标已纳入当前任务汇报。`
      : `${task.title} 未完整完成，系统已记录本段轨迹、状态与关键结果。`,
  }
}

function applyAstarQueueProgress(
  scenario: MissionScenario,
  status: DemoAstarStatusResponse,
) {
  if (scenario.id !== 'astar' || scenario.parsedMission.tasks.length === 0) {
    return {
      scenario,
      hasNextTask: false,
      nextTaskTitle: null as string | null,
    }
  }

  const next = cloneScenario(scenario)
  const activeTaskIndex = next.parsedMission.tasks.findIndex(
    (task) =>
      task.status === 'active' &&
      (!status.astar.goalPoiId || task.poiId === status.astar.goalPoiId),
  )
  const goalTaskIndex =
    activeTaskIndex >= 0
      ? activeTaskIndex
      : next.parsedMission.tasks.findIndex((task) => task.poiId === status.astar.goalPoiId)
  const resolvedTaskIndex =
    goalTaskIndex >= 0
      ? goalTaskIndex
      : next.parsedMission.tasks.findIndex((task) => task.status === 'active')

  if (resolvedTaskIndex < 0) {
    return {
      scenario: next,
      hasNextTask: false,
      nextTaskTitle: null as string | null,
    }
  }

  const currentTask = next.parsedMission.tasks[resolvedTaskIndex]
  const taskResult = buildAstarTaskResult(currentTask, status)
  next.parsedMission.tasks[resolvedTaskIndex] = {
    ...currentTask,
    status: taskResult.status,
  }

  const nextQueuedTask = next.parsedMission.tasks.find((task) => task.status === 'queued')
  if (nextQueuedTask) {
    nextQueuedTask.status = 'active'
  }

  const taskResults = [
    ...(next.report.taskResults ?? []).filter((item) => item.taskId !== currentTask.id),
    taskResult,
  ]
  const totalTasks = next.parsedMission.tasks.length
  const completedTasks = next.parsedMission.tasks.filter((task) => task.status === 'completed').length
  const failedTasks = next.parsedMission.tasks.filter((task) => task.status === 'failed').length
  const totalDuration = taskResults.reduce((sum, item) => sum + item.durationSec, 0)
  const totalPathLength = taskResults.reduce((sum, item) => sum + item.pathLengthM, 0)
  const totalReplans = taskResults.reduce((sum, item) => sum + item.replans, 0)
  const minObstacleDistance = taskResults.length
    ? taskResults.reduce((minDistance, item) => Math.min(minDistance, item.minObstacleDistanceM || Number.POSITIVE_INFINITY), Number.POSITIVE_INFINITY)
    : next.runtime.nearestObstacleM
  const currentTaskIndex = nextQueuedTask
    ? next.parsedMission.tasks.findIndex((task) => task.id === nextQueuedTask.id) + 1
    : totalTasks
  const hasNextTask = Boolean(nextQueuedTask)

  next.runtime = {
    ...next.runtime,
    status: hasNextTask ? 'running' : failedTasks > 0 ? 'failed' : 'completed',
    progress: Math.round(((completedTasks + failedTasks) / Math.max(totalTasks, 1)) * 100),
    autoFlowNote: hasNextTask
      ? `第 ${resolvedTaskIndex + 1}/${totalTasks} 项已结束，系统正在推进下一项任务。`
      : failedTasks > 0
        ? '当前任务队列已结束，系统已保留全部任务结果供后续复核。'
        : '当前任务队列已全部执行完成。',
  }

  next.report = {
    ...next.report,
    success: completedTasks === totalTasks && failedTasks === 0,
    durationSec: totalDuration,
    completedTargets: completedTasks,
    failedTargets: failedTasks,
    highlights: [
      `系统已完成 ${completedTasks}/${totalTasks} 项任务${failedTasks > 0 ? `，其中 ${failedTasks} 项未完整完成` : ''}。`,
      hasNextTask
        ? `系统正在推进第 ${currentTaskIndex}/${totalTasks} 项：${nextQueuedTask?.title}。`
        : failedTasks > 0
          ? '当前任务队列已结束，全部任务结果均已写入报告。'
          : '当前任务队列已顺序执行完成，可直接查看完整结果汇总。',
      taskResult.summary,
    ],
    metrics: [
      {
        label: '总耗时',
        value: formatSeconds(totalDuration),
        note: '累计任务用时',
        trend: flatTrend(totalDuration),
      },
      {
        label: '路径长度',
        value: formatMeters(totalPathLength),
        note: '累计规划路径',
        trend: flatTrend(totalPathLength),
      },
      {
        label: '最小障碍距离',
        value: formatMeters(Number.isFinite(minObstacleDistance) ? minObstacleDistance : 0),
        note: '全程最小安全余量',
        trend: flatTrend(Number.isFinite(minObstacleDistance) ? minObstacleDistance : 0),
      },
      {
        label: '路径调整次数',
        value: String(totalReplans),
        note: '执行过程中的动态修正',
        trend: flatTrend(totalReplans),
      },
    ],
    factSummary: [
      { label: '策略', value: next.label },
      { label: '总任务数', value: String(totalTasks) },
      { label: '已完成', value: String(completedTasks) },
      { label: '未完成', value: String(failedTasks) },
    ],
    llmSummary: hasNextTask
      ? `系统已完成第 ${resolvedTaskIndex + 1}/${totalTasks} 项任务结果记录，并继续推进下一目标的稳定执行。`
      : failedTasks > 0
        ? `系统已完成 ${completedTasks}/${totalTasks} 项任务，并保留未完整完成任务的轨迹与状态结果，便于统一复盘。`
        : `系统已按顺序完成全部 ${totalTasks} 项任务，形成从任务解析到结果汇报的稳定主闭环。`,
    nextStep: hasNextTask
      ? '系统正在自动推进下一项任务。'
      : '可前往 Mission Report 查看整条任务队列的结果汇总。',
    taskResults,
    queueProgress: {
      totalTasks,
      completedTasks,
      failedTasks,
      currentTaskIndex,
      currentTaskTitle: nextQueuedTask?.title ?? taskResult.title,
    },
    aiSummary: undefined,
  }

  const withMessage = appendAssistantMessage(
    next,
    taskResult.status === 'completed' ? '当前任务已完成' : '当前任务已结束',
    hasNextTask
      ? `${taskResult.title} 已记录结果，系统正在切换到下一项任务：${nextQueuedTask?.title}。`
      : failedTasks > 0
        ? '当前任务队列已结束，系统已保留全部任务结果并可直接生成报告。'
        : '当前任务队列已全部完成，结果已写入任务报告。',
    taskResult.status === 'completed' ? 'highlight' : 'warning',
  )

  return {
    scenario: withMessage,
    hasNextTask,
    nextTaskTitle: nextQueuedTask?.title ?? null,
  }
}

interface MissionUiState {
  selectedScenarioId: StrategyId
  scenarios: ScenarioRecord
  phaseThreeRuntime: RuntimeRecord
  reportKeyframes: Partial<Record<StrategyId, DemoCameraFrame | null>>
  selectScenario: (scenarioId: StrategyId) => void
  primeScenario: (scenario: MissionScenario) => void
  resetScenario: (scenario: MissionScenario) => void
  setReportKeyframe: (scenarioId: StrategyId, frame: DemoCameraFrame | null) => void
  updateDraftText: (scenario: MissionScenario, text: string) => void
  runTaskParse: (scenario: MissionScenario) => Promise<void>
  refreshReportSummary: (scenario: MissionScenario) => Promise<void>
  triggerVoiceTranscript: (scenario: MissionScenario) => Promise<void>
  handleControlAction: (scenario: MissionScenario, actionId: string) => void
}

export const useMissionStore = create<MissionUiState>((set, get) => ({
  selectedScenarioId: 'astar',
  scenarios: {},
  phaseThreeRuntime: {},
  reportKeyframes: {},
  selectScenario: (selectedScenarioId) => set({ selectedScenarioId }),
  primeScenario: (scenario) =>
    set((state) => {
      if (state.scenarios[scenario.id]) {
        return state
      }

      return {
        scenarios: {
          ...state.scenarios,
          [scenario.id]: cloneScenario(scenario),
        },
        phaseThreeRuntime: {
          ...state.phaseThreeRuntime,
          [scenario.id]: createPhaseThreeRuntimeState(),
        },
      }
    }),
  setReportKeyframe: (scenarioId, frame) =>
    set((state) => ({
      reportKeyframes: {
        ...state.reportKeyframes,
        [scenarioId]: frame,
      },
    })),
  resetScenario: (scenario) => {
    clearScenarioRealtime(scenario.id)

    set((state) => ({
      scenarios: {
        ...state.scenarios,
        [scenario.id]: cloneScenario(scenario),
      },
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...createPhaseThreeRuntimeState('Scenario reset to current deck snapshot.'),
          lastUpdatedAt: timestamp(),
        },
      },
      reportKeyframes: {
        ...state.reportKeyframes,
        [scenario.id]: null,
      },
    }))
  },
  updateDraftText: (scenario, text) =>
    set((state) => {
      const current = cloneScenario(state.scenarios[scenario.id] ?? scenario)
      current.taskInput.text = text
      current.assistantState = text.trim() ? 'parsing' : current.assistantState

      return {
        scenarios: {
          ...state.scenarios,
          [scenario.id]: current,
        },
      }
    }),
  runTaskParse: async (scenario) => {
    const current = get().scenarios[scenario.id] ?? scenario
    const draftText = current.taskInput.text.trim()

    if (draftText) {
      set((state) => ({
        scenarios: {
          ...state.scenarios,
          [scenario.id]: prependAssistantMessages(
            {
              ...cloneScenario(current),
              taskInput: {
                ...cloneScenario(current).taskInput,
                text: '',
              },
            },
            [
              buildConversationMessage(
                current,
                'user',
                '任务请求',
                draftText,
                'neutral',
              ),
            ],
          ),
        },
      }))
    }

    set((state) => ({
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          parseStatus: 'parsing',
          lastUpdatedAt: timestamp(),
          lastNote: '系统正在整理当前任务说明，并更新目标顺序。',
        },
      },
    }))

    const latestScenario = get().scenarios[scenario.id] ?? scenario
    const result = await runTaskParseWithFallback(latestScenario, draftText || latestScenario.taskInput.text)
    const normalizedScenario =
      result.scenario.id === 'astar' && !result.scenario.parsedMission.clarificationNeeded
        ? prepareAstarExecutionQueue(result.scenario)
        : result.scenario
    const conversationalScenario = buildTaskParseConversation(normalizedScenario, draftText)

    set((state) => ({
      scenarios: {
        ...state.scenarios,
        [scenario.id]: syncControlStates(
          conversationalScenario,
          conversationalScenario.parsedMission.contract ? 'idle' : state.phaseThreeRuntime[scenario.id]?.streamStatus ?? 'idle',
        ),
      },
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          parseStatus: 'ready',
          streamStatus: 'idle',
          sourceMode: result.sourceMode,
          lastUpdatedAt: timestamp(),
          lastNote: conversationalScenario.parsedMission.clarificationNeeded
            ? conversationalScenario.parsedMission.commandHint
            : `任务顺序已更新，当前整理出 ${conversationalScenario.parsedMission.tasks.length} 个任务节点。`,
        },
      },
    }))
  },
  refreshReportSummary: async (scenario) => {
    const current = get().scenarios[scenario.id] ?? scenario
    const result = await summarizeReportWithFallback(current)
    const conversationalScenario = buildReportConversation(result.scenario)

    set((state) => ({
      scenarios: {
        ...state.scenarios,
        [scenario.id]: syncControlStates(
          conversationalScenario,
          state.phaseThreeRuntime[scenario.id]?.streamStatus ?? 'idle',
        ),
      },
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          sourceMode: result.sourceMode,
          lastUpdatedAt: timestamp(),
          lastNote: result.note,
        },
      },
    }))
  },
  triggerVoiceTranscript: async (scenario) => {
    set((state) => ({
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          voiceStatus: 'listening',
          lastUpdatedAt: timestamp(),
          lastNote: 'Local ASR emulator is listening.',
        },
      },
    }))

    await new Promise((resolve) => {
      window.setTimeout(resolve, 320)
    })

    set((state) => ({
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          voiceStatus: 'transcribing',
          lastUpdatedAt: timestamp(),
          lastNote: 'Local ASR emulator is transcribing.',
        },
      },
    }))

    await new Promise((resolve) => {
      window.setTimeout(resolve, 380)
    })

    const current = get().scenarios[scenario.id] ?? scenario
    const result = emulateVoiceTranscription(current)

    set((state) => ({
      scenarios: {
        ...state.scenarios,
        [scenario.id]: syncControlStates(result.scenario, state.phaseThreeRuntime[scenario.id]?.streamStatus ?? 'idle'),
      },
      phaseThreeRuntime: {
        ...state.phaseThreeRuntime,
        [scenario.id]: {
          ...(state.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          voiceStatus: 'ready',
          lastUpdatedAt: timestamp(),
          lastNote: result.note,
        },
      },
    }))
  },
  handleControlAction: (scenario, actionId) => {
    const state = get()
    const current = cloneScenario(state.scenarios[scenario.id] ?? scenario)

    if (scenario.id === 'astar') {
      const shouldPollAstarStatus = (status: Awaited<ReturnType<typeof fetchRealAstarDemoStatus>>) =>
        status.ue4.state === 'launching' ||
        status.astar.state === 'starting' ||
        status.astar.state === 'opening_scene' ||
        status.astar.state === 'waiting_rpc' ||
        status.astar.state === 'running' ||
        ((status.astar.state === 'completed' || status.astar.state === 'failed') &&
          !status.astar.reportReady)

      const buildPendingControls = (
        controls: MissionScenario['controls'],
        pendingActionId: string,
      ) =>
        controls.map((action) => {
          if (action.id === 'astar-open-scene' && pendingActionId === 'astar-open-scene') {
            return {
              ...action,
              label: '场景启动中',
              hint: '城市任务环境正在打开',
              state: 'disabled' as const,
            }
          }

          if (action.id === 'astar-start' && pendingActionId === 'astar-start') {
            return {
              ...action,
              label: '执行中',
              hint: '真实 A* 演示正在准备',
              state: 'disabled' as const,
            }
          }

          if (action.id === 'astar-stop') {
            return {
              ...action,
              state:
                pendingActionId === 'astar-start' || pendingActionId === 'astar-stop'
                  ? ('secondary' as const)
                  : action.state,
            }
          }

          return action
        })

      const setPendingAstarState = (
        note: string,
        pendingActionId: 'astar-open-scene' | 'astar-start' | 'astar-stop',
        tone: 'neutral' | 'highlight' = 'neutral',
      ) => {
        set((store) => {
          const latest = cloneScenario(store.scenarios[scenario.id] ?? scenario)
          const nextScenario = appendAssistantMessage(
            {
              ...latest,
              controls: buildPendingControls(latest.controls, pendingActionId),
              runtime: {
                ...latest.runtime,
                autoFlowNote: note,
                windowState: {
                  ...latest.runtime.windowState,
                  ue4:
                    pendingActionId === 'astar-open-scene' || pendingActionId === 'astar-start'
                      ? 'requested'
                      : latest.runtime.windowState.ue4,
                },
              },
            },
            pendingActionId === 'astar-start' ? '任务演示准备中' : '外部场景状态已更新',
            note,
            tone,
          )

          return {
            scenarios: {
              ...store.scenarios,
              [scenario.id]: nextScenario,
            },
            phaseThreeRuntime: {
              ...store.phaseThreeRuntime,
              [scenario.id]: {
                ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
                streamStatus: pendingActionId === 'astar-stop' ? 'paused' : 'connecting',
                sourceMode: 'remote_api',
                lastUpdatedAt: timestamp(),
                lastNote: note,
              },
            },
          }
        })
      }

      const applyRemoteAstarStatus = (
        status: Awaited<ReturnType<typeof fetchRealAstarDemoStatus>>,
      ) => {
        const latest = cloneScenario(get().scenarios[scenario.id] ?? scenario)
        const nextScenario = applyAstarDemoStatusToScenario(latest, status)

        set((store) => ({
          scenarios: {
            ...store.scenarios,
            [scenario.id]: nextScenario,
          },
          phaseThreeRuntime: {
            ...store.phaseThreeRuntime,
            [scenario.id]: {
              ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
              streamStatus: mapAstarDemoStatusToStreamStatus(status),
              sourceMode: 'remote_api',
              lastUpdatedAt: timestamp(),
              lastNote:
                nextScenario.runtime.autoFlowNote ??
                status.astar.note ??
                status.ue4.note ??
                '真实演示状态已更新。',
            },
          },
        }))

        return nextScenario
      }

      const applyRemoteAstarError = (title: string, body: string) => {
        set((store) => {
          const latest = cloneScenario(store.scenarios[scenario.id] ?? scenario)
          const nextScenario = appendAssistantMessage(
            {
              ...latest,
              runtime: {
                ...latest.runtime,
                autoFlowNote: body,
              },
            },
            title,
            body,
            'warning',
          )

          return {
            scenarios: {
              ...store.scenarios,
              [scenario.id]: nextScenario,
            },
            phaseThreeRuntime: {
              ...store.phaseThreeRuntime,
              [scenario.id]: {
                ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
                streamStatus: 'paused',
                sourceMode: 'remote_api',
                lastUpdatedAt: timestamp(),
                lastNote: body,
              },
            },
          }
        })
      }

      const setAstarScenarioState = (
        nextScenario: MissionScenario,
        streamStatus: PhaseThreeRuntimeState['streamStatus'],
        note: string,
      ) => {
        set((store) => ({
          scenarios: {
            ...store.scenarios,
            [scenario.id]: nextScenario,
          },
          phaseThreeRuntime: {
            ...store.phaseThreeRuntime,
            [scenario.id]: {
              ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
              streamStatus,
              sourceMode: 'remote_api',
              lastUpdatedAt: timestamp(),
              lastNote: note,
            },
          },
        }))
      }

      const handleAstarTerminalStatus = async (
        status: Awaited<ReturnType<typeof fetchRealAstarDemoStatus>>,
        latestScenario: MissionScenario,
        allowAutoAdvance = true,
      ) => {
        const queueResult = applyAstarQueueProgress(latestScenario, status)
        const transitionNote =
          queueResult.scenario.runtime.autoFlowNote ??
          status.astar.note ??
          '系统已记录当前任务结果。'

        setAstarScenarioState(
          queueResult.scenario,
          queueResult.hasNextTask && allowAutoAdvance
            ? 'connecting'
            : mapAstarDemoStatusToStreamStatus(status),
          transitionNote,
        )

        if (queueResult.hasNextTask && allowAutoAdvance) {
          setPendingAstarState(
            `上一项任务已结束，系统正在推进 ${queueResult.nextTaskTitle}。`,
            'astar-start',
          )

          try {
            const nextStatus = await startRealAstarDemo(queueResult.scenario)
            const nextScenario = applyRemoteAstarStatus(nextStatus)

            if (shouldPollAstarStatus(nextStatus)) {
              scheduleAstarPolling()
              return
            }

            clearStreamTimers(scenario.id)

            if (nextStatus.astar.state === 'completed' || nextStatus.astar.state === 'failed') {
              await handleAstarTerminalStatus(nextStatus, nextScenario, true)
            }
          } catch (error) {
            clearStreamTimers(scenario.id)
            applyRemoteAstarError(
              '下一项任务暂未启动',
              error instanceof Error
                ? error.message
                : '系统暂时未能推进下一项任务，请稍后重试。',
            )
          }

          return
        }

        if (!queueResult.hasNextTask) {
          await get().refreshReportSummary(queueResult.scenario)
        }
      }

      const scheduleAstarPolling = () => {
        clearStreamTimers(scenario.id)

        const poll = async () => {
          try {
            const status = await fetchRealAstarDemoStatus()
            const nextScenario = applyRemoteAstarStatus(status)

            if (shouldPollAstarStatus(status)) {
              const handle = window.setTimeout(() => {
                void poll()
              }, 1500)
              streamHandles[scenario.id] = [handle]
              return
            }

            clearStreamTimers(scenario.id)

            if (status.astar.state === 'completed' || status.astar.state === 'failed') {
              await handleAstarTerminalStatus(status, nextScenario, true)
            }
          } catch (_error) {
            clearStreamTimers(scenario.id)
            applyRemoteAstarError(
              '任务状态同步稍后继续',
              '系统暂时未拿到本次真实演示的最新状态，稍后可再次查看当前任务结果。',
            )
          }
        }

        const handle = window.setTimeout(() => {
          void poll()
        }, 1200)

        streamHandles[scenario.id] = [handle]
      }

      if (actionId === 'astar-open-scene') {
        setPendingAstarState('城市任务环境正在打开。', 'astar-open-scene')

        void openUe4ForAstarDemo()
          .then((status) => {
            applyRemoteAstarStatus(status)

            if (shouldPollAstarStatus(status)) {
              scheduleAstarPolling()
            } else {
              clearStreamTimers(scenario.id)
            }
          })
          .catch(() => {
            clearStreamTimers(scenario.id)
            applyRemoteAstarError(
              '外部场景暂未打开',
              '当前未能成功打开城市任务环境，请确认本地演示环境可用后重试。',
            )
          })

        return
      }

      if (actionId === 'astar-start') {
        if (current.parsedMission.contract?.executionReadiness === 'blocked') {
          applyRemoteAstarError('任务条件待接通', 'M0 已记录任务约束，但执行适配尚未完成；本次任务没有启动。')
          return
        }
        const preparedScenario = prepareAstarExecutionQueue(current)
        set((store) => ({
          scenarios: {
            ...store.scenarios,
            [scenario.id]: preparedScenario,
          },
        }))
        setPendingAstarState('A* 演示正在准备，系统将同步本次任务结果。', 'astar-start')

        void startRealAstarDemo(preparedScenario)
          .then((status) => {
            const nextScenario = applyRemoteAstarStatus(status)

            if (shouldPollAstarStatus(status)) {
              scheduleAstarPolling()
              return
            }

            clearStreamTimers(scenario.id)

            if (status.astar.state === 'completed' || status.astar.state === 'failed') {
              void handleAstarTerminalStatus(status, nextScenario, true)
            }
          })
          .catch((error) => {
            clearStreamTimers(scenario.id)
            applyRemoteAstarError(
              '任务演示暂未启动',
              error instanceof Error
                ? error.message
                : '当前未能启动真实 A* 演示，请稍后重试。',
            )
          })

        return
      }

      if (actionId === 'astar-stop') {
        clearStreamTimers(scenario.id)
        setPendingAstarState('系统正在结束当前 A* 演示。', 'astar-stop')

        void stopRealAstarDemo()
          .then((status) => {
            const nextScenario = applyRemoteAstarStatus(status)

            if (status.astar.state === 'completed' || status.astar.state === 'failed') {
              void handleAstarTerminalStatus(status, nextScenario, false)
            }
          })
          .catch(() => {
            applyRemoteAstarError(
              '任务暂未停止',
              '系统暂时未能结束当前 A* 演示，请稍后重试。',
            )
          })

        return
      }
    }

    if (scenario.id === 'rl') {
      const shouldTrackRlStatus = (status: Awaited<ReturnType<typeof fetchRealRlDemoStatus>>) =>
        status.ue4.state === 'launching' ||
        status.rl.state === 'starting' ||
        status.rl.state === 'opening_scene' ||
        status.rl.state === 'waiting_rpc' ||
        status.rl.state === 'ground_ready' ||
        status.rl.state === 'takeoff' ||
        status.rl.state === 'climb_to_cruise' ||
        status.rl.state === 'rl_cruise' ||
        status.rl.state === 'goal_reached' ||
        status.rl.state === 'scripted_landing' ||
        ((status.rl.state === 'completed' || status.rl.state === 'failed') &&
          !status.rl.reportReady)

      const buildPendingRlControls = (
        controls: MissionScenario['controls'],
        pendingActionId: string,
      ) =>
        controls.map((action) => {
          if (action.id === 'rl-open-scene' && pendingActionId === 'rl-open-scene') {
            return {
              ...action,
              label: '场景启动中',
              hint: '城市演示环境正在打开',
              state: 'disabled' as const,
            }
          }

          if (action.id === 'rl-start' && pendingActionId === 'rl-start') {
            return {
              ...action,
              label: '执行中',
              hint: '真实 RL 演示正在准备',
              state: 'disabled' as const,
            }
          }

          if (action.id === 'rl-stop') {
            return {
              ...action,
              state:
                pendingActionId === 'rl-start' || pendingActionId === 'rl-stop'
                  ? ('secondary' as const)
                  : action.state,
            }
          }

          return action
        })

      const setPendingRlState = (
        note: string,
        pendingActionId: 'rl-open-scene' | 'rl-start' | 'rl-stop',
        tone: 'neutral' | 'highlight' = 'neutral',
      ) => {
        set((store) => {
          const latest = cloneScenario(store.scenarios[scenario.id] ?? scenario)
          const nextScenario = appendAssistantMessage(
            {
              ...latest,
              controls: buildPendingRlControls(latest.controls, pendingActionId),
              runtime: {
                ...latest.runtime,
                autoFlowNote: note,
                windowState: {
                  ...latest.runtime.windowState,
                  ue4:
                    pendingActionId === 'rl-open-scene' || pendingActionId === 'rl-start'
                      ? 'requested'
                      : latest.runtime.windowState.ue4,
                },
              },
            },
            pendingActionId === 'rl-start' ? '任务演示准备中' : '外部场景状态已更新',
            note,
            tone,
          )

          return {
            scenarios: {
              ...store.scenarios,
              [scenario.id]: nextScenario,
            },
            phaseThreeRuntime: {
              ...store.phaseThreeRuntime,
              [scenario.id]: {
                ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
                streamStatus: pendingActionId === 'rl-stop' ? 'paused' : 'connecting',
                sourceMode: 'remote_api',
                lastUpdatedAt: timestamp(),
                lastNote: note,
              },
            },
          }
        })
      }

      const applyRemoteRlStatus = (
        status: Awaited<ReturnType<typeof fetchRealRlDemoStatus>>,
      ) => {
        const latest = cloneScenario(get().scenarios[scenario.id] ?? scenario)
        const nextScenario = applyRlDemoStatusToScenario(latest, status)

        set((store) => ({
          scenarios: {
            ...store.scenarios,
            [scenario.id]: nextScenario,
          },
          phaseThreeRuntime: {
            ...store.phaseThreeRuntime,
            [scenario.id]: {
              ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
              streamStatus: mapRlDemoStatusToStreamStatus(status),
              sourceMode: 'remote_api',
              lastUpdatedAt: timestamp(),
              lastNote:
                nextScenario.runtime.autoFlowNote ??
                status.rl.note ??
                status.ue4.note ??
                '真实演示状态已更新。',
            },
          },
        }))

        return nextScenario
      }

      const applyRemoteRlError = (title: string, body: string) => {
        set((store) => {
          const latest = cloneScenario(store.scenarios[scenario.id] ?? scenario)
          const nextScenario = appendAssistantMessage(
            {
              ...latest,
              runtime: {
                ...latest.runtime,
                autoFlowNote: body,
              },
            },
            title,
            body,
            'warning',
          )

          return {
            scenarios: {
              ...store.scenarios,
              [scenario.id]: nextScenario,
            },
            phaseThreeRuntime: {
              ...store.phaseThreeRuntime,
              [scenario.id]: {
                ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
                streamStatus: 'paused',
                sourceMode: 'remote_api',
                lastUpdatedAt: timestamp(),
                lastNote: body,
              },
            },
          }
        })
      }

      const scheduleRlPolling = (delayMs = 1600) => {
        clearStreamTimers(scenario.id)

        const handle = window.setTimeout(async () => {
          try {
            const status = await fetchRealRlDemoStatus()
            const nextScenario = applyRemoteRlStatus(status)

            if (shouldTrackRlStatus(status)) {
              scheduleRlPolling(1800)
              return
            }

            clearStreamTimers(scenario.id)

            if (
              (status.rl.state === 'completed' || status.rl.state === 'failed') &&
              status.rl.reportReady
            ) {
              clearSocketHandle(scenario.id)
              void get().refreshReportSummary(nextScenario)
            }
          } catch (_error) {
            clearStreamTimers(scenario.id)
            clearSocketHandle(scenario.id)
            applyRemoteRlError(
              '任务状态同步稍后继续',
              '系统暂时未拿到本次真实演示的最新状态，稍后可再次查看当前任务结果。',
            )
          }
        }, delayMs)

        streamHandles[scenario.id] = [handle]
      }

      const attachRlSocket = () => {
        clearSocketHandle(scenario.id)

        socketHandles[scenario.id] = subscribeRealRlDemoStatus(
          (status) => {
            const nextScenario = applyRemoteRlStatus(status)

            if (!shouldTrackRlStatus(status)) {
              clearStreamTimers(scenario.id)

              if (
                (status.rl.state === 'completed' || status.rl.state === 'failed') &&
                status.rl.reportReady
              ) {
                clearSocketHandle(scenario.id)
                void get().refreshReportSummary(nextScenario)
              }
            }
          },
          {
            onClose: () => {
              socketHandles[scenario.id] = null
              const latest = get().scenarios[scenario.id] ?? scenario
              if (
                latest.runtime.status === 'running' ||
                latest.runtime.executionPhase === 'ground_ready' ||
                latest.runtime.executionPhase === 'takeoff' ||
                latest.runtime.executionPhase === 'climb_to_cruise' ||
                latest.runtime.executionPhase === 'rl_cruise' ||
                latest.runtime.executionPhase === 'goal_reached' ||
                latest.runtime.executionPhase === 'scripted_landing'
              ) {
                scheduleRlPolling(900)
              }
            },
            onError: () => {
              if (!streamHandles[scenario.id]?.length) {
                scheduleRlPolling(900)
              }
            },
          },
        )
      }

      if (actionId === 'rl-open-scene') {
        setPendingRlState('城市场景正在打开。', 'rl-open-scene')

        void openUe4ForRlDemo()
          .then((status) => {
            applyRemoteRlStatus(status)

            if (shouldTrackRlStatus(status)) {
              attachRlSocket()
              scheduleRlPolling()
            } else {
              clearScenarioRealtime(scenario.id)
            }
          })
          .catch(() => {
            clearScenarioRealtime(scenario.id)
            applyRemoteRlError(
              '外部场景暂未打开',
              '当前未能成功打开城市场景，请确认本地演示环境可用后重试。',
            )
          })

        return
      }

      if (actionId === 'rl-start') {
        if (current.parsedMission.contract?.executionReadiness === 'blocked') {
          applyRemoteRlError('任务条件待接通', 'M0 已记录任务约束，但执行适配尚未完成；本次任务没有启动。')
          return
        }
        setPendingRlState('RL 演示正在准备，系统将同步本次任务结果。', 'rl-start')

        void startRealRlDemo(current)
          .then((status) => {
            const nextScenario = applyRemoteRlStatus(status)

            if (shouldTrackRlStatus(status)) {
              attachRlSocket()
              scheduleRlPolling()
              return
            }

            clearScenarioRealtime(scenario.id)

            if (
              (status.rl.state === 'completed' || status.rl.state === 'failed') &&
              status.rl.reportReady
            ) {
              void get().refreshReportSummary(nextScenario)
            }
          })
          .catch((error) => {
            clearScenarioRealtime(scenario.id)
            applyRemoteRlError(
              '任务演示暂未启动',
              error instanceof Error
                ? error.message
                : '当前未能启动真实 RL 演示，请稍后重试。',
            )
          })

        return
      }

      if (actionId === 'rl-stop') {
        clearScenarioRealtime(scenario.id)
        setPendingRlState('系统正在结束当前 RL 演示。', 'rl-stop')

        void stopRealRlDemo()
          .then((status) => {
            const nextScenario = applyRemoteRlStatus(status)

            if (
              (status.rl.state === 'completed' || status.rl.state === 'failed') &&
              status.rl.reportReady
            ) {
              void get().refreshReportSummary(nextScenario)
            }
          })
          .catch(() => {
            applyRemoteRlError(
              '任务暂未停止',
              '系统暂时未能结束当前 RL 演示，请稍后重试。',
            )
          })

        return
      }
    }

    if (actionId.endsWith('-reset')) {
      get().resetScenario(scenario)
      return
    }

    if (actionId.endsWith('-stop') || actionId.endsWith('-hold')) {
      clearScenarioRealtime(scenario.id)

      set((store) => ({
        scenarios: {
          ...store.scenarios,
          [scenario.id]: appendAssistantMessage(
            syncControlStates(current, 'paused'),
            '执行流已暂停',
            '当前只暂停前端侧 local execution stream，不会影响任何真实训练或执行进程。',
            'warning',
          ),
        },
        phaseThreeRuntime: {
          ...store.phaseThreeRuntime,
          [scenario.id]: {
            ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
            streamStatus: 'paused',
            lastUpdatedAt: timestamp(),
            lastNote: 'Local execution stream paused.',
          },
        },
      }))
      return
    }

    if (actionId.endsWith('-start')) {
      const frames = buildExecutionFrames(current)

      if (!frames.length) {
        set((store) => ({
          scenarios: {
            ...store.scenarios,
            [scenario.id]: appendAssistantMessage(
              current,
              '执行链仍为预留',
              'Hybrid 目前只保留入口与架构位置，尚未进入真实执行链联调。',
              'warning',
            ),
          },
          phaseThreeRuntime: {
            ...store.phaseThreeRuntime,
            [scenario.id]: {
              ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
              streamStatus: 'idle',
              lastUpdatedAt: timestamp(),
              lastNote: 'This strategy keeps a reserved execution placeholder.',
            },
          },
        }))
        return
      }

      clearStreamTimers(scenario.id)

      set((store) => ({
        scenarios: {
          ...store.scenarios,
          [scenario.id]: syncControlStates(current, 'connecting'),
        },
        phaseThreeRuntime: {
          ...store.phaseThreeRuntime,
          [scenario.id]: {
            ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
            streamStatus: 'connecting',
            lastUpdatedAt: timestamp(),
            lastNote: 'Local execution stream is connecting.',
          },
        },
      }))

      streamHandles[scenario.id] = frames.map((frame, frameIndex) =>
        window.setTimeout(() => {
          const latest = cloneScenario(get().scenarios[scenario.id] ?? scenario)
          const livePoint = selectRoutePoint(latest, frame.progress)
          const nextScenario = syncControlStates(
            {
              ...latest,
              assistantState: 'planned',
              runtime: {
                ...latest.runtime,
                status: frame.taskStatus,
                executionPhase: frame.executionPhase,
                progress: frame.progress,
                goalDistance: frame.goalDistance,
                position: livePoint,
              },
              route: {
                ...latest.route,
                live: livePoint,
              },
              events: [
                {
                  id: `${scenario.id}-stream-${frame.executionPhase}-${frameIndex}`,
                  title: frame.executionPhase,
                  detail: frame.note,
                  timestamp: new Date().toLocaleTimeString('zh-CN', {
                    hour: '2-digit',
                    minute: '2-digit',
                  }),
                  severity: frame.taskStatus === 'completed' ? 'success' : 'info',
                  status: frame.taskStatus === 'completed' ? 'completed' : 'active',
                },
                ...latest.events.slice(0, 5),
              ],
              assistantMessages: [frame.message, ...latest.assistantMessages.slice(0, 3)],
              report: {
                ...latest.report,
                success: frame.taskStatus === 'completed' ? true : latest.report.success,
                nextStep:
                  frame.taskStatus === 'completed'
                    ? '下一步可把本地 execution stream 替换为真实 WebSocket / mission status backend。'
                    : latest.report.nextStep,
              },
            },
            frameIndex === frames.length - 1 ? 'completed' : 'streaming',
          )

          set((store) => ({
            scenarios: {
              ...store.scenarios,
              [scenario.id]: nextScenario,
            },
            phaseThreeRuntime: {
              ...store.phaseThreeRuntime,
              [scenario.id]: {
                ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
                streamStatus: frameIndex === frames.length - 1 ? 'completed' : 'streaming',
                lastUpdatedAt: timestamp(),
                lastNote: frame.note,
              },
            },
          }))
        }, frame.delayMs),
      )

      return
    }

    const noteScenario = appendAssistantMessage(
      current,
      '本地操作说明',
      `已记录 ${actionId}，当前仅更新前端侧说明与状态，不触发浏览器外部工具或真实执行接口。`,
      'neutral',
    )

    set((store) => ({
      scenarios: {
        ...store.scenarios,
        [scenario.id]: noteScenario,
      },
      phaseThreeRuntime: {
        ...store.phaseThreeRuntime,
        [scenario.id]: {
          ...(store.phaseThreeRuntime[scenario.id] ?? createPhaseThreeRuntimeState()),
          lastUpdatedAt: timestamp(),
          lastNote: `Handled local control action ${actionId}.`,
        },
      },
    }))
  },
}))
