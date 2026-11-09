import assert from 'node:assert/strict'
import path from 'node:path'
import os from 'node:os'
import { mkdtemp, mkdir, writeFile, readFile, rm, symlink } from 'node:fs/promises'
import { createHash } from 'node:crypto'
import { createServer } from 'node:http'
import { fileURLToPath, pathToFileURL } from 'node:url'
import ts from 'typescript'

const app = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const temporary = await mkdtemp(path.join(os.tmpdir(), 'autms-legacy-read-'))
const fixtureApp = path.join(temporary, 'workspace', 'uav_frontend_workspace', 'frontend_app')
const source = path.join(temporary, 'workspace', 'A_No_CNN 150K', 'logs', 'astar_runs')
const schema = { success: true, end_reason: 'goal_reached', start_xy: [0, 0], goal_xy: [1, 1], runtime_sec: 0, planned_length_m: 0 }
async function fixture(runId, content) {
  const dir = path.join(source, runId)
  await mkdir(dir, { recursive: true })
  await writeFile(path.join(dir, 'metrics.json'), typeof content === 'string' ? content : JSON.stringify(content))
}

try {
  await mkdir(fixtureApp, { recursive: true })
  const input = await readFile(path.join(app, 'bff', 'legacyReadModel.ts'), 'utf8')
  const compiled = ts.transpileModule(input, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ESNext } }).outputText
  const modulePath = path.join(temporary, 'legacyReadModel.mjs')
  await writeFile(modulePath, compiled)
  const { readLegacyRecords } = await import(pathToFileURL(modulePath).href)
  assert.deepEqual(await readLegacyRecords(fixtureApp), { records: [] }, 'missing source is an empty factual result')
  await fixture('20261024_120000', { ...schema, args: { altitude_lock_mode: 'clamp' } })
  await fixture('20261024_120001', '{ invalid json')
  await fixture('20261024_120002', { ...schema, success: 'false', runtime_sec: '0', planned_length_m: -1 })
  await fixture('20261024_120003', { arbitrary: 'JSON' })
  await fixture('20261024_120004', ' '.repeat(256 * 1024 + 1))
  await fixture('not-a-run', schema)
  await mkdir(path.join(source, '20261024_120005'))
  let data = await readLegacyRecords(fixtureApp)
  assert.equal(data.records.length, 2, 'invalid, missing, oversized and unexpected directory formats are excluded')
  const zero = data.records.find(record => record.runId === '20261024_120000')
  assert.equal(zero.durationSeconds, 0)
  assert.equal(zero.plannedLengthM, 0)
  assert.equal(zero.navigationSuccess, true)
  assert.equal(zero.inspectionComplete, 'unknown')
  assert.equal(zero.missionSuccess, 'unknown')
  assert.equal(zero.recordedAt, null)
  assert.equal(zero.actualPath, null)
  assert.ok(zero.limitations.some(item => item.includes('clamp')))
  const bytes = await readFile(path.join(source, zero.runId, 'metrics.json'))
  assert.equal(zero.sha256, createHash('sha256').update(bytes).digest('hex'))
  const invalidTypes = data.records.find(record => record.runId === '20261024_120002')
  assert.equal(invalidTypes.navigationSuccess, null)
  assert.equal(invalidTypes.durationSeconds, null)
  assert.equal(invalidTypes.plannedLengthM, null)

  // A valid JSON elsewhere, even inside this workspace, must not become a source.
  const outside = path.join(temporary, 'outside')
  await mkdir(outside)
  await writeFile(path.join(outside, 'metrics.json'), JSON.stringify(schema))
  await symlink(outside, path.join(source, '20261024_120006'), process.platform === 'win32' ? 'junction' : 'dir')
  data = await readLegacyRecords(fixtureApp)
  assert.equal(data.records.length, 2, 'symlink/junction run folders are excluded')
  const secondApp = path.join(temporary, 'other', 'uav_frontend_workspace', 'frontend_app')
  const secondParent = path.join(temporary, 'other', 'A_No_CNN 150K', 'logs')
  await mkdir(secondApp, { recursive: true })
  await mkdir(secondParent, { recursive: true })
  await symlink(source, path.join(secondParent, 'astar_runs'), process.platform === 'win32' ? 'junction' : 'dir')
  assert.deepEqual(await readLegacyRecords(secondApp), { records: [] }, 'redirected source root is rejected')

  await fixture('20261024_120007', { ...schema, success: true, end_reason: 'collision' })
  data = await readLegacyRecords(fixtureApp)
  assert.equal(data.records.find(item => item.runId === '20261024_120007').navigationSuccess, null, 'contradictory outcomes stay unknown')

  const pluginInput = await readFile(path.join(app, 'bff', 'viteRuntimePlugin.ts'), 'utf8')
  const pluginOutput = ts.transpileModule(pluginInput, { compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.ESNext } }).outputText.replace("'./legacyReadModel'", "'./legacyReadModel.mjs'")
  const pluginPath = path.join(temporary, 'viteRuntimePlugin.mjs')
  await writeFile(pluginPath, pluginOutput)
  const { createRuntimePlugin } = await import(pathToFileURL(pluginPath).href)
  let middleware
  const plugin = createRuntimePlugin(fixtureApp, { AUTMS_RUNTIME_URL: 'http://127.0.0.1:1' })
  plugin.configureServer({ middlewares: { use(handler) { middleware = handler } } })
  const server = createServer((req, res) => middleware(req, res, () => { res.statusCode = 404; res.end() }))
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  try {
    const url = `http://127.0.0.1:${server.address().port}/api/runtime/legacy-records`
    const response = await fetch(url)
    assert.equal(response.status, 200, 'verified records remain accessible with runtime offline')
    assert.equal((await response.json()).records.length, 3)
    assert.equal((await fetch(`${url}?sourcePath=../../outside/metrics.json`)).status, 400, 'URL cannot override the source')
    assert.equal((await fetch(url, { method: 'POST' })).status, 405, 'adapter is read-only')
  } finally {
    await new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()))
  }

  for (let index = 10; index < 35; index += 1) await fixture(`20261024_1200${index}`, schema)
  data = await readLegacyRecords(fixtureApp)
  assert.equal(data.records.length, 20, 'list is bounded')
  assert.equal(data.records[0].runId, '20261024_120034')
  assert.deepEqual(data.records.map(item => item.id), (await readLegacyRecords(fixtureApp)).records.map(item => item.id), 'identity remains stable across reads')
  console.log('PASS legacy read model: missing/invalid/bounded files, zeros, strict booleans, success isolation, hashes, directory constraints, stable IDs, list limit, offline HTTP and read-only/path guards')
} finally {
  const resolvedTemporary = path.resolve(temporary)
  if (path.dirname(resolvedTemporary) !== path.resolve(os.tmpdir()) || !path.basename(resolvedTemporary).startsWith('autms-legacy-read-')) throw new Error('Unsafe temporary cleanup path')
  await rm(temporary, { recursive: true, force: true })
}
