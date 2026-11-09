import assert from 'node:assert/strict'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const server = await createServer({ root, optimizeDeps: { noDiscovery: true, include: [] }, server: { host: '127.0.0.1', port: 0, open: false }, logLevel: 'error' })
try {
  await server.listen()
  const base = `http://127.0.0.1:${server.httpServer.address().port}`
  const library = await (await fetch(base + '/api/m1/library')).json()
  assert.equal(library.index.pois.length, 8)
  assert.equal(library.index.calibration, 'not_calibrated')
  assert.ok(library.index.pois.every(p => p.observationWaypoints.length === 0))
  assert.equal((await fetch(base + '/api/m1/image?observationId=..')).status, 400)
  const post = body => fetch(base + '/api/m1/capture', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  assert.equal((await post({ poiId: 'nonexistent' })).status, 400)
  assert.equal((await post({ poiId: library.index.pois[0].poiId, split: 'reference', sessionId: '../x', sceneVersion: 'v1' })).status, 400)
  assert.equal((await post({ poiId: library.index.pois[0].poiId, split: 'query', sessionId: 'test', sceneVersion: 'v1', acquisitionRunId: 'nonexistent-test-run' })).status, 400)
  assert.equal((await fetch(base + '/mission-control')).status, 200)
  console.log(JSON.stringify({ passed: true, poiCount: 8, observations: library.totalObservations, scope: 'library and HTTP validation; no AirSim or flight commands' }))
} finally { await server.close() }
