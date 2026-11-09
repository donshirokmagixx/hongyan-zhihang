import type { IntegrationReservations } from '@/types/integration'
import type { MissionContract } from '@/domain/missionContract'

export type StrategyId = 'astar' | 'rl' | 'simpleavoid' | 'hybrid'
export type SceneId = 'CityEnviron' | 'SimpleAvoid'
export type DeployMode = 'Simulation' | 'HITL' | 'Real-Ready'
export type TaskLifecycle = 'idle' | 'parsing' | 'planned' | 'running' | 'completed' | 'failed'
export type AssistantState = 'idle' | 'listening' | 'parsing' | 'clarification_needed' | 'planned'
export type MissionTaskStatus = 'queued' | 'active' | 'completed' | 'failed' | 'reserved'
export type EventSeverity = 'info' | 'success' | 'warning'
export type EventStatus = 'completed' | 'active' | 'pending'
export type WindowSurfaceState = 'hidden' | 'optional' | 'requested' | 'live' | 'reserved'
export type UiAccent = 'cyan' | 'amber' | 'slate'
export type AvailabilityState = 'ready' | 'preview' | 'reserved'
export type RuntimePhase =
  | 'route_locked'
  | 'monitoring'
  | 'showcase'
  | 'planned'
  | 'ground_ready'
  | 'takeoff'
  | 'climb_to_cruise'
  | 'rl_cruise'
  | 'goal_reached'
  | 'scripted_landing'
  | 'completed'

export interface GeoPoint {
  x: number
  y: number
  z?: number
}

export interface TaskInput {
  text: string
  voiceText: string
  scene: SceneId
  constraints: {
    preferStableRoute: boolean
    needObstacleAvoidanceDemo: boolean
  }
}

export interface MissionTask {
  id: string
  title: string
  priority: number
  poiId?: string
  coord: [number, number, number]
  reason: string
  status: MissionTaskStatus
}

export interface ParsedMission {
  contract?: MissionContract
  missionId: string
  intent: string
  startPoiId?: string
  tasks: MissionTask[]
  clarificationNeeded: boolean
  reasoningSummary: string
  commandHint: string
}

export interface AssistantMessage {
  id: string
  role: 'system' | 'agent' | 'user'
  title: string
  body: string
  timestamp: string
  tone: 'neutral' | 'highlight' | 'warning'
}

export interface MissionRuntime {
  missionId: string
  strategy: StrategyId
  scene: SceneId
  status: TaskLifecycle
  executionPhase: RuntimePhase
  position: GeoPoint
  velocity: {
    vxy: number
    vz: number
  }
  yawRate: number
  goalDistance: number
  headingError: number
  nearestObstacleM: number
  progress: number
  signal: 'stable' | 'adaptive' | 'preview'
  windowState: {
    ue4: WindowSurfaceState
    pyqt: WindowSurfaceState
  }
  autoFlowNote?: string
}

export interface TelemetryMetric {
  id: string
  label: string
  unit: string
  value: number
  change: string
  trend: number[]
  accent: UiAccent
}

export interface LightMetricSummary {
  label: string
  value: string
  helper: string
  trend: number[]
}

export interface MissionEvent {
  id: string
  title: string
  detail: string
  timestamp: string
  severity: EventSeverity
  status: EventStatus
}

export interface ControlAction {
  id: string
  label: string
  hint: string
  state: 'primary' | 'secondary' | 'muted' | 'disabled'
}

export interface ModeCardStat {
  label: string
  value: string
}

export interface ModeCard {
  id: StrategyId
  label: string
  eyebrow: string
  description: string
  badge: string
  accent: UiAccent
  availability: AvailabilityState
  note: string
  stats: ModeCardStat[]
}

export interface BridgeNodeStatus {
  label: string
  value: string
  detail: string
  status: 'mock' | 'reserved' | 'connected'
}

export interface BridgeStatus {
  deployTarget: DeployMode
  nodes: BridgeNodeStatus[]
}

export interface MissionReportMetric {
  label: string
  value: string
  note: string
  trend: number[]
}

export interface FactItem {
  label: string
  value: string
}

export interface MissionQueueProgress {
  totalTasks: number
  completedTasks: number
  failedTasks: number
  currentTaskIndex: number
  currentTaskTitle: string
}

export interface MissionTaskResult {
  taskId: string
  title: string
  status: Extract<MissionTaskStatus, 'completed' | 'failed'>
  runId: string
  durationSec: number
  pathLengthM: number
  minObstacleDistanceM: number
  replans: number
  endReason: string
  summary: string
}

export interface MissionReport {
  missionId: string
  strategy: StrategyId
  scene: SceneId
  success: boolean
  durationSec: number
  completedTargets: number
  failedTargets: number
  highlights: string[]
  metrics: MissionReportMetric[]
  factSummary: FactItem[]
  llmSummary: string
  nextStep: string
  queueProgress?: MissionQueueProgress
  taskResults?: MissionTaskResult[]
  aiSummary?: {
    heroSummary: string
    executiveSummary: string
    llmSummary: string
    recommendation: string
    highlights: string[]
  }
}

export interface RouteGeometry {
  planned: GeoPoint[]
  actual: GeoPoint[]
  live: GeoPoint
  start: GeoPoint
  goal: GeoPoint
  simpleObstacles?: GeoPoint[]
  altitudeBand: number
}

export interface PoiCapabilities {
  canLaunchAstar: boolean
  canLandAstar: boolean
  canLaunchRl: boolean
  canLandRl: boolean
}

export interface PoiCatalogEntry {
  id: string
  displayName: string
  scenarioName: string
  aliases: string[]
  featureType: string
  coordXyM: [number, number]
  preferredStrategy: string
  supportedStrategies: string[]
  altitudeProfiles: {
    astar: number
    rl: number
  }
  surfaceRole: string
  allowedMissionTypes: string[]
  capabilities: PoiCapabilities
  status: string
}

export interface PendingPoiReview {
  id: string
  featureType: string
  coordXyM: [number, number]
  status: string
  notes: string
}

export interface PoiCatalog {
  schemaName: string
  schemaVersion: string
  sceneId: string
  sourceAnnotationFile: string
  catalogStatus: string
  defaultAltitudeProfiles: {
    astar: number
    rl: number
  }
  formalPois: PoiCatalogEntry[]
  pendingReview: PendingPoiReview[]
}

export interface MissionScenario {
  id: StrategyId
  label: string
  scene: SceneId
  shortSummary: string
  systemNote: string
  modeCard: ModeCard
  taskInput: TaskInput
  assistantState: AssistantState
  assistantMessages: AssistantMessage[]
  parsedMission: ParsedMission
  runtime: MissionRuntime
  telemetry: TelemetryMetric[]
  historyMetrics: LightMetricSummary[]
  route: RouteGeometry
  events: MissionEvent[]
  controls: ControlAction[]
  bridgeStatus: BridgeStatus[]
  report: MissionReport
}

export interface MissionDeckSnapshot {
  generatedAt: string
  poiCatalog: PoiCatalog
  scenarios: Record<StrategyId, MissionScenario>
  integrations: IntegrationReservations
}
