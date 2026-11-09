import type {
  MissionRunViewModel, ObservationPacket, PerceptionPacket, ProjectionIssue, ResearchMission,
  RunRef, RuntimeEvent,
} from '../types/runView'

const identityKeys = ['source', 'missionId', 'taskId', 'runId', 'diagnosticId', 'scenarioId', 'legacyId', 'view'] as const
const runtimeId = /^mission-[a-f0-9]{32}$/
const runId = /^run-[a-f0-9]{32}$/
const diagnosticId = /^diagnostic-[a-f0-9]{32}$/
const legacyId = /^[a-zA-Z0-9_.-]{1,160}$/

/** Parse only identity parameters; unrelated page parameters remain owned by that page. */
export function parseRunRef(search: string): { ref: RunRef | null; error: string | null } {
  const params = new URLSearchParams(search)
  const fail = (message: string) => ({ ref: null, error: message })
  if (!identityKeys.some(key => params.has(key))) return { ref: null, error: null }
  for (const key of identityKeys) {
    if (params.getAll(key).length > 1) return fail(`重复的运行身份参数：${key}`)
    if (params.has(key) && !params.get(key)?.trim()) return fail(`运行身份参数为空：${key}`)
  }
  const source = params.get('source') ?? 'runtime'
  const view = params.get('view') ?? (['runtime', 'diagnostic', 'observation_task'].includes(source) ? 'live' : 'replay')
  if (view !== 'live' && view !== 'replay') return fail('运行视图必须为 live 或 replay')
  const allowed: Record<string, readonly string[]> = {
    runtime: ['source', 'missionId', 'runId', 'view'],
    observation_task: ['source', 'taskId', 'runId', 'view'],
    diagnostic: ['source', 'diagnosticId', 'view'],
    legacy_verified: ['source', 'legacyId', 'view'],
    legacy_unverified: ['source', 'scenarioId', 'view'],
    design_example: ['source', 'scenarioId', 'view'],
  }
  if (!Object.hasOwn(allowed, source)) return fail('未知的运行数据来源')
  for (const key of identityKeys) {
    if (params.has(key) && !allowed[source].includes(key)) return fail(`参数 ${key} 不属于 ${source}`)
  }
  if (source === 'runtime') {
    const mid = params.get('missionId')
    const rid = params.get('runId')
    if (!mid || !runtimeId.test(mid)) return fail('任务 ID 格式不正确')
    if (rid !== null && !runId.test(rid)) return fail('运行 ID 格式不正确')
    return { ref: { source, missionId: mid, runId: rid, view }, error: null }
  }
  if (source === 'diagnostic') {
    const did = params.get('diagnosticId')
    if (!did || !diagnosticId.test(did)) return fail('诊断 ID 格式不正确')
    return { ref: { source, diagnosticId: did, view }, error: null }
  }
  if (source === 'observation_task') {
    const taskId = params.get('taskId')
    const rid = params.get('runId')
    if (!taskId || !/^observation-task-[a-f0-9]{32}$/.test(taskId)) return fail('有限观察任务 ID 格式不正确')
    if (rid !== null && !/^vertical-[a-f0-9]{32}$/.test(rid)) return fail('受限飞行运行 ID 格式不正确')
    return { ref: { source, taskId, runId: rid, view }, error: null }
  }
  if (view !== 'replay') return fail('旧记录和设计示例只允许 replay 视图')
  if (source === 'legacy_verified') {
    const id = params.get('legacyId')
    if (!id || !legacyId.test(id)) return fail('旧记录 ID 格式不正确')
    return { ref: { source, legacyId: id, view }, error: null }
  }
  const id = params.get('scenarioId')
  if (!id || !legacyId.test(id)) return fail('场景 ID 格式不正确')
  if (source === 'legacy_unverified' && !['astar', 'rl', 'simpleavoid', 'hybrid'].includes(id)) return fail('旧展示场景不存在')
  if (source === 'design_example' && id !== 'workflow') return fail('设计示例不存在')
  return { ref: { source: source as 'legacy_unverified' | 'design_example', scenarioId: id, view }, error: null }
}

export function runRefSearch(ref: RunRef): string {
  const params = new URLSearchParams({ source: ref.source, view: ref.view })
  if (ref.source === 'runtime') {
    params.set('missionId', ref.missionId)
    if (ref.runId !== null) params.set('runId', ref.runId)
  } else if (ref.source === 'observation_task') {
    params.set('taskId', ref.taskId)
    if (ref.runId !== null) params.set('runId', ref.runId)
  } else if (ref.source === 'diagnostic') params.set('diagnosticId', ref.diagnosticId)
  else if (ref.source === 'legacy_verified') params.set('legacyId', ref.legacyId)
  else params.set('scenarioId', ref.scenarioId)
  return `?${params.toString()}`
}

/** Including provenance and view prevents reuse of live state or stale scenario overlays. */
export function runKey(ref: RunRef): string {
  return runRefSearch(ref).slice(1)
}

export function validateRuntimeRef(ref: RunRef, mission: ResearchMission): void {
  if (ref.source !== 'runtime' || ref.missionId !== mission.id) throw new Error('任务归属不匹配')
  if (ref.runId !== null && ref.runId !== mission.runId) throw new Error('运行 ID 不属于此任务；未切换到其他记录')
  if (mission.contract.missionId !== undefined && mission.contract.missionId !== mission.id) throw new Error('契约归属不匹配')
}

/** Event sequence is global SQLite order, not a contiguous per-mission counter. */
export function mergeEvents(previous: RuntimeEvent[], batch: RuntimeEvent[], missionId: string): RuntimeEvent[] {
  const merged = new Map<number, RuntimeEvent>()
  for (const event of [...previous, ...batch]) {
    if (event.missionId !== missionId) throw new Error('事件不属于当前任务')
    if (!Number.isSafeInteger(event.seq) || event.seq < 1) throw new Error('事件序号无效')
    if (!event.eventType || !event.recordedAt || !isRecord(event.payload)) throw new Error('事件格式不完整')
    const existing = merged.get(event.seq)
    if (existing && JSON.stringify(existing) !== JSON.stringify(event)) throw new Error('相同事件序号存在冲突内容')
    merged.set(event.seq, event)
  }
  return [...merged.values()].sort((left, right) => left.seq - right.seq)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function nonNegativeInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

function finiteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}

function validImageSize(value: unknown): boolean {
  return isRecord(value) && nonNegativeInteger(value.width) && value.width > 0
    && nonNegativeInteger(value.height) && value.height > 0
}

function validGeometry(value: unknown): boolean {
  return isRecord(value) && typeof value.eligible === 'boolean'
    && Array.isArray(value.reasons) && value.reasons.every(reason => typeof reason === 'string')
}

function validAnalysisShape(value: Record<string, unknown>): boolean {
  return typeof value.backend === 'string' && value.backend.length > 0
    && finiteNumber(value.elapsedMs) && value.elapsedMs >= 0
    && validGeometry(value.geometryInputCheck)
    && (value.sourceImageSize === undefined || validImageSize(value.sourceImageSize))
    && (value.rankedTextCandidates === undefined || (Array.isArray(value.rankedTextCandidates)
      && value.rankedTextCandidates.every(candidate => isRecord(candidate)
        && typeof candidate.text === 'string' && finiteNumber(candidate.cosineSimilarity))))
    && (value.detections === undefined || (Array.isArray(value.detections)
      && value.detections.every(detection => isRecord(detection)
        && typeof detection.label === 'string' && finiteNumber(detection.score)
        && Array.isArray(detection.box) && detection.box.length === 4 && detection.box.every(finiteNumber))))
}

function packetIdentityMatches(packet: Record<string, unknown>, mission: ResearchMission): boolean {
  return mission.runId !== null && packet.missionId === mission.id && packet.runId === mission.runId
    && typeof packet.observationId === 'string' && packet.observationId.length > 0
}

/** Read-only, deterministic projection. It never fills missing records with demo content. */
export function projectMission(mission: ResearchMission, inputEvents: RuntimeEvent[]): MissionRunViewModel {
  validateRuntimeRef({ source: 'runtime', missionId: mission.id, runId: mission.runId, view: 'replay' }, mission)
  const events = mergeEvents([], inputEvents, mission.id)
  const issues: ProjectionIssue[] = []
  const observations = new Map<string, ObservationPacket>()
  const addObservation = (candidate: unknown, seq?: number) => {
    if (!isRecord(candidate) || !packetIdentityMatches(candidate, mission)) {
      issues.push({ code: 'observation_identity_mismatch', seq })
      return
    }
    const versionFields = ['taskVersion', 'planVersion', 'sceneVersion', 'mapVersion', 'sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest']
    if (versionFields.some(key => mission.contract[key] !== undefined && candidate[key] !== mission.contract[key])) {
      issues.push({ code: 'observation_configuration_mismatch', seq, observationId: candidate.observationId as string })
      return
    }
    if (!validImageSize(candidate.intrinsics) || !nonNegativeInteger(candidate.sensorSkewNs)
      || (candidate.geometryInputCheck !== undefined && !validGeometry(candidate.geometryInputCheck))) {
      issues.push({ code: 'observation_shape_invalid', seq, observationId: candidate.observationId as string })
      return
    }
    const packet = candidate as unknown as ObservationPacket
    const existing = observations.get(packet.observationId)
    if (existing && JSON.stringify(existing) !== JSON.stringify(packet)) {
      issues.push({ code: 'observation_identity_conflict', seq, observationId: packet.observationId })
      return
    }
    observations.set(packet.observationId, packet)
  }
  for (const event of events) if (event.eventType === 'observation_captured') addObservation(event.payload, event.seq)
  if (mission.latestObservation) addObservation(mission.latestObservation)

  const analyses: PerceptionPacket[] = []
  const analysisKeys = new Set<string>()
  const addAnalysis = (candidate: unknown, seq?: number) => {
    if (!isRecord(candidate) || !packetIdentityMatches(candidate, mission)) {
      issues.push({ code: 'analysis_identity_mismatch', seq })
      return
    }
    if (!validAnalysisShape(candidate)) {
      issues.push({ code: 'analysis_shape_invalid', seq, observationId: candidate.observationId as string })
      return
    }
    const observed = observations.get(candidate.observationId as string)
    if (!observed) {
      issues.push({ code: 'analysis_observation_unavailable', seq, observationId: candidate.observationId as string })
      return
    }
    // Values absent in both old packet types stay unknown. When either side carries a
    // version, source hash or clock identity, a missing/different counterpart is rejected.
    const fields = ['taskVersion', 'planVersion', 'sceneVersion', 'mapVersion', 'sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest', 'commandVersion', 'taskIndex', 'clockSessionId', 'sensorTimestampNs']
    if (fields.some(key => (candidate[key] !== undefined || observed[key] !== undefined) && candidate[key] !== observed[key])
      || ((candidate.sourceImageSha256 !== undefined || observed.sha256 !== undefined) && candidate.sourceImageSha256 !== observed.sha256)) {
      issues.push({ code: 'analysis_provenance_mismatch', seq, observationId: observed.observationId })
      return
    }
    const key = JSON.stringify(candidate)
    if (!analysisKeys.has(key)) {
      analysisKeys.add(key)
      analyses.push(candidate as unknown as PerceptionPacket)
    }
  }
  for (const event of events) if (event.eventType === 'perception_diagnostic') addAnalysis(event.payload, event.seq)
  if (mission.latestPerception) addAnalysis(mission.latestPerception)

  const versions: Record<string, string> = {}
  if (mission.runtimeVersion) versions.runtimeVersion = mission.runtimeVersion
  if (nonNegativeInteger(mission.commandVersion)) versions.commandVersion = String(mission.commandVersion)
  for (const key of ['schemaVersion', 'taskVersion', 'planVersion', 'sceneVersion', 'mapVersion', 'sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest']) {
    const value = mission.contract[key]
    if (typeof value === 'string' || typeof value === 'number') versions[key] = String(value)
  }
  const result: Record<string, string> = {}
  for (const [key, value] of Object.entries(isRecord(mission.result) ? mission.result : {})) if (typeof value === 'string') result[key] = value
  // A complete initial event prefix certifies that no diagnostic calls occurred.
  // An empty or increment-only event batch cannot certify a zero.
  const hasFullPrefix = events[0]?.eventType === 'mission_created'
  return {
    mission, events, observations: [...observations.values()], analyses, result,
    costs: {
      observations: nonNegativeInteger(mission.observationCount) ? mission.observationCount : null,
      localPerceptionRequests: hasFullPrefix ? events.filter(event => event.eventType === 'perception_diagnostic').length : null,
    },
    actualRoute: [], versions,
    provenance: { source: 'runtime', label: 'SQLite 任务记录与原始事件；完成状态以记录为准' },
    eventCursor: events.at(-1)?.seq ?? 0,
    projectionIssues: issues,
  }
}
