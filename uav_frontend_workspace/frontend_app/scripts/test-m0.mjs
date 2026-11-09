import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { buildMissionContract, normalizeLegacyResult, assertContractExecutable } from '../src/domain/missionContract.ts'
import { persistContract, readAuditEvents, importRun } from '../bff/missionAudit.ts'

const input = { missionId: 'm0-test', originalText: '前往塔楼', sceneId: 'CityEnviron', strategy: 'astar', tasks: [{ poiId: 'tower', title: '塔楼', priority: 1 }] }
test('plain navigation remains explicitly limited to legacy arrival', () => {
  const c = buildMissionContract(input, ['tower'])
  assert.equal(c.executionReadiness, 'legacy_navigation_only')
  assert.doesNotThrow(() => assertContractExecutable(c))
})
test('no landing preserved and not silently passed to legacy landing executor', () => {
  const c = buildMissionContract({ ...input, originalText: '前往塔楼，不要降落' }, ['tower'])
  assert.deepEqual(c.constraints.map((x) => x.kind), ['no_landing'])
  assert.throws(() => assertContractExecutable(c))
})
test('contradictory landing has explicit issue', () => {
  const c = buildMissionContract({ ...input, originalText: '不要降落，到达后降落' }, ['tower'])
  assert.ok(c.issues.includes('landing_constraint_conflict'))
})
test('unknown POI and unsupported visual completion cannot pass', () => {
  const c = buildMissionContract({ ...input, originalText: '检查塔楼' }, [])
  assert.ok(c.issues.includes('unknown_poi'))
  assert.ok(c.issues.includes('visual_completion_not_connected'))
})
test('direction, ordering, avoidance and dwell keep source evidence', () => {
  const c = buildMissionContract({ ...input, originalText: '先去右侧塔楼，再避开禁区，停留5秒' }, ['tower'])
  for (const kind of ['direction','order','avoid','dwell']) assert.ok(c.constraints.some((x) => x.kind === kind))
  assert.ok(c.constraints.every((x) => x.state === 'unknown'))
})
test('legacy success never becomes inspection or complete mission success', () => {
  const r = normalizeLegacyResult(true, false)
  assert.equal(r.navigation_success, 'satisfied')
  assert.equal(r.mission_success, 'unknown')
  assert.equal(r.landing_success, 'not_applicable')
  assert.equal(normalizeLegacyResult(false).mission_success, 'violated')
  assert.equal(normalizeLegacyResult('true').navigation_success, 'unknown')
})
test('append, replay, source provenance, import idempotency and traversal rejection', () => {
  const workspace = fs.mkdtempSync(path.join(os.tmpdir(), 'autms-m0-'))
  const root = path.join(workspace, 'uav_frontend_workspace', 'frontend_app')
  fs.mkdirSync(root, { recursive: true })
  fs.writeFileSync(path.resolve(root, '../city_environ_poi_catalog.v1.json'), JSON.stringify({ formal_pois: [{ id: 'tower' }] }))
  const c = persistContract(root, input, 'local_fallback')
  assert.equal(c.persistence, 'stored')
  assert.ok(c.issues.includes('fallback_requires_review'))
  const run = path.join(workspace, 'A_No_CNN 150K/logs/astar_runs/test_run')
  fs.mkdirSync(run, { recursive: true })
  fs.writeFileSync(path.join(run, 'metrics.json'), JSON.stringify({ success: true, args: { altitude_lock_mode: 'clamp', landing: false } }))
  const first = importRun(root, input.missionId, 'astar', 'test_run')
  assert.equal(first.payload.simulationMode, 'clamp')
  assert.equal(first.sourceMode, 'historical_run')
  assert.equal(first.eventId, importRun(root, input.missionId, 'astar', 'test_run').eventId)
  assert.equal(readAuditEvents(root, input.missionId).length, 2)
  assert.throws(() => readAuditEvents(root, '../escape'))
  assert.throws(() => importRun(root, input.missionId, 'astar', '../escape'))
  // Keep the small temporary fixture for inspection; never delete a computed directory.
})
