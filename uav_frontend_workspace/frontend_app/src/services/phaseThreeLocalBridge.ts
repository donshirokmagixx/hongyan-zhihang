import { getFormalPoiCatalog } from '@/services/poiCatalog'
import type { MissionScenario, MissionTask, PoiCatalogEntry } from '@/types/mission'
import type {
  PhaseThreeExecutionFrame,
  PhaseThreeParseResult,
  PhaseThreeRuntimeState,
  PhaseThreeVoiceResult,
} from '@/types/phaseThree'

function nowLabel() {
  return new Date().toLocaleTimeString('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function cloneScenario(scenario: MissionScenario) {
  return structuredClone(scenario)
}

function toTask(
  poi: PoiCatalogEntry,
  priority: number,
  strategy: MissionScenario['id'],
  title?: string,
  reason?: string,
): MissionTask {
  const altitude =
    strategy === 'rl' ? poi.altitudeProfiles.rl : poi.altitudeProfiles.astar

  return {
    id: `phase3-${poi.id}`,
    title: title?.trim() || `前往 ${poi.displayName}`,
    priority,
    poiId: poi.id,
    coord: [poi.coordXyM[0], poi.coordXyM[1], altitude],
    reason: reason?.trim() || `Local parser matched formal POI catalog entry ${poi.id}.`,
    status: priority === 1 ? 'active' : 'queued',
  }
}

const taskClauseSeparators = /(?:然后|再继续|继续对|继续前往|随后|接着|最后|之后|完成后|结束后)/g

function normalizeMatchText(value: string) {
  return value
    .toLowerCase()
    .replace(/[\s,.;:!?()[\]{}"'`~@#$%^&*_+=<>|\\/，。；：！？、“”‘’（）【】《》]/g, '')
}

function splitTaskClauses(inputText: string) {
  return inputText
    .replace(taskClauseSeparators, '→')
    .split(/[，。；;\n\r→]+/)
    .map((segment) => segment.trim())
    .filter((segment) => segment.length >= 2)
}

function findPoiMentionsInClause(
  clauseText: string,
  formalPois: PoiCatalogEntry[],
): Array<{
  poi: PoiCatalogEntry
  firstMentionIndex: number
  strongestLabelLength: number
}> {
  const normalizedClause = normalizeMatchText(clauseText)

  if (!normalizedClause) {
    return []
  }

  const matches = formalPois
    .map((poi) => {
      const candidates = [poi.displayName, poi.scenarioName, poi.id, ...poi.aliases]
        .map((candidate) => normalizeMatchText(candidate))
        .filter((candidate) => candidate.length >= 2)
      const matchedLabels = candidates.filter((candidate) => normalizedClause.includes(candidate))

      if (!matchedLabels.length) {
        return null
      }

      const firstMentionIndex = Math.min(
        ...matchedLabels.map((label) => normalizedClause.indexOf(label)),
      )
      const strongestLabelLength = Math.max(...matchedLabels.map((label) => label.length))

      return {
        poi,
        firstMentionIndex,
        strongestLabelLength,
      }
    })
    .filter(
      (
        item,
      ): item is {
        poi: PoiCatalogEntry
        firstMentionIndex: number
        strongestLabelLength: number
      } => Boolean(item),
    )
    .sort((left, right) => {
      if (left.firstMentionIndex !== right.firstMentionIndex) {
        return left.firstMentionIndex - right.firstMentionIndex
      }

      return right.strongestLabelLength - left.strongestLabelLength
    })

  return matches
}

function buildTaskTitleFromClause(poi: PoiCatalogEntry, clauseText: string) {
  if (/(复核|确认|核查)/.test(clauseText)) {
    return `复核 ${poi.displayName}`
  }

  if (/(观察|视角|查看)/.test(clauseText)) {
    return `确认 ${poi.displayName}周边视角`
  }

  if (/(巡检|检查)/.test(clauseText)) {
    return `巡检 ${poi.displayName}`
  }

  return `前往 ${poi.displayName}`
}

function buildTaskReasonFromClause(poi: PoiCatalogEntry, clauseText: string) {
  if (/(复核|确认|核查)/.test(clauseText)) {
    return `系统识别到“${poi.displayName}”的复核或确认要求，并将其保留为独立任务节点。`
  }

  if (/(观察|视角|查看)/.test(clauseText)) {
    return `系统识别到对“${poi.displayName}”周边视角的观察要求，并单独生成观察任务。`
  }

  if (/(巡检|检查)/.test(clauseText)) {
    return `系统识别到对“${poi.displayName}”的巡检要求，并按任务顺序加入队列。`
  }

  return `系统根据任务描述匹配到正式目标点“${poi.displayName}”，并加入当前任务队列。`
}

function isLaunchPreludeClause(
  clauseText: string,
  poiId: string,
  explicitStartPoiId: string | undefined,
) {
  if (!explicitStartPoiId || explicitStartPoiId !== poiId) {
    return false
  }

  const hasLaunchMarker = /(起飞|出发|发车)/.test(clauseText)
  const hasTaskMarker = /(前往|巡检|检查|复核|确认|观察|查看|抵达)/.test(clauseText)

  return hasLaunchMarker && !hasTaskMarker
}

function extractTasksFromInputText(
  inputText: string,
  strategy: MissionScenario['id'],
  explicitStartPoiId: string | undefined,
  maxTasks: number,
) {
  const catalog = getFormalPoiCatalog()
  const clauses = splitTaskClauses(inputText)
  const clauseTasks = clauses
    .flatMap((clauseText) =>
      findPoiMentionsInClause(clauseText, catalog.formalPois)
        .filter(
          (mention) => !isLaunchPreludeClause(clauseText, mention.poi.id, explicitStartPoiId),
        )
        .map((mention) =>
          toTask(
            mention.poi,
            1,
            strategy,
            buildTaskTitleFromClause(mention.poi, clauseText),
            buildTaskReasonFromClause(mention.poi, clauseText),
          ),
        ),
    )
    .slice(0, maxTasks)

  if (clauseTasks.length > 0) {
    return clauseTasks.map((task, index) => ({
      ...task,
      priority: index + 1,
      status: index === 0 ? ('active' as const) : ('queued' as const),
    }))
  }

  const normalized = normalizeMatchText(inputText)
  const matchedPois = catalog.formalPois
    .map((poi) => {
      const candidates = [poi.displayName, poi.scenarioName, poi.id, ...poi.aliases]
        .map((candidate) => normalizeMatchText(candidate))
        .filter((candidate) => candidate.length >= 2)
      const matchedLabels = candidates.filter((candidate) => normalized.includes(candidate))

      if (!matchedLabels.length) {
        return null
      }

      return {
        poi,
        firstMentionIndex: Math.min(
          ...matchedLabels.map((candidate) => normalized.indexOf(candidate)),
        ),
      }
    })
    .filter((item): item is { poi: PoiCatalogEntry; firstMentionIndex: number } => Boolean(item))
    .sort((left, right) => left.firstMentionIndex - right.firstMentionIndex)
    .slice(0, maxTasks)

  return matchedPois.map(({ poi }, index) =>
    toTask(
      poi,
      index + 1,
      strategy,
      `前往 ${poi.displayName}`,
      `系统根据输入文本中的正式目标点匹配到“${poi.displayName}”，并将其加入任务队列。`,
    ),
  )
}

function inferIntent(inputText: string, fallback: string) {
  if (inputText.includes('配送') || inputText.includes('delivery')) {
    return '城市配送任务'
  }

  if (inputText.includes('交通') || inputText.includes('巡检') || inputText.includes('inspection')) {
    return '城市巡检任务'
  }

  if (inputText.includes('演示') || inputText.includes('demo')) {
    return '城市演示任务'
  }

  return fallback
}

function inferExplicitStartPoi(
  inputText: string,
  strategy: MissionScenario['id'],
) {
  const catalog = getFormalPoiCatalog()
  const matches = catalog.formalPois
    .flatMap((poi) => {
      const labels = [...new Set([poi.displayName, poi.scenarioName, poi.id, ...poi.aliases])]
        .map((label) => label.trim())
        .filter(Boolean)
        .sort((left, right) => right.length - left.length)
      return labels.flatMap((label) => {
        const markers = [`从${label}`, `自${label}`, `由${label}`, `${label}起飞`, `${label}出发`]
        return markers
          .map((marker) => inputText.indexOf(marker))
          .filter((index) => index >= 0)
          .map((index) => ({
            poi,
            index,
            labelLength: label.length,
          }))
      })
    })
    .filter((match) => {
      if (strategy === 'astar') {
        return match.poi.capabilities.canLaunchAstar
      }

      if (strategy === 'rl') {
        return match.poi.capabilities.canLaunchRl
      }

      return true
    })
    .sort((left, right) => {
      if (left.index !== right.index) {
        return left.index - right.index
      }

      return right.labelLength - left.labelLength
    })

  return matches[0]?.poi ?? null
}

export function createPhaseThreeRuntimeState(
  note = 'Phase 3 local emulator ready.',
): PhaseThreeRuntimeState {
  return {
    parseStatus: 'idle',
    voiceStatus: 'idle',
    streamStatus: 'idle',
    sourceMode: 'local_emulator',
    lastUpdatedAt: null,
    lastNote: note,
  }
}

export function emulateTaskParsing(
  scenario: MissionScenario,
  draftText: string,
): PhaseThreeParseResult {
  const next = cloneScenario(scenario)
  const startPoi = inferExplicitStartPoi(draftText, scenario.id)
  const nextTasks = extractTasksFromInputText(
    draftText,
    scenario.id,
    startPoi?.id,
    scenario.id === 'rl' ? 1 : 5,
  )
  const matchedTaskCount = nextTasks.length

  next.taskInput.text = draftText
  next.assistantState = 'planned'
  next.parsedMission.intent = inferIntent(draftText, next.parsedMission.intent)
  next.parsedMission.startPoiId = startPoi?.id
  if (matchedTaskCount > 0) {
    next.parsedMission.tasks = nextTasks
  }
  if (startPoi) {
    const altitude =
      scenario.id === 'rl' ? startPoi.altitudeProfiles.rl : startPoi.altitudeProfiles.astar
    next.route.start = {
      x: startPoi.coordXyM[0],
      y: startPoi.coordXyM[1],
      z: altitude,
    }
    next.route.live = {
      x: startPoi.coordXyM[0],
      y: startPoi.coordXyM[1],
      z: altitude,
    }
    next.runtime.position = {
      x: startPoi.coordXyM[0],
      y: startPoi.coordXyM[1],
      z: altitude,
    }
  }
  next.parsedMission.clarificationNeeded = matchedTaskCount === 0 && draftText.length < 8
  next.parsedMission.reasoningSummary =
    matchedTaskCount > 0
      ? `Local parser matched ${matchedTaskCount} formal POI entries from the official catalog and rebuilt the task sequence for ${scenario.label}.`
      : 'Local parser kept the existing task list because no explicit formal POI alias was detected in the current draft.'
  next.parsedMission.commandHint =
    scenario.id === 'rl'
      ? '解析完成 -> 保持 phase chain 可见 -> 进入本地 execution stream'
      : '解析完成 -> 保持正式 POI 任务序列 -> 进入本地 execution stream'
  next.assistantMessages = [
    {
      id: `${scenario.id}-phase3-parse`,
      role: 'agent',
      title: '本地任务解析完成',
      body:
        matchedTaskCount > 0
          ? `已从正式 POI 目录中提取 ${nextTasks
              .map((task) => task.title)
              .join(' / ')}，并更新当前任务序列。`
          : '当前草稿未命中正式 POI 别名，已保留现有任务序列并等待后续真实 LLM bridge 接入。',
      timestamp: nowLabel(),
      tone: matchedTaskCount > 0 ? 'highlight' : 'warning',
    },
    ...next.assistantMessages.slice(0, 3),
  ]
  next.report.llmSummary = `${next.report.llmSummary} 当前报告会同步反映最新任务输入对应的目标顺序与任务结论。`
  next.report.nextStep =
    '后续可继续围绕任务顺序、关键目标与执行结果完善复盘。'

  return {
    scenario: next,
    note: matchedTaskCount > 0
      ? `Local parse matched ${matchedTaskCount} formal POIs.`
      : 'Local parse completed with fallback task list.',
  }
}

export function emulateVoiceTranscription(
  scenario: MissionScenario,
): PhaseThreeVoiceResult {
  const next = cloneScenario(scenario)
  const transcript = next.taskInput.voiceText || next.taskInput.text

  next.taskInput.voiceText = transcript
  next.assistantState = 'planned'
  next.assistantMessages = [
    {
      id: `${scenario.id}-phase3-voice`,
      role: 'system',
      title: '本地语音转写已生成',
      body: `当前 transcript 已写回任务输入区，可继续走解析与执行链演示。`,
      timestamp: nowLabel(),
      tone: 'neutral',
    },
    ...next.assistantMessages.slice(0, 3),
  ]

  return {
    scenario: next,
    note: 'Local ASR transcript ready.',
  }
}

export function buildExecutionFrames(
  scenario: MissionScenario,
): PhaseThreeExecutionFrame[] {
  const sequences: Record<MissionScenario['id'], PhaseThreeExecutionFrame[]> = {
    astar: [
      {
        delayMs: 150,
        executionPhase: 'route_locked',
        taskStatus: 'planned',
        progress: 0.74,
        goalDistance: 24,
        note: 'A* route locked by local execution emulator.',
        message: {
          id: 'astar-phase3-stream-1',
          role: 'system',
          title: 'A* 执行流已连接',
          body: 'Local execution stream 已接管 Mission Control 的任务状态更新，但仍不连接真实训练或执行进程。',
          timestamp: nowLabel(),
          tone: 'neutral',
        },
      },
      {
        delayMs: 1100,
        executionPhase: 'monitoring',
        taskStatus: 'running',
        progress: 0.88,
        goalDistance: 8.2,
        note: 'A* monitoring phase is active.',
        message: {
          id: 'astar-phase3-stream-2',
          role: 'agent',
          title: 'A* 路径执行推进',
          body: '前端执行链正在把路径锁定、监测和结果回写串成连续状态机。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
      {
        delayMs: 2200,
        executionPhase: 'completed',
        taskStatus: 'completed',
        progress: 1,
        goalDistance: 0.4,
        note: 'A* local execution stream completed.',
        message: {
          id: 'astar-phase3-stream-3',
          role: 'agent',
          title: 'A* 本地执行闭环完成',
          body: 'Mission Control 与 Mission Report 现可在前端侧共享同一条执行状态链。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
    ],
    rl: [
      {
        delayMs: 150,
        executionPhase: 'ground_ready',
        taskStatus: 'planned',
        progress: 0.14,
        goalDistance: 58,
        note: 'RL stream entered ground_ready.',
        message: {
          id: 'rl-phase3-stream-1',
          role: 'system',
          title: 'ground_ready',
          body: '本地执行流已进入 ground_ready，保持对真实 auto takeoff / landing 的保守表达。',
          timestamp: nowLabel(),
          tone: 'neutral',
        },
      },
      {
        delayMs: 900,
        executionPhase: 'takeoff',
        taskStatus: 'running',
        progress: 0.26,
        goalDistance: 52,
        note: 'RL stream entered takeoff.',
        message: {
          id: 'rl-phase3-stream-2',
          role: 'agent',
          title: 'takeoff',
          body: '前端状态机已开始表达起飞阶段，但这仍是本地 emulator，不代表真实执行侧闭环已完成。',
          timestamp: nowLabel(),
          tone: 'warning',
        },
      },
      {
        delayMs: 1700,
        executionPhase: 'climb_to_cruise',
        taskStatus: 'running',
        progress: 0.39,
        goalDistance: 44,
        note: 'RL stream entered climb_to_cruise.',
        message: {
          id: 'rl-phase3-stream-3',
          role: 'agent',
          title: 'climb_to_cruise',
          body: 'RL Live 的起飞后爬升阶段已被纳入前端统一状态机。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
      {
        delayMs: 2500,
        executionPhase: 'rl_cruise',
        taskStatus: 'running',
        progress: 0.63,
        goalDistance: 21,
        note: 'RL stream entered rl_cruise.',
        message: {
          id: 'rl-phase3-stream-4',
          role: 'agent',
          title: 'rl_cruise',
          body: '本地执行流正在演示 RL 中段巡航与避障状态回写。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
      {
        delayMs: 3300,
        executionPhase: 'goal_reached',
        taskStatus: 'running',
        progress: 0.82,
        goalDistance: 4.6,
        note: 'RL stream entered goal_reached.',
        message: {
          id: 'rl-phase3-stream-5',
          role: 'system',
          title: 'goal_reached',
          body: '目标已到达，前端已准备承接后续 scripted landing 的真实执行反馈。',
          timestamp: nowLabel(),
          tone: 'neutral',
        },
      },
      {
        delayMs: 4100,
        executionPhase: 'scripted_landing',
        taskStatus: 'running',
        progress: 0.94,
        goalDistance: 1.2,
        note: 'RL stream entered scripted_landing.',
        message: {
          id: 'rl-phase3-stream-6',
          role: 'agent',
          title: 'scripted_landing',
          body: '前端执行链已具备 landing 阶段容器，后续可以直接接真实执行侧反馈。',
          timestamp: nowLabel(),
          tone: 'warning',
        },
      },
      {
        delayMs: 5000,
        executionPhase: 'completed',
        taskStatus: 'completed',
        progress: 1,
        goalDistance: 0.2,
        note: 'RL stream completed in local emulator.',
        message: {
          id: 'rl-phase3-stream-7',
          role: 'agent',
          title: 'RL 本地执行闭环完成',
          body: '当前是前端侧完整 phase chain 演示，等真实执行链 ready 后可直接替换数据源。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
    ],
    simpleavoid: [
      {
        delayMs: 200,
        executionPhase: 'showcase',
        taskStatus: 'running',
        progress: 0.7,
        goalDistance: 18,
        note: 'SimpleAvoid showcase stream running.',
        message: {
          id: 'simple-phase3-stream-1',
          role: 'system',
          title: 'SimpleAvoid showcase',
          body: '本地执行流已接管 SimpleAvoid 的轻量演示状态。',
          timestamp: nowLabel(),
          tone: 'neutral',
        },
      },
      {
        delayMs: 1500,
        executionPhase: 'completed',
        taskStatus: 'completed',
        progress: 1,
        goalDistance: 0.6,
        note: 'SimpleAvoid showcase completed.',
        message: {
          id: 'simple-phase3-stream-2',
          role: 'agent',
          title: 'SimpleAvoid 本地演示完成',
          body: '执行流、评估摘要与结果页现已共享同一条前端状态链。',
          timestamp: nowLabel(),
          tone: 'highlight',
        },
      },
    ],
    hybrid: [],
  }

  return sequences[scenario.id]
}
