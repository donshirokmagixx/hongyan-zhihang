import type { Plugin, PreviewServer, ViteDevServer } from 'vite'
import type { ContractInput } from '../src/domain/missionContract.ts'
import { importRun, persistContract, readAuditEvents } from './missionAudit.ts'

export function createMissionAuditPlugin(rootDir: string): Plugin {
  function attach(server: ViteDevServer | PreviewServer) {
    server.middlewares.use(async (req, res, next) => {
      const url = new URL(req.url ?? '/', 'http://localhost')
      if (!url.pathname.startsWith('/api/m0/')) return next()
      res.setHeader('Content-Type', 'application/json; charset=utf-8')
      res.setHeader('Cache-Control', 'no-store')
      try {
        let body = ''
        if (req.method === 'POST') {
          for await (const chunk of req) {
            body += chunk.toString()
            if (Buffer.byteLength(body) > 65536) throw new Error('Body too large')
          }
        }
        if (req.method === 'POST' && url.pathname === '/api/m0/contracts') {
          const input = JSON.parse(body) as ContractInput & { sourceMode?: string }
          res.end(JSON.stringify(persistContract(rootDir, input, input.sourceMode === 'local_fallback' ? 'local_fallback' : 'parsed_request')))
        } else if (req.method === 'GET' && url.pathname === '/api/m0/events') {
          res.end(JSON.stringify({ events: readAuditEvents(rootDir, url.searchParams.get('missionId') ?? '') }))
        } else if (req.method === 'POST' && url.pathname === '/api/m0/import-run') {
          const input = JSON.parse(body)
          res.end(JSON.stringify(importRun(rootDir, input.missionId, input.strategy, input.runId)))
        } else { res.statusCode = 404; res.end(JSON.stringify({ error: 'Unknown M0 endpoint' })) }
      } catch (error) {
        res.statusCode = 400
        res.end(JSON.stringify({ error: error instanceof Error ? error.message : 'M0 audit failed' }))
      }
    })
  }
  return { name: 'mission-audit-m0', configureServer: attach, configurePreviewServer: attach }
}
