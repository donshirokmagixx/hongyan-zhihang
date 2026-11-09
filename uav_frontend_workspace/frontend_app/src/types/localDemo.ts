import type { GeoPoint } from '@/types/mission'

export type LocalDemoStatus = 'reserved' | 'connected'

export interface LocalReplayPath {
  points: GeoPoint[]
  sourcePath: string
  pointCount: number
}

export interface LocalAstarReplay {
  plannedPath: LocalReplayPath | null
  actualPath: LocalReplayPath | null
  livePoint: GeoPoint | null
}

export interface LocalAstarRunSnapshot {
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
}

export interface LocalAstarSnapshot {
  status: LocalDemoStatus
  sourceDirectory: string
  latestRun: LocalAstarRunSnapshot | null
  recentRuns: LocalAstarRunSnapshot[]
  replay: LocalAstarReplay | null
}

export interface LocalRlSummary {
  runLabel: string
  rewardMean: number
  successRate: number
  crashRate: number
  averageSuccessStepNum: number
}

export interface LocalRlRepresentativeEpisode {
  episodeIndex: number
  stepCount: number
  outcomeFlag: number
  start: GeoPoint | null
  end: GeoPoint | null
  nearestConfiguredGoalDistanceM: number | null
  sourcePath: string
  selectionReason: string
  flagHistogram: Record<string, number>
}

export interface LocalRlSnapshot {
  status: LocalDemoStatus
  sourcePath: string
  resultsPath: string
  trajectoryPath: string
  summary: LocalRlSummary | null
  representativeEpisode: LocalRlRepresentativeEpisode | null
}

export interface LocalSimpleAvoidSummary {
  runPath: string
  modelPath: string
  episodes: number
  successRate: number
  crashRate: number
  timeoutRate: number
  rewardMean: number
  episodeLengthMean: number
  successCount: number
  crashCount: number
  timeoutCount: number
}

export interface LocalSimpleAvoidSnapshot {
  status: LocalDemoStatus
  sourcePath: string
  summary: LocalSimpleAvoidSummary | null
}

export interface LocalDemoSnapshot {
  generatedAt: string
  astar: LocalAstarSnapshot
  rl: LocalRlSnapshot
  simpleavoid: LocalSimpleAvoidSnapshot
}
