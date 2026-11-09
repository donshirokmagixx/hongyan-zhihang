import type { TaskVerification, VerificationRequest, VerificationSource, VerificationState, VerificationSummary } from '../types/taskVerification'

const verificationId = /^verification-[a-f0-9]{32}$/
const missionId = /^mission-[a-f0-9]{32}$/
const taskId = /^observation-task-[a-f0-9]{32}$/
const missionRun = /^run-[a-f0-9]{32}$/
const motionRun = /^vertical-[a-f0-9]{32}$/
const record = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value)
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(item => typeof item === 'string')
const stamp = (value: unknown): value is string => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value) && Number.isFinite(Date.parse(value))

export function verificationSourceKey(source: VerificationSource): string {
  validateVerificationSource(source)
  return `${source.kind}:${source.id}:${source.runId ?? 'draft'}`
}

export function validateVerificationSource(source: VerificationSource): void {
  if (!record(source) || Object.keys(source).sort().join(',') !== 'id,kind,runId' || !['mission', 'observation_task'].includes(source.kind)
    || !(source.kind === 'mission' ? missionId : taskId).test(source.id)
    || (source.runId !== null && !(source.kind === 'mission' ? missionRun : motionRun).test(source.runId))) {
    throw new Error('证据核验来源或运行编号不完整。')
  }
}

export function sameVerificationSource(a: VerificationSource, b: VerificationSource): boolean {
  return a.kind === b.kind && a.id === b.id && a.runId === b.runId
}

export function verificationListUrl(source: VerificationSource): string {
  validateVerificationSource(source)
  return `/api/runtime/task-verifications?${new URLSearchParams({ kind: source.kind, sourceId: source.id, runId: source.runId ?? '' })}`
}

export function verificationSummaryId(summary: VerificationSummary): string {
  const id = summary.verificationId ?? summary.id
  if (typeof id !== 'string' || !verificationId.test(id) || (summary.id && summary.verificationId && summary.id !== summary.verificationId)) throw new Error('核验快照编号不一致。')
  return id
}

export function validateVerificationList(source: VerificationSource, value: { verifications: VerificationSummary[] }): VerificationSummary[] {
  validateVerificationSource(source)
  if (!value || !Array.isArray(value.verifications) || value.verifications.length > 100) throw new Error('核验快照列表不可用。')
  const ids = new Set<string>()
  for (const item of value.verifications) {
    if (!record(item) || !record(item.source) || !sameVerificationSource(item.source, source) || !stamp(item.createdAt)
      || !['operational_flow', 'semantic_requirements'].includes(item.subject)
      || !['satisfied', 'unknown', 'violated'].includes(item.overallState)) throw new Error('核验列表包含不属于当前运行的记录。')
    const id = verificationSummaryId(item)
    validateVerificationSource(item.source)
    if (ids.has(id)) throw new Error('核验列表包含重复编号。')
    ids.add(id)
  }
  return [...value.verifications].sort((a, b) => Date.parse(b.createdAt) - Date.parse(a.createdAt) || verificationSummaryId(b).localeCompare(verificationSummaryId(a)))
}

export function validateTaskVerification(source: VerificationSource, value: TaskVerification): void {
  validateVerificationSource(source)
  if (!record(value) || value.schemaVersion !== '1.0' || !verificationId.test(value.verificationId)
    || !record(value.source) || !sameVerificationSource(source, value.source)
    || !stamp(value.createdAt) || !stamp(value.asOf) || !/^[a-f0-9]{64}$/.test(value.contractSha256)
    || !['operational_flow', 'semantic_requirements'].includes(value.subject)) throw new Error('核验快照与当前任务或运行不匹配。')
  validateVerificationSource(value.source)
  if (!record(value.graph) || !record(value.graph.source) || !sameVerificationSource(source, value.graph.source)
    || !Array.isArray(value.graph.nodes) || value.graph.nodes.length < 1 || value.graph.nodes.length > 64
    || !Array.isArray(value.graph.edges) || value.graph.edges.length > 256 || !record(value.evaluation)
    || !Array.isArray(value.evaluation.nodes) || value.evaluation.nodes.length !== value.graph.nodes.length) throw new Error('核验条件图不完整。')
  validateVerificationSource(value.graph.source)
  if (value.evaluation.source && !sameVerificationSource(source, value.evaluation.source)) throw new Error('核验结果来源不一致。')
  if (value.snapshotOnly !== true || value.executionEligible !== false || value.acceptedAsCompletionEvidence !== false
    || value.evaluation.executionEligible !== false || value.evaluation.acceptedAsCompletionEvidence !== false
    || !['satisfied', 'unknown', 'violated'].includes(value.evaluation.overallState)
    || !record(value.semanticSummary) || value.semanticSummary.state !== 'unknown' || typeof value.semanticSummary.reason !== 'string') throw new Error('核验快照越过了只读完成核验边界。')
  const ids = new Set<string>()
  for (const node of value.graph.nodes) {
    if (!record(node) || typeof node.nodeId !== 'string' || !node.nodeId || ids.has(node.nodeId)
      || typeof node.label !== 'string' || !node.label || typeof node.predicate !== 'string'
      || !['historical_fact', 'current_state'].includes(node.temporalScope)) throw new Error('核验条件编号或类型无效。')
    ids.add(node.nodeId)
  }
  const evaluated = new Set<string>()
  for (const node of value.evaluation.nodes) {
    if (!record(node) || !ids.has(node.nodeId) || evaluated.has(node.nodeId) || !['satisfied', 'violated', 'unknown', 'blocked'].includes(node.state)
      || typeof node.factState !== 'string' || !strings(node.reasons) || !strings(node.acceptedEvidenceIds) || !Array.isArray(node.rejectedEvidence)) throw new Error('核验条件与结果不能一一对应。')
    evaluated.add(node.nodeId)
  }
  for (const edge of value.graph.edges) if (!record(edge) || !ids.has(edge.from) || !ids.has(edge.to) || !['evidence', 'order'].includes(edge.kind)) throw new Error('核验依赖引用无效。')
  for (const field of ['missingNodeIds', 'violatedNodeIds'] as const) if (!strings(value.evaluation[field]) || value.evaluation[field].some(id => !ids.has(id))) throw new Error('核验结果引用未知条件。')
  if (!Array.isArray(value.sourceIssues) || value.sourceIssues.some(issue => typeof issue !== 'string' && (!record(issue) || typeof issue.code !== 'string'))) throw new Error('核验来源问题记录无效。')
  if (value.comparison !== null) {
    const comparison = value.comparison
    if (!record(comparison) || !verificationId.test(comparison.previousVerificationId) || !strings(comparison.changedNodeIds)
      || !record(comparison.impact)) throw new Error('局部影响比较缺少对应快照。')
    for (const names of [comparison.changedNodeIds, comparison.impact.evidenceAffectedNodeIds, comparison.impact.orderRecheckNodeIds, comparison.impact.unaffectedNodeIds]) {
      if (!strings(names) || names.some(id => !ids.has(id))) throw new Error('局部影响引用未知条件。')
    }
  }
}

function pendingKey(source: VerificationSource): string { return `autms.verification.pending.v1:${verificationSourceKey(source)}` }

/** Keep the exact request through a lost reply; only an explicit click resends it. */
export function pendingVerificationRequest(source: VerificationSource): VerificationRequest | null {
  const raw = localStorage.getItem(pendingKey(source))
  if (!raw) return null
  const request: VerificationRequest = JSON.parse(raw)
  if (!record(request) || !record(request.source) || !sameVerificationSource(source, request.source)
    || Object.keys(request).some(key => !['requestId', 'source', 'previousVerificationId'].includes(key))
    || typeof request.requestId !== 'string' || !/^[A-Za-z0-9_.:-]{1,128}$/.test(request.requestId)
    || (request.previousVerificationId !== undefined && !verificationId.test(request.previousVerificationId))) throw new Error('待核对的快照请求身份无效。')
  validateVerificationSource(request.source)
  return request
}

export function prepareVerificationRequest(source: VerificationSource, previousVerificationId?: string): VerificationRequest {
  const existing = pendingVerificationRequest(source)
  if (existing) return existing
  if (previousVerificationId !== undefined && !verificationId.test(previousVerificationId)) throw new Error('上一份核验快照编号无效。')
  const request: VerificationRequest = { requestId: `verification-${crypto.randomUUID()}`, source: { ...source }, ...(previousVerificationId ? { previousVerificationId } : {}) }
  const raw = JSON.stringify(request)
  localStorage.setItem(pendingKey(source), raw)
  if (localStorage.getItem(pendingKey(source)) !== raw) throw new Error('无法保存核验请求身份。')
  return request
}

export function acknowledgeVerificationRequest(request: VerificationRequest): void {
  const pending = pendingVerificationRequest(request.source)
  if (pending?.requestId === request.requestId) localStorage.removeItem(pendingKey(request.source))
}

export function verificationStateText(state: VerificationState, subject: TaskVerification['subject']): string {
  if (state === 'satisfied') return subject === 'operational_flow' ? '流程事实有支持' : '条件有证据支持'
  return ({ violated: '存在违反记录', unknown: '尚未确认', blocked: '前置条件未满足' })[state]
}

const reasonNames: Record<string, string> = {
  no_evidence: '尚无合格证据', missing_evidence: '尚无合格证据', evidence_missing: '尚无合格证据', no_applicable_evidence: '尚无适用于本条件的合格证据',
  calibration_required: '语义核验尚未校准', uncalibrated_evidence: '语义核验尚未校准',
  calibrated_verifier_required: '需要经过校准的语义核验', verifier_versions_required: '核验器版本资料不全',
  diagnostic_not_authoritative: '诊断结果不足以证明完成', prediction_not_evidence: '预测不能证明实际完成',
  non_authoritative_evidence: '诊断或预测不足以证明实际完成', evidence_verdict_unknown: '原始证据结论尚未确认',
  evidence_expired: '当前状态证据已过期', current_state_expired: '当前状态证据已过期', valid_until_required: '缺少当前证据有效期限',
  evidence_conflict: '支持证据相互冲突', source_mismatch: '证据来源不匹配', run_mismatch: '运行归属不匹配',
  order_not_satisfied: '先前步骤尚未确认完成', order_dependency_unsatisfied: '先前步骤尚未确认完成',
  dependency_not_satisfied: '前置证据尚不充分', evidence_dependency_unsatisfied: '前置证据尚不充分',
  evidence_dependency_not_satisfied: '前置证据尚不充分', order_dependency_not_satisfied: '先前步骤尚未确认完成', order_dependency_time_unknown: '先前步骤缺少可核对的完成时间',
  available_after_cutoff: '核验时证据尚不可用', evidence_from_future: '核验时证据尚不可用',
  not_available_at_as_of: '核验时证据尚不可用', future_occurrence: '证据晚于核验时间', run_not_assigned: '尚未关联实际运行',
  conflicting_evidence: '支持证据相互冲突', hard_constraint_violated: '已有硬约束违反记录',
  context_binding_missing: '任务上下文缺少关联资料', evidence_binding_missing: '证据缺少关联资料', binding_mismatch: '证据版本或上下文不一致',
}
export function verificationReasonText(reason: string): string { return reasonNames[reason.split(':')[0]] || '需要进一步核对' }
