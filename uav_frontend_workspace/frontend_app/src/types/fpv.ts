export interface FpvConfig {
  templateId: 'slalom' | 'figure8'
  algorithm: 'naive' | 'timestamp_replay'
  durationS: number
  seed: number
  delayMs: number
  dropoutRate: number
  positionNoiseM: number
  accelNoiseMps2: number
  accelBiasMps2: number
  failureThresholdM: number
  blackout: boolean
}

export interface FpvMetrics {
  rmseM: number
  p95ErrorM: number
  maxErrorM: number
  failureDurationS: number | null
  failureRate: number | null
  recoveryTimeS: number | null
  meanComputeMs: number | null
  p95ComputeMs: number | null
  measurementCount: number | null
  droppedCount: number | null
  trajectoryLengthM: number
}

export interface FpvSample {
  t: number
  reference: [number, number, number]
  estimate: [number, number, number]
  errorM: number
  speedMps: number
  measurementAgeMs: number | null
  observed: boolean
  gapBefore?: boolean
}

export interface FpvFailureWindow { startS: number; endS: number; peakErrorM: number; label: string }
export interface FpvResult {
  sourceKind: string
  sourceLabel: string
  limitations: string[]
  metrics: FpvMetrics
  samples: FpvSample[]
  failureWindows: FpvFailureWindow[]
  observationDigest: string
  engineVersion: string
  association?: Record<string, unknown>
}
export interface FpvImportConfig { kind: 'trajectory_evaluation'; name: string; alignment: 'none' | 'se3'; maxDiffS: number; failureThresholdM: number }
export interface FpvImportRequest extends Omit<FpvImportConfig, 'kind'> { referenceText: string; estimateText: string }
export type FpvRunState = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
export interface FpvRun {
  id: string
  state: FpvRunState
  createdAt: string
  updatedAt: string
  config: FpvConfig | FpvImportConfig
  progress: number
  error: string | null
  sourceKind: string
  metrics?: FpvMetrics
  result?: FpvResult
}
export interface FpvCatalog {
  templates: { id: string; name: string; description: string; sourceKind: string }[]
  algorithms: { id: string; name: string; description: string }[]
}
export interface FpvDataset {
  id: string
  name: string
  sourceKind: 'public_reference_only'
  sampleCount: number
  durationS: number
  trajectoryLengthM: number
  license: string
  notes: string[]
}
export interface FpvDatasetDetail { record: FpvDataset; points: { t: number; position: [number, number, number] }[] }
