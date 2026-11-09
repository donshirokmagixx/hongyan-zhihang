import { createHash } from 'node:crypto'
import { existsSync } from 'node:fs'
import type { Socket } from 'node:net'
import path from 'node:path'
import { spawn, spawnSync } from 'node:child_process'
import { URL } from 'node:url'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'

type StrategyId = 'astar' | 'rl'
type DemoCameraStreamState = 'idle' | 'connecting' | 'waiting' | 'live' | 'error'

interface DemoCameraFrame {
  strategy: StrategyId
  state: DemoCameraStreamState
  cameraId: string
  mimeType: string
  imageBase64: string | null
  width: number | null
  height: number | null
  timestamp: string
  note: string
}

interface CameraStreamPluginOptions {
  rootDir: string
  env: Record<string, string>
}

interface CondaEnvEntry {
  name: string
  path: string
}

interface CameraProcessSpec {
  command: string
  args: string[]
  env: Record<string, string>
}

const defaultCondaCandidates = ['airsim_drl', 'airsim_project', 'airsim']
const cameraClients = new Set<Socket>()
let websocketHooked = false
let cameraProcess: ReturnType<typeof spawn> | null = null
let processGeneration = 0
let currentStrategy: StrategyId = 'astar'
let stdoutBuffer = ''
let idleStopHandle: NodeJS.Timeout | null = null

let latestFrame: DemoCameraFrame = {
  strategy: 'astar',
  state: 'idle',
  cameraId: 'front_center',
  mimeType: 'image/png',
  imageBase64: null,
  width: null,
  height: null,
  timestamp: new Date().toISOString(),
  note: '等待实时飞行画面接入。',
}

function listAvailableCondaEnvs() {
  const result = spawnSync('conda', ['env', 'list', '--json'], {
    encoding: 'utf8',
    windowsHide: true,
  })

  if (result.status !== 0 || !result.stdout) {
    return [] as CondaEnvEntry[]
  }

  try {
    const payload = JSON.parse(result.stdout) as {
      envs?: string[]
      envs_details?: Record<string, { name?: string }>
    }

    return (payload.envs ?? []).map((entry) => {
      const details = payload.envs_details?.[entry]
      const normalized = entry.replace(/\\/g, '/')
      const segments = normalized.split('/')
      const fallbackName = segments[segments.length - 1] ?? entry

      return {
        name: details?.name ?? fallbackName,
        path: entry,
      }
    })
  } catch {
    return []
  }
}

function resolveCameraCondaEnv(strategy: StrategyId, env: Record<string, string>) {
  const explicit =
    (strategy === 'rl' ? env.RL_CONDA_ENV : env.ASTAR_CONDA_ENV)?.trim() ||
    env.CAMERA_CONDA_ENV?.trim() ||
    process.env.CAMERA_CONDA_ENV?.trim() ||
    process.env.ASTAR_CONDA_ENV?.trim() ||
    process.env.RL_CONDA_ENV?.trim()

  if (explicit) {
    return explicit
  }

  const available = listAvailableCondaEnvs()
  const preferred = defaultCondaCandidates.find((name) =>
    available.some((entry) => entry.name === name),
  )

  return preferred ?? 'airsim_drl'
}

function resolvePythonExecutable(condaEnv: string) {
  const normalized = condaEnv.replace(/\//g, '\\')

  if (normalized.toLowerCase().endsWith('python.exe') && existsSync(normalized)) {
    return normalized
  }

  if (existsSync(normalized) && existsSync(path.join(normalized, 'python.exe'))) {
    return path.join(normalized, 'python.exe')
  }

  const matchedEnv = listAvailableCondaEnvs().find(
    (entry) => entry.name === condaEnv || entry.path === condaEnv,
  )

  if (matchedEnv) {
    const executable = path.join(matchedEnv.path, 'python.exe')
    if (existsSync(executable)) {
      return executable
    }
  }

  return null
}

function buildCameraProcessSpec(
  options: CameraStreamPluginOptions,
  strategy: StrategyId,
): CameraProcessSpec {
  const condaEnv = resolveCameraCondaEnv(strategy, options.env)
  const scriptPath = path.resolve(options.rootDir, 'bff', 'airsim_camera_stream.py')
  const pythonExecutable = resolvePythonExecutable(condaEnv)
  const baseEnv = {
    ...process.env,
    ...options.env,
    PYTHONUNBUFFERED: '1',
  } as Record<string, string>

  if (pythonExecutable) {
    return {
      command: pythonExecutable,
      args: ['-u', scriptPath, '--strategy', strategy, '--interval', '0.45'],
      env: baseEnv,
    }
  }

  return {
    command: 'conda',
    args: ['run', '-n', condaEnv, 'python', '-u', scriptPath, '--strategy', strategy, '--interval', '0.45'],
    env: baseEnv,
  }
}

function sendWebSocketFrame(socket: Socket, payload: string) {
  const data = Buffer.from(payload)
  let header: number[] = [0x81]

  if (data.length < 126) {
    header.push(data.length)
  } else if (data.length < 65536) {
    header.push(126, (data.length >> 8) & 0xff, data.length & 0xff)
  } else {
    const lengthBuffer = Buffer.alloc(8)
    lengthBuffer.writeBigUInt64BE(BigInt(data.length))
    header = [...header, 127, ...lengthBuffer]
  }

  socket.write(Buffer.concat([Buffer.from(header), data]))
}

function broadcastFrame() {
  const payload = JSON.stringify(latestFrame)

  for (const socket of cameraClients) {
    if (socket.destroyed) {
      cameraClients.delete(socket)
      continue
    }

    try {
      sendWebSocketFrame(socket, payload)
    } catch {
      cameraClients.delete(socket)
      socket.destroy()
    }
  }
}

function updateLatestFrame(partial: Partial<DemoCameraFrame>) {
  latestFrame = {
    ...latestFrame,
    ...partial,
    timestamp: partial.timestamp ?? new Date().toISOString(),
  }
  broadcastFrame()
}

function stopCameraStream(note = '实时飞行画面已关闭。') {
  if (idleStopHandle) {
    clearTimeout(idleStopHandle)
    idleStopHandle = null
  }

  const previousProcess = cameraProcess
  cameraProcess = null
  processGeneration += 1
  if (previousProcess && !previousProcess.killed) previousProcess.kill()
  stdoutBuffer = ''
  updateLatestFrame({
    state: 'idle',
    imageBase64: latestFrame.imageBase64,
    note,
  })
}

function scheduleIdleStop() {
  if (idleStopHandle) {
    clearTimeout(idleStopHandle)
  }

  idleStopHandle = setTimeout(() => {
    if (cameraClients.size === 0) {
      stopCameraStream('实时飞行画面已进入待命状态。')
    }
  }, 4_000)
}

function startCameraStream(options: CameraStreamPluginOptions, strategy: StrategyId) {
  if (idleStopHandle) {
    clearTimeout(idleStopHandle)
    idleStopHandle = null
  }

  if (cameraProcess && currentStrategy === strategy) {
    return
  }

  if (cameraProcess && currentStrategy !== strategy) {
    stopCameraStream('实时视角正在切换到新的执行链。')
  }

  currentStrategy = strategy
  updateLatestFrame({
    strategy,
    state: 'connecting',
    imageBase64: null,
    note: '正在接入 AirSim 实时相机。',
  })

  const generation = ++processGeneration
  const startupFailure = (error?: Error) => {
    const code = (error as NodeJS.ErrnoException | undefined)?.code
    updateLatestFrame({
      strategy,
      state: 'error',
      note: `实时相机进程启动失败${code && /^[A-Z0-9_]+$/.test(code) ? `（${code}）` : ''}。请检查 Conda/Python 路径配置，然后重新连接相机。`,
    })
  }
  let child: ReturnType<typeof spawn>
  try {
    const processSpec = buildCameraProcessSpec(options, strategy)
    child = spawn(processSpec.command, processSpec.args, {
      cwd: options.rootDir,
      env: processSpec.env,
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
  } catch (error) {
    startupFailure(error instanceof Error ? error : undefined)
    return
  }
  cameraProcess = child
  const ownsProcess = () => cameraProcess === child && processGeneration === generation
  // spawn() reports ENOENT asynchronously. An unhandled error would terminate Vite.
  child.on('error', (error) => {
    if (!ownsProcess()) return
    cameraProcess = null
    stdoutBuffer = ''
    startupFailure(error)
    // Do not retry startup errors. A later exit/close belongs to this failed child.
  })
  if (!child.stdout || !child.stderr) {
    cameraProcess = null
    if (!child.killed) child.kill()
    startupFailure()
    return
  }

  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk: string) => {
    if (!ownsProcess()) return
    stdoutBuffer += chunk
    const lines = stdoutBuffer.split(/\r?\n/)
    stdoutBuffer = lines.pop() ?? ''

    for (const line of lines) {
      const normalized = line.trim()
      if (!normalized || !normalized.startsWith('{')) {
        continue
      }

      try {
        const payload = JSON.parse(normalized) as DemoCameraFrame
        updateLatestFrame({
          ...payload,
          strategy,
        })
      } catch {
        // Keep the stream alive even if a malformed chunk appears.
      }
    }
  })

  child.stderr.setEncoding('utf8')
  child.stderr.on('data', () => {
    if (!ownsProcess()) return
    if (latestFrame.state === 'connecting') {
      updateLatestFrame({
        strategy,
        state: 'waiting',
        note: '实时相机正在等待有效视角返回。',
      })
    }
  })

  child.on('exit', (code) => {
    if (!ownsProcess()) return
    cameraProcess = null
    stdoutBuffer = ''

    if (cameraClients.size === 0) {
      updateLatestFrame({
        strategy,
        state: 'idle',
        note: '实时飞行画面已进入待命状态。',
      })
      return
    }

    updateLatestFrame({
      strategy,
      state: code === 0 ? 'waiting' : 'error',
      note:
        code === 0
          ? '实时相机已暂停输出，系统正在等待新的飞行画面。'
          : '实时相机暂时不可用，系统会继续保留任务舞台展示。',
    })

    setTimeout(() => {
      if (processGeneration === generation && cameraClients.size > 0 && !cameraProcess) {
        startCameraStream(options, strategy)
      }
    }, 1_600)
  })
}

function attachCameraSocket(server: ViteDevServer | PreviewServer, options: CameraStreamPluginOptions) {
  const httpServer = 'httpServer' in server ? server.httpServer : null
  if (!httpServer || websocketHooked) {
    return
  }

  websocketHooked = true

  httpServer.on('upgrade', (req, socket) => {
    const parsedUrl = req.url ? new URL(req.url, 'http://localhost') : null
    if (parsedUrl?.pathname !== '/ws/demo/camera') {
      return
    }
    if ((options.env.AUTMS_RESEARCH_MODE || process.env.AUTMS_RESEARCH_MODE) === '1') {
      const body = 'Legacy camera streaming is disabled in research mode.'
      socket.on('error', () => socket.destroy())
      socket.end(`HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`)
      return
    }

    const strategyParam = parsedUrl.searchParams.get('strategy')
    const strategy: StrategyId = strategyParam === 'rl' ? 'rl' : 'astar'
    const key = req.headers['sec-websocket-key']

    if (!key || Array.isArray(key)) {
      socket.write('HTTP/1.1 400 Bad Request\r\n\r\n')
      socket.destroy()
      return
    }

    const accept = createHash('sha1')
      .update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`)
      .digest('base64')

    socket.write(
      [
        'HTTP/1.1 101 Switching Protocols',
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Sec-WebSocket-Accept: ${accept}`,
        '\r\n',
      ].join('\r\n'),
    )

    cameraClients.add(socket)
    socket.on('close', () => {
      cameraClients.delete(socket)
      if (cameraClients.size === 0) {
        scheduleIdleStop()
      }
    })
    socket.on('end', () => {
      cameraClients.delete(socket)
      if (cameraClients.size === 0) {
        scheduleIdleStop()
      }
    })
    socket.on('error', () => {
      cameraClients.delete(socket)
      if (cameraClients.size === 0) {
        scheduleIdleStop()
      }
    })

    if (currentStrategy !== strategy || !cameraProcess) {
      startCameraStream(options, strategy)
    }

    sendWebSocketFrame(socket, JSON.stringify({ ...latestFrame, strategy }))
  })
}

export function createCameraStreamPlugin(options: CameraStreamPluginOptions): Plugin {
  return {
    name: 'demo-camera-stream-bff',
    configureServer(server) {
      attachCameraSocket(server, options)
    },
    configurePreviewServer(server) {
      attachCameraSocket(server, options)
    },
  }
}
