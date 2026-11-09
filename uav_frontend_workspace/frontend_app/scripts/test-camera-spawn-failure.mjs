import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { EventEmitter } from 'node:events'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import vm from 'node:vm'
import ts from 'typescript'

const require = createRequire(import.meta.url)
const input = await readFile(new URL('../bff/viteCameraStreamPlugin.ts', import.meta.url), 'utf8')
const compiled = ts.transpileModule(input, {
  compilerOptions: { target: ts.ScriptTarget.ES2023, module: ts.ModuleKind.CommonJS, esModuleInterop: true },
}).outputText

class FakeStream extends EventEmitter { setEncoding() {} }
class FakeChild extends EventEmitter {
  stdout = new FakeStream()
  stderr = new FakeStream()
  killed = false
  kill() { this.killed = true }
}
class FakeSocket extends EventEmitter {
  destroyed = false
  writes = []
  write(data) { this.writes.push(data); return true }
  end(data) { if (data) this.write(data); this.destroyed = true }
  destroy() { this.destroyed = true }
  frames() {
    return this.writes.filter(Buffer.isBuffer).map(bytes => {
      const flag = bytes[1] & 0x7f
      const offset = flag === 126 ? 4 : flag === 127 ? 10 : 2
      return JSON.parse(bytes.subarray(offset).toString('utf8'))
    })
  }
}

function fixture({ env = {}, processEnv = {}, synchronousFailure = false } = {}) {
  const children = []
  const timers = []
  const module = { exports: {} }
  vm.runInNewContext(compiled, {
    module, exports: module.exports, Buffer, Error,
    process: { env: processEnv },
    require(name) {
      if (name === 'node:child_process') return {
        spawnSync() { return { status: 1, stdout: '' } },
        spawn() {
          const child = new FakeChild()
          children.push(child)
          if (synchronousFailure) throw Object.assign(new Error('not found'), { code: 'ENOENT' })
          return child
        },
      }
      if (name === 'node:fs') return { existsSync() { return false } }
      return require(name)
    },
    setTimeout(callback, delay) { const timer = { callback, delay, cleared: false }; timers.push(timer); return timer },
    clearTimeout(timer) { if (timer) timer.cleared = true },
  }, { filename: 'viteCameraStreamPlugin.test.cjs' })
  const server = createServer((req, res) => {
    res.setHeader('Content-Type', 'application/json')
    res.end(JSON.stringify({ healthy: true, route: req.url }))
  })
  const plugin = module.exports.createCameraStreamPlugin({ rootDir: '/unused-test-root', env })
  plugin.configureServer({ httpServer: server })
  return {
    server, children, timers,
    connect(strategy = 'astar') {
      const socket = new FakeSocket()
      server.emit('upgrade', { url: `/ws/demo/camera?strategy=${strategy}`, headers: { 'sec-websocket-key': 'mock-key' } }, socket)
      return socket
    },
  }
}

const broken = fixture()
await new Promise(resolve => broken.server.listen(0, '127.0.0.1', resolve))
try {
  const socket = broken.connect()
  assert.equal(broken.children.length, 1)
  const child = broken.children[0]
  assert.ok(child.listenerCount('error') > 0, 'spawn error must have a listener before the async event')
  await new Promise(resolve => queueMicrotask(() => {
    assert.doesNotThrow(() => child.emit('error', Object.assign(new Error('spawn conda ENOENT'), { code: 'ENOENT' })))
    resolve()
  }))
  assert.equal(socket.frames().at(-1).state, 'error')
  assert.match(socket.frames().at(-1).note, /ENOENT/)
  assert.match(socket.frames().at(-1).note, /Conda\/Python/)
  child.emit('exit', -2)
  assert.equal(socket.frames().at(-1).state, 'error', 'failed child exit cannot replace startup error with waiting')
  assert.equal(broken.timers.filter(timer => timer.delay === 1600 && !timer.cleared).length, 0, 'spawn failure must not schedule a restart loop')
  assert.equal(broken.children.length, 1)
  const response = await fetch(`http://127.0.0.1:${broken.server.address().port}/api/other-health`)
  assert.equal(response.status, 200, 'HTTP/BFF remains available after child spawn error')
  assert.equal((await response.json()).healthy, true)
} finally {
  await new Promise((resolve, reject) => broken.server.close(error => error ? reject(error) : resolve()))
}

const normal = fixture()
const astar = normal.connect('astar')
const oldChild = normal.children[0]
oldChild.stdout.emit('data', `${JSON.stringify({ state: 'live', imageBase64: 'real-test-frame', width: 640, height: 360 })}\n`)
assert.equal(astar.frames().at(-1).state, 'live', 'normal frame parsing remains available')
const rl = normal.connect('rl')
const newChild = normal.children[1]
assert.equal(oldChild.killed, true)
newChild.stdout.emit('data', `${JSON.stringify({ state: 'live', imageBase64: 'new-frame' })}\n`)
oldChild.emit('exit', 0)
oldChild.stderr.emit('data', 'late stderr')
oldChild.stdout.emit('data', `${JSON.stringify({ state: 'live', imageBase64: 'stale-frame' })}\n`)
oldChild.emit('error', Object.assign(new Error('late error'), { code: 'ENOENT' }))
assert.equal(rl.frames().at(-1).imageBase64, 'new-frame', 'old child cannot overwrite new child frames/status')
assert.equal(rl.frames().at(-1).state, 'live')
newChild.emit('exit', 0)
const restart = normal.timers.find(timer => timer.delay === 1600)
assert.ok(restart, 'normal exit retains the existing reconnect behavior')
normal.connect('astar')
const count = normal.children.length
restart.callback()
assert.equal(normal.children.length, count, 'an old scheduled restart cannot replace a newer child')

const syncError = fixture({ synchronousFailure: true })
assert.equal(syncError.connect().frames().at(-1).state, 'error', 'synchronous spawn errors are also contained')

for (const options of [{ env: { AUTMS_RESEARCH_MODE: '1' } }, { processEnv: { AUTMS_RESEARCH_MODE: '1' } }]) {
  const research = fixture(options)
  const socket = research.connect()
  assert.match(socket.writes[0], /^HTTP\/1\.1 403 Forbidden/)
  assert.equal(socket.destroyed, true)
  assert.equal(research.children.length, 0, 'research mode must not spawn the legacy camera process')
}
console.log('PASS camera plugin: async/sync spawn errors contained, socket error status, HTTP survival, no startup retry loop, stale-child/retry isolation, normal frames and research WS 403')
