import { createContext } from 'react'
import type { LegacyRecord } from '@/types/legacyRecord'
import type { DiagnosticReport, ExecutionStatus, MissionRunViewModel, PerceptionHealth, ResearchMission, RunRef, RuntimeHealth } from '@/types/runView'
import type { ObservationTask, ObservationTaskReport } from '@/types/observationTask'

export interface RunSelection {
  ref: RunRef | null
  search: string
  missions: ResearchMission[]
  observationTasks: ObservationTask[]
  observationTaskReport: ObservationTaskReport | null
  legacyRecords: LegacyRecord[]
  health: RuntimeHealth | null
  perception: PerceptionHealth | null
  execution: ExecutionStatus | null
  connected: boolean
  connectionError: string
  selectionError: string
  model: MissionRunViewModel | null
  diagnostic: DiagnosticReport | null
  lastConfirmedAt: string | null
  selectedConfirmedAt: string | null
  select: (ref: RunRef | null) => void
  refresh: () => void
}
export const RunSelectionContext = createContext<RunSelection | null>(null)
