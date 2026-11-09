import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL, fileURLToPath } from 'node:url'
import ts from 'typescript'

const workspace = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const temporary = await mkdtemp(path.join(os.tmpdir(), 'autms-run-projection-'))
try {
  const source = await readFile(path.join(workspace, 'src/services/runProjection.ts'), 'utf8')
  const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ESNext } })
  const moduleFile = path.join(temporary, 'runProjection.mjs')
  await writeFile(moduleFile, compiled.outputText)
  const { parseRunRef, runRefSearch, runKey, validateRuntimeRef, mergeEvents, projectMission } = await import(pathToFileURL(moduleFile).href)
  const mid = 'mission-' + 'a'.repeat(32)
  const otherMid = 'mission-' + 'b'.repeat(32)
  const rid = 'run-' + 'c'.repeat(32)
  const oid = 'obs-' + 'd'.repeat(32)
  const mission = {
    id: mid, runId: rid, state: 'unconfirmed', mode: 'shadow', observationCount: 1,
    runtimeVersion: '0.4.0', contract: { missionId: mid, originalText: '检查施工路口', sourceMode: 'offline',
      semanticReviewRequired: true, targets: [], constraints: [], issues: [], taskVersion: 1, sceneVersion: 'city', mapVersion: 'z80' },
    result: { mission_success: 'unknown', navigation_success: 'unknown' },
  }
  const event = (seq, eventType, payload = {}) => ({ seq, missionId: mid, recordedAt: '2026-10-24T01:00:00Z', eventType, payload })
  const observation = {
    missionId: mid, runId: rid, observationId: oid, intrinsics: { width: 640, height: 360 }, sensorSkewNs: 1,
    taskVersion: 1, planVersion: 1, sceneVersion: 'city', mapVersion: 'z80', clockSessionId: 'clock',
    sensorTimestampNs: '1792730960331963904', sha256: 'original-rgb-hash', pose: { x: 1, y: 2, z: 3 },
  }
  const analysis = {
    missionId: mid, runId: rid, observationId: oid, backend: 'grounding_dino', elapsedMs: 10,
    taskVersion: 1, planVersion: 1, sceneVersion: 'city', mapVersion: 'z80', clockSessionId: 'clock',
    sensorTimestampNs: observation.sensorTimestampNs, sourceImageSha256: observation.sha256,
    geometryInputCheck: { eligible: false, reasons: ['not_calibrated'] },
    detections: [{ label: 'building', score: .5, box: [.1, .2, .3, .4] }], visualGoalVerified: 'unknown',
  }
  let checks = 0
  const check = (name, fn) => { fn(); checks++; console.log(`PASS ${name}`) }

  check('all provenances round trip without changing live/replay identity', () => {
    for (const ref of [
      { source: 'runtime', missionId: mid, runId: rid, view: 'live' },
      { source: 'runtime', missionId: mid, runId: null, view: 'replay' },
      { source: 'diagnostic', diagnosticId: 'diagnostic-' + 'd'.repeat(32), view: 'replay' },
      { source: 'legacy_verified', legacyId: 'legacy-001', view: 'replay' },
      { source: 'legacy_unverified', scenarioId: 'astar', view: 'replay' },
      { source: 'design_example', scenarioId: 'workflow', view: 'replay' },
    ]) assert.deepEqual(parseRunRef(runRefSearch(ref)), { ref, error: null })
    assert.notEqual(runKey({ source: 'design_example', scenarioId: 'scenario_a', view: 'replay' }),
      runKey({ source: 'legacy_unverified', scenarioId: 'scenario_a', view: 'replay' }))
  })
  check('default source only applies to an explicit valid mission reference', () => {
    assert.equal(parseRunRef(`?missionId=${mid}`).ref.source, 'runtime')
    assert.deepEqual(parseRunRef('?tab=overview'), { ref: null, error: null })
    assert.equal(parseRunRef('?view=replay').ref, null)
    assert.ok(parseRunRef('?view=replay').error)
  })
  check('invalid, duplicate, empty and cross-source identity query is rejected', () => {
    for (const query of [
      '?source=no_such_source', '?source=__proto__', '?source=constructor', '?source=runtime&missionId=', '?source=runtime&missionId=../../other',
      `?missionId=${mid}&runId=bad`, `?missionId=${mid}&view=other`,
      `?missionId=${mid}&missionId=${otherMid}`, `?missionId=${mid}&scenarioId=legacy`,
      '?source=design_example&scenarioId=a&view=live', '?source=legacy_verified&legacyId=../a',
      '?source=design_example&scenarioId=not_existing', '?source=legacy_unverified&scenarioId=not_existing',
    ]) { assert.equal(parseRunRef(query).ref, null, query); assert.ok(parseRunRef(query).error, query) }
  })
  check('explicit wrong run and mission fail without historical fallback', () => {
    validateRuntimeRef({ source: 'runtime', missionId: mid, runId: rid, view: 'live' }, mission)
    validateRuntimeRef({ source: 'runtime', missionId: mid, runId: null, view: 'live' }, mission)
    assert.throws(() => validateRuntimeRef({ source: 'runtime', missionId: mid, runId: 'run-' + 'e'.repeat(32), view: 'live' }, mission))
    assert.throws(() => validateRuntimeRef({ source: 'runtime', missionId: otherMid, runId: rid, view: 'live' }, mission))
    assert.throws(() => validateRuntimeRef({ source: 'runtime', missionId: mid, runId: rid, view: 'live' },
      { ...mission, contract: { ...mission.contract, missionId: otherMid } }))
  })
  check('incremental stream sorts, deduplicates and preserves global sequence gaps', () => {
    const first = event(3, 'mission_created')
    const later = event(9, 'observation_captured', observation)
    assert.deepEqual(mergeEvents([first], [later, first], mid), [first, later])
    assert.throws(() => mergeEvents([first], [{ ...first, missionId: otherMid }], mid))
    assert.throws(() => mergeEvents([first], [{ ...first, payload: { changed: true } }], mid))
    assert.throws(() => mergeEvents([], [event(NaN, 'bad')], mid))
  })
  check('unknown/missing results remain unknown/missing and camera poses never create flight path', () => {
    const projected = projectMission(mission, [event(3, 'mission_created'), event(9, 'observation_captured', observation)])
    assert.deepEqual(projected.result, mission.result)
    assert.equal('inspection_complete' in projected.result, false)
    assert.deepEqual(projected.actualRoute, [])
    assert.equal(projected.costs.observations, 1)
    assert.equal(projected.costs.localPerceptionRequests, 0)
    assert.equal(projected.eventCursor, 9)
    assert.equal(projected.versions.taskVersion, '1')
  })
  check('missing costs do not become zero and partial event window does not imply zero calls', () => {
    const projected = projectMission({ ...mission, observationCount: undefined, result: undefined }, [])
    assert.deepEqual(projected.costs, { observations: null, localPerceptionRequests: null })
    assert.deepEqual(projected.result, {})
  })
  check('analysis associates only exact mission/run/observation/version/hash identity', () => {
    const good = [event(3, 'mission_created'), event(9, 'observation_captured', observation), event(11, 'perception_diagnostic', analysis)]
    assert.equal(projectMission({ ...mission, latestObservation: observation, latestPerception: analysis }, good).analyses.length, 1)
    for (const change of [
      { missionId: otherMid }, { runId: 'run-' + 'f'.repeat(32) }, { observationId: 'missing' },
      { taskVersion: 2 }, { planVersion: undefined }, { clockSessionId: 'another' },
      { sensorTimestampNs: '1792730960331963905' }, { sourceImageSha256: 'other-frame' },
    ]) {
      const projected = projectMission({ ...mission, latestPerception: { ...analysis, ...change } }, good.slice(0, 2))
      assert.equal(projected.analyses.length, 0, JSON.stringify(change))
      assert.ok(projected.projectionIssues.length)
    }
  })
  check('late perception without its frame cannot attach to latest other frame', () => {
    const projected = projectMission({ ...mission, latestObservation: { ...observation, observationId: 'new-frame' }, latestPerception: analysis }, [])
    assert.equal(projected.observations.length, 1)
    assert.equal(projected.analyses.length, 0)
    assert.equal(projected.projectionIssues[0].code, 'analysis_observation_unavailable')
  })
  check('malformed saved image/model shapes cannot crash typed presentation components', () => {
    for (const change of [{ intrinsics: null }, { intrinsics: { width: 0, height: 360 } }, { sensorSkewNs: -1 }]) {
      const projected = projectMission({ ...mission, latestObservation: { ...observation, ...change } }, [])
      assert.equal(projected.observations.length, 0)
      assert.equal(projected.projectionIssues[0].code, 'observation_shape_invalid')
    }
    for (const change of [{ detections: {} }, { rankedTextCandidates: [null] }, { geometryInputCheck: null },
      { detections: [{ label: 'building', score: .5, box: [NaN, 1, 2, 3] }] }]) {
      const projected = projectMission({ ...mission, latestObservation: observation, latestPerception: { ...analysis, ...change } }, [])
      assert.equal(projected.analyses.length, 0)
      assert.equal(projected.projectionIssues[0].code, 'analysis_shape_invalid')
    }
  })
  check('projection does not mutate saved mission, packets or events', () => {
    const original = JSON.stringify({ mission, observation, analysis })
    const events = [event(3, 'mission_created'), event(9, 'observation_captured', observation), event(11, 'perception_diagnostic', analysis)]
    projectMission(mission, events)
    assert.equal(JSON.stringify({ mission, observation, analysis }), original)
    assert.equal(events.length, 3)
  })
  check('configured observations and analyses cannot mix sensor/home/command epochs', () => {
    const versions = { planVersion: 2, sensorVersion: 'rgbd-v1', homeVersion: 'unregistered', runConfigId: 'read-only', runConfigDigest: 'config-hash' }
    const configured = { ...mission, contract: { ...mission.contract, ...versions } }
    const frame = { ...observation, ...versions, commandVersion: 3, taskIndex: 0 }
    const inference = { ...analysis, ...versions, commandVersion: 3, taskIndex: 0 }
    const good = projectMission({ ...configured, latestObservation: frame, latestPerception: inference }, [])
    assert.equal(good.observations.length, 1)
    assert.equal(good.analyses.length, 1)
    assert.equal(good.versions.sensorVersion, versions.sensorVersion)
    for (const field of Object.keys(versions)) {
      const projected = projectMission({ ...configured, latestObservation: { ...frame, [field]: 'other' } }, [])
      assert.equal(projected.observations.length, 0)
      assert.equal(projected.projectionIssues[0].code, 'observation_configuration_mismatch')
    }
    for (const field of [...Object.keys(versions), 'commandVersion', 'taskIndex']) {
      const projected = projectMission({ ...configured, latestObservation: frame, latestPerception: { ...inference, [field]: 'other' } }, [])
      assert.equal(projected.analyses.length, 0)
    }
    assert.deepEqual(good.actualRoute, [])
  })
  console.log(`${checks} run identity/projection checks passed; no network, models or flight requested.`)
} finally {
  await rm(temporary, { recursive: true, force: true })
}
