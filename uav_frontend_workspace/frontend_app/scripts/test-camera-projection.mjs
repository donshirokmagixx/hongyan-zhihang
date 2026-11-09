import assert from 'node:assert/strict'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'

const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'autms-camera-projection-'))
try {
  const source = await fs.readFile(new URL('../src/services/cameraProjection.ts', import.meta.url), 'utf8')
  const file = path.join(temp, 'camera.mjs')
  await fs.writeFile(file, ts.transpileModule(source, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ES2022 } }).outputText)
  const { latestGroundCameraJob, cameraJobForMission } = await import(pathToFileURL(file).href)
  const mission = { id: 'm1', runId: 'r1', cameraJobId: `camera-${'a'.repeat(32)}` }
  const job = { id: mission.cameraJobId, missionId: 'm1', state: 'waiting', flightControlApplied: false, controlScope: 'ground_camera_only', restoreVerified: false, viewIndex: -1, plan: [{ yawDegrees: -130, pitchDegrees: 80 }, { yawDegrees: -12, pitchDegrees: 60 }, { yawDegrees: 100, pitchDegrees: 60 }] }
  const event = (seq, payload = job, eventType = 'camera_state_changed', missionId = 'm1') => ({ seq, payload, eventType, missionId })
  assert.equal(latestGroundCameraJob(mission, []), undefined)
  assert.equal(latestGroundCameraJob(mission, [event(1)]), job)
  assert.equal(cameraJobForMission({ ...mission, runId: null }, job), job, 'pre-run reservation has no synthetic run ID')
  for (const patch of [{ id: `camera-${'b'.repeat(32)}` }, { missionId: 'other' }, { runId: 'other' }, { flightControlApplied: true }, { controlScope: 'flight' }, { state: 'approved' }, { plan: [null] }, { viewIndex: 3 }, { viewIndex: -2 }, { viewIndex: .5 }, { restoreVerified: 'true' }, { pointingVerified: 1 }, { reason: {} }]) {
    assert.equal(cameraJobForMission(mission, { ...job, ...patch }), undefined)
    assert.equal(latestGroundCameraJob(mission, [event(1), event(2, { ...job, ...patch })]), job)
  }
  assert.equal(latestGroundCameraJob(mission, [event(1, job, 'camera_state_changed', 'other')]), undefined)
  assert.equal(latestGroundCameraJob(mission, [event(1, job, 'observation_captured')]), undefined)
  assert.equal(cameraJobForMission(mission, { ...job, plan: [{ yawDegrees: NaN, pitchDegrees: 80 }, ...job.plan.slice(1)] }), undefined)
  assert.equal(cameraJobForMission(mission, { ...job, plan: [{ yawDegrees: '-130', pitchDegrees: 80 }, ...job.plan.slice(1)] }), undefined)
  assert.equal(latestGroundCameraJob({ ...mission, cameraJobId: undefined }, [event(1)]), undefined)
  const restored = { ...job, state: 'completed', viewIndex: 2, restoreVerified: true, lastPoseComparison: { matches: true, positionErrorMeters: .001, orientationErrorDegrees: .01 } }
  const events = [event(1), event(2, restored, 'camera_job_finished')]
  assert.equal(latestGroundCameraJob(mission, events.filter(e => e.seq <= 1)), job, 'past prefix cannot show future restoration')
  assert.equal(latestGroundCameraJob(mission, events), restored)
  const before = JSON.stringify({ mission, events })
  latestGroundCameraJob(mission, events)
  assert.equal(JSON.stringify({ mission, events }), before)
  console.log(JSON.stringify({ passed: true, groups: 6, scope: 'camera identity, reservation/run association, state/shape rejection, event provenance, prefix restoration isolation and immutability; no HTTP or control' }))
} finally {
  assert.ok(temp.startsWith(path.join(os.tmpdir(), 'autms-camera-projection-')))
  await fs.rm(temp, { recursive: true, force: true })
}
