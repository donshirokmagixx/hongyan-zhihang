import fs from 'node:fs'
import path from 'node:path'
import { createHash } from 'node:crypto'
import type { Socket } from 'node:net'
import { spawn, spawnSync } from 'node:child_process'
import { URL } from 'node:url'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'

type DemoUe4State = 'closed' | 'launching' | 'live' | 'error'
type DemoRlState =
  | 'idle'
  | 'starting'
  | 'opening_scene'
  | 'waiting_rpc'
  | 'ground_ready'
  | 'takeoff'
  | 'climb_to_cruise'
  | 'rl_cruise'
  | 'goal_reached'
  | 'scripted_landing'
  | 'completed'
  | 'failed'
  | 'stopped'

interface GeoPoint {
  x: number
  y: number
  z: number
}

interface DemoPathReplay {
  points: GeoPoint[]
  pointCount: number
}

interface DemoRlResult {
  runId: string
  success: boolean
  crashed: boolean
  runtimeSec: number
  rewardMean: number
  successRate: number
  crashRate: number
  averageSuccessStepNum: number
  stepCount: number
  minObstacleDistanceM: number
  finalDistanceToGoalM: number
  cruiseAltitudeM: number
  startPoint: GeoPoint
  goalPoint: GeoPoint
  plannedPath: DemoPathReplay
  actualPath: DemoPathReplay
  livePoint: GeoPoint
  sourcePath: string
  trajectoryPath: string
  statePath: string
  resultsPath: string
  landingNote: string | null
}

interface DemoRlStatusResponse {
  strategy: 'rl'
  ue4: {
    state: DemoUe4State
    note: string
    processId: number | null
  }
  rl: {
    state: DemoRlState
    note: string
    missionId: string | null
    currentTaskTitle: string | null
    goalPoiId: string | null
    runId: string | null
    startedAt: string | null
    completedAt: string | null
    reportReady: boolean
    lastError: string | null
    progress: number
    livePoint: GeoPoint | null
    trajectoryPreview: GeoPoint[]
    latestResult: DemoRlResult | null
  }
}

interface DemoRlStartRequest {
  missionId: string
  sceneId: string
  currentTaskTitle: string
  goalPoiId: string
  startPoint: GeoPoint
  requestedAltitudeM: number
}

interface PoiCatalogEntry {
  id: string
  displayName: string
  coordXyM: [number, number]
  altitudeRlM: number
}

interface DemoExecutionPluginOptions {
  rootDir: string
  env: Record<string, string>
}

interface RunnerStatusPayload {
  runId?: string
  missionId?: string
  goalPoiId?: string
  currentTaskTitle?: string
  state?: DemoRlState
  note?: string
  reportReady?: boolean
  progress?: number
  currentPosition?: GeoPoint | null
  trajectoryPreview?: GeoPoint[]
  result?: DemoRlResult | null
}

interface MutableRlDemoState {
  ue4: DemoRlStatusResponse['ue4']
  rl: DemoRlStatusResponse['rl']
  childPid: number | null
  runDirectory: string | null
  requestedStartPoint: GeoPoint | null
  requestedAltitudeM: number | null
  stateChangedAt: number
}

const processName = 'CityEnviron'
const defaultCondaCandidates = ['airsim_drl', 'airsim_project', 'airsim']
const runningStates = new Set<DemoRlState>([
  'starting',
  'opening_scene',
  'waiting_rpc',
  'ground_ready',
  'takeoff',
  'climb_to_cruise',
  'rl_cruise',
  'goal_reached',
  'scripted_landing',
])
const rlSocketClients = new Set<Socket>()
let websocketHooked = false
const rlLandingTimeoutMs = 60_000
const rlRunTimeoutMs = 360_000

const rlDemoState: MutableRlDemoState = {
  ue4: {
    state: 'closed',
    note: '城市场景待命。',
    processId: null,
  },
  rl: {
    state: 'idle',
    note: 'RL Live 待命。',
    missionId: null,
    currentTaskTitle: null,
    goalPoiId: null,
    runId: null,
    startedAt: null,
    completedAt: null,
    reportReady: false,
    lastError: null,
    progress: 0,
    livePoint: null,
    trajectoryPreview: [],
    latestResult: null,
  },
  childPid: null,
  runDirectory: null,
  requestedStartPoint: null,
  requestedAltitudeM: null,
  stateChangedAt: Date.now(),
}

function nowIso() {
  return new Date().toISOString()
}

function json(res: ServerResponse, statusCode: number, payload: unknown) {
  res.statusCode = statusCode
  res.setHeader('Content-Type', 'application/json; charset=utf-8')
  res.end(JSON.stringify(payload))
}

async function readJsonBody<T>(req: IncomingMessage) {
  const chunks: Buffer[] = []
  for await (const chunk of req) {
    chunks.push(Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk))
  }
  const raw = Buffer.concat(chunks).toString('utf8').trim()
  return (raw ? JSON.parse(raw) : {}) as T
}

function safeNumber(value: unknown, fallback = 0) {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function hasReadableTaskTitle(value: string | null | undefined): value is string {
  if (!value) {
    return false
  }

  const normalized = value.trim()
  if (!normalized) {
    return false
  }

  return !/^\?+$/.test(normalized)
}

function isIgnorableRlStderr(content: string) {
  return /UserWarning|Box bound precision lowered by casting to float32/i.test(content)
}

function getRunningProcessIds(name: string) {
  const result = spawnSync(
    'powershell.exe',
    [
      '-NoProfile',
      '-Command',
      `try { Get-Process -Name '${name}' -ErrorAction Stop | Select-Object -ExpandProperty Id } catch { '' }`,
    ],
    {
      encoding: 'utf8',
      windowsHide: true,
    },
  )

  return `${result.stdout ?? ''}`
    .split(/\r?\n/)
    .map((value) => value.trim())
    .filter((value) => /^\d+$/.test(value))
    .map((value) => Number(value))
}

function getRunningProcessId(name: string) {
  return getRunningProcessIds(name)[0] ?? null
}

function refreshUe4State() {
  const processId = getRunningProcessId(processName)
  rlDemoState.ue4.processId = processId

  if (processId) {
    rlDemoState.ue4.state = 'live'
    rlDemoState.ue4.note = '城市场景已就绪。'
    return
  }

  if (rlDemoState.ue4.state === 'launching') {
    rlDemoState.ue4.note = '城市场景正在打开。'
    return
  }

  rlDemoState.ue4.state = 'closed'
  rlDemoState.ue4.note = '城市场景待命。'
}

function appendRunLog(filePath: string | null, content: string) {
  if (!filePath || !content) {
    return
  }

  fs.appendFileSync(filePath, content, { encoding: 'utf8' })
}

function getRlRoot(rootDir: string) {
  return path.resolve(rootDir, '..', '..', 'UAV_Navigation_DRL_AirSim')
}

function getRlDemoLogRoot(rootDir: string) {
  return path.resolve(getRlRoot(rootDir), 'logs', 'City', 'DEMO_FRONTEND')
}

function getRlRunnerPath(rootDir: string) {
  return path.resolve(rootDir, 'bff', 'rl_demo_runner.py')
}

function getRlConfigTemplatePath(rootDir: string, env: Record<string, string>) {
  return (
    env.RL_CONFIG_TEMPLATE?.trim() ||
    process.env.RL_CONFIG_TEMPLATE?.trim() ||
    path.resolve(
      getRlRoot(rootDir),
      'configs',
      'config_City_Multirotor_2D_nocnn_resume_from_150k_origlike_h110.ini',
    )
  )
}

function getRlModelPath(rootDir: string, env: Record<string, string>) {
  return (
    env.RL_MODEL_FILE?.trim() ||
    process.env.RL_MODEL_FILE?.trim() ||
    path.resolve(
      getRlRoot(rootDir),
      'saved_models',
      'city_ckpt_best_530000_steps_20260314_2156.zip',
    )
  )
}

function getRlUe4ExecutablePath(rootDir: string) {
  const primary = path.resolve(
    getRlRoot(rootDir),
    'third_party_envs',
    'AirSimOfficial',
    'CityEnviron',
    'CityEnviron',
    'WindowsNoEditor',
    'CityEnviron.exe',
  )
  if (fs.existsSync(primary)) {
    return primary
  }

  return path.resolve(
    rootDir,
    '..',
    '..',
    'A_No_CNN 150K',
    'CityEnviron',
    'WindowsNoEditor',
    'CityEnviron.exe',
  )
}

function listAvailableCondaEnvs() {
  const result = spawnSync('conda', ['env', 'list', '--json'], {
    encoding: 'utf8',
    windowsHide: true,
  })

  if (result.status !== 0 || !result.stdout) {
    return new Set<string>()
  }

  try {
    const payload = JSON.parse(result.stdout) as { envs?: string[] }
    return new Set(
      (payload.envs ?? []).map((entry) => {
        const normalized = entry.replace(/\\/g, '/')
        const parts = normalized.split('/')
        return parts[parts.length - 1] ?? entry
      }),
    )
  } catch {
    return new Set<string>()
  }
}

function resolveRlCondaEnv(env: Record<string, string>) {
  const explicit = env.RL_CONDA_ENV?.trim() || process.env.RL_CONDA_ENV?.trim()
  if (explicit) {
    return explicit
  }
  const available = listAvailableCondaEnvs()
  return defaultCondaCandidates.find((name) => available.has(name)) ?? 'airsim_drl'
}

function readFormalPoiCatalog(rootDir: string) {
  const catalogPath = path.resolve(rootDir, '..', 'city_environ_poi_catalog.v1.json')
  const rawCatalog = JSON.parse(fs.readFileSync(catalogPath, 'utf8')) as {
    formal_pois: Array<{
      id: string
      display_name: string
      coord_xy_m: [number, number]
      altitude_profiles: { rl: number }
    }>
  }

  return rawCatalog.formal_pois.map<PoiCatalogEntry>((poi) => ({
    id: poi.id,
    displayName: poi.display_name,
    coordXyM: poi.coord_xy_m,
    altitudeRlM: poi.altitude_profiles.rl,
  }))
}

function ensureRlAirSimSettings(rootDir: string) {
  const templatePath = path.resolve(getRlRoot(rootDir), 'airsim_settings', 'settings_multirotor.json')
  const targetDir = path.resolve(process.env.USERPROFILE ?? '', 'Documents', 'AirSim')
  const targetPath = path.resolve(targetDir, 'settings.json')

  if (!fs.existsSync(templatePath)) {
    return
  }

  fs.mkdirSync(targetDir, { recursive: true })

  let shouldCopy = !fs.existsSync(targetPath)
  if (!shouldCopy) {
    try {
      const current = JSON.parse(fs.readFileSync(targetPath, 'utf8')) as { SimMode?: string }
      shouldCopy = current.SimMode !== 'Multirotor'
    } catch {
      shouldCopy = true
    }
  }

  if (!shouldCopy) {
    return
  }

  if (fs.existsSync(targetPath)) {
    const backupPath = path.resolve(
      targetDir,
      `settings.backup_frontend_rl_${new Date().toISOString().replace(/[:.]/g, '-')}.json`,
    )
    fs.copyFileSync(targetPath, backupPath)
  }

  fs.copyFileSync(templatePath, targetPath)
}

function waitForProcess(name: string, timeoutMs: number) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    const processId = getRunningProcessId(name)
    if (processId) {
      return processId
    }
    Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 500)
  }
  return null
}

function startUe4(rootDir: string) {
  const exePath = getRlUe4ExecutablePath(rootDir)
  if (!fs.existsSync(exePath)) {
    throw new Error('未找到 CityEnviron 场景程序，暂时无法启动 RL 外部演示环境。')
  }

  const child = spawn(
    exePath,
    ['-windowed', '-ResX=1440', '-ResY=900', '-WinX=72', '-WinY=48'],
    {
      cwd: path.dirname(exePath),
      windowsHide: true,
      detached: true,
      stdio: 'ignore',
    },
  )

  child.unref()
  rlDemoState.ue4.state = 'launching'
  rlDemoState.ue4.processId = child.pid ?? null
  rlDemoState.ue4.note = '城市场景正在打开。'
}

function updateRlState(
  nextState: DemoRlState,
  note: string,
  overrides: Partial<DemoRlStatusResponse['rl']> = {},
) {
  if (rlDemoState.rl.state !== nextState) {
    rlDemoState.stateChangedAt = Date.now()
  }
  rlDemoState.rl = {
    ...rlDemoState.rl,
    ...overrides,
    state: nextState,
    note,
  }
  broadcastRlStatus()
}

function toRlStatusResponse(): DemoRlStatusResponse {
  refreshUe4State()
  return {
    strategy: 'rl',
    ue4: {
      ...rlDemoState.ue4,
    },
    rl: {
      ...rlDemoState.rl,
    },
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

function broadcastRlStatus() {
  const payload = JSON.stringify(toRlStatusResponse())
  for (const socket of rlSocketClients) {
    if (socket.destroyed) {
      rlSocketClients.delete(socket)
      continue
    }
    try {
      sendWebSocketFrame(socket, payload)
    } catch {
      rlSocketClients.delete(socket)
      socket.destroy()
    }
  }
}

function attachRlSocket(server: ViteDevServer | PreviewServer) {
  const httpServer = 'httpServer' in server ? server.httpServer : null
  if (!httpServer || websocketHooked) {
    return
  }

  websocketHooked = true
  httpServer.on('upgrade', (req, socket) => {
    const pathname = req.url ? new URL(req.url, 'http://localhost').pathname : ''
    if (pathname !== '/ws/demo/rl') {
      return
    }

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

    rlSocketClients.add(socket)
    socket.on('close', () => rlSocketClients.delete(socket))
    socket.on('end', () => rlSocketClients.delete(socket))
    socket.on('error', () => rlSocketClients.delete(socket))
    sendWebSocketFrame(socket, JSON.stringify(toRlStatusResponse()))
  })
}

function readJsonFile<T>(filePath: string) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8')) as T
}

function readLatestRlResult(rootDir: string, startedAt: string | null) {
  const logRoot = getRlDemoLogRoot(rootDir)
  if (!fs.existsSync(logRoot)) {
    return null
  }

  if (rlDemoState.runDirectory) {
    const currentSummaryPath = path.resolve(rlDemoState.runDirectory, 'frontend_summary.json')
    if (fs.existsSync(currentSummaryPath)) {
      return readJsonFile<DemoRlResult>(currentSummaryPath)
    }
  }

  const startedAtMs = startedAt ? new Date(startedAt).getTime() : 0
  const latest = fs
    .readdirSync(logRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => {
      const runDir = path.resolve(logRoot, entry.name)
      const summaryPath = path.resolve(runDir, 'frontend_summary.json')
      if (!fs.existsSync(summaryPath)) {
        return null
      }
      const stat = fs.statSync(summaryPath)
      return {
        runDir,
        summaryPath,
        mtimeMs: stat.mtimeMs,
      }
    })
    .filter(
      (
        entry,
      ): entry is {
        runDir: string
        summaryPath: string
        mtimeMs: number
      } => Boolean(entry),
    )
    .filter((entry) => entry.mtimeMs >= startedAtMs - 1_000)
    .sort((left, right) => right.mtimeMs - left.mtimeMs)[0]

  if (!latest) {
    return null
  }

  return readJsonFile<DemoRlResult>(latest.summaryPath)
}

function syncLatestRlResult(rootDir: string) {
  const latestResult = readLatestRlResult(rootDir, rlDemoState.rl.startedAt)
  if (latestResult) {
    rlDemoState.rl.latestResult = latestResult
    rlDemoState.rl.livePoint = latestResult.livePoint
    rlDemoState.rl.trajectoryPreview = latestResult.actualPath?.points ?? []
    rlDemoState.rl.reportReady = true
    rlDemoState.rl.runId = latestResult.runId
  }
  return latestResult
}

function buildFallbackRlResult(rootDir: string) {
  if (!rlDemoState.runDirectory) {
    return null
  }

  const formalPois = readFormalPoiCatalog(rootDir)
  const goalPoi = rlDemoState.rl.goalPoiId
    ? formalPois.find((poi) => poi.id === rlDemoState.rl.goalPoiId)
    : null
  const requestedAltitude =
    rlDemoState.requestedAltitudeM ?? goalPoi?.altitudeRlM ?? 90
  const requestedStart =
    rlDemoState.requestedStartPoint ??
    rlDemoState.rl.trajectoryPreview[0] ?? {
      x: 0,
      y: 0,
      z: requestedAltitude,
    }
  const livePoint =
    rlDemoState.rl.livePoint ??
    rlDemoState.rl.trajectoryPreview[rlDemoState.rl.trajectoryPreview.length - 1] ??
    requestedStart
  const goalPoint = {
    x: goalPoi?.coordXyM[0] ?? livePoint.x,
    y: goalPoi?.coordXyM[1] ?? livePoint.y,
    z: requestedAltitude,
  }
  const actualPoints =
    rlDemoState.rl.trajectoryPreview.length > 0
      ? rlDemoState.rl.trajectoryPreview
      : [requestedStart]
  const runtimeSec = rlDemoState.rl.startedAt
    ? Math.max(0, (Date.now() - new Date(rlDemoState.rl.startedAt).getTime()) / 1000)
    : 0
  const finalDistanceToGoalM = Math.hypot(goalPoint.x - livePoint.x, goalPoint.y - livePoint.y)
  const result: DemoRlResult = {
    runId: rlDemoState.rl.runId ?? path.basename(rlDemoState.runDirectory),
    success: false,
    crashed: false,
    runtimeSec,
    rewardMean: 0,
    successRate: 0,
    crashRate: 0,
    averageSuccessStepNum: 0,
    stepCount: actualPoints.length,
    minObstacleDistanceM: 0,
    finalDistanceToGoalM,
    cruiseAltitudeM: requestedAltitude,
    startPoint: {
      x: requestedStart.x,
      y: requestedStart.y,
      z: requestedStart.z ?? requestedAltitude,
    },
    goalPoint,
    plannedPath: {
      points: [
        { x: requestedStart.x, y: requestedStart.y, z: requestedAltitude },
        goalPoint,
      ],
      pointCount: 2,
    },
    actualPath: {
      points: actualPoints,
      pointCount: actualPoints.length,
    },
    livePoint,
    sourcePath: rlDemoState.runDirectory.replace(/\\/g, '/'),
    trajectoryPath: '',
    statePath: '',
    resultsPath: '',
    landingNote:
      rlDemoState.rl.state === 'scripted_landing'
        ? '本次执行在收尾阶段超时，系统已记录当前轨迹与状态。'
        : null,
  }

  const summaryPath = path.resolve(rlDemoState.runDirectory, 'frontend_summary.json')
  fs.writeFileSync(summaryPath, JSON.stringify(result, null, 2), 'utf8')
  rlDemoState.rl.latestResult = result
  rlDemoState.rl.reportReady = true

  return result
}

function applyRunnerStatus(rootDir: string, payload: RunnerStatusPayload) {
  const nextTaskTitle: string | null = hasReadableTaskTitle(payload.currentTaskTitle)
    ? payload.currentTaskTitle
    : rlDemoState.rl.currentTaskTitle ?? null

  if (payload.state && payload.state !== rlDemoState.rl.state) {
    rlDemoState.stateChangedAt = Date.now()
  }

  rlDemoState.rl = {
    ...rlDemoState.rl,
    state: payload.state ?? rlDemoState.rl.state,
    note: payload.note ?? rlDemoState.rl.note,
    missionId: payload.missionId ?? rlDemoState.rl.missionId,
    currentTaskTitle: nextTaskTitle,
    goalPoiId: payload.goalPoiId ?? rlDemoState.rl.goalPoiId,
    runId: payload.runId ?? rlDemoState.rl.runId,
    progress: safeNumber(payload.progress, rlDemoState.rl.progress),
    livePoint: payload.currentPosition ?? rlDemoState.rl.livePoint,
    trajectoryPreview: payload.trajectoryPreview ?? rlDemoState.rl.trajectoryPreview,
    reportReady: payload.reportReady ?? rlDemoState.rl.reportReady,
    latestResult: payload.result ?? rlDemoState.rl.latestResult,
    completedAt:
      payload.state === 'completed' || payload.state === 'failed'
        ? nowIso()
        : rlDemoState.rl.completedAt,
  }

  if (payload.result) {
    rlDemoState.runDirectory = payload.result.sourcePath
  }

  if (
    (payload.state === 'completed' || payload.state === 'failed') &&
    !payload.result
  ) {
    syncLatestRlResult(rootDir) ?? buildFallbackRlResult(rootDir)
  }

  broadcastRlStatus()
}

function finalizeTimedOutRlRun(
  rootDir: string,
  note: string,
  lastError: string,
) {
  stopRlProcessTree()
  rlDemoState.childPid = null
  refreshUe4State()
  const latestResult = syncLatestRlResult(rootDir) ?? buildFallbackRlResult(rootDir)
  updateRlState('failed', note, {
    completedAt: nowIso(),
    reportReady: Boolean(latestResult),
    lastError,
    latestResult: latestResult ?? rlDemoState.rl.latestResult,
  })
}

function enforceRlTimeouts(rootDir: string) {
  if (!rlDemoState.childPid || !runningStates.has(rlDemoState.rl.state)) {
    return
  }

  const now = Date.now()
  const phaseAgeMs = now - rlDemoState.stateChangedAt
  const runAgeMs = rlDemoState.rl.startedAt
    ? now - new Date(rlDemoState.rl.startedAt).getTime()
    : 0

  if (rlDemoState.rl.state === 'scripted_landing' && phaseAgeMs >= rlLandingTimeoutMs) {
    finalizeTimedOutRlRun(
      rootDir,
      '本次执行未完整结束，系统已记录当前轨迹与状态，可直接查看 Mission Report。',
      'RL landing timeout',
    )
    return
  }

  if (runAgeMs >= rlRunTimeoutMs) {
    finalizeTimedOutRlRun(
      rootDir,
      '本次执行超出预设演示时长，系统已记录当前轨迹与状态，可直接查看 Mission Report。',
      'RL run timeout',
    )
  }
}

function stopRlProcessTree() {
  if (!rlDemoState.childPid) {
    return
  }

  spawnSync('taskkill', ['/pid', String(rlDemoState.childPid), '/t', '/f'], {
    windowsHide: true,
    encoding: 'utf8',
  })
  rlDemoState.childPid = null
}

function startRlProcess(
  rootDir: string,
  env: Record<string, string>,
  request: DemoRlStartRequest,
) {
  if (runningStates.has(rlDemoState.rl.state) && rlDemoState.childPid) {
    return
  }

  const formalPois = readFormalPoiCatalog(rootDir)
  const goalPoi = formalPois.find((poi) => poi.id === request.goalPoiId)
  if (!goalPoi) {
    throw new Error('当前任务尚未映射到正式目标点，暂时无法启动 RL Live。')
  }

  const runnerPath = getRlRunnerPath(rootDir)
  if (!fs.existsSync(runnerPath)) {
    throw new Error('未找到 RL 演示启动器，暂时无法启动真实执行链。')
  }

  ensureRlAirSimSettings(rootDir)
  refreshUe4State()
  if (!rlDemoState.ue4.processId) {
    startUe4(rootDir)
    waitForProcess(processName, 25_000)
  }

  const runId = new Date().toISOString().replace(/[-:.TZ]/g, '').slice(0, 14)
  const runRoot = path.resolve(getRlDemoLogRoot(rootDir), runId)
  fs.mkdirSync(runRoot, { recursive: true })
  const stdoutLogPath = path.resolve(runRoot, 'runner.stdout.log')
  const stderrLogPath = path.resolve(runRoot, 'runner.stderr.log')
  fs.writeFileSync(stdoutLogPath, '', 'utf8')
  fs.writeFileSync(stderrLogPath, '', 'utf8')

  rlDemoState.runDirectory = runRoot
  rlDemoState.childPid = null
  rlDemoState.requestedStartPoint = request.startPoint
  rlDemoState.requestedAltitudeM = request.requestedAltitudeM
  rlDemoState.stateChangedAt = Date.now()
  rlDemoState.rl = {
    state: 'starting',
    note: 'RL 演示任务已锁定，系统正在准备固定目标执行链。',
    missionId: request.missionId,
    currentTaskTitle: request.currentTaskTitle,
    goalPoiId: request.goalPoiId,
    runId,
    startedAt: nowIso(),
    completedAt: null,
    reportReady: false,
    lastError: null,
    progress: 0.02,
    livePoint: null,
    trajectoryPreview: [],
    latestResult: null,
  }
  broadcastRlStatus()

  const child = spawn(
    'conda',
    [
      'run',
      '--no-capture-output',
      '-n',
      resolveRlCondaEnv(env),
      'python',
      '-u',
      runnerPath,
      '--repo-root',
      getRlRoot(rootDir),
      '--run-root',
      runRoot,
      '--config-template',
      getRlConfigTemplatePath(rootDir, env),
      '--model-file',
      getRlModelPath(rootDir, env),
      '--mission-id',
      request.missionId,
      '--goal-poi-id',
      request.goalPoiId,
      '--current-task-title',
      request.currentTaskTitle,
      '--start-x',
      String(request.startPoint.x),
      '--start-y',
      String(request.startPoint.y),
      '--goal-x',
      String(goalPoi.coordXyM[0]),
      '--goal-y',
      String(goalPoi.coordXyM[1]),
      '--cruise-z',
      String(request.requestedAltitudeM || goalPoi.altitudeRlM),
      '--eval-eps',
      '1',
      '--land-after-success',
    ],
    {
      cwd: getRlRoot(rootDir),
      env: {
        ...process.env,
        PYTHONUNBUFFERED: '1',
        CUDA_VISIBLE_DEVICES: '-1',
      },
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    },
  )

  rlDemoState.childPid = child.pid ?? null

  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk: string) => {
    appendRunLog(stdoutLogPath, chunk)
    chunk
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .forEach((line) => {
        if (line.startsWith('RL_STATUS:')) {
          try {
            const payload = JSON.parse(line.slice('RL_STATUS:'.length)) as RunnerStatusPayload
            applyRunnerStatus(rootDir, payload)
          } catch {
            rlDemoState.rl.note = 'RL 状态流已更新。'
          }
          return
        }

        if (line.includes('Connected!')) {
          updateRlState('waiting_rpc', '任务环境已接通，正在准备城市实时演示。')
          return
        }

        if (line.includes('start evaluation')) {
          updateRlState('ground_ready', '策略推理已启动，演示链即将进入起飞阶段。')
        }
      })
  })

  child.stderr.setEncoding('utf8')
  child.stderr.on('data', (chunk: string) => {
    appendRunLog(stderrLogPath, chunk)
    const content = chunk.trim()
    if (!content) {
      return
    }
    if (isIgnorableRlStderr(content)) {
      return
    }
    rlDemoState.rl.lastError = content
    broadcastRlStatus()
  })

  child.on('error', (error) => {
    rlDemoState.childPid = null
    updateRlState('failed', 'RL 演示未能成功启动，请稍后重试。', {
      completedAt: nowIso(),
      lastError: error.message,
    })
  })

  child.on('close', (code) => {
    rlDemoState.childPid = null
    refreshUe4State()
    const latestResult = syncLatestRlResult(rootDir) ?? buildFallbackRlResult(rootDir)

    if (rlDemoState.rl.state === 'stopped') {
      return
    }

    if (latestResult) {
      updateRlState(
        latestResult.success ? 'completed' : 'failed',
        latestResult.success
          ? 'RL 演示已完成，结果正在同步到任务报告页。'
          : 'RL 演示已结束，系统已保留当前任务结果。',
        {
          completedAt: nowIso(),
          lastError: latestResult.success ? null : rlDemoState.rl.lastError,
          reportReady: true,
        },
      )
      return
    }

    updateRlState(
      code === 0 ? 'completed' : 'failed',
      code === 0
        ? 'RL 演示已结束，系统正在等待结果文件同步。'
        : 'RL 演示中断，请检查本地环境后重试。',
      {
        completedAt: nowIso(),
        reportReady: false,
      },
    )
  })
}

async function handleRlStart(
  req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  const payload = await readJsonBody<DemoRlStartRequest>(req)

  if (
    !payload.missionId?.trim() ||
    !payload.currentTaskTitle?.trim() ||
    !payload.goalPoiId?.trim() ||
    !Number.isFinite(payload.startPoint?.x) ||
    !Number.isFinite(payload.startPoint?.y) ||
    !Number.isFinite(payload.requestedAltitudeM)
  ) {
    json(res, 400, { error: 'RL 演示启动请求缺少必要参数。' })
    return
  }

  startRlProcess(options.rootDir, options.env, payload)
  json(res, 200, toRlStatusResponse())
}

function handleRlStatus(
  _req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  enforceRlTimeouts(options.rootDir)

  if (
    (rlDemoState.rl.state === 'completed' || rlDemoState.rl.state === 'failed') &&
    !rlDemoState.rl.latestResult
  ) {
    syncLatestRlResult(options.rootDir) ?? buildFallbackRlResult(options.rootDir)
  }

  json(res, 200, toRlStatusResponse())
}

async function handleRlStop(
  _req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  stopRlProcessTree()
  const latestResult =
    syncLatestRlResult(options.rootDir) ?? buildFallbackRlResult(options.rootDir)
  updateRlState('stopped', 'RL 演示已停止，当前结果已保留。', {
    completedAt: nowIso(),
    reportReady: Boolean(latestResult),
    latestResult: latestResult ?? rlDemoState.rl.latestResult,
  })
  json(res, 200, toRlStatusResponse())
}

function attachRlExecutionApi(
  server: ViteDevServer | PreviewServer,
  options: DemoExecutionPluginOptions,
) {
  attachRlSocket(server)

  server.middlewares.use(async (req, res, next) => {
    const method = req.method?.toUpperCase()
    const url = req.url ? new URL(req.url, 'http://localhost') : null
    const pathname = url?.pathname ?? ''

    if (!pathname.startsWith('/api/demo/rl/')) {
      next()
      return
    }

    try {
      if (method === 'POST' && pathname === '/api/demo/rl/start') {
        await handleRlStart(req, res, options)
        return
      }

      if (method === 'GET' && pathname === '/api/demo/rl/status') {
        handleRlStatus(req, res, options)
        return
      }

      if (method === 'POST' && pathname === '/api/demo/rl/stop') {
        await handleRlStop(req, res, options)
        return
      }

      json(res, 404, { error: `Unknown RL demo endpoint: ${pathname}` })
    } catch (error) {
      json(res, 500, {
        error: error instanceof Error ? error.message : 'RL demo execution request failed.',
      })
    }
  })
}

export function createRlExecutionPlugin(options: DemoExecutionPluginOptions): Plugin {
  return {
    name: 'rl-execution-bff',
    configureServer(server) {
      attachRlExecutionApi(server, options)
    },
    configurePreviewServer(server) {
      attachRlExecutionApi(server, options)
    },
  }
}
