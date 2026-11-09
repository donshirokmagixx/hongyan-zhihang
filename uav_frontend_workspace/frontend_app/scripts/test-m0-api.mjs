import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const server = await createServer({ root, optimizeDeps: { noDiscovery: true, include: [] }, server: { host: '127.0.0.1', port: 0, open: false }, logLevel: 'error' })
try {
  await server.listen()
  const port = server.httpServer.address().port
  const base = `http://127.0.0.1:${port}`
  const catalog = JSON.parse(fs.readFileSync(path.resolve(root, '../city_environ_poi_catalog.v1.json'), 'utf8'))
  const poi = catalog.formal_pois[0]
  const missionId = `m0-api-test-${Date.now()}`
  const post = (url, body) => fetch(base + url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  const response = await post('/api/m0/contracts', {
    missionId, originalText: '前往目标，不要降落', sceneId: 'CityEnviron', strategy: 'astar',
    tasks: [{ poiId: poi.id, title: poi.display_name, priority: 1 }],
  })
  assert.equal(response.status, 200)
  const contract = await response.json()
  assert.equal(contract.executionReadiness, 'blocked')
  assert.equal(contract.persistence, 'stored')
  const run = await post('/api/m0/import-run', { missionId, strategy: 'astar', runId: '20260331_013747' })
  assert.equal(run.status, 200)
  assert.equal((await run.json()).payload.result.mission_success, 'unknown')
  const replay = await fetch(`${base}/api/m0/events?missionId=${missionId}`)
  assert.equal((await replay.json()).events.length, 2)
  assert.equal((await fetch(`${base}/api/m0/events?missionId=..`)).status, 400)
  assert.equal((await fetch(`${base}/mission-control`)).status, 200)
  console.log(JSON.stringify({ passed: true, missionId, scope: 'HTTP audit integration only; no flight, camera subscription or model request' }))
} finally { await server.close() }
