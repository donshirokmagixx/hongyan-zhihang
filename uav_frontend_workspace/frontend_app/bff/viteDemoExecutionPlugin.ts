import fs from 'node:fs'
import path from 'node:path'
import { spawn, spawnSync } from 'node:child_process'
import { URL } from 'node:url'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Plugin, PreviewServer, ViteDevServer } from 'vite'

type StrategyId = 'astar'
type DemoUe4State = 'closed' | 'launching' | 'live' | 'error'
type DemoAstarState =
  | 'idle'
  | 'starting'
  | 'opening_scene'
  | 'waiting_rpc'
  | 'running'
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

interface DemoAstarResult {
  runId: string
  success: boolean
  endReason: string
  runtimeSec: number
  plannedLengthM: number
  minObstacleDistanceM: number
  replans: number
  plannedWaypoints: number
  finalDistanceToGoalM: number
  cruiseAltitudeM: number
  takeoff: boolean
  landing: boolean
  sourcePath: string
  plannedPath: DemoPathReplay | null
  actualPath: DemoPathReplay | null
  livePoint: GeoPoint | null
}

interface DemoAstarStatusResponse {
  strategy: StrategyId
  ue4: {
    state: DemoUe4State
    note: string
    processId: number | null
  }
  astar: {
    state: DemoAstarState
    note: string
    missionId: string | null
    currentTaskTitle: string | null
    goalPoiId: string | null
    startedAt: string | null
    completedAt: string | null
    reportReady: boolean
    lastError: string | null
    latestResult: DemoAstarResult | null
  }
}

interface PoiCatalogEntry {
  id: string
  displayName: string
  coordXyM: [number, number]
  altitudeAstarM: number
  capabilities: {
    canLaunchAstar: boolean
    canLandAstar: boolean
  }
}

interface VerifiedLaunchPoint {
  id: string
  coordXyM: [number, number]
  preferredAltitudeM: number
}

interface DemoAstarStartRequest {
  missionId: string
  sceneId: string
  currentTaskTitle: string
  goalPoiId: string
  startPoint: GeoPoint
  useExplicitStartPoint?: boolean
  continueInFlight?: boolean
  isFinalSegment?: boolean
  requestedAltitudeM: number
  segmentIndex?: number
}

interface DemoExecutionPluginOptions {
  rootDir: string
  env: Record<string, string>
}

interface MutableDemoState {
  ue4: DemoAstarStatusResponse['ue4']
  astar: DemoAstarStatusResponse['astar']
  childPid: number | null
}

const processName = 'CityEnviron'
const defaultCondaCandidates = [
  'airsim_project',
  'airsim_drl',
  'uav_path_planning',
  'airsim',
]
const runningStates = new Set<DemoAstarState>([
  'starting',
  'opening_scene',
  'waiting_rpc',
  'running',
])

const demoState: MutableDemoState = {
  ue4: {
    state: 'closed',
    note: '城市任务环境待命。',
    processId: null,
  },
  astar: {
    state: 'idle',
    note: 'A* 演示待命。',
    missionId: null,
    currentTaskTitle: null,
    goalPoiId: null,
    startedAt: null,
    completedAt: null,
    reportReady: false,
    lastError: null,
    latestResult: null,
  },
  childPid: null,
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

function readFormalPoiCatalog(rootDir: string) {
  const catalogPath = path.resolve(rootDir, '..', 'city_environ_poi_catalog.v1.json')
  const rawCatalog = JSON.parse(fs.readFileSync(catalogPath, 'utf8')) as {
    formal_pois: Array<{
      id: string
      display_name: string
      coord_xy_m: [number, number]
      altitude_profiles: {
        astar: number
      }
      capabilities: {
        can_launch_astar: boolean
        can_land_astar: boolean
      }
    }>
  }

  return rawCatalog.formal_pois.map<PoiCatalogEntry>((poi) => ({
    id: poi.id,
    displayName: poi.display_name,
    coordXyM: poi.coord_xy_m,
    altitudeAstarM: poi.altitude_profiles.astar,
    capabilities: {
      canLaunchAstar: poi.capabilities.can_launch_astar,
      canLandAstar: poi.capabilities.can_land_astar,
    },
  }))
}

function readVerifiedLaunchPoint(rootDir: string) {
  const launchSeedPath = path.resolve(
    getAstarRoot(rootDir),
    'planning_foundation',
    'data',
    'annotations',
    'city_environ_sites.seed.json',
  )

  if (!fs.existsSync(launchSeedPath)) {
    return null
  }

  const seed = JSON.parse(fs.readFileSync(launchSeedPath, 'utf8')) as {
    features?: Array<{
      feature_id: string
      feature_type: string
      labels?: string[]
      geometry?: {
        coordinates_world_xy_m?: [number, number]
      }
      properties?: {
        preferred_altitude_m?: number
      }
    }>
  }

  const launchFeature = (seed.features ?? []).find(
    (feature) =>
      feature.feature_type === 'launch_point' &&
      Array.isArray(feature.geometry?.coordinates_world_xy_m) &&
      (feature.labels ?? []).includes('sim_verified'),
  )

  if (!launchFeature?.geometry?.coordinates_world_xy_m) {
    return null
  }

  return {
    id: launchFeature.feature_id,
    coordXyM: launchFeature.geometry.coordinates_world_xy_m,
    preferredAltitudeM: safeNumber(launchFeature.properties?.preferred_altitude_m, 80),
  } satisfies VerifiedLaunchPoint
}

function getAstarRoot(rootDir: string) {
  return path.resolve(rootDir, '..', '..', 'A_No_CNN 150K')
}

function getAstarScriptPath(rootDir: string) {
  return path.resolve(getAstarRoot(rootDir), 'run_astar_pipeline.ps1')
}

function getUe4ExecutablePath(rootDir: string) {
  return path.resolve(
    getAstarRoot(rootDir),
    'CityEnviron',
    'WindowsNoEditor',
    'CityEnviron.exe',
  )
}

function getAstarLogRoot(rootDir: string) {
  return path.resolve(getAstarRoot(rootDir), 'logs', 'astar_runs')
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

function resolveAstarCondaEnv(env: Record<string, string>) {
  const explicit = env.ASTAR_CONDA_ENV?.trim() || process.env.ASTAR_CONDA_ENV?.trim()

  if (explicit) {
    return explicit
  }

  const available = listAvailableCondaEnvs()
  const preferred = defaultCondaCandidates.find((name) => available.has(name))

  return preferred ?? 'airsim_project'
}

function safeNumber(value: unknown, fallback = 0) {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function getRunningProcessId(name: string) {
  const processIds = getRunningProcessIds(name)
  return processIds[0] ?? null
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

function refreshUe4State() {
  const processId = getRunningProcessId(processName)
  demoState.ue4.processId = processId

  if (processId) {
    demoState.ue4.state = 'live'

    if (!demoState.ue4.note.trim() || demoState.ue4.state === 'live') {
      demoState.ue4.note = '城市任务环境已就绪。'
    }

    return
  }

  if (demoState.ue4.state === 'launching') {
    demoState.ue4.note = '城市任务环境正在打开。'
    return
  }

  demoState.ue4.state = 'closed'
  demoState.ue4.note = '城市任务环境待命。'
}

function toDemoStatusResponse(): DemoAstarStatusResponse {
  refreshUe4State()

  return {
    strategy: 'astar',
    ue4: {
      ...demoState.ue4,
    },
    astar: {
      ...demoState.astar,
    },
  }
}

function readCsvRows(csvPath: string) {
  if (!fs.existsSync(csvPath)) {
    return []
  }

  const raw = fs.readFileSync(csvPath, 'utf8').trim()

  if (!raw) {
    return []
  }

  const [headerLine, ...lines] = raw.split(/\r?\n/)
  const headers = headerLine.split(',').map((value) => value.trim())

  return lines
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const values = line.split(',').map((value) => value.trim())
      return Object.fromEntries(headers.map((header, index) => [header, values[index] ?? '']))
    })
}

function readPlannedPath(runDir: string, altitudeM: number) {
  const rows = readCsvRows(path.resolve(runDir, 'planned_path.csv'))
  const points = rows
    .map((row) => ({
      x: Number(row.x),
      y: Number(row.y),
      z: altitudeM,
    }))
    .filter(
      (point) =>
        Number.isFinite(point.x) &&
        Number.isFinite(point.y) &&
        Number.isFinite(point.z),
    )

  if (!points.length) {
    return null
  }

  return {
    points,
    pointCount: points.length,
  } satisfies DemoPathReplay
}

function readActualPath(runDir: string) {
  const rows = readCsvRows(path.resolve(runDir, 'trajectory.csv'))
  const points = rows
    .map((row) => ({
      x: Number(row.x),
      y: Number(row.y),
      z: Number(row.z_m),
    }))
    .filter(
      (point) =>
        Number.isFinite(point.x) &&
        Number.isFinite(point.y) &&
        Number.isFinite(point.z),
    )

  if (!points.length) {
    return null
  }

  return {
    points,
    pointCount: points.length,
  } satisfies DemoPathReplay
}

function findLatestRunDirectory(rootDir: string, startedAt: string | null) {
  const logRoot = getAstarLogRoot(rootDir)

  if (!fs.existsSync(logRoot)) {
    return null
  }

  const startedAtMs = startedAt ? new Date(startedAt).getTime() : 0

  return fs
    .readdirSync(logRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => {
      const runDir = path.resolve(logRoot, entry.name)
      const metricsPath = path.resolve(runDir, 'metrics.json')

      if (!fs.existsSync(metricsPath)) {
        return null
      }

      const stat = fs.statSync(metricsPath)
      return {
        runId: entry.name,
        runDir,
        mtimeMs: stat.mtimeMs,
      }
    })
    .filter(
      (
        entry,
      ): entry is {
        runId: string
        runDir: string
        mtimeMs: number
      } => Boolean(entry),
    )
    .filter((entry) => entry.mtimeMs >= startedAtMs - 30_000)
    .sort((left, right) => right.mtimeMs - left.mtimeMs || right.runId.localeCompare(left.runId))[0]
}

function readLatestAstarResult(rootDir: string, startedAt: string | null) {
  const run = findLatestRunDirectory(rootDir, startedAt)

  if (!run) {
    return null
  }

  const metricsPath = path.resolve(run.runDir, 'metrics.json')
  const metrics = JSON.parse(fs.readFileSync(metricsPath, 'utf8')) as Record<string, unknown> & {
    args?: Record<string, unknown>
  }

  const cruiseAltitudeM = safeNumber(metrics.z_m ?? metrics.args?.z, 80)
  const plannedPath = readPlannedPath(run.runDir, cruiseAltitudeM)
  const actualPath = readActualPath(run.runDir)
  const finalX = Array.isArray(metrics.final_xy) ? Number(metrics.final_xy[0]) : Number.NaN
  const finalY = Array.isArray(metrics.final_xy) ? Number(metrics.final_xy[1]) : Number.NaN
  const finalZ = safeNumber(metrics.final_z_m, cruiseAltitudeM)
  const livePoint =
    actualPath?.points[actualPath.points.length - 1] ??
    (Number.isFinite(finalX) && Number.isFinite(finalY)
      ? {
          x: finalX,
          y: finalY,
          z: finalZ,
        }
      : null)

  return {
    runId: run.runId,
    success: Boolean(metrics.success),
    endReason: typeof metrics.end_reason === 'string' ? metrics.end_reason : 'completed',
    runtimeSec: safeNumber(metrics.runtime_sec),
    plannedLengthM: safeNumber(metrics.planned_length_m),
    minObstacleDistanceM: safeNumber(metrics.min_obstacle_distance_m),
    replans: safeNumber(metrics.replans),
    plannedWaypoints: safeNumber(metrics.planned_waypoints),
    finalDistanceToGoalM: safeNumber(metrics.final_distance_to_goal_m),
    cruiseAltitudeM,
    takeoff: metrics.args?.takeoff !== false,
    landing: metrics.args?.landing !== false,
    sourcePath: run.runDir,
    plannedPath,
    actualPath,
    livePoint,
  } satisfies DemoAstarResult
}

function updateAstarState(
  nextState: DemoAstarState,
  note: string,
  overrides: Partial<DemoAstarStatusResponse['astar']> = {},
) {
  demoState.astar = {
    ...demoState.astar,
    ...overrides,
    state: nextState,
    note,
  }
}

function syncLatestResult(rootDir: string) {
  const latestResult = readLatestAstarResult(rootDir, demoState.astar.startedAt)

  if (latestResult) {
    demoState.astar.latestResult = latestResult
    demoState.astar.reportReady = true
  }

  return latestResult
}

function processOutputLine(rootDir: string, rawLine: string) {
  const line = rawLine.trim()

  if (!line) {
    return
  }

  if (line.includes('Starting CityEnviron')) {
    demoState.ue4.state = 'launching'
    demoState.ue4.note = '城市任务环境正在打开。'
    updateAstarState('opening_scene', '城市任务环境正在打开，演示准备中。')
    return
  }

  if (line.includes('Waiting AirSim RPC')) {
    refreshUe4State()
    updateAstarState('waiting_rpc', '任务环境已启动，正在完成联机校准。')
    return
  }

  if (line.includes('Running A* pipeline')) {
    refreshUe4State()
    updateAstarState('running', 'A* 演示已开始执行，系统正在同步路径结果。')
    return
  }

  if (line.includes('Using goal position')) {
    updateAstarState('starting', '任务目标已锁定，正在准备本次 A* 演示。')
    return
  }

  if (line.includes('goal_reached') || line.includes('Goal reached')) {
    updateAstarState('running', '任务接近目标，系统正在整理本次执行结果。')
    return
  }

  if (line.includes('metrics.json') || line.includes('trajectory.csv')) {
    const latestResult = syncLatestResult(rootDir)

    if (latestResult) {
      updateAstarState(
        latestResult.success ? 'completed' : 'failed',
        latestResult.success
          ? '真实 A* 执行已完成，结果正在同步到报告页。'
          : '真实 A* 执行已结束，系统正在保留本次任务结果。',
        {
          completedAt: nowIso(),
        },
      )
    }
  }
}

function startUe4(rootDir: string) {
  const exePath = getUe4ExecutablePath(rootDir)

  if (!fs.existsSync(exePath)) {
    throw new Error('未找到城市场景程序，暂时无法打开外部演示环境。')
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
  demoState.ue4.state = 'launching'
  demoState.ue4.processId = child.pid ?? null
  demoState.ue4.note = '城市任务环境正在打开。'
}

function stopAstarProcessTree() {
  if (!demoState.childPid) {
    return
  }

  spawnSync(
    'taskkill',
    ['/pid', String(demoState.childPid), '/t', '/f'],
    {
      windowsHide: true,
      encoding: 'utf8',
    },
  )

  demoState.childPid = null
}

function startAstarProcess(
  rootDir: string,
  env: Record<string, string>,
  request: DemoAstarStartRequest,
) {
  if (runningStates.has(demoState.astar.state) && demoState.childPid) {
    return
  }

  const scriptPath = getAstarScriptPath(rootDir)

  if (!fs.existsSync(scriptPath)) {
    throw new Error('未找到 A* 演示脚本，暂时无法启动本次任务。')
  }

  const formalPois = readFormalPoiCatalog(rootDir)
  const goalPoi = formalPois.find((poi) => poi.id === request.goalPoiId)
  const verifiedLaunchPoint = readVerifiedLaunchPoint(rootDir)

  if (!goalPoi) {
    throw new Error('当前任务尚未映射到正式目标点，暂时无法启动 A* 演示。')
  }

  refreshUe4State()
  if (demoState.ue4.processId) {
    demoState.ue4.state = 'live'
    demoState.ue4.note = '城市任务环境保持联机，不因新任务关闭场景。'
  }

  const shouldUseVerifiedLaunchPoint =
    (request.segmentIndex ?? 1) <= 1 &&
    Boolean(verifiedLaunchPoint) &&
    !request.useExplicitStartPoint

  const preferredLaunchPoint = verifiedLaunchPoint
    ? {
        x: verifiedLaunchPoint.coordXyM[0],
        y: verifiedLaunchPoint.coordXyM[1],
        z: verifiedLaunchPoint.preferredAltitudeM,
      }
    : null

  const launchPoint = shouldUseVerifiedLaunchPoint && preferredLaunchPoint
    ? {
        x: preferredLaunchPoint.x,
        y: preferredLaunchPoint.y,
        z: preferredLaunchPoint.z,
      }
    : request.startPoint
  const cruiseAltitudeM = shouldUseVerifiedLaunchPoint
    ? (preferredLaunchPoint?.z ?? request.requestedAltitudeM)
    : request.requestedAltitudeM
  const launchArgs = [
    '-ExecutionPolicy',
    'Bypass',
    '-File',
    scriptPath,
    '-StartX',
    String(launchPoint.x),
    '-StartY',
    String(launchPoint.y),
    '-GoalX',
    String(goalPoi.coordXyM[0]),
    '-GoalY',
    String(goalPoi.coordXyM[1]),
    '-Z',
    String(cruiseAltitudeM),
    '-CondaEnv',
    resolveAstarCondaEnv(env),
  ]

  if (request.useExplicitStartPoint) {
    launchArgs.push('-NoTakeoff')
    launchArgs.push('-PlanningExtraInflateM', '0')
  }
  if (request.continueInFlight) {
    launchArgs.push('-NoTakeoff')
  }
  if (request.isFinalSegment === false) {
    launchArgs.push('-NoLanding')
  }

  const child = spawn(
    'powershell.exe',
    launchArgs,
    {
      cwd: getAstarRoot(rootDir),
      env: process.env,
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    },
  )

  demoState.childPid = child.pid ?? null
  demoState.astar = {
    state: 'starting',
    note: request.useExplicitStartPoint
      ? 'A* 演示正在准备，本次任务将从解析出的起始目标点进入真实执行链。'
      : request.continueInFlight
        ? 'A* 演示正在准备，系统将从上一段任务终点继续飞向下一目标。'
        : 'A* 演示正在准备，本次任务将从当前任务位置进入真实执行链。',
    missionId: request.missionId,
    currentTaskTitle: request.currentTaskTitle,
    goalPoiId: request.goalPoiId,
    startedAt: nowIso(),
    completedAt: null,
    reportReady: false,
    lastError: null,
    latestResult: null,
  }

  refreshUe4State()
  if (!demoState.ue4.processId) {
    demoState.ue4.state = 'launching'
    demoState.ue4.note = '城市任务环境正在打开。'
  }

  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk: string) => {
    chunk
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean)
      .forEach((line) => processOutputLine(rootDir, line))
  })

  child.stderr.setEncoding('utf8')
  child.stderr.on('data', (chunk: string) => {
    const content = chunk.trim()

    if (!content) {
      return
    }

    demoState.astar.lastError = content
  })

  child.on('error', (error) => {
    demoState.childPid = null
    updateAstarState('failed', 'A* 演示未能成功启动，请稍后重试。', {
      completedAt: nowIso(),
      lastError: error.message,
    })
  })

  child.on('close', (code) => {
    demoState.childPid = null
    refreshUe4State()
    const latestResult = syncLatestResult(rootDir)

    if (demoState.astar.state === 'stopped') {
      return
    }

    if (latestResult) {
      updateAstarState(
        latestResult.success ? 'completed' : 'failed',
        latestResult.success
          ? '真实 A* 执行已完成，结果已同步到展示层。'
          : '真实 A* 执行已结束，系统已保留本次任务结果。',
        {
          completedAt: nowIso(),
          lastError: latestResult.success ? null : demoState.astar.lastError,
        },
      )
      return
    }

    if (demoState.astar.lastError) {
      updateAstarState('failed', 'A* 演示未能成功启动，请检查本地运行环境后重试。', {
        completedAt: nowIso(),
        reportReady: false,
      })
      return
    }

    updateAstarState(
      code === 0 ? 'completed' : 'failed',
      code === 0
        ? 'A* 演示已结束，系统正在等待结果文件同步。'
        : 'A* 演示中断，请检查本地演示环境后重试。',
      {
        completedAt: nowIso(),
        reportReady: false,
      },
    )
  })

}

async function handleUe4Open(
  req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  await readJsonBody<Record<string, unknown>>(req)
  refreshUe4State()

  if (!demoState.ue4.processId) {
    startUe4(options.rootDir)
  }

  json(res, 200, toDemoStatusResponse())
}

async function handleAstarStart(
  req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  const payload = await readJsonBody<DemoAstarStartRequest>(req)

  if (
    !payload.missionId?.trim() ||
    !payload.currentTaskTitle?.trim() ||
    !payload.goalPoiId?.trim() ||
    !Number.isFinite(payload.startPoint?.x) ||
    !Number.isFinite(payload.startPoint?.y) ||
    !Number.isFinite(payload.requestedAltitudeM)
  ) {
    json(res, 400, { error: 'A* 演示启动请求缺少必要参数。' })
    return
  }

  startAstarProcess(options.rootDir, options.env, payload)
  json(res, 200, toDemoStatusResponse())
}

async function handleAstarStop(
  _req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  stopAstarProcessTree()
  syncLatestResult(options.rootDir)
  updateAstarState('stopped', 'A* 演示已停止，当前结果已保留。', {
    completedAt: nowIso(),
    reportReady: Boolean(demoState.astar.latestResult),
  })
  json(res, 200, toDemoStatusResponse())
}

function handleAstarStatus(
  _req: IncomingMessage,
  res: ServerResponse,
  options: DemoExecutionPluginOptions,
) {
  if (
    (demoState.astar.state === 'completed' || demoState.astar.state === 'failed') &&
    !demoState.astar.latestResult
  ) {
    syncLatestResult(options.rootDir)
  }

  json(res, 200, toDemoStatusResponse())
}

function attachDemoExecutionApi(
  server: ViteDevServer | PreviewServer,
  options: DemoExecutionPluginOptions,
) {
  server.middlewares.use(async (req, res, next) => {
    const method = req.method?.toUpperCase()
    const url = req.url ? new URL(req.url, 'http://localhost') : null
    const pathname = url?.pathname ?? ''

    if (!pathname.startsWith('/api/demo/')) {
      next()
      return
    }

    try {
      if (method === 'POST' && pathname === '/api/demo/ue4/open') {
        await handleUe4Open(req, res, options)
        return
      }

      if (method === 'POST' && pathname === '/api/demo/astar/start') {
        await handleAstarStart(req, res, options)
        return
      }

      if (method === 'GET' && pathname === '/api/demo/astar/status') {
        handleAstarStatus(req, res, options)
        return
      }

      if (method === 'POST' && pathname === '/api/demo/astar/stop') {
        await handleAstarStop(req, res, options)
        return
      }

      json(res, 404, { error: `Unknown demo endpoint: ${pathname}` })
    } catch (error) {
      json(res, 500, {
        error: error instanceof Error ? error.message : 'Demo execution request failed.',
      })
    }
  })
}

export function createDemoExecutionPlugin(
  options: DemoExecutionPluginOptions,
): Plugin {
  return {
    name: 'demo-execution-bff',
    configureServer(server) {
      attachDemoExecutionApi(server, options)
    },
    configurePreviewServer(server) {
      attachDemoExecutionApi(server, options)
    },
  }
}
