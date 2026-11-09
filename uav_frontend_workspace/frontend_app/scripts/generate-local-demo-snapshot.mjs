import fs from 'node:fs'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)
const appRoot = path.resolve(__dirname, '..')
const autmsRoot = path.resolve(appRoot, '..', '..')

const ASTAR_RUNS_DIR = path.join(autmsRoot, 'A_No_CNN 150K', 'logs', 'astar_runs')
const RL_EVAL_OUT_PATH = path.join(autmsRoot, 'UAV_Navigation_DRL_AirSim', 'logs', 'eval_city.out')
const RL_RESULTS_PATH = path.join(
  autmsRoot,
  'UAV_Navigation_DRL_AirSim',
  'logs',
  'City',
  '2026_03_05_00_37_Multirotor_No_CNN_SAC',
  'eval_20_City_Multirotor',
  'results.npy',
)
const RL_TRAJ_PATH = path.join(
  autmsRoot,
  'UAV_Navigation_DRL_AirSim',
  'logs',
  'City',
  '2026_03_05_00_37_Multirotor_No_CNN_SAC',
  'eval_20_City_Multirotor',
  'traj_eval.npy',
)
const SIMPLEAVOID_EVAL_PATH = path.join(
  autmsRoot,
  'UAV_Navigation_DRL_AirSim',
  'artifacts',
  'models',
  'simpleavoid_nocnn_origcfg_150k_20260224',
  'eval_30eps.json',
)
const POI_CATALOG_PATH = path.join(autmsRoot, 'uav_frontend_workspace', 'city_environ_poi_catalog.v1.json')
const OUTPUT_PATH = path.join(appRoot, 'src', 'generated', 'localDemoSnapshot.ts')

const toPosixPath = (value) => value.replaceAll('\\', '/')
const round = (value, digits = 3) => Number(value.toFixed(digits))

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8'))
}

function readCsvRows(filePath) {
  const text = fs.readFileSync(filePath, 'utf8').trim()

  if (!text) {
    return []
  }

  const [headerLine, ...lines] = text.split(/\r?\n/)
  const headers = headerLine.split(',')

  return lines
    .filter(Boolean)
    .map((line) => {
      const values = line.split(',')
      return Object.fromEntries(
        headers.map((header, index) => [header, values[index] ?? '']),
      )
    })
}

function parseNumericPoint(x, y, z) {
  return {
    x: round(Number(x)),
    y: round(Number(y)),
    ...(z === undefined ? {} : { z: round(Number(z)) }),
  }
}

function downsamplePoints(points, maxPoints) {
  if (points.length <= maxPoints) {
    return points
  }

  const sampled = []

  for (let index = 0; index < maxPoints; index += 1) {
    const sourceIndex = Math.round((index * (points.length - 1)) / (maxPoints - 1))
    sampled.push(points[sourceIndex])
  }

  return sampled
}

function readAstarReplay(runDir) {
  const plannedPathPath = path.join(runDir, 'planned_path.csv')
  const trajectoryPath = path.join(runDir, 'trajectory.csv')

  if (!fs.existsSync(plannedPathPath) || !fs.existsSync(trajectoryPath)) {
    return null
  }

  const plannedRows = readCsvRows(plannedPathPath)
  const trajectoryRows = readCsvRows(trajectoryPath)

  if (!plannedRows.length || !trajectoryRows.length) {
    return null
  }

  const plannedPoints = plannedRows.map((row) => parseNumericPoint(row.x, row.y, 80))
  const actualPoints = trajectoryRows.map((row) => parseNumericPoint(row.x, row.y, row.z_m))

  return {
    plannedPath: {
      points: plannedPoints,
      sourcePath: toPosixPath(plannedPathPath),
      pointCount: plannedPoints.length,
    },
    actualPath: {
      points: downsamplePoints(actualPoints, 180),
      sourcePath: toPosixPath(trajectoryPath),
      pointCount: actualPoints.length,
    },
    livePoint: actualPoints.at(-1) ?? null,
  }
}

function readConfiguredRlGoal() {
  if (!fs.existsSync(POI_CATALOG_PATH)) {
    return null
  }

  const catalog = readJson(POI_CATALOG_PATH)
  const goal = catalog.formal_pois?.find(
    (poi) => poi.id === 'poi_financial_center_perimeter_01',
  )

  if (!goal) {
    return null
  }

  return {
    x: Number(goal.coord_xy_m[0]),
    y: Number(goal.coord_xy_m[1]),
  }
}

function readRlRepresentativeEpisode() {
  if (!fs.existsSync(RL_TRAJ_PATH)) {
    return null
  }

  const configuredGoal = readConfiguredRlGoal()
  const pythonScript = `
import json
import math
import sys
import numpy as np

traj_path = sys.argv[1]
goal = json.loads(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] != "null" else None
traj = np.load(traj_path, allow_pickle=True)

histogram = {}
episodes = []

for index, episode in enumerate(traj):
    items = list(episode)
    if not items:
        continue

    outcome_flag = int(items[-1])
    histogram[str(outcome_flag)] = histogram.get(str(outcome_flag), 0) + 1

    points = []
    for point in items[:-1]:
        if len(point) >= 3:
            points.append([float(point[0]), float(point[1]), float(point[2])])

    if not points:
        continue

    end_point = points[-1]
    distance = None
    if goal is not None:
        distance = math.dist(end_point[:2], [goal["x"], goal["y"]])

    episodes.append(
        {
            "episodeIndex": index,
            "stepCount": len(points),
            "outcomeFlag": outcome_flag,
            "start": points[0],
            "end": end_point,
            "goalDistance": distance,
        }
    )

if not episodes:
    print("null")
    raise SystemExit(0)

majority_flag = max(histogram.items(), key=lambda item: item[1])[0]

def sort_key(item):
    same_flag = 0 if str(item["outcomeFlag"]) == majority_flag else 1
    goal_distance = item["goalDistance"] if item["goalDistance"] is not None else 1e9
    return (same_flag, goal_distance, -item["stepCount"])

selected = sorted(episodes, key=sort_key)[0]

payload = {
    "episodeIndex": selected["episodeIndex"],
    "stepCount": selected["stepCount"],
    "outcomeFlag": selected["outcomeFlag"],
    "start": selected["start"],
    "end": selected["end"],
    "nearestConfiguredGoalDistanceM": selected["goalDistance"],
    "flagHistogram": histogram,
}

print(json.dumps(payload))
`
  const result = spawnSync(
    'python',
    ['-c', pythonScript, RL_TRAJ_PATH, JSON.stringify(configuredGoal)],
    {
      encoding: 'utf8',
    },
  )

  if (result.status !== 0) {
    throw new Error(
      `Failed to parse RL trajectory snapshot: ${result.stderr || result.stdout || 'unknown error'}`,
    )
  }

  const text = result.stdout.trim()

  if (!text || text === 'null') {
    return null
  }

  const parsed = JSON.parse(text)

  return {
    episodeIndex: Number(parsed.episodeIndex),
    stepCount: Number(parsed.stepCount),
    outcomeFlag: Number(parsed.outcomeFlag),
    start: parsed.start
      ? parseNumericPoint(parsed.start[0], parsed.start[1], parsed.start[2])
      : null,
    end: parsed.end
      ? parseNumericPoint(parsed.end[0], parsed.end[1], parsed.end[2])
      : null,
    nearestConfiguredGoalDistanceM:
      parsed.nearestConfiguredGoalDistanceM === null
        ? null
        : round(Number(parsed.nearestConfiguredGoalDistanceM)),
    sourcePath: toPosixPath(RL_TRAJ_PATH),
    selectionReason:
      'selected from traj_eval.npy by majority outcome flag, then nearest configured city goal',
    flagHistogram: parsed.flagHistogram ?? {},
  }
}

function readAstarSnapshot() {
  if (!fs.existsSync(ASTAR_RUNS_DIR)) {
    return {
      status: 'reserved',
      sourceDirectory: toPosixPath(ASTAR_RUNS_DIR),
      latestRun: null,
      recentRuns: [],
      replay: null,
    }
  }

  const recentRuns = fs
    .readdirSync(ASTAR_RUNS_DIR, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => path.join(ASTAR_RUNS_DIR, entry.name))
    .sort()
    .slice(-5)
    .map((runDir) => {
      const metricsPath = path.join(runDir, 'metrics.json')

      if (!fs.existsSync(metricsPath)) {
        return null
      }

      const metrics = readJson(metricsPath)

      return {
        runId: path.basename(runDir),
        success: Boolean(metrics.success),
        endReason: String(metrics.end_reason ?? 'unknown'),
        runtimeSec: round(Number(metrics.runtime_sec ?? 0)),
        plannedLengthM: round(Number(metrics.planned_length_m ?? 0)),
        minObstacleDistanceM: round(Number(metrics.min_obstacle_distance_m ?? 0)),
        replans: Number(metrics.replans ?? 0),
        plannedWaypoints: Number(metrics.planned_waypoints ?? 0),
        finalDistanceToGoalM: round(Number(metrics.final_distance_to_goal_m ?? 0)),
        cruiseAltitudeM: round(Number(metrics.z_m ?? 0), 1),
        takeoff: Boolean(metrics.args?.takeoff),
        landing: Boolean(metrics.args?.landing),
        sourcePath: toPosixPath(metricsPath),
      }
    })
    .filter(Boolean)

  return {
    status: recentRuns.length ? 'connected' : 'reserved',
    sourceDirectory: toPosixPath(ASTAR_RUNS_DIR),
    latestRun: recentRuns.at(-1) ?? null,
    recentRuns,
    replay: recentRuns.length ? readAstarReplay(path.join(ASTAR_RUNS_DIR, recentRuns.at(-1).runId)) : null,
  }
}

function readRlSnapshot() {
  if (!fs.existsSync(RL_EVAL_OUT_PATH)) {
    return {
      status: 'reserved',
      sourcePath: toPosixPath(RL_EVAL_OUT_PATH),
      resultsPath: toPosixPath(RL_RESULTS_PATH),
      trajectoryPath: toPosixPath(RL_TRAJ_PATH),
      summary: null,
      representativeEpisode: null,
    }
  }

  const text = fs.readFileSync(RL_EVAL_OUT_PATH, 'utf8')
  const matches = Array.from(
    text.matchAll(
      /Average episode reward:\s*(-?\d+(?:\.\d+)?)\s+Success rate:\s*(\d+(?:\.\d+)?)\s+Crash rate:\s*(\d+(?:\.\d+)?)\s+average success step num:\s*(\d+(?:\.\d+)?)/g,
    ),
  )

  const summaryMatch = matches.at(-1)

  if (!summaryMatch) {
    return {
      status: 'reserved',
      sourcePath: toPosixPath(RL_EVAL_OUT_PATH),
      resultsPath: toPosixPath(RL_RESULTS_PATH),
      trajectoryPath: toPosixPath(RL_TRAJ_PATH),
      summary: null,
      representativeEpisode: null,
    }
  }

  const runLabels = Array.from(text.matchAll(/Running eval for:\s+(.+)/g))
  const runLabel = runLabels.at(-1)?.[1]?.trim() ?? 'City eval summary'

  return {
    status: 'connected',
    sourcePath: toPosixPath(RL_EVAL_OUT_PATH),
    resultsPath: toPosixPath(RL_RESULTS_PATH),
    trajectoryPath: toPosixPath(RL_TRAJ_PATH),
    summary: {
      runLabel,
      rewardMean: round(Number(summaryMatch[1])),
      successRate: round(Number(summaryMatch[2])),
      crashRate: round(Number(summaryMatch[3])),
      averageSuccessStepNum: round(Number(summaryMatch[4])),
    },
    representativeEpisode: readRlRepresentativeEpisode(),
  }
}

function readSimpleAvoidSnapshot() {
  if (!fs.existsSync(SIMPLEAVOID_EVAL_PATH)) {
    return {
      status: 'reserved',
      sourcePath: toPosixPath(SIMPLEAVOID_EVAL_PATH),
      summary: null,
    }
  }

  const summary = readJson(SIMPLEAVOID_EVAL_PATH)

  return {
    status: 'connected',
    sourcePath: toPosixPath(SIMPLEAVOID_EVAL_PATH),
    summary: {
      runPath: toPosixPath(String(summary.run ?? '')),
      modelPath: toPosixPath(String(summary.model ?? '')),
      episodes: Number(summary.episodes ?? 0),
      successRate: round(Number(summary.success_rate ?? 0)),
      crashRate: round(Number(summary.crash_rate ?? 0)),
      timeoutRate: round(Number(summary.timeout_rate ?? 0)),
      rewardMean: round(Number(summary.ep_rew_mean ?? 0)),
      episodeLengthMean: round(Number(summary.ep_len_mean ?? 0)),
      successCount: Number(summary.success_count ?? 0),
      crashCount: Number(summary.crash_count ?? 0),
      timeoutCount: Number(summary.timeout_count ?? 0),
    },
  }
}

const snapshot = {
  generatedAt: new Date().toISOString(),
  astar: readAstarSnapshot(),
  rl: readRlSnapshot(),
  simpleavoid: readSimpleAvoidSnapshot(),
}

const output = `import type { LocalDemoSnapshot } from '@/types/localDemo'

export const generatedLocalDemoSnapshot: LocalDemoSnapshot = ${JSON.stringify(snapshot, null, 2)}
`

fs.mkdirSync(path.dirname(OUTPUT_PATH), { recursive: true })
fs.writeFileSync(OUTPUT_PATH, output, 'utf8')

console.log(`Wrote local demo snapshot to ${OUTPUT_PATH}`)
