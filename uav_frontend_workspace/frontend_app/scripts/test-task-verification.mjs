import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import ts from 'typescript'

const workspace = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const temporary = await mkdtemp(path.join(os.tmpdir(), 'autms-task-verification-'))
try {
  const sourceText = await readFile(path.join(workspace, 'src/services/taskVerification.ts'), 'utf8')
  const compiled = ts.transpileModule(sourceText, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ESNext } })
  const modulePath = path.join(temporary, 'taskVerification.mjs')
  await writeFile(modulePath, compiled.outputText)
  const api = await import(pathToFileURL(modulePath).href)
  const source = { kind: 'observation_task', id: 'observation-task-' + 'a'.repeat(32), runId: 'vertical-' + 'b'.repeat(32) }
  const mission = { kind: 'mission', id: 'mission-' + 'a'.repeat(32), runId: 'run-' + 'b'.repeat(32) }
  const firstId = 'verification-' + '1'.repeat(32)
  const secondId = 'verification-' + '2'.repeat(32)
  const snapshot = {
    schemaVersion: '1.0', verificationId: firstId,
    createdAt: '2026-11-06T02:00:00Z', asOf: '2026-11-06T02:00:00Z',
    source, subject: 'operational_flow', contractSha256: 'c'.repeat(64),
    graph: { source, nodes: [
      { nodeId: 'historical', label: '观测工件已保存', predicate: 'observation_recorded', temporalScope: 'historical_fact' },
      { nodeId: 'current', label: '当前观测有效性', predicate: 'current_observation_available', temporalScope: 'current_state' },
    ], edges: [{ from: 'historical', to: 'current', kind: 'evidence' }] },
    evaluation: { source, nodes: [
      { nodeId: 'historical', state: 'satisfied', factState: 'satisfied', reasons: [], acceptedEvidenceIds: ['real-artifact'], rejectedEvidence: [] },
      { nodeId: 'current', state: 'unknown', factState: 'unknown', reasons: ['no_applicable_evidence'], acceptedEvidenceIds: [], rejectedEvidence: [{ evidenceId: 'old-image', reasons: ['evidence_expired'] }] },
    ], overallState: 'satisfied', missingNodeIds: [], violatedNodeIds: [], executionEligible: false, acceptedAsCompletionEvidence: false },
    semanticSummary: { state: 'unknown', reason: 'semantic_target_not_defined_in_fixed_template' },
    sourceIssues: [], comparison: null, snapshotOnly: true, executionEligible: false, acceptedAsCompletionEvidence: false,
  }
  const clone = value => structuredClone(value)
  const invalid = change => { const value = clone(snapshot); change(value); assert.throws(() => api.validateTaskVerification(source, value)) }
  let count = 0
  const check = (name, run) => { run(); count++; console.log(`PASS ${name}`) }

  check('source and run namespaces stay exact, including explicit draft URL', () => {
    for (const ref of [source, mission]) {
      const url = new URL(api.verificationListUrl(ref), 'http://localhost')
      assert.equal(url.searchParams.get('runId'), ref.runId)
      const draft = { ...ref, runId: null }
      assert.equal(new URL(api.verificationListUrl(draft), 'http://localhost').searchParams.get('runId'), '')
      assert.notEqual(api.verificationSourceKey(ref), api.verificationSourceKey(draft))
    }
    for (const ref of [{ ...source, runId: mission.runId }, { ...mission, runId: source.runId }, { ...source, id: '../other' }, { ...source, runId: undefined }, { ...source, action: 'start' }]) assert.throws(() => api.verificationListUrl(ref))
  })
  check('operational support never becomes semantic success or execution permission', () => {
    const before = JSON.stringify(snapshot)
    api.validateTaskVerification(source, snapshot)
    assert.equal(JSON.stringify(snapshot), before)
    assert.equal(snapshot.semanticSummary.state, 'unknown')
    assert.equal(api.verificationStateText('satisfied', 'operational_flow'), '流程事实有支持')
    assert.equal(api.verificationStateText('satisfied', 'semantic_requirements'), '条件有证据支持')
    for (const field of ['executionEligible', 'acceptedAsCompletionEvidence']) {
      invalid(value => { value[field] = true })
      invalid(value => { value.evaluation[field] = true })
    }
    invalid(value => { value.snapshotOnly = false })
    invalid(value => { value.semanticSummary.state = 'satisfied' })
  })
  check('cross-source and cross-run snapshots are rejected at every envelope', () => {
    for (const field of ['source', 'graph', 'evaluation']) invalid(value => {
      if (field === 'source') value.source = mission
      else value[field].source = mission
    })
    invalid(value => { value.source.runId = 'vertical-' + 'f'.repeat(32) })
    invalid(value => { value.graph.source.runId = null })
    invalid(value => { value.evaluation.source.runId = null })
    invalid(value => { value.graph.source.extra = 'unexpected' })
  })
  check('duplicate, dangling and missing condition results cannot render', () => {
    invalid(value => { value.graph.nodes[1].nodeId = 'historical' })
    invalid(value => { value.evaluation.nodes[1].nodeId = 'historical' })
    invalid(value => { value.evaluation.nodes.pop() })
    invalid(value => { value.evaluation.nodes[1].nodeId = 'foreign' })
    invalid(value => { value.graph.edges[0].to = 'foreign' })
    invalid(value => { value.evaluation.missingNodeIds = ['foreign'] })
  })
  check('time scopes and saved expiry are preserved without present-clock reinterpretation', () => {
    api.validateTaskVerification(source, snapshot)
    assert.equal(snapshot.graph.nodes[0].temporalScope, 'historical_fact')
    assert.equal(snapshot.graph.nodes[1].temporalScope, 'current_state')
    assert.equal(snapshot.evaluation.nodes[1].rejectedEvidence[0].reasons[0], 'evidence_expired')
    for (const field of ['asOf', 'createdAt']) invalid(value => { value[field] = '2026-11-06T02:00:00' })
    invalid(value => { value.graph.nodes[1].temporalScope = 'forever' })
  })
  check('local impact only refers to conditions in the exact snapshot', () => {
    const value = clone(snapshot)
    value.comparison = { previousVerificationId: secondId, changedNodeIds: ['current'], impact: { evidenceAffectedNodeIds: [], orderRecheckNodeIds: [], unaffectedNodeIds: ['historical'] } }
    api.validateTaskVerification(source, value)
    for (const field of ['changedNodeIds', 'evidenceAffectedNodeIds', 'orderRecheckNodeIds', 'unaffectedNodeIds']) {
      const changed = clone(value)
      if (field === 'changedNodeIds') changed.comparison[field] = ['foreign']
      else changed.comparison.impact[field] = ['foreign']
      assert.throws(() => api.validateTaskVerification(source, changed))
    }
  })
  const summary = { id: firstId, source, createdAt: snapshot.createdAt, subject: snapshot.subject, overallState: snapshot.evaluation.overallState }
  check('list sorting is pure and rejects mixed origins, IDs and duplicate records', () => {
    const newer = { ...summary, id: secondId, createdAt: '2026-11-06T02:01:00Z' }
    const list = { verifications: [summary, newer] }
    assert.equal(api.validateVerificationList(source, list)[0].id, secondId)
    assert.equal(list.verifications[0].id, firstId)
    for (const entry of [{ ...summary, source: mission }, { ...summary, verificationId: secondId }, { ...summary, id: '../other' }]) assert.throws(() => api.validateVerificationList(source, { verifications: [entry] }))
    assert.throws(() => api.validateVerificationList(source, { verifications: [summary, summary] }))
    assert.deepEqual(api.validateVerificationList(source, { verifications: [] }), [])
  })
  check('unknown and prefixed reasons retain readable conservative descriptions', () => {
    assert.equal(api.verificationReasonText('evidence_dependency_not_satisfied:historical'), '前置证据尚不充分')
    assert.equal(api.verificationReasonText('binding_mismatch:sceneVersion'), '证据版本或上下文不一致')
    assert.equal(api.verificationReasonText('new_server_reason'), '需要进一步核对')
    assert.equal(api.verificationStateText('blocked', 'semantic_requirements'), '前置条件未满足')
  })
  const values = new Map()
  globalThis.localStorage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) }
  check('lost-reply retries keep the original exact request and comparison identity', () => {
    const request = api.prepareVerificationRequest(source, firstId)
    assert.deepEqual(api.prepareVerificationRequest(source, secondId), request)
    assert.equal(api.pendingVerificationRequest(source).previousVerificationId, firstId)
    assert.deepEqual(Object.keys(request).sort(), ['previousVerificationId', 'requestId', 'source'])
    assert.notEqual(api.prepareVerificationRequest(mission).requestId, request.requestId)
    assert.notEqual(api.prepareVerificationRequest({ ...source, runId: null }).requestId, request.requestId)
    api.acknowledgeVerificationRequest({ ...request, requestId: 'foreign-response' })
    assert.deepEqual(api.pendingVerificationRequest(source), request)
    api.acknowledgeVerificationRequest(request)
    assert.equal(api.pendingVerificationRequest(source), null)
  })
  check('persistence failure blocks a save payload and corrupt requests cannot be sent', () => {
    globalThis.localStorage = { getItem: () => null, setItem: () => { throw new Error('disk unavailable') } }
    assert.throws(() => api.prepareVerificationRequest(source), /disk unavailable/)
    globalThis.localStorage = { getItem: () => JSON.stringify({ requestId: 'known', source, action: 'start' }) }
    assert.throws(() => api.prepareVerificationRequest(source))
    globalThis.localStorage = { getItem: () => JSON.stringify({ requestId: 'known', source: mission }) }
    assert.throws(() => api.prepareVerificationRequest(source))
  })
  console.log(`${count} task-verification checks passed`)
} finally {
  await rm(temporary, { recursive: true, force: true })
}
