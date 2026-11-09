/** A file-backed navigation record. This adapter never infers visual inspection success. */
export interface LegacyRecord {
  id: string
  title: string
  runId: string
  recordedAt: string | null
  source: 'legacy_verified'
  sourcePath: string
  sha256: string
  navigationSuccess: boolean | null
  inspectionComplete: 'unknown'
  missionSuccess: 'unknown'
  durationSeconds: number | null
  plannedLengthM: number | null
  actualPath: Array<{ x: number; y: number; z: number }> | null
  limitations: string[]
}
