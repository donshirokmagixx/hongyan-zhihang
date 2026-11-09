/** A finite motion-and-capture contract, independent of semantic inspection missions. */
export interface ObservationTaskContract {
  [key: string]: unknown
  template: 'checkpoint_rgbd_return_v1'
  profileReference: { profileId: string; artifactSha256: string; expectedExecutorInstance: string }
  landingPolicy: 'return_and_land' | 'no_landing'
  captureBudget: { maxFrames: number; maxArtifactBytes: number; maxRequestSeconds: number }
}

export interface ObservationTask {
  [key: string]: unknown
  id: string
  source: 'observation_task'
  state: string
  derivedState?: string
  runId: string | null
  contract: ObservationTaskContract
  blockingReasons: string[]
  createdAt?: string
  updatedAt?: string
}

export interface MotionTrial {
  [key: string]: unknown
  runId: string
  state: string
  reason?: string | null
  apiReleaseConfirmed?: boolean
  stopConfirmed?: boolean
  groundStopConfirmed?: boolean
  maxHeightMeters?: number
  commandsSent?: number
  lastTelemetry?: { landed?: boolean; apiControl?: boolean; speed?: number; [key: string]: unknown }
}

export interface MotionObservation {
  [key: string]: unknown
  observationId: string
  runId: string
  ownerKind: 'motion_trial'
  intrinsics: { width: number; height: number; [key: string]: unknown }
  sha256: string
  depthSha256: string
  sensorSkewNs?: number
  sourceMode?: string
  cameraExtrinsics?: { state?: string; reason?: string }
}

export interface MotionCaptureRecord {
  [key: string]: unknown
  runId: string
  state: string
  packet?: MotionObservation | null
  usage?: Record<string, number>
  workerStats?: { processStarts?: number; requests?: number; replies?: number; exitConfirmed?: boolean; [key: string]: unknown }
  usageRecovery?: { state: string; reasons?: string[]; workerExitConfirmed?: boolean; [key: string]: unknown }
}

export interface ObservationTaskEvent {
  [key: string]: unknown
  eventType?: string
  kind?: string
  recordedAt?: string
  taskId?: string
  runId?: string
}

export interface ObservationTaskReport {
  task: ObservationTask
  contract: ObservationTaskContract
  execution: { trial: MotionTrial; events: ObservationTaskEvent[]; [key: string]: unknown } | null
  observationCapture: MotionCaptureRecord | null
  result: { motion: string; capture: string; controlSession: string; semanticMission: 'unknown' }
  events: ObservationTaskEvent[]
}
