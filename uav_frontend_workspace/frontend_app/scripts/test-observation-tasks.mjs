import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL, fileURLToPath } from 'node:url'
import ts from 'typescript'

const workspace = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const temporary = await mkdtemp(path.join(os.tmpdir(), 'autms-observation-task-'))
try {
  const modules = {}
  for (const name of ['runProjection', 'observationTasks']) {
    const source = await readFile(path.join(workspace, `src/services/${name}.ts`), 'utf8')
    const compiled = ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ESNext } })
    const file = path.join(temporary, `${name}.mjs`)
    await writeFile(file, compiled.outputText)
    modules[name] = await import(pathToFileURL(file).href)
  }
  const { parseRunRef, runRefSearch, runKey } = modules.runProjection
  const { validateObservationTaskReport, motionArtifactUrl, observationCommandId, observationResultText } = modules.observationTasks
  const id = 'observation-task-' + 'a'.repeat(32)
  const rid = 'vertical-' + 'b'.repeat(32)
  const oid = 'obs-' + 'c'.repeat(32)
  const profile = { profileId: 'horizontal-' + 'd'.repeat(32), artifactSha256: 'e'.repeat(64), expectedExecutorInstance: 'f'.repeat(32) }
  const contract = { template: 'checkpoint_rgbd_return_v1', profileReference: profile, landingPolicy: 'return_and_land', captureBudget: { maxFrames: 1, maxArtifactBytes: 8388608, maxRequestSeconds: .8 } }
  const task = { source: 'observation_task', id, runId: rid, state: 'accepted', blockingReasons: [], contract }
  const ref = { source: 'observation_task', taskId: id, runId: rid, view: 'live' }
  const packet = { observationId: oid, runId: rid, ownerKind: 'motion_trial', intrinsics: { width: 640, height: 360 }, sha256: '1'.repeat(64), depthSha256: '2'.repeat(64) }
  const report = { task, contract, execution: { trial: { runId: rid, state: 'passed', apiReleaseConfirmed: true, groundStopConfirmed: true, lastTelemetry: { landed: true, apiControl: false } }, events: [{ runId: rid, kind: 'passed' }] }, observationCapture: { runId: rid, state: 'captured_unverified', packet }, result: { motion: 'passed', capture: 'captured_unverified', controlSession: 'released', semanticMission: 'unknown' }, events: [{ taskId: id, runId: rid, eventType: 'accepted' }] }
  let count = 0
  const check = (name, fn) => { fn(); count++; console.log(`PASS ${name}`) }

  check('finite tasks round-trip independently of old mission/run namespace', () => {
    for (const view of ['live', 'replay']) for (const runId of [rid, null]) {
      const value = { ...ref, runId, view }
      assert.deepEqual(parseRunRef(runRefSearch(value)), { ref: value, error: null })
    }
    assert.equal(parseRunRef(`?source=observation_task&taskId=${id}`).ref.view, 'live')
    assert.notEqual(runKey(ref), runKey({ ...ref, runId: null }))
    assert.notEqual(runKey(ref), runKey({ ...ref, view: 'replay' }))
  })
  check('cross-source, duplicate, traversal and invalid IDs are rejected', () => {
    for (const query of [`?source=observation_task&taskId=${id}&missionId=mission-${'a'.repeat(32)}`, `?source=observation_task&taskId=${id}&runId=run-${'b'.repeat(32)}`, `?source=observation_task&taskId=${id}&taskId=${id}`, '?source=observation_task&taskId=../other', `?source=runtime&taskId=${id}`, `?source=observation_task&taskId=${id}&runId=`]) {
      assert.equal(parseRunRef(query).ref, null, query)
      assert.ok(parseRunRef(query).error, query)
    }
  })
  check('valid report is a pure read and keeps semantic completion unknown', () => {
    const raw = JSON.stringify(report)
    validateObservationTaskReport(ref, report)
    validateObservationTaskReport({ ...ref, runId: null }, report)
    assert.equal(JSON.stringify(report), raw)
    assert.equal(observationResultText('semanticMission', 'passed'), '目标未核验')
  })
  check('task, native run, capture packet and events require exact identity', () => {
    const variants = [
      { ...report, task: { ...task, id: 'observation-task-' + 'f'.repeat(32) } },
      { ...report, execution: { ...report.execution, trial: { ...report.execution.trial, runId: 'vertical-' + '1'.repeat(32) } } },
      { ...report, observationCapture: { ...report.observationCapture, runId: 'vertical-' + '1'.repeat(32) } },
      { ...report, observationCapture: { ...report.observationCapture, packet: { ...packet, runId: 'vertical-' + '1'.repeat(32) } } },
      { ...report, observationCapture: { ...report.observationCapture, packet: { ...packet, missionId: 'mission-' + 'a'.repeat(32) } } },
      { ...report, events: [{ taskId: 'observation-task-' + 'f'.repeat(32) }] },
      { ...report, execution: { ...report.execution, events: [{ runId: 'vertical-' + '1'.repeat(32) }] } },
    ]
    for (const value of variants) assert.throws(() => validateObservationTaskReport(ref, value))
    assert.throws(() => validateObservationTaskReport({ ...ref, runId: 'vertical-' + 'f'.repeat(32) }, report))
  })
  check('pre-dispatch null-run task events remain valid after exact native assignment', () => {
    const events = [
      { taskId: id, runId: null, kind: 'task_created' },
      { taskId: id, runId: null, kind: 'start_attempted' },
      { taskId: id, runId: rid, kind: 'native_run_accepted' },
    ]
    validateObservationTaskReport(ref, { ...report, events })
    assert.throws(() => validateObservationTaskReport(ref, { ...report, events: [{ kind: 'task_created', runId: null }] }))
    assert.throws(() => validateObservationTaskReport(ref, { ...report, events: [{ taskId: 'observation-task-' + 'f'.repeat(32), kind: 'task_created', runId: null }] }))
    assert.throws(() => validateObservationTaskReport(ref, { ...report, events: [{ taskId: id, kind: 'native_run_accepted', runId: 'vertical-' + 'f'.repeat(32) }] }))
    assert.throws(() => validateObservationTaskReport(ref, { ...report, execution: { ...report.execution, events: [{ taskId: id, kind: 'sample', runId: null }] } }))
    assert.throws(() => validateObservationTaskReport(ref, { ...report, execution: { ...report.execution, events: [{ taskId: id, kind: 'sample' }] } }))
  })
  check('image references reject invalid hashes, dimensions and observation IDs', () => {
    for (const changed of [{ sha256: 'fake' }, { observationId: '../other' }, { intrinsics: { width: NaN, height: 360 } }, { ownerKind: 'mission' }]) {
      assert.throws(() => validateObservationTaskReport(ref, { ...report, observationCapture: { ...report.observationCapture, packet: { ...packet, ...changed } } }))
    }
    assert.equal(motionArtifactUrl(rid, oid, 'rgb.png'), `/api/runtime/horizontal-observation-trials/${rid}/artifacts/${oid}/rgb.png`)
    assert.throws(() => motionArtifactUrl('../run', oid, 'rgb.png'))
  })
  check('a receipt or passed motion alone never verifies released control', () => {
    for (const changed of [{ apiReleaseConfirmed: false }, { groundStopConfirmed: false }, { lastTelemetry: { landed: false, apiControl: false } }, { lastTelemetry: { landed: true, apiControl: true } }]) {
      assert.throws(() => validateObservationTaskReport(ref, { ...report, execution: { ...report.execution, trial: { ...report.execution.trial, ...changed } } }))
    }
    assert.throws(() => validateObservationTaskReport(ref, { ...report, result: { ...report.result, semanticMission: 'passed' } }))
  })
  check('unstarted or unsupported landing contracts need no invented execution', () => {
    const unsupported = { ...contract, landingPolicy: 'no_landing' }
    const value = { ...report, task: { ...task, state: 'blocked', runId: null, contract: unsupported, blockingReasons: ['no_landing_hold_and_handover_not_verified'] }, contract: unsupported, execution: null, observationCapture: null, result: { motion: 'not_started', capture: 'not_collected', controlSession: 'not_started', semanticMission: 'unknown' }, events: [] }
    validateObservationTaskReport({ ...ref, runId: null }, value)
    assert.equal(value.task.state, 'blocked')
    assert.equal(value.execution, null)
  })
  check('missing or mismatched contract and invalid budgets do not render', () => {
    assert.throws(() => validateObservationTaskReport(ref, { ...report, contract: { ...contract, landingPolicy: 'no_landing' } }))
    for (const budget of [{ maxFrames: 2 }, { maxArtifactBytes: 0 }, { maxRequestSeconds: Infinity }, { maxRequestSeconds: 1.1 }]) {
      const invalidContract = { ...contract, captureBudget: { ...contract.captureBudget, ...budget } }
      assert.throws(() => validateObservationTaskReport(ref, { ...report, task: { ...task, contract: invalidContract }, contract: invalidContract }))
    }
  })
  check('durable command identity survives repeated starts and remains task-scoped', () => {
    const values = new Map()
    globalThis.localStorage = { getItem: key => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) }
    const first = observationCommandId(id, 'start')
    assert.equal(observationCommandId(id, 'start'), first)
    assert.notEqual(observationCommandId(id, 'abort'), first)
    assert.notEqual(observationCommandId('observation-task-' + 'f'.repeat(32), 'start'), first)
    assert.equal(values.size, 3)
    assert.throws(() => observationCommandId('../task', 'start'))
  })
  check('storage failure prevents issuing an unrecorded command identity', () => {
    globalThis.localStorage = { getItem: () => null, setItem: () => {} }
    assert.throws(() => observationCommandId(id, 'start'))
    globalThis.localStorage = { getItem: () => { throw new Error('storage unavailable') } }
    assert.throws(() => observationCommandId(id, 'start'))
  })
  console.log(`${count} observation-task projection checks passed`)
} finally {
  delete globalThis.localStorage
  await rm(temporary, { recursive: true, force: true })
}
