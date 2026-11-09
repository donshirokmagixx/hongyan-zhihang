import fs from 'node:fs'
import path from 'node:path'
import { URL } from 'node:url'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'

type StrategyId = 'astar' | 'rl' | 'simpleavoid' | 'hybrid'

interface TaskParseApiRequest {
  text: string
  sceneId: string
  currentStrategyId: StrategyId
  currentIntent?: string
  maxTasks?: number
}

interface ParsedTaskSelection {
  title: string
  priority: number
  poiId: string
  reason: string
}

interface TaskParseApiResponse {
  intent: string
  recommendedStrategy: StrategyId
  clarificationNeeded: boolean
  reasoningSummary: string
  startPoiId?: string
  tasks: ParsedTaskSelection[]
}

interface ReportSummaryApiRequest {
  scenarioId: StrategyId
  strategyLabel: string
  presentationRole: string
  executionNarrative: string
  sceneId: string
  missionIntent: string
  currentTaskTitle: string
  statusLabel: string
  durationSec: number
  completedTargets: number
  failedTargets: number
  metrics: Array<{
    label: string
    value: string
    note: string
  }>
  facts: Array<{
    label: string
    value: string
  }>
  highlights: string[]
  events: Array<{
    title: string
    detail: string
  }>
}

interface ReportSummaryApiResponse {
  heroSummary: string
  executiveSummary: string
  llmSummary: string
  recommendation: string
  highlights: string[]
}

interface PoiCatalogEntry {
  id: string
  displayName: string
  scenarioName: string
  aliases: string[]
  featureType: string
  coordXyM: [number, number]
  preferredStrategy: string
  supportedStrategies: string[]
  allowedMissionTypes: string[]
  capabilities?: {
    canLaunchAstar: boolean
    canLaunchRl: boolean
  }
}

interface PhaseThreeApiPluginOptions {
  rootDir: string
  env: Record<string, string>
}

const strategyIds = new Set<StrategyId>(['astar', 'rl', 'simpleavoid', 'hybrid'])
const summaryBannedPattern =
  /(mock|adapter|fallback|emulator|phase|bridge|\/api\/|poi\s*catalog|catalog|websocket|ws\/|local eval|results\.npy|traj_eval|planned_path|trajectory|source path)/i
const poiLabelTrimSuffixes = ['区域', '片区', '群', '点位', '观测点', '观察点', '巡检点', '草坪']
const defaultTaskParseIntent = '城市任务执行'
const defaultTaskParseReasoning = '系统已根据正式目标目录完成任务整理。'
const defaultReportHeroSummary = '系统已完成当前任务结果汇总，报告聚焦任务完成度、关键结果与执行结论。'
const defaultReportExecutiveSummary = '本页用于集中查看当前任务的执行摘要、关键结果与系统结论。'
const defaultReportLlmSummary = '系统已根据当前任务结果生成中文汇报摘要。'
const defaultReportRecommendation = '建议在答辩中结合任务路径、目标完成度和执行节奏进行说明。'

const minPoiVariantLength = 4
const taskClauseSeparators = /(?:然后|再继续|继续对|继续前往|随后|接着|最后|之后|完成后|结束后)/g

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

function normalizeStrategy(value: unknown, fallback: StrategyId): StrategyId {
  if (typeof value !== 'string') {
    return fallback
  }

  const normalized = value.trim().toLowerCase() as StrategyId
  return strategyIds.has(normalized) ? normalized : fallback
}

function readFormalPoiCatalog(rootDir: string) {
  const catalogPath = path.resolve(rootDir, '..', 'city_environ_poi_catalog.v1.json')
  const rawCatalog = JSON.parse(fs.readFileSync(catalogPath, 'utf8')) as {
    formal_pois: Array<{
      id: string
      display_name: string
      scenario_name: string
      aliases: string[]
      feature_type: string
      coord_xy_m: [number, number]
      preferred_strategy: string
      supported_strategies: string[]
      allowed_mission_types: string[]
      capabilities?: {
        can_launch_astar?: boolean
        can_launch_rl?: boolean
      }
    }>
  }

  return rawCatalog.formal_pois.map<PoiCatalogEntry>((poi) => ({
    id: poi.id,
    displayName: poi.display_name,
    scenarioName: poi.scenario_name,
    aliases: poi.aliases,
    featureType: poi.feature_type,
    coordXyM: poi.coord_xy_m,
    preferredStrategy: poi.preferred_strategy,
    supportedStrategies: poi.supported_strategies,
    allowedMissionTypes: poi.allowed_mission_types,
    capabilities: {
      canLaunchAstar: Boolean(poi.capabilities?.can_launch_astar),
      canLaunchRl: Boolean(poi.capabilities?.can_launch_rl),
    },
  }))
}

function normalizeMatchText(value: string) {
  return value
    .toLowerCase()
    .replace(/[\s,.;:!?()[\]{}"'`~@#$%^&*_+=<>|\\/，。；：！？、“”‘’（）【】《》、-]/g, '')
}

function buildPoiLabelVariants(poi: PoiCatalogEntry) {
  const variants = new Set<string>()

  const registerVariant = (rawLabel: string) => {
    const normalized = normalizeMatchText(rawLabel)

    if (!normalized) {
      return
    }

    variants.add(normalized)

    for (const suffix of poiLabelTrimSuffixes) {
      if (normalized.endsWith(suffix)) {
        const trimmed = normalized.slice(0, normalized.length - suffix.length)

        if (trimmed && trimmed.length >= minPoiVariantLength) {
          variants.add(trimmed)
        }
      }
    }
  }

  ;[poi.id, poi.displayName, poi.scenarioName, ...poi.aliases].forEach(registerVariant)

  return [...variants]
}

function buildPoiRawLabels(poi: PoiCatalogEntry) {
  return [...new Set([poi.displayName, poi.scenarioName, poi.id, ...poi.aliases])]
    .map((label) => label.trim())
    .filter(Boolean)
    .sort((left, right) => right.length - left.length)
}

function inferExplicitStartPoi(
  inputText: string,
  formalPois: PoiCatalogEntry[],
  strategyId: StrategyId,
) {
  const rawText = inputText.trim()

  const matches = formalPois
    .flatMap((poi) =>
      buildPoiRawLabels(poi).flatMap((label) => {
        const markers = [
          `从${label}`,
          `自${label}`,
          `由${label}`,
          `${label}起飞`,
          `${label}出发`,
        ]
        return markers
          .map((marker) => rawText.indexOf(marker))
          .filter((index) => index >= 0)
          .map((index) => ({
            poi,
            index,
            labelLength: label.length,
          }))
      }),
    )
    .filter((match) => {
      if (strategyId === 'astar') {
        return match.poi.capabilities?.canLaunchAstar ?? true
      }

      if (strategyId === 'rl') {
        return match.poi.capabilities?.canLaunchRl ?? true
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
      const matchedLabels = buildPoiLabelVariants(poi).filter((label) =>
        normalizedClause.includes(label),
      )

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

function splitTaskClauses(inputText: string) {
  return inputText
    .replace(taskClauseSeparators, '｜')
    .split(/[，。；;、\n\r｜]+/)
    .map((segment) => segment.trim())
    .filter((segment) => segment.length >= 2)
}

function dedupeTaskSelectionsByPoi(
  tasks: ParsedTaskSelection[],
  maxTasks: number,
) {
  const seenPoiIds = new Set<string>()
  const deduped: ParsedTaskSelection[] = []

  for (const task of tasks) {
    if (seenPoiIds.has(task.poiId)) {
      continue
    }

    seenPoiIds.add(task.poiId)
    deduped.push({
      ...task,
      priority: deduped.length + 1,
    })

    if (deduped.length >= maxTasks) {
      break
    }
  }

  return deduped
}

function buildTaskParseSystemPrompt(maxTasks: number) {
  return [
    'You are the task parser for a UAV mission control console.',
    'Convert the user task into a structured task list.',
    'You may only select poiId values from the provided formal POI catalog.',
    'If the user explicitly describes a launch point or says from X / starting at X, return startPoiId using the same formal POI catalog.',
    'Do not output free coordinates, x, y, z, coord, lat, lng, or any poiId outside the catalog.',
    'recommendedStrategy must be one of: astar, rl, simpleavoid, hybrid.',
    'If the task is ambiguous, set clarificationNeeded to true.',
    'Return a JSON object only. Do not add markdown or extra commentary.',
    `Return at most ${maxTasks} tasks.`,
  ].join('\n')
}

function buildReportSummarySystemPrompt() {
  return [
    'You are the executive reporting engine for a UAV mission control console.',
    'Write mature, concise Chinese mission summaries for judges.',
    'The output must be Chinese and use a formal system-report tone.',
    'Treat A* as the current stable main execution chain for the full mission loop.',
    'Treat RL as an intelligent enhancement and comparison demo, not the current stable main chain.',
    'If the RL route has reached the target but the wrap-up stage is still unstable, describe it as the primary objective completed with wrap-up state recorded.',
    'Do not mention mock, adapter, fallback, emulator, phase, bridge, API, catalog, or WebSocket.',
    'Return a JSON object with heroSummary, executiveSummary, llmSummary, recommendation, and highlights.',
    'highlights must contain 2 to 3 concise Chinese strings.',
    'Return JSON only.',
  ].join('\n')
}

function extractTasksFromInputTextStable(
  inputText: string,
  formalPois: PoiCatalogEntry[],
  strategyId: StrategyId,
  maxTasks: number,
) {
  const explicitStartPoiId = inferExplicitStartPoi(inputText, formalPois, strategyId)?.id
  const clauseTasks = splitTaskClauses(inputText)
    .flatMap((clauseText) =>
      findPoiMentionsInClause(clauseText, formalPois)
        .filter(
          (matchedPoi) =>
            !isLaunchPreludeClause(clauseText, matchedPoi.poi.id, explicitStartPoiId),
        )
        .map((matchedPoi) => ({
          title: buildTaskTitleFromClause(matchedPoi.poi, clauseText),
          priority: 0,
          poiId: matchedPoi.poi.id,
          reason: `任务输入中已明确提及 ${matchedPoi.poi.displayName}，系统按语句顺序纳入当前任务队列。`,
        })),
    )

  if (clauseTasks.length > 0) {
    return dedupeTaskSelectionsByPoi(clauseTasks, maxTasks)
  }

  const normalizedInput = normalizeMatchText(inputText)

  return formalPois
    .map((poi) => {
      const positions = buildPoiLabelVariants(poi)
        .map((label) => normalizedInput.indexOf(label))
        .filter((index) => index >= 0)

      if (!positions.length) {
        return null
      }

      return {
        poi,
        firstMentionIndex: Math.min(...positions),
      }
    })
    .filter((item): item is { poi: PoiCatalogEntry; firstMentionIndex: number } => Boolean(item))
    .sort((left, right) => left.firstMentionIndex - right.firstMentionIndex)
    .map((item, index) => ({
      title: `前往 ${item.poi.displayName}`,
      priority: index + 1,
      poiId: item.poi.id,
      reason: `任务输入已明确提及 ${item.poi.displayName}，系统已纳入当前任务顺序。`,
    }))
    .filter((task, index, tasks) => tasks.findIndex((item) => item.poiId === task.poiId) === index)
    .slice(0, maxTasks)
    .map((task, index) => ({
      ...task,
      priority: index + 1,
    }))
}

function validateTaskSelectionsStable(
  rawTasks: unknown,
  formalPois: PoiCatalogEntry[],
  maxTasks: number,
) {
  const allowedPoiIds = new Set(formalPois.map((poi) => poi.id))
  const poiById = new Map(formalPois.map((poi) => [poi.id, poi]))

  const resolvedTasks = validateTaskSelections(rawTasks, formalPois, maxTasks)

  return dedupeTaskSelectionsByPoi(resolvedTasks, maxTasks).map((task) => {
    const poi = poiById.get(task.poiId)

    if (!poi || !allowedPoiIds.has(task.poiId)) {
      return task
    }

    const normalizedTitle = normalizeMatchText(task.title)
    const normalizedPoiId = normalizeMatchText(task.poiId)
    const safeTitle =
      normalizedTitle && normalizedTitle !== normalizedPoiId
        ? task.title
        : `前往 ${poi.displayName}`
    const safeReason = task.reason.trim()
      ? task.reason
      : `系统已根据任务目标确认 ${poi.displayName} 的执行顺序。`

    return {
      ...task,
      title: safeTitle,
      reason: safeReason,
    }
  })
}

function json(
  res: ServerResponse,
  statusCode: number,
  payload: unknown,
) {
  res.statusCode = statusCode
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(payload))
}

async function readJsonBody<T>(req: IncomingMessage) {
  const chunks: Buffer[] = []

  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk))
  }

  const raw = Buffer.concat(chunks).toString('utf8').trim()
  return (raw ? JSON.parse(raw) : {}) as T
}

function extractFirstJsonObject(text: string) {
  const start = text.indexOf('{')
  const end = text.lastIndexOf('}')

  if (start < 0 || end < start) {
    throw new Error('Model response did not contain a JSON object.')
  }

  return JSON.parse(text.slice(start, end + 1)) as Record<string, unknown>
}

function normalizeAssistantContent(content: unknown): string {
  if (typeof content === 'string') {
    return content
  }

  if (Array.isArray(content)) {
    return content
      .map((item) => {
        if (typeof item === 'string') {
          return item
        }

        if (item && typeof item === 'object' && 'text' in item && typeof item.text === 'string') {
          return item.text
        }

        return ''
      })
      .join('')
  }

  return ''
}

function extractCompletionText(payload: unknown) {
  if (
    payload &&
    typeof payload === 'object' &&
    'choices' in payload &&
    Array.isArray(payload.choices) &&
    payload.choices[0] &&
    typeof payload.choices[0] === 'object' &&
    'message' in payload.choices[0] &&
    payload.choices[0].message &&
    typeof payload.choices[0].message === 'object' &&
    'content' in payload.choices[0].message
  ) {
    return normalizeAssistantContent(payload.choices[0].message.content)
  }

  throw new Error('Model response did not contain assistant content.')
}

async function requestArkJsonCompletion(options: {
  apiKey: string
  baseUrl: string
  model: string
  systemPrompt: string
  userPrompt: string
}) {
  const response = await fetch(`${options.baseUrl.replace(/\/$/, '')}/chat/completions`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${options.apiKey}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      model: options.model,
      temperature: 0.2,
      messages: [
        {
          role: 'system',
          content: options.systemPrompt,
        },
        {
          role: 'user',
          content: options.userPrompt,
        },
      ],
    }),
  })

  const payload = (await response.json().catch(() => null)) as unknown

  if (!response.ok) {
    throw new Error(
      `Ark request failed with status ${response.status}${payload ? `: ${JSON.stringify(payload)}` : ''}`,
    )
  }

  return extractFirstJsonObject(extractCompletionText(payload))
}

function validateTaskSelections(
  rawTasks: unknown,
  formalPois: PoiCatalogEntry[],
  maxTasks: number,
) {
  const allowedPoiIds = new Set(formalPois.map((poi) => poi.id))

  function resolvePoiId(value: unknown, title: unknown) {
    const candidates = [value, title]
      .filter((candidate): candidate is string => typeof candidate === 'string')
      .map((candidate) => normalizeMatchText(candidate.trim()))
      .filter(Boolean)

    for (const candidate of candidates) {
      const matchedPoi = formalPois.find((poi) => {
        const labels = buildPoiLabelVariants(poi)

        return labels.some(
          (label) =>
            label === candidate ||
            candidate.includes(label) ||
            label.includes(candidate),
        )
      })

      if (matchedPoi) {
        return matchedPoi.id
      }
    }

    return ''
  }

  if (!Array.isArray(rawTasks)) {
    return []
  }

  return rawTasks
    .map((task, index) => {
      if (!task || typeof task !== 'object') {
        return null
      }

      const poiId = resolvePoiId(task.poiId, task.title)

      if (!allowedPoiIds.has(poiId)) {
        return null
      }

      return {
        title:
          typeof task.title === 'string' && task.title.trim()
            ? task.title.trim()
            : `前往 ${poiId}`,
        priority:
          typeof task.priority === 'number'
            ? clamp(Math.round(task.priority), 1, maxTasks)
            : index + 1,
        poiId,
        reason:
          typeof task.reason === 'string' && task.reason.trim()
            ? task.reason.trim()
            : '系统已根据任务目标完成排序。',
      }
    })
    .filter((task): task is ParsedTaskSelection => Boolean(task))
    .sort((left, right) => left.priority - right.priority)
    .slice(0, maxTasks)
}

function extractTasksFromInputText(
  inputText: string,
  formalPois: PoiCatalogEntry[],
  maxTasks: number,
) {
  const normalizedInput = normalizeMatchText(inputText)

  return formalPois
    .map((poi) => {
      const labels = buildPoiLabelVariants(poi)
      const positions = labels
        .map((label) => normalizedInput.indexOf(label))
        .filter((index) => index >= 0)

      if (!positions.length) {
        return null
      }

      return {
        poi,
        firstMentionIndex: Math.min(...positions),
      }
    })
    .filter((item): item is { poi: PoiCatalogEntry; firstMentionIndex: number } => Boolean(item))
    .sort((left, right) => left.firstMentionIndex - right.firstMentionIndex)
    .slice(0, maxTasks)
    .map((item, index) => ({
      title: `前往 ${item.poi.displayName}`,
      priority: index + 1,
      poiId: item.poi.id,
      reason: `任务输入已明确提及 ${item.poi.displayName}，系统已纳入当前任务顺序。`,
    }))
}

function sanitizeSummaryText(value: unknown, fallbackText: string, maxLength: number) {
  if (typeof value !== 'string') {
    return fallbackText
  }

  const normalized = value.replace(/\s+/g, ' ').trim()

  if (!normalized || summaryBannedPattern.test(normalized)) {
    throw new Error('Summary output contained blocked engineering language.')
  }

  return normalized.slice(0, maxLength)
}

function sanitizeHighlights(value: unknown) {
  if (!Array.isArray(value)) {
    return []
  }

  const highlights = value
    .filter((item): item is string => typeof item === 'string')
    .map((item) => item.replace(/\s+/g, ' ').trim())
    .filter((item) => item && !summaryBannedPattern.test(item))

  return highlights.slice(0, 3)
}

export async function handleTaskParse(
  req: IncomingMessage,
  res: ServerResponse,
  options: PhaseThreeApiPluginOptions,
) {
  const apiKey = options.env.TEXT_LLM_API_KEY?.trim()
  const baseUrl = options.env.TEXT_LLM_BASE_URL?.trim()
  const model = options.env.TEXT_LLM_MODEL_PARSE?.trim()

  if (!apiKey || !baseUrl || !model) {
    json(res, 503, {
      error: 'TEXT_LLM_API_KEY, TEXT_LLM_BASE_URL, or TEXT_LLM_MODEL_PARSE is not configured.',
    })
    return
  }

  const payload = await readJsonBody<TaskParseApiRequest>(req)
  const text = payload.text?.trim()

  if (!text) {
    json(res, 400, { error: 'Task parse request requires non-empty text.' })
    return
  }

  const formalPois = readFormalPoiCatalog(options.rootDir)
  const maxTasks = clamp(
    payload.maxTasks ?? (payload.currentStrategyId === 'rl' ? 1 : 5),
    1,
    5,
  )
  const compactPoiCatalog = formalPois.map((poi) => ({
    poiId: poi.id,
    name: poi.displayName,
    scenarioName: poi.scenarioName,
    aliases: poi.aliases,
    featureType: poi.featureType,
    preferredStrategy: poi.preferredStrategy,
    supportedStrategies: poi.supportedStrategies,
    allowedMissionTypes: poi.allowedMissionTypes,
  }))
  const matchedTasks = extractTasksFromInputTextStable(
    text,
    formalPois,
    payload.currentStrategyId,
    maxTasks,
  )
  const explicitStartPoi = inferExplicitStartPoi(text, formalPois, payload.currentStrategyId)

  if (matchedTasks.length > 0) {
    json(res, 200, {
      intent: payload.currentIntent?.trim() || defaultTaskParseIntent,
      recommendedStrategy: payload.currentStrategyId,
      clarificationNeeded: false,
      reasoningSummary: defaultTaskParseReasoning,
      startPoiId: explicitStartPoi?.id,
      tasks: matchedTasks,
    } satisfies TaskParseApiResponse)
    return
  }

  const rawResponse = await requestArkJsonCompletion({
    apiKey,
    baseUrl,
    model,
    systemPrompt: [
      '你是无人机任务控制台的任务解析器。',
      '你的职责是把自然语言任务解析成结构化任务序列。',
      '你只能从给定的正式 POI 目录中选择 poiId。',
      '如果用户明确说明了起飞点、出发点或“从某处开始”，请返回 startPoiId。',
      '绝对禁止输出自由坐标、x、y、z、coord、lat、lng 或任何目录外的 poiId。',
      '如果输入不够明确，可以把 clarificationNeeded 设为 true。',
      '推荐策略 recommendedStrategy 只能是 astar、rl、simpleavoid、hybrid 之一。',
      '返回 JSON 对象，且只返回 JSON，不要附加解释文字。',
      `最多输出 ${maxTasks} 个任务。`,
    ].join('\n'),
    userPrompt: JSON.stringify(
      {
        taskText: text,
        sceneId: payload.sceneId,
        currentStrategyId: payload.currentStrategyId,
        currentIntent: payload.currentIntent ?? '',
        maxTasks,
        poiCatalog: compactPoiCatalog,
      },
      null,
      2,
    ),
  })

  const response: TaskParseApiResponse = {
    intent:
      typeof rawResponse.intent === 'string' && rawResponse.intent.trim()
        ? rawResponse.intent.trim()
        : payload.currentIntent?.trim() || '城市任务执行',
    recommendedStrategy: normalizeStrategy(
      rawResponse.recommendedStrategy,
      payload.currentStrategyId,
    ),
    clarificationNeeded: Boolean(rawResponse.clarificationNeeded),
    reasoningSummary:
      typeof rawResponse.reasoningSummary === 'string' && rawResponse.reasoningSummary.trim()
        ? rawResponse.reasoningSummary.trim()
        : '系统已根据正式目标目录完成任务整理。',
    startPoiId:
      typeof rawResponse.startPoiId === 'string' && rawResponse.startPoiId.trim()
        ? rawResponse.startPoiId.trim()
        : undefined,
    tasks: validateTaskSelectionsStable(rawResponse.tasks, formalPois, maxTasks),
  }

  if (explicitStartPoi?.id) {
    response.startPoiId = explicitStartPoi.id
  }

  if (matchedTasks.length > 0) {
    response.tasks = matchedTasks
    response.clarificationNeeded = false
    response.reasoningSummary = '系统已结合正式目标目录和任务输入完成目标排序。'
  } else if (response.tasks.length === 0) {
    const fallbackTasks = extractTasksFromInputText(text, formalPois, maxTasks)

    if (fallbackTasks.length > 0) {
      response.tasks = fallbackTasks
      response.clarificationNeeded = false
      response.reasoningSummary = '系统已结合正式目标目录和任务输入完成目标排序。'
    }
  }

  if (matchedTasks.length > 0) {
    response.tasks = matchedTasks
    response.clarificationNeeded = false
    response.reasoningSummary = '系统已结合正式目标目录和任务输入完成目标排序。'
  }

  json(res, 200, response)
}

export async function handleReportSummary(
  req: IncomingMessage,
  res: ServerResponse,
  options: PhaseThreeApiPluginOptions,
) {
  const apiKey = options.env.TEXT_LLM_API_KEY?.trim()
  const baseUrl = options.env.TEXT_LLM_BASE_URL?.trim()
  const model = options.env.TEXT_LLM_MODEL_SUMMARY?.trim()

  if (!apiKey || !baseUrl || !model) {
    json(res, 503, {
      error: 'TEXT_LLM_API_KEY, TEXT_LLM_BASE_URL, or TEXT_LLM_MODEL_SUMMARY is not configured.',
    })
    return
  }

  const payload = await readJsonBody<ReportSummaryApiRequest>(req)
  const rawResponse = await requestArkJsonCompletion({
    apiKey,
    baseUrl,
    model,
    systemPrompt: [
      '你是无人机任务控制台的系统汇报引擎。',
      '你要面向评委输出成熟、克制、专业的中文任务总结。',
      '输出必须是中文，并采用系统汇报风格。',
      '严禁出现 mock、adapter、fallback、emulator、phase、bridge、/api、catalog、WebSocket 等工程术语。',
      '返回 JSON 对象，字段为 heroSummary、executiveSummary、llmSummary、recommendation、highlights。',
      'highlights 必须是 2 到 3 条简洁中文要点。',
      '只返回 JSON，不要附加解释文字。',
    ].join('\n'),
    userPrompt: JSON.stringify(payload, null, 2),
  })

  const response: ReportSummaryApiResponse = {
    heroSummary: sanitizeSummaryText(
      rawResponse.heroSummary,
      '系统已完成当前任务结果汇总，报告聚焦任务完成度、关键结果与执行结论。',
      120,
    ),
    executiveSummary: sanitizeSummaryText(
      rawResponse.executiveSummary,
      '本页用于集中查看当前任务的执行摘要、关键结果与结论。',
      180,
    ),
    llmSummary: sanitizeSummaryText(
      rawResponse.llmSummary,
      '系统已根据当前任务结果生成中文汇报摘要。',
      320,
    ),
    recommendation: sanitizeSummaryText(
      rawResponse.recommendation,
      '建议在答辩中结合任务路径、目标完成度和执行节奏进行说明。',
      180,
    ),
    highlights: sanitizeHighlights(rawResponse.highlights),
  }

  json(res, 200, response)
}

async function handleTaskParseStable(
  req: IncomingMessage,
  res: ServerResponse,
  options: PhaseThreeApiPluginOptions,
) {
  const apiKey = options.env.TEXT_LLM_API_KEY?.trim()
  const baseUrl = options.env.TEXT_LLM_BASE_URL?.trim()
  const model = options.env.TEXT_LLM_MODEL_PARSE?.trim()

  if (!apiKey || !baseUrl || !model) {
    json(res, 503, {
      error: 'TEXT_LLM_API_KEY, TEXT_LLM_BASE_URL, or TEXT_LLM_MODEL_PARSE is not configured.',
    })
    return
  }

  const payload = await readJsonBody<TaskParseApiRequest>(req)
  const text = payload.text?.trim()

  if (!text) {
    json(res, 400, { error: 'Task parse request requires non-empty text.' })
    return
  }

  const formalPois = readFormalPoiCatalog(options.rootDir)
  const maxTasks = clamp(
    payload.maxTasks ?? (payload.currentStrategyId === 'rl' ? 1 : 5),
    1,
    5,
  )
  const compactPoiCatalog = formalPois.map((poi) => ({
    poiId: poi.id,
    name: poi.displayName,
    scenarioName: poi.scenarioName,
    aliases: poi.aliases,
    featureType: poi.featureType,
    preferredStrategy: poi.preferredStrategy,
    supportedStrategies: poi.supportedStrategies,
    allowedMissionTypes: poi.allowedMissionTypes,
  }))
  const matchedTasks = extractTasksFromInputTextStable(
    text,
    formalPois,
    payload.currentStrategyId,
    maxTasks,
  )
  const explicitStartPoi = inferExplicitStartPoi(text, formalPois, payload.currentStrategyId)

  if (matchedTasks.length > 0) {
    json(res, 200, {
      intent: payload.currentIntent?.trim() || defaultTaskParseIntent,
      recommendedStrategy: payload.currentStrategyId,
      clarificationNeeded: false,
      reasoningSummary: defaultTaskParseReasoning,
      startPoiId: explicitStartPoi?.id,
      tasks: matchedTasks,
    } satisfies TaskParseApiResponse)
    return
  }

  const rawResponse = await requestArkJsonCompletion({
    apiKey,
    baseUrl,
    model,
    systemPrompt: buildTaskParseSystemPrompt(maxTasks),
    userPrompt: JSON.stringify(
      {
        taskText: text,
        sceneId: payload.sceneId,
        currentStrategyId: payload.currentStrategyId,
        currentIntent: payload.currentIntent ?? '',
        maxTasks,
        poiCatalog: compactPoiCatalog,
      },
      null,
      2,
    ),
  })

  const response: TaskParseApiResponse = {
    intent:
      typeof rawResponse.intent === 'string' && rawResponse.intent.trim()
        ? rawResponse.intent.trim()
        : payload.currentIntent?.trim() || defaultTaskParseIntent,
    recommendedStrategy: normalizeStrategy(
      rawResponse.recommendedStrategy,
      payload.currentStrategyId,
    ),
    clarificationNeeded: Boolean(rawResponse.clarificationNeeded),
    reasoningSummary:
      typeof rawResponse.reasoningSummary === 'string' && rawResponse.reasoningSummary.trim()
        ? rawResponse.reasoningSummary.trim()
        : defaultTaskParseReasoning,
    startPoiId:
      typeof rawResponse.startPoiId === 'string' && rawResponse.startPoiId.trim()
        ? rawResponse.startPoiId.trim()
        : undefined,
    tasks: validateTaskSelectionsStable(rawResponse.tasks, formalPois, maxTasks),
  }

  if (explicitStartPoi?.id) {
    response.startPoiId = explicitStartPoi.id
  }

  if (response.tasks.length === 0) {
    const matchedTasks = extractTasksFromInputTextStable(
      text,
      formalPois,
      payload.currentStrategyId,
      maxTasks,
    )

    if (matchedTasks.length > 0) {
      response.tasks = matchedTasks
      response.clarificationNeeded = false
      response.reasoningSummary = '系统已结合正式目标目录和任务输入完成目标排序。'
    }
  }

  if (matchedTasks.length > 0) {
    response.tasks = matchedTasks
    response.clarificationNeeded = false
    response.reasoningSummary = '系统已结合正式目标目录和任务输入完成目标排序。'
  }

  json(res, 200, response)
}

async function handleReportSummaryStable(
  req: IncomingMessage,
  res: ServerResponse,
  options: PhaseThreeApiPluginOptions,
) {
  const apiKey = options.env.TEXT_LLM_API_KEY?.trim()
  const baseUrl = options.env.TEXT_LLM_BASE_URL?.trim()
  const model = options.env.TEXT_LLM_MODEL_SUMMARY?.trim()

  if (!apiKey || !baseUrl || !model) {
    json(res, 503, {
      error: 'TEXT_LLM_API_KEY, TEXT_LLM_BASE_URL, or TEXT_LLM_MODEL_SUMMARY is not configured.',
    })
    return
  }

  const payload = await readJsonBody<ReportSummaryApiRequest>(req)
  const rawResponse = await requestArkJsonCompletion({
    apiKey,
    baseUrl,
    model,
    systemPrompt: buildReportSummarySystemPrompt(),
    userPrompt: JSON.stringify(payload, null, 2),
  })

  const response: ReportSummaryApiResponse = {
    heroSummary: sanitizeSummaryText(rawResponse.heroSummary, defaultReportHeroSummary, 120),
    executiveSummary: sanitizeSummaryText(
      rawResponse.executiveSummary,
      defaultReportExecutiveSummary,
      180,
    ),
    llmSummary: sanitizeSummaryText(rawResponse.llmSummary, defaultReportLlmSummary, 320),
    recommendation: sanitizeSummaryText(
      rawResponse.recommendation,
      defaultReportRecommendation,
      180,
    ),
    highlights: sanitizeHighlights(rawResponse.highlights),
  }

  json(res, 200, response)
}

function attachPhaseThreeApi(
  server: ViteDevServer | PreviewServer,
  options: PhaseThreeApiPluginOptions,
) {
  server.middlewares.use(async (req, res, next) => {
    const method = req.method?.toUpperCase()
    const url = req.url ? new URL(req.url, 'http://localhost') : null
    const pathname = url?.pathname ?? ''

    if (!pathname.startsWith('/api/')) {
      next()
      return
    }

    try {
      if (method === 'POST' && pathname === '/api/task/parse') {
        await handleTaskParseStable(req, res, options)
        return
      }

      if (method === 'POST' && pathname === '/api/report/summary') {
        await handleReportSummaryStable(req, res, options)
        return
      }

      if (method === 'POST' && pathname === '/api/voice/transcribe') {
        json(res, 501, { error: 'Voice transcription is reserved for a later phase.' })
        return
      }

      if (method === 'POST' && pathname === '/api/voice/speak') {
        json(res, 501, { error: 'Voice synthesis is reserved for a later phase.' })
        return
      }

      next()
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unknown BFF error.'
      json(res, 500, { error: message })
    }
  })
}

export function createPhaseThreeApiPlugin(options: PhaseThreeApiPluginOptions): Plugin {
  return {
    name: 'phase-three-api-bff',
    configureServer(server) {
      attachPhaseThreeApi(server, options)
    },
    configurePreviewServer(server) {
      attachPhaseThreeApi(server, options)
    },
  }
}
