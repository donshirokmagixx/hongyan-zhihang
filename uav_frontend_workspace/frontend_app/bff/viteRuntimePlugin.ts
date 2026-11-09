import path from 'node:path'
import { access } from 'node:fs/promises'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'
import { readLegacyRecords } from './legacyReadModel'

function send(res: ServerResponse, status: number, body: unknown) {
  res.statusCode = status
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(body))
}

export function createRuntimePlugin(rootDir: string, env: Record<string, string>): Plugin {
  const researchMode = (env.AUTMS_RESEARCH_MODE || process.env.AUTMS_RESEARCH_MODE) === '1'
  const base = new URL(env.AUTMS_RUNTIME_URL || process.env.AUTMS_RUNTIME_URL || 'http://127.0.0.1:5180')
  if (!['127.0.0.1', 'localhost'].includes(base.hostname) || base.protocol !== 'http:') {
    throw new Error('AUTMS_RUNTIME_URL must use local HTTP')
  }
  const workspace = path.resolve(rootDir, '../..').toLowerCase()
  const maintenanceFile = env.AUTMS_MAINTENANCE_FILE || process.env.AUTMS_MAINTENANCE_FILE
    || path.resolve(rootDir, '../../research/mainline_20261020/runtime_data/maintenance.json')
  const legacyWrites = new Set([
    '/api/demo/astar/start', '/api/demo/astar/stop', '/api/demo/rl/start',
    '/api/demo/rl/stop', '/api/demo/ue4/open',
  ])
  const attach = (server: ViteDevServer | PreviewServer) => {
    server.middlewares.use(async (req: IncomingMessage, res: ServerResponse, next) => {
      const route = req.url ? new URL(req.url, 'http://localhost') : null
      if (!route) return next()
      let maintenance = false
      try { await access(maintenanceFile); maintenance = true } catch { /* No maintenance barrier. */ }
      if (maintenance && req.method === 'POST' &&
        (legacyWrites.has(route.pathname) || (route.pathname.startsWith('/api/runtime/') && !route.pathname.endsWith('/reconcile-capture')))) {
        return send(res,409,{ error: '研究服务维护升级中，请稍后重试。', code: 'research_maintenance' })
      }
      if (req.method === 'POST' && legacyWrites.has(route.pathname)) {
        let active = researchMode
        if (!active) {
          try {
            await access(path.resolve(rootDir, '../../research/mainline_20261020/runtime_data/execution_unresolved.json'))
            active = true
          } catch { /* No unresolved marker; continue service checks. */ }
          try {
            const check = await fetch(new URL('/api/runtime/health', base), { signal: AbortSignal.timeout(1200) })
            const health = await check.json() as { service?: string; activeMissionId?: string }
            active = active || (health.service === 'autms-research-runtime' && Boolean(health.activeMissionId))
          } catch { /* Legacy mode remains usable when no research runtime is running. */ }
          if (!active) {
            try {
              const check = await fetch('http://127.0.0.1:5182/api/executor/health', { signal: AbortSignal.timeout(1500) })
              const execution = await check.json() as { service?: string; workspace?: string }
              active = execution.service === 'autms-executor' && path.resolve(execution.workspace || '').toLowerCase() === workspace
            } catch { /* The shared Python process lock still guards supported flight runners. */ }
          }
        }
        if (active) return send(res, 409, { error: '研究运行模式已启用，请在研究任务页操作。旧飞行和场景重启入口已锁定。', code: 'research_runtime_owns_execution' })
      }
      if (!route.pathname.startsWith('/api/runtime/')) return next()
      if (route.pathname === '/api/runtime/legacy-records') {
        res.setHeader('Cache-Control', 'no-store')
        if (req.method !== 'GET') return send(res, 405, { error: 'Method not allowed' })
        if (route.search) return send(res, 400, { error: 'Legacy records use a fixed local source; query parameters are not supported.' })
        return send(res, 200, await readLegacyRecords(rootDir))
      }
      if (route.pathname === '/api/runtime/bridge' && req.method === 'GET') {
        return send(res, 200, { researchMode, maintenance })
      }
      try {
        if (!['GET', 'POST'].includes(req.method || '')) return send(res, 405, { error: 'Method not allowed' })
        const chunks: Buffer[] = []
        let size = 0
        for await (const chunk of req) {
          const part = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
          size += part.length
          if (size > 65536) return send(res, 413, { error: 'Request too large' })
          chunks.push(part)
        }
        const response = await fetch(new URL(route.pathname + route.search, base), {
          method: req.method,
          headers: { 'Content-Type': 'application/json' },
          body: req.method === 'POST' ? Buffer.concat(chunks) : undefined,
          signal: AbortSignal.timeout(route.pathname.endsWith('/analyze') ? 100000 : 55000),
        })
        const contentType = response.headers.get('Content-Type') || 'application/json'
        const bytes = Buffer.from(await response.arrayBuffer())
        if (route.pathname === '/api/runtime/health' && response.ok) {
          const health = JSON.parse(bytes.toString('utf8')) as { service?: string; workspace?: string }
          if (health.service !== 'autms-research-runtime' || path.resolve(health.workspace || '').toLowerCase() !== workspace) {
            return send(res, 502, { error: '运行时不属于当前工作区。' })
          }
        }
        res.statusCode = response.status
        res.setHeader('Content-Type', contentType)
        res.setHeader('Cache-Control', 'no-store')
        res.end(bytes)
      } catch {
        send(res, 503, { error: '研究运行服务未就绪。请使用 START_RESEARCH.cmd 启动，日志位于 demo_logs。' })
      }
    })
  }
  return { name: 'autms-research-runtime', configureServer: attach, configurePreviewServer: attach }
}
