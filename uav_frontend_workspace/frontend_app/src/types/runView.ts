/** A selected record's identity. Presentation mode never changes its provenance. */
export type RunRef =
  | { source: 'runtime'; missionId: string; runId: string | null; view: 'live' | 'replay' }
  | { source: 'observation_task'; taskId: string; runId: string | null; view: 'live' | 'replay' }
  | { source: 'diagnostic'; diagnosticId: string; view: 'live' | 'replay' }
  | { source: 'legacy_verified'; legacyId: string; view: 'replay' }
  | { source: 'legacy_unverified'; scenarioId: string; view: 'replay' }
  | { source: 'design_example'; scenarioId: string; view: 'replay' }

export interface RuntimeEvent {
  seq: number
  missionId: string
  recordedAt: string
  eventType: string
  payload: Record<string, unknown>
}

export interface ObservationPacket {
  [key: string]: unknown
  observationId: string
  missionId: string
  runId: string
  intrinsics: { width: number; height: number; [key: string]: unknown }
  sensorSkewNs: number
  schemaVersion?: string
  taskVersion?: number
  planVersion?: number
  sceneVersion?: string
  mapVersion?: string
  sensorVersion?: string
  homeVersion?: string
  runConfigId?: string
  runConfigDigest?: string
  commandVersion?: number
  taskIndex?: number
  sensorTimestampNs?: string | number
  depthTimestampNs?: string | number
  clockSessionId?: string
  receivedMonotonicNs?: number
  imageRef?: string
  sha256?: string
  depthRef?: string
  depthSha256?: string
  pose?: { x: number; y: number; z: number }
  orientation?: { w: number; x: number; y: number; z: number }
  poseSource?: string
  bodyEstimateBefore?: BodyEstimate
  bodyEstimateAfter?: BodyEstimate
  cameraExtrinsics?: { state: string; reason?: string }
  frame?: string
  geometryInputCheck?: { eligible: boolean; reasons: string[]; [key: string]: unknown }
}

export interface BodyEstimate {
  available: boolean
  source: string
  frame?: string
  pose?: { x: number; y: number; z: number }
  sensorTimestampNs?: string
  receivedMonotonicNs: number
  timestampDeltaToRgbNs?: number
  synchronizedWithImage: boolean
  errorType?: string
}

export interface PerceptionPacket {
  [key: string]: unknown
  missionId: string
  runId: string
  observationId: string
  schemaVersion?: string
  taskVersion?: number
  planVersion?: number
  sceneVersion?: string
  mapVersion?: string
  sensorVersion?: string
  homeVersion?: string
  runConfigId?: string
  runConfigDigest?: string
  commandVersion?: number
  taskIndex?: number
  clockSessionId?: string
  sensorTimestampNs?: string | number
  backend: string
  elapsedMs: number
  sourceImageSize?: { width: number; height: number }
  encoderVersion?: string
  featureDimension?: number
  rankedTextCandidates?: Array<{ text: string; cosineSimilarity: number }>
  detections?: Array<{ label: string; score: number; box: number[] }>
  geometryInputCheck: { eligible: boolean; reasons: string[]; [key: string]: unknown }
  diagnosticWorldPointNed?: { x: number; y: number; z: number }
  sourceImageSha256?: string
  artifactRef?: string
  artifactSha256?: string
  controlEligible?: boolean
  visualGoalVerified?: string
  acceptedAsCompletionEvidence?: boolean
}

export interface ResearchMission {
  [key: string]: unknown
  id: string
  state: string
  mode: string
  runId: string | null
  observationCount: number
  usageSchemaVersion?: string
  usage?: Record<string, number>
  usageRecovery?: { state: 'pending' | 'reconciled' | 'blocked'; reasons: string[]; checkedAt?: string; observedArtifactBytes?: number; completeArtifacts?: number; artifactIssues?: string[]; evidenceAdopted?: boolean }
  captureSession?: { processStarts: number; requests?: number; queueCapacity?: number; queueOverflows?: number; exitConfirmed: boolean; [key: string]: unknown }
  runtimeVersion?: string
  cameraJobId?: string
  commandVersion?: number
  createdAt?: string
  updatedAt?: string
  capabilities?: Record<string, boolean>
  taskIndex?: number
  error?: string
  contract: {
    [key: string]: unknown
    originalText: string
    sourceMode: string
    semanticReviewRequired: boolean
    targets: Array<{ description: string; candidatePoiIds: string[]; [key: string]: unknown }>
    constraints: Array<{ kind: string; seconds?: number; [key: string]: unknown }>
    issues: string[]
    schemaVersion?: string
    missionId?: string
    taskVersion?: number
    planVersion?: number
    sceneVersion?: string
    mapVersion?: string
    sensorVersion?: string
    homeVersion?: string
    runConfigId?: string
    runConfigDigest?: string
    runConfiguration?: { id: string; label: string; regionId?: string; regionDigest?: string; regionSnapshot?: { label: string; review: { state: string }; observationCandidates: Array<{ id: string; state: string; position: { x: number; y: number; z: number } }> } }
    budget?: { maxObservations?: number; maxSeconds?: number; maxModelCalls?: number }
    verificationCriteria?: string[]
    retrieval?: Array<Record<string, unknown>>
    modelUsage?: unknown
  }
  result: Record<string, string>
  latestObservation?: ObservationPacket
  latestPerception?: PerceptionPacket
  latestDecision?: Record<string, unknown>
}

export interface RuntimeHealth {
  [key: string]: unknown
  service: string
  version?: string
  schemaVersion?: string
  instanceId?: string
  workspace?: string
  pid?: number
  activeMissionId: string | null
  activeCameraJobId?: string | null
  maintenance?: boolean
  captureRecoveryPending?: Array<{ missionId: string; state: string; reasons: string[] }>
  capabilities: { flight: boolean; [key: string]: boolean }
}

export interface PathCheck {
  pathCheckId: string
  missionId: string
  runId: string | null
  runConfigDigest: string
  regionId: string
  regionDigest: string
  geometryState: 'clear' | 'unknown' | 'blocked'
  startSource: 'hypothetical' | 'recorded_body'
  baseObservationId: string | null
  regionReview: string
  blockingReasons: string[]
  marginsMeters: { x: number; y: number; z: number }
  segments: Array<{ index: number; state: string; reasons: string[]; lengthMeters: number }>
  executionEligible: false
  controlApplied: false
}

export interface PerceptionHealth {
  [key: string]: unknown
  available: boolean
  models?: Record<string, { configured: boolean; loaded: boolean; [key: string]: unknown }>
}

export interface DiagnosticRecord {
  [key: string]: unknown
  id: string
  state: string
  reason?: string
  maxHeight?: number
  maxHorizontalDrift?: number
  createdAt?: string
  updatedAt?: string
  scope?: string
  missionSuccess?: string
  landingAllowed?: boolean
}

export interface ExecutionStatus {
  executor: {
    [key: string]: unknown
    available: boolean
    connected?: boolean
    quarantined?: boolean
    phase?: string
    heartbeatTtlSeconds?: number
    activeCameraJobId?: string | null
    cameraQuarantined?: boolean
    cameraJob?: import('@/components/runtime/GroundCameraCollection').GroundCameraJob | null
    telemetry?: { landed?: boolean; apiControl?: boolean; speed?: number; [key: string]: unknown }
  }
  activeDiagnosticId: string | null
  diagnostics: DiagnosticRecord[]
}

export interface DiagnosticReport {
  diagnostic: DiagnosticRecord
  events: Array<{ recordedAt?: string; kind?: string; diagnosticId?: string; [key: string]: unknown }>
  scope: string
}

export interface ProjectionIssue {
  code: string
  seq?: number
  observationId?: string
}

export interface MissionRunViewModel {
  mission: ResearchMission
  events: RuntimeEvent[]
  observations: ObservationPacket[]
  analyses: PerceptionPacket[]
  result: Record<string, string>
  costs: { observations: number | null; localPerceptionRequests: number | null }
  /** Runtime 0.4 records camera poses, which are not body telemetry. */
  actualRoute: never[]
  versions: Record<string, string>
  provenance: { source: 'runtime'; label: string }
  eventCursor: number
  projectionIssues: ProjectionIssue[]
}
