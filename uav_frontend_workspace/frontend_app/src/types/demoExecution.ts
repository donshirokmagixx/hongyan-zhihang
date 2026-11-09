import type { GeoPoint, StrategyId } from '@/types/mission'

export type DemoUe4State = 'closed' | 'launching' | 'live' | 'error'
export type DemoAstarState =
  | 'idle'
  | 'starting'
  | 'opening_scene'
  | 'waiting_rpc'
  | 'running'
  | 'completed'
  | 'failed'
  | 'stopped'

export type DemoRlState =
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

export interface DemoPathReplay {
  points: GeoPoint[]
  pointCount: number
}

export interface DemoAstarResult {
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

export interface DemoRlResult {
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

export interface DemoUe4Status {
  state: DemoUe4State
  note: string
  processId: number | null
}

export interface DemoAstarStatus {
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

export interface DemoRlStatus {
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

export interface DemoAstarStatusResponse {
  strategy: StrategyId
  ue4: DemoUe4Status
  astar: DemoAstarStatus
}

export interface DemoRlStatusResponse {
  strategy: StrategyId
  ue4: DemoUe4Status
  rl: DemoRlStatus
}

export interface DemoUe4OpenRequest {
  sceneId?: string
}

export interface DemoAstarStartRequest {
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

export interface DemoRlStartRequest {
  missionId: string
  sceneId: string
  currentTaskTitle: string
  goalPoiId: string
  startPoint: GeoPoint
  requestedAltitudeM: number
}
