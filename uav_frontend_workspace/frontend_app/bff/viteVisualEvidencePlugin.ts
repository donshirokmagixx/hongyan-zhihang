import fs from 'node:fs'
import path from 'node:path'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'
import { appendAuditEvent, readAuditEvents, safeId } from './missionAudit.ts'

const execute = promisify(execFile)
export function visualRoot(rootDir: string) { return path.resolve(rootDir, '../../research/vln_integration_20260910/m1_visual') }
export function initializeVisualIndex(rootDir: string) {
  const dir = visualRoot(rootDir)
  fs.mkdirSync(path.join(dir, 'observations'), { recursive: true })
  const indexFile = path.join(dir, 'index.json')
  if (!fs.existsSync(indexFile)) {
    const catalog = JSON.parse(fs.readFileSync(path.resolve(rootDir, '../city_environ_poi_catalog.v1.json'), 'utf8'))
    fs.writeFileSync(indexFile, JSON.stringify({ schemaVersion: '1.0', catalogVersion: catalog.schema_version,
      status: 'awaiting_real_reference_capture', backend: 'orb_hamming_ransac_v1', calibration: 'not_calibrated',
      pois: catalog.formal_pois.map((p: { id: string; display_name: string; coord_xy_m: number[] }) => ({
        poiId: p.id, name: p.display_name, targetXy: p.coord_xy_m,
        desiredReferenceViews: 3, observationWaypoints: [], waypointStatus: 'not_validated',
      })),
    }, null, 2), 'utf8')
  }
  return JSON.parse(fs.readFileSync(indexFile, 'utf8'))
}

export function createVisualEvidencePlugin(rootDir: string, env: Record<string, string>): Plugin {
  let busy = false
  const dir = visualRoot(rootDir)
  function attach(server: ViteDevServer | PreviewServer) {
    server.middlewares.use(async (req, res, next) => {
      const url = new URL(req.url ?? '/', 'http://localhost')
      if (!url.pathname.startsWith('/api/m1/')) return next()
      res.setHeader('Cache-Control', 'no-store')
      const send = (status: number, body: unknown) => {
        res.statusCode = status; res.setHeader('Content-Type', 'application/json; charset=utf-8'); res.end(JSON.stringify(body))
      }
      try {
        const index = initializeVisualIndex(rootDir)
        if (req.method === 'GET' && url.pathname === '/api/m1/library') {
          const observations = fs.readdirSync(path.join(dir, 'observations')).flatMap((id) => {
            const file = path.join(dir, 'observations', safeId(id), 'metadata.json')
            return fs.existsSync(file) ? [JSON.parse(fs.readFileSync(file, 'utf8'))] : []
          }).sort((a, b) => b.receivedAt.localeCompare(a.receivedAt))
          return send(200, { index, totalObservations: observations.length, observations: observations.slice(0, 200) })
        }
        if (req.method === 'GET' && url.pathname === '/api/m1/image') {
          const id = safeId(url.searchParams.get('observationId') ?? '')
          res.setHeader('Content-Type', 'image/png')
          res.end(fs.readFileSync(path.join(dir, 'observations', id, 'image.png')))
          return
        }
        if (req.method !== 'POST' || !['/api/m1/capture', '/api/m1/verify'].includes(url.pathname)) return send(404, { error: 'Unknown visual endpoint' })
        let body = ''
        for await (const chunk of req) {
          body += chunk.toString()
          if (Buffer.byteLength(body) > 8192) throw new Error('Request too large')
        }
        const input = JSON.parse(body)
        if (!index.pois.some((p: { poiId: string }) => p.poiId === input.poiId)) throw new Error('Unknown formal POI')
        const command = url.pathname.endsWith('/capture') ? 'capture' : 'verify'
        const args = [path.join(rootDir, 'bff/visual_evidence.py'), command, '--root', dir, '--poi', input.poiId]
        if (command === 'capture') {
          if (!['reference', 'query'].includes(input.split)) throw new Error('Invalid split')
          args.push('--split', input.split, '--session', safeId(input.sessionId), '--scene-version', safeId(input.sceneVersion))
          if (input.acquisitionRunId) {
            const runId = safeId(input.acquisitionRunId)
            if (!fs.existsSync(path.resolve(rootDir, '../../A_No_CNN 150K/logs/astar_runs', runId, 'metrics.json'))) throw new Error('Unknown completed A* acquisition run')
            args.push('--acquisition-run', runId)
          }
          if (input.missionId) {
            safeId(input.missionId)
            if (!readAuditEvents(rootDir, input.missionId).some((e) => e.eventType === 'contract_created')) throw new Error('Unknown mission')
            args.push('--mission', input.missionId)
          }
        } else args.push('--observation', safeId(input.observationId))
        if (busy) return send(409, { error: 'One visual request is already running' })
        busy = true
        try {
          const python = env.VISUAL_PYTHON_EXE || 'E:\\anaconda\\envs\\airsim_drl\\python.exe'
          const { stdout } = await execute(python, ['-B', ...args], {
            cwd: rootDir, windowsHide: true, timeout: 20000, maxBuffer: 2 * 1024 * 1024,
            env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
          })
          const result = JSON.parse(stdout.trim().split(/\r?\n/).at(-1) ?? '{}')
          if (result.missionId) {
            appendAuditEvent(rootDir, result.missionId, command === 'capture' ? 'visual_capture' : 'visual_match_proposal',
              command === 'capture' ? 'airsim_live' : 'historical_run', result)
          }
          return send(200, result)
        } catch (error) {
          const detail = error as { stdout?: string }
          let message = '视觉采集或匹配失败；请检查 AirSim、参考图和独立采集批次。'
          try { message = JSON.parse(detail.stdout?.trim().split(/\r?\n/).at(-1) ?? '{}').error || message } catch { /* retain useful bounded error */ }
          return send(503, { error: message })
        } finally { busy = false }
      } catch (error) { send(400, { error: error instanceof Error ? error.message : 'Invalid visual request' }) }
    })
  }
  return { name: 'visual-evidence-m1', configureServer: attach, configurePreviewServer: attach }
}
