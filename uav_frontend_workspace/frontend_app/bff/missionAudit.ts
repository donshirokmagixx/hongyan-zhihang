import fs from 'node:fs'
import path from 'node:path'
import { createHash, randomUUID } from 'node:crypto'
import { buildMissionContract, normalizeLegacyResult } from '../src/domain/missionContract.ts'
import type { ContractInput, SourceMode } from '../src/domain/missionContract.ts'

export function auditRoot(rootDir: string) { return path.resolve(rootDir, '../../research/vln_integration_20260910/m0_runtime') }
export function safeId(value: string) {
  if (typeof value !== 'string' || !/^[a-zA-Z0-9_-]{1,120}$/.test(value)) throw new Error('Invalid identifier')
  return value
}
export function appendAuditEvent(rootDir: string, missionId: string, eventType: string, sourceMode: SourceMode, payload: unknown) {
  const dir = path.join(auditRoot(rootDir), 'missions', safeId(missionId))
  fs.mkdirSync(dir, { recursive: true })
  const event = { schemaVersion: '1.0', eventId: randomUUID(), missionId, recordedAt: new Date().toISOString(), eventType, sourceMode, payload }
  fs.appendFileSync(path.join(dir, 'events.jsonl'), `${JSON.stringify(event)}\n`, 'utf8')
  return event
}
export function persistContract(rootDir: string, input: ContractInput, sourceMode: 'parsed_request' | 'local_fallback') {
  safeId(input.missionId)
  if (!['astar', 'rl', 'simpleavoid', 'hybrid'].includes(input.strategy)) throw new Error('Invalid strategy')
  if (!['CityEnviron', 'SimpleAvoid'].includes(input.sceneId)) throw new Error('Invalid scene')
  if (typeof input.originalText !== 'string' || input.originalText.length > 12000 || !Array.isArray(input.tasks) || input.tasks.length > 20) throw new Error('Invalid contract input')
  for (const task of input.tasks) {
    if (!task || typeof task.poiId !== 'string' || typeof task.title !== 'string' || typeof task.priority !== 'number') throw new Error('Invalid task')
  }
  const catalog = JSON.parse(fs.readFileSync(path.resolve(rootDir, '../city_environ_poi_catalog.v1.json'), 'utf8'))
  const contract = buildMissionContract(input, catalog.formal_pois.map((p: { id: string }) => p.id))
  if (sourceMode === 'local_fallback') {
    contract.issues.push('fallback_requires_review')
    contract.executionReadiness = 'blocked'
  }
  contract.persistence = 'stored'
  appendAuditEvent(rootDir, input.missionId, 'contract_created', sourceMode, contract)
  return contract
}
export function readAuditEvents(rootDir: string, missionId: string) {
  const file = path.join(auditRoot(rootDir), 'missions', safeId(missionId), 'events.jsonl')
  if (!fs.existsSync(file)) return []
  return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line))
}
/** Import only known run roots. Never accept a client-supplied filesystem path. */
export function importRun(rootDir: string, missionId: string, strategy: string, runId: string) {
  safeId(missionId); safeId(runId)
  if (!['astar', 'rl'].includes(strategy)) throw new Error('Unsupported run strategy')
  const relative = strategy === 'astar'
    ? `../../A_No_CNN 150K/logs/astar_runs/${runId}/metrics.json`
    : `../../UAV_Navigation_DRL_AirSim/logs/City/DEMO_FRONTEND/${runId}/frontend_summary.json`
  const sourcePath = path.resolve(rootDir, relative)
  const bytes = fs.readFileSync(sourcePath)
  const raw = JSON.parse(bytes.toString('utf8'))
  const sha256 = createHash('sha256').update(bytes).digest('hex')
  const existing = readAuditEvents(rootDir, missionId).find((e) => e.eventType === 'legacy_run_imported' && e.payload?.sha256 === sha256 && e.payload?.sourcePath === sourcePath)
  if (existing) return existing
  return appendAuditEvent(rootDir, missionId, 'legacy_run_imported', 'historical_run', {
    strategy, runId, sourcePath, sha256, raw,
    simulationMode: strategy === 'astar' ? raw.args?.altitude_lock_mode ?? 'unknown' : 'unknown',
    result: normalizeLegacyResult(raw.success, strategy === 'astar' ? raw.args?.landing : undefined),
    note: 'Imported existing artifact; not a new flight or a full mission completion claim.',
  })
}
