import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createHash } from 'node:crypto'
import { importRun, auditRoot } from '../bff/missionAudit.ts'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const workspace = path.resolve(root, '../..')
const stamp = new Date().toISOString().replace(/[:.]/g, '-')
const output = path.join(auditRoot(root), 'baselines', stamp)
fs.mkdirSync(output, { recursive: true })
const sources = [
  'uav_frontend_workspace/frontend_app/package.json',
  'uav_frontend_workspace/city_environ_poi_catalog.v1.json',
  'A_No_CNN 150K/run_astar_pipeline.ps1',
  'A_No_CNN 150K/airsim_settings/settings_city_multirotor.json',
  'A_No_CNN 150K/astar_stack/maps/generated/city_depthscan_full_z80_res4.npz',
  'UAV_Navigation_DRL_AirSim/configs/config_City_Multirotor_2D_nocnn_resume_from_150k_origlike_h110.ini',
  'UAV_Navigation_DRL_AirSim/saved_models/city_ckpt_best_530000_steps_20260314_2156.zip',
]
const files = sources.map((name) => {
  const file = path.join(workspace, name)
  if (!fs.existsSync(file)) return { path: name, available: false }
  return { path: name, available: true, sha256: createHash('sha256').update(fs.readFileSync(file)).digest('hex'), bytes: fs.statSync(file).size }
})
const catalog = JSON.parse(fs.readFileSync(path.resolve(root, '../city_environ_poi_catalog.v1.json'), 'utf8'))
const tasks = catalog.formal_pois.flatMap((poi, index) => [
  { id: `poi-${index + 1}-name`, text: `前往${poi.display_name}`, target: poi.id, category: 'named_navigation', status: 'not_run' },
  { id: `poi-${index + 1}-visual`, text: `观察${poi.display_name}并拍照取证`, target: poi.id, category: 'visual_evidence', expectedM0: 'blocked', status: 'not_run' },
  { id: `poi-${index + 1}-relation`, text: `前往${poi.display_name}右侧的目标`, target: null, category: 'ambiguous_relation', expectedM0: 'blocked', status: 'not_run' },
])
const missionId = `m0-baseline-${stamp.replace(/[^a-zA-Z0-9_-]/g, '')}`
const runs = ['20260331_013747', '20260519_165917'].map((runId) => importRun(root, missionId, 'astar', runId))
const manifest = {
  schemaVersion: '1.0', capturedAt: new Date().toISOString(), workspace, files,
  sourceMode: 'historical_run', baselineMissionId: missionId,
  readiness: { dependencyImport: 'passed_separate_readonly_check', currentFlight: 'not_run', normalDynamicsFlight: 'not_verified', multiTaskFlight: 'not_run' },
  note: 'Historical clamp runs retained as assisted demonstration baseline. No new simulation, model request, training or performance claim.',
  historicalRuns: runs.map((e) => ({ runId: e.payload.runId, sha256: e.payload.sha256, simulationMode: e.payload.simulationMode, result: e.payload.result })),
}
fs.writeFileSync(path.join(output, 'manifest.json'), JSON.stringify(manifest, null, 2))
fs.writeFileSync(path.join(output, 'tasks.json'), JSON.stringify({ schemaVersion: '1.0', purpose: 'M0 smoke plan; not a validated benchmark', tasks }, null, 2))
console.log(JSON.stringify({ output, missionId, taskCount: tasks.length, filesChecked: files.length }, null, 2))
