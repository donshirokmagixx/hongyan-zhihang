import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import fs from 'node:fs/promises'
import net from 'node:net'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const app = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const workspace = path.resolve(app, '../..')
const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'autms-runtime-api-'))
const socket = net.createServer()
await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve))
const port = socket.address().port
await new Promise(resolve => socket.close(resolve))
const runtimeBase = `http://127.0.0.1:${port}`
const python = process.env.AUTMS_RESEARCH_PYTHON || path.join(os.homedir(), 'AppData/Local/Programs/Python/Python311/python.exe')
const child = spawn(python, ['-m', 'autms_runtime.server', '--workspace', workspace, '--data-root', temp, '--port', String(port)], {
  cwd: workspace, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
})
let stderr = ''
child.stderr.on('data', chunk => { stderr += chunk.toString() })
const oldMode = process.env.AUTMS_RESEARCH_MODE
const oldUrl = process.env.AUTMS_RUNTIME_URL
const oldMaintenance = process.env.AUTMS_MAINTENANCE_FILE
let server
try {
  let ready = false
  for (let i = 0; i < 100; i++) {
    if (child.exitCode !== null) throw new Error(stderr)
    try { ready = (await fetch(runtimeBase + '/api/runtime/health')).ok } catch { /* Await listener. */ }
    if (ready) break
    await new Promise(resolve => setTimeout(resolve, 50))
  }
  assert.ok(ready, stderr)
  process.env.AUTMS_RESEARCH_MODE = '1'
  process.env.AUTMS_RUNTIME_URL = runtimeBase
  process.env.AUTMS_MAINTENANCE_FILE = path.join(temp,'maintenance.json')
  server = await createServer({ root: app, cacheDir: path.join(temp,'vite-cache'), optimizeDeps: { noDiscovery: true, include: [] },
    server: { host: '127.0.0.1', port: 0, open: false }, logLevel: 'error' })
  await server.listen()
  const base = `http://127.0.0.1:${server.httpServer.address().port}`
  const post = (route, body) => fetch(base + route, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  assert.equal((await (await fetch(base+'/api/runtime/bridge')).json()).researchMode, true)
  assert.equal((await (await fetch(base+'/api/runtime/health')).json()).service, 'autms-research-runtime')
  const registry = await (await fetch(base+'/api/runtime/configurations')).json()
  assert.equal(registry.defaultId, 'city_readonly_rgbd640_v1')
  assert.equal(registry.profiles[0].executionScope, 'read_only_shadow')
  assert.equal((await post('/api/runtime/missions', { text: '施工路口', runConfigId: 'not_registered' })).status,400)
  for (const route of ['/api/demo/astar/start','/api/demo/rl/start','/api/demo/astar/stop','/api/demo/ue4/open']) {
    assert.equal((await post(route, {})).status,409, route)
  }
  const created = await post('/api/runtime/missions', { text: '检查施工路口，不要降落', parser: 'offline', mode: 'flight' })
  assert.equal(created.status,201)
  const mission = await created.json()
  assert.equal(mission.contract.runConfigId, registry.defaultId)
  assert.equal(mission.contract.mapVersion, 'city_unreviewed_v1')
  assert.equal(mission.contract.homeVersion, 'home_unregistered_v1')
  assert.equal((await post(`/api/runtime/missions/${mission.id}/start`, {})).status,409)
  assert.equal((await fetch(`${base}/api/runtime/missions/${mission.id}/report`)).status,200)
  await fs.writeFile(process.env.AUTMS_MAINTENANCE_FILE,'{}')
  assert.equal((await (await fetch(base+'/api/runtime/bridge')).json()).maintenance,true)
  const blocked = await post('/api/runtime/missions',{ text:'施工路口',parser:'offline' })
  assert.equal(blocked.status,409)
  assert.equal((await blocked.json()).code,'research_maintenance')
  assert.equal((await fetch(`${base}/api/runtime/missions/${mission.id}/report`)).status,200)
  assert.equal((await post(`/api/runtime/missions/${mission.id}/reconcile-capture`,{})).status,200)
  assert.equal((await (await fetch(base+'/api/runtime/missions')).json()).missions.length,1)
  await fs.unlink(process.env.AUTMS_MAINTENANCE_FILE)
  const regions = await (await fetch(base+'/api/runtime/regions')).json()
  assert.equal(regions.regions[0].region.review.state,'pending')
  const pathMission = await (await post('/api/runtime/missions',{ text:'检查施工路口',parser:'offline',runConfigId:'city_local_geometry_shadow_v1',budget:{ maxPathChecks:1 } })).json()
  const pathPayload = { startSource:'hypothetical',frame:'airsim_ned',waypoints:[{ x:0,y:0,z:-1.5 },{ x:2,y:0,z:-1.5 }] }
  const pathResponse = await post(`/api/runtime/missions/${pathMission.id}/check-path`,pathPayload)
  assert.equal(pathResponse.status,200)
  const checked = await pathResponse.json()
  assert.equal(checked.geometryState,'unknown')
  assert.equal(checked.controlApplied,false)
  assert.equal((await post(`/api/runtime/missions/${pathMission.id}/check-path`,pathPayload)).status,400)
  const pathReport = await (await fetch(`${base}/api/runtime/missions/${pathMission.id}/report`)).json()
  assert.equal(pathReport.mission.state,'draft')
  assert.equal(pathReport.mission.usage.pathCheckRequests,1)
  assert.equal(pathReport.result.mission_success,'unknown')
  assert.equal((await fetch(base+'/research')).status,200)
  await server.close()
  server = null
  // Closing Vite must not own/terminate the independent runtime.
  const persisted = await (await fetch(`${runtimeBase}/api/runtime/missions/${mission.id}`)).json()
  assert.equal(persisted.state, 'draft')
  console.log(JSON.stringify({ passed: true, runtimeIndependentOfVite: true, researchLegacyGuards: true,
    scope: 'temporary SQLite and HTTP validation; no flight, model requests, or image capture' }))
} finally {
  if (server) await server.close()
  if (child.exitCode === null) {
    const stopped = once(child, 'exit')
    child.kill()
    await stopped
  }
  if (oldMode === undefined) delete process.env.AUTMS_RESEARCH_MODE
  else process.env.AUTMS_RESEARCH_MODE = oldMode
  if (oldUrl === undefined) delete process.env.AUTMS_RUNTIME_URL
  else process.env.AUTMS_RUNTIME_URL = oldUrl
  if (oldMaintenance === undefined) delete process.env.AUTMS_MAINTENANCE_FILE
  else process.env.AUTMS_MAINTENANCE_FILE = oldMaintenance
  assert.ok(temp.startsWith(path.join(os.tmpdir(), 'autms-runtime-api-')))
  await fs.rm(temp, { recursive: true, force: true })
}
