import { emulateTaskParsing, emulateVoiceTranscription } from '@/services/phaseThreeLocalBridge'
import { attachMissionContract } from '@/services/missionAudit'
import { findFormalPoiById } from '@/services/poiCatalog'
import {
  parseTask,
  speakText,
  summarizeReport,
  transcribeVoice,
} from '@/services/phaseThreeApi'
import type { MissionScenario, MissionTask, StrategyId } from '@/types/mission'
import type { PhaseThreeRuntimeState, PhaseThreeVoiceResult } from '@/types/phaseThree'
import type {
  NormalizedVoiceTranscription,
  ParsedTaskSelection,
  ReportSummaryApiRequest,
  ReportSummaryApiResponse,
  VoiceSpeakApiRequest,
  VoiceSpeakApiResponse,
  VoiceTranscribeApiRequest,
} from '@/types/phaseThreeApi'

type RuntimeSourceMode = Extract<
  PhaseThreeRuntimeState['sourceMode'],
  'remote_api' | 'fallback_local'
>

interface PhaseThreeBridgeResult {
  scenario: MissionScenario
  note: string
  sourceMode: RuntimeSourceMode
}

interface PhaseThreeVoiceBridgeResult extends PhaseThreeVoiceResult {
  transcription: NormalizedVoiceTranscription
  sourceMode: RuntimeSourceMode
}

const strategyLabels: Record<StrategyId, string> = {
  astar: 'A* Live',
  rl: 'RL Live',
  simpleavoid: 'SimpleAvoid Showcase',
  hybrid: 'Hybrid',
}

const reportPayloadNoisePattern =
  /(success rate|crash rate|成功率|崩溃率|超时率|航高度带|adapter|bridge|fallback|emulator|phase|catalog|poi 来源|来源|更新时间|\/api\/|planned_path|trajectory|results\.npy|traj_eval|ue4|pyqt|websocket|ws\/)/i

function cloneScenario(scenario: MissionScenario) {
  return structuredClone(scenario)
}

function getTaskAltitude(strategyId: StrategyId, poiId: string) {
  const poi = findFormalPoiById(poiId)

  if (!poi) {
    return null
  }

  const altitude =
    strategyId === 'rl' ? poi.altitudeProfiles.rl : poi.altitudeProfiles.astar

  return {
    poi,
    altitude,
  }
}

function applyMissionStartPoi(
  scenario: MissionScenario,
  strategyId: StrategyId,
  startPoiId: string | undefined,
) {
  if (!startPoiId) {
    return scenario
  }

  const resolvedPoi = getTaskAltitude(strategyId, startPoiId)

  if (!resolvedPoi) {
    return scenario
  }

  scenario.parsedMission.startPoiId = resolvedPoi.poi.id
  const startPoint: [number, number, number] = [
    resolvedPoi.poi.coordXyM[0],
    resolvedPoi.poi.coordXyM[1],
    resolvedPoi.altitude,
  ]

  scenario.route.start = {
    x: startPoint[0],
    y: startPoint[1],
    z: startPoint[2],
  }
  scenario.route.live = {
    x: startPoint[0],
    y: startPoint[1],
    z: startPoint[2],
  }
  scenario.runtime.position = {
    x: startPoint[0],
    y: startPoint[1],
    z: startPoint[2],
  }

  return scenario
}

function toMissionTask(
  selection: ParsedTaskSelection,
  strategyId: StrategyId,
  index: number,
): MissionTask | null {
  const resolvedPoi = getTaskAltitude(strategyId, selection.poiId)

  if (!resolvedPoi) {
    return null
  }

  return {
    id: `phase3-${resolvedPoi.poi.id}-${index + 1}`,
    title: selection.title.trim() || `前往 ${resolvedPoi.poi.displayName}`,
    priority: index + 1,
    poiId: resolvedPoi.poi.id,
    coord: [
      resolvedPoi.poi.coordXyM[0],
      resolvedPoi.poi.coordXyM[1],
      resolvedPoi.altitude,
    ],
    reason: selection.reason.trim() || `优先前往 ${resolvedPoi.poi.displayName}`,
    status: index === 0 ? 'active' : 'queued',
  }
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

function getReportStatusLabel(scenario: MissionScenario) {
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

function getPresentationRole(scenario: MissionScenario) {
  if (scenario.id === 'astar') {
    return '稳定主执行链'
  }

  if (scenario.id === 'rl') {
    return '智能增强演示'
  }

  if (scenario.id === 'simpleavoid') {
    return '补充展示入口'
  }

  return '未来能力预览'
}

function getExecutionNarrative(scenario: MissionScenario) {
  if (scenario.id === 'astar') {
    return '承担自然语言任务解析后的主任务执行闭环，默认用于稳定答辩展示。'
  }

  if (scenario.id === 'rl') {
    return '用于展示中心喷泉草坪至楼顶太阳能板群短路线下的动态避障、实时响应与目标接近能力，不承担当前系统主闭环。'
  }

  if (scenario.id === 'simpleavoid') {
    return '作为轻量补充展示，用于辅助说明避障表现。'
  }

  return '作为未来系统能力预览，用于说明后续整合方向。'
}

function buildParseMessage(
  scenario: MissionScenario,
  taskTitles: string[],
  recommendedStrategy: StrategyId,
  clarificationNeeded: boolean,
) {
  if (clarificationNeeded) {
    return {
      title: '任务信息待补充',
      body: '系统已完成初步理解，请补充更明确的目标名称或任务范围后再次解析。',
      tone: 'warning' as const,
    }
  }

  const taskSummary = taskTitles.slice(0, 3).join(' / ')
  const strategyHint =
    recommendedStrategy === scenario.id
      ? ''
      : ` 推荐展示策略为 ${strategyLabels[recommendedStrategy]}。`

  return {
    title: '任务解析已更新',
    body: taskSummary
      ? `系统已确认本轮任务顺序：${taskSummary}。${strategyHint}`.trim()
      : `系统已更新任务说明与执行顺序。${strategyHint}`.trim(),
    tone: 'highlight' as const,
  }
}

function applyRemoteTaskParse(
  scenario: MissionScenario,
  draftText: string,
  response: {
    intent: string
    recommendedStrategy: StrategyId
    clarificationNeeded: boolean
    reasoningSummary: string
    startPoiId?: string
    tasks: ParsedTaskSelection[]
  },
) {
  const next = cloneScenario(scenario)
  const nextTasks = response.tasks
    .sort((left, right) => left.priority - right.priority)
    .map((task, index) => toMissionTask(task, scenario.id, index))
    .filter((task): task is MissionTask => Boolean(task))

  next.taskInput.text = draftText
  next.assistantState = response.clarificationNeeded ? 'clarification_needed' : 'planned'
  next.parsedMission.intent = response.intent.trim() || next.parsedMission.intent
  next.parsedMission.clarificationNeeded = response.clarificationNeeded
  next.parsedMission.reasoningSummary =
    response.reasoningSummary.trim() || next.parsedMission.reasoningSummary
  next.parsedMission.commandHint = response.clarificationNeeded
    ? '请补充更明确的目标名称或任务范围。'
    : '任务顺序已更新，可继续进入展示执行。'

  if (nextTasks.length > 0) {
    next.parsedMission.tasks = nextTasks
  }

  applyMissionStartPoi(next, scenario.id, response.startPoiId)

  const message = buildParseMessage(
    scenario,
    nextTasks.map((task) => task.title),
    response.recommendedStrategy,
    response.clarificationNeeded,
  )

  next.assistantMessages = [
    {
      id: `${scenario.id}-remote-parse-${Date.now()}`,
      role: 'agent',
      title: message.title,
      body: message.body,
      timestamp: new Date().toLocaleTimeString('zh-CN', {
        hour: '2-digit',
        minute: '2-digit',
      }),
      tone: message.tone,
    },
    ...next.assistantMessages.slice(0, 3),
  ]

  next.report.aiSummary = undefined

  return next
}

function buildReportSummaryRequest(scenario: MissionScenario): ReportSummaryApiRequest {
  const currentTaskTitle = getCurrentTaskTitle(scenario)
  const cleanedEvents = scenario.events
    .map((event) => ({
      title: event.title,
      detail: reportPayloadNoisePattern.test(event.detail)
        ? '系统已记录当前阶段结果。'
        : event.detail,
    }))
    .filter((event) => !reportPayloadNoisePattern.test(`${event.title} ${event.detail}`))
    .slice(0, 4)
  const cleanedMetrics = scenario.report.metrics
    .filter((metric) => !reportPayloadNoisePattern.test(`${metric.label} ${metric.note}`))
    .slice(0, 5)
  const cleanedFacts = scenario.report.factSummary
    .filter((fact) => !reportPayloadNoisePattern.test(`${fact.label} ${fact.value}`))
    .slice(0, 4)
  const cleanedHighlights = scenario.report.highlights
    .filter((highlight) => !reportPayloadNoisePattern.test(highlight))
    .slice(0, 4)

  return {
    scenarioId: scenario.id,
    strategyLabel: scenario.label,
    presentationRole: getPresentationRole(scenario),
    executionNarrative: getExecutionNarrative(scenario),
    sceneId: scenario.scene,
    missionIntent: scenario.parsedMission.intent,
    currentTaskTitle,
    statusLabel: getReportStatusLabel(scenario),
    durationSec: scenario.report.durationSec,
    completedTargets: scenario.report.completedTargets,
    failedTargets: scenario.report.failedTargets,
    metrics: cleanedMetrics,
    facts: cleanedFacts,
    highlights: cleanedHighlights,
    events: cleanedEvents,
  }
}

function applyRemoteReportSummary(
  scenario: MissionScenario,
  response: ReportSummaryApiResponse,
) {
  const next = cloneScenario(scenario)

  next.report.aiSummary = {
    heroSummary: response.heroSummary,
    executiveSummary: response.executiveSummary,
    llmSummary: response.llmSummary,
    recommendation: response.recommendation,
    highlights: response.highlights,
  }
  next.report.llmSummary = response.llmSummary

  return next
}

export async function runTaskParseWithFallback(
  scenario: MissionScenario,
  draftText: string,
): Promise<PhaseThreeBridgeResult> {
  try {
    const response = await parseTask({
      text: draftText,
      sceneId: scenario.scene,
      currentStrategyId: scenario.id,
      currentIntent: scenario.parsedMission.intent,
      maxTasks: scenario.id === 'rl' ? 1 : 5,
    })

    if (response.tasks.length === 0) {
      throw new Error('Remote task parse returned no valid formal POI selections.')
    }

    return {
      scenario: await attachMissionContract(applyRemoteTaskParse(scenario, draftText, response), draftText, 'parsed_request'),
      note: 'Remote task parse completed successfully.',
      sourceMode: 'remote_api',
    }
  } catch (error) {
    const fallback = emulateTaskParsing(scenario, draftText)

    return {
      scenario: await attachMissionContract(fallback.scenario, draftText, 'local_fallback'),
      note:
        error instanceof Error
          ? `Remote task parse failed; local fallback used. ${error.message}`
          : 'Remote task parse failed; local fallback used.',
      sourceMode: 'fallback_local',
    }
  }
}

export async function summarizeReportWithFallback(
  scenario: MissionScenario,
): Promise<PhaseThreeBridgeResult> {
  try {
    const response = await summarizeReport(buildReportSummaryRequest(scenario))

    return {
      scenario: applyRemoteReportSummary(scenario, response),
      note: 'Remote report summary completed successfully.',
      sourceMode: 'remote_api',
    }
  } catch (error) {
    const fallback = cloneScenario(scenario)
    fallback.report.aiSummary = undefined

    return {
      scenario: fallback,
      note:
        error instanceof Error
          ? `Remote report summary failed; local fallback used. ${error.message}`
          : 'Remote report summary failed; local fallback used.',
      sourceMode: 'fallback_local',
    }
  }
}

export async function transcribeVoiceWithFallback(
  scenario: MissionScenario,
  request: VoiceTranscribeApiRequest,
): Promise<PhaseThreeVoiceBridgeResult> {
  try {
    const transcription = await transcribeVoice(request)
    const next = cloneScenario(scenario)

    next.taskInput.voiceText = transcription.text

    return {
      scenario: next,
      note: 'Remote voice transcription completed successfully.',
      sourceMode: 'remote_api',
      transcription,
    }
  } catch (error) {
    const fallback = emulateVoiceTranscription(scenario)

    return {
      scenario: fallback.scenario,
      note:
        error instanceof Error
          ? `Remote voice transcription failed; local fallback used. ${error.message}`
          : 'Remote voice transcription failed; local fallback used.',
      sourceMode: 'fallback_local',
      transcription: {
        text: fallback.scenario.taskInput.voiceText,
        language: 'zh',
      },
    }
  }
}

export function speakTextViaBridge(request: VoiceSpeakApiRequest): Promise<VoiceSpeakApiResponse> {
  return speakText(request)
}
