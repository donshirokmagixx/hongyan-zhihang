/** M0 contract: deterministic extraction is deliberately partial, never a semantic proof. */
export type Outcome = 'satisfied' | 'violated' | 'unknown' | 'not_applicable'
export type SourceMode = 'airsim_live' | 'historical_run' | 'local_fallback' | 'parsed_request' | 'mock'
export interface ContractInput {
  missionId: string
  originalText: string
  sceneId: string
  strategy: string
  tasks: Array<{ poiId: string; title: string; priority: number }>
}
export interface MissionConstraint {
  kind: 'no_landing' | 'landing' | 'order' | 'direction' | 'dwell' | 'avoid' | 'numeric_limit'
  sourceText: string
  state: Outcome
}
export interface MissionContract extends ContractInput {
  schemaVersion: '1.0'
  taskVersion: number
  createdAt: string
  referenceFrame: 'unspecified'
  constraints: MissionConstraint[]
  verificationCriteria: string[]
  issues: string[]
  executionReadiness: 'blocked' | 'legacy_navigation_only'
  semanticCoverage: 'partial_rules'
  persistence?: 'stored' | 'unavailable'
}
export interface UnifiedMissionResult {
  navigation_success: Outcome
  visual_goal_verified: Outcome
  inspection_complete: Outcome
  landing_success: Outcome
  mission_success: Outcome
  scope: 'legacy_run_not_full_mission'
}

/** Reserved M1/M2 exchange contracts; no sensor/control implementation is implied. */
export interface ObservationPacket {
  schemaVersion: '1.0'
  observationId: string
  missionId: string
  capturedAt: string
  receivedAt: string
  clockDomain: string
  sourceMode: SourceMode
  frame: 'world_z_up' | 'airsim_ned'
  imageRefs: string[]
  pose?: { x: number; y: number; z: number; yawRadians: number }
}
export interface GoalEvidence {
  evidenceId: string
  observationId: string
  poiId: string
  state: Outcome
  reasonCodes: string[]
}
export interface ActionProposal {
  proposalId: string
  missionId: string
  taskVersion: number
  observationId: string
  validUntil: string
  frame: 'world_z_up' | 'airsim_ned'
  waypoint: { x: number; y: number; z: number }
  sourcePolicy: string
  executionMode: 'shadow' | 'limited'
}
export interface DecisionEvent {
  schemaVersion: '1.0'
  eventId: string
  missionId: string
  recordedAt: string
  eventType: string
  sourceMode: SourceMode
  payload: unknown
}

export function buildMissionContract(input: ContractInput, formalPoiIds: string[]): MissionContract {
  const text = input.originalText.trim()
  const constraints: MissionConstraint[] = []
  const rules: Array<[MissionConstraint['kind'], RegExp]> = [
    ['no_landing', /(?:不要|不得|禁止|不允许|无需|不需)降落/g],
    ['order', /(?:先|然后|再|最后|依次|顺序)/g],
    ['direction', /(?:左侧|右侧|左边|右边|前方|后方|东侧|西侧|南侧|北侧)/g],
    ['dwell', /(?:停留|悬停|等待)\s*(?:\d+(?:\.\d+)?\s*(?:秒|分钟))?/g],
    ['avoid', /(?:避开|绕开|禁入|禁止进入|不要进入|不得进入)[^，。；\n]*/g],
    ['numeric_limit', /(?:高度|间距|距离|限速|速度|分钟内|秒内|不超过|至少)[^，。；\n]*/g],
  ]
  for (const [kind, pattern] of rules) {
    for (const match of text.matchAll(pattern)) constraints.push({ kind, sourceText: match[0], state: 'unknown' })
  }
  const positiveLandingText = text.replace(/(?:不要|不得|禁止|不允许|无需|不需)降落/g, '')
  if (/降落/.test(positiveLandingText)) constraints.push({ kind: 'landing', sourceText: '降落', state: 'unknown' })
  const issues: string[] = []
  if (!text) issues.push('empty_instruction')
  if (!input.tasks.length) issues.push('no_selected_target')
  if (input.tasks.some((task) => !formalPoiIds.includes(task.poiId))) issues.push('unknown_poi')
  if (new Set(input.tasks.map((task) => task.poiId)).size !== input.tasks.length) issues.push('repeated_target_requires_review')
  if (input.tasks.some((task) => !Number.isFinite(task.priority) || task.priority < 1)) issues.push('invalid_priority')
  if (constraints.some((c) => c.kind === 'no_landing') && constraints.some((c) => c.kind === 'landing')) issues.push('landing_constraint_conflict')
  // M0 records constraints; no existing flight executor claims to enforce them yet.
  if (constraints.length) issues.push('constraints_require_execution_adapter')
  if (/巡检|检查|观察|取证|拍照|识别/.test(text)) issues.push('visual_completion_not_connected')
  return {
    ...input, originalText: text, tasks: input.tasks.map((task) => ({ ...task })),
    schemaVersion: '1.0', taskVersion: 1, createdAt: new Date().toISOString(),
    referenceFrame: 'unspecified', constraints, issues,
    verificationCriteria: ['navigation_arrival', 'required_constraints', 'fresh_visual_evidence_when_required'],
    executionReadiness: issues.length ? 'blocked' : 'legacy_navigation_only', semanticCoverage: 'partial_rules',
  }
}

/** Legacy success is navigation evidence only, never proof of inspection/landing. */
export function normalizeLegacyResult(success: unknown, landingRequested?: boolean): UnifiedMissionResult {
  const navigation = success === true ? 'satisfied' : success === false ? 'violated' : 'unknown'
  return {
    navigation_success: navigation, visual_goal_verified: 'unknown', inspection_complete: 'unknown',
    landing_success: landingRequested === false ? 'not_applicable' : 'unknown',
    mission_success: navigation === 'violated' ? 'violated' : 'unknown', scope: 'legacy_run_not_full_mission',
  }
}

export function assertContractExecutable(contract?: MissionContract) {
  if (contract?.executionReadiness === 'blocked') {
    throw new Error('M0 已记录任务约束，但执行适配尚未完成。请先查看契约待办，或使用明确的纯到点任务验证旧执行链。')
  }
}
