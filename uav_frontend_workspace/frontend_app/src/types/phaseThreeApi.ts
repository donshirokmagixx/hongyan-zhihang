import type { FactItem, MissionReportMetric, SceneId, StrategyId } from '@/types/mission'

export interface TaskParseApiRequest {
  text: string
  sceneId: SceneId
  currentStrategyId: StrategyId
  currentIntent?: string
  maxTasks?: number
}

export interface ParsedTaskSelection {
  title: string
  priority: number
  poiId: string
  reason: string
}

export interface TaskParseApiResponse {
  intent: string
  recommendedStrategy: StrategyId
  clarificationNeeded: boolean
  reasoningSummary: string
  startPoiId?: string
  tasks: ParsedTaskSelection[]
}

export interface ReportSummaryApiRequest {
  scenarioId: StrategyId
  strategyLabel: string
  presentationRole: string
  executionNarrative: string
  sceneId: SceneId
  missionIntent: string
  currentTaskTitle: string
  statusLabel: string
  durationSec: number
  completedTargets: number
  failedTargets: number
  metrics: MissionReportMetric[]
  facts: FactItem[]
  highlights: string[]
  events: Array<{
    title: string
    detail: string
  }>
}

export interface ReportSummaryApiResponse {
  heroSummary: string
  executiveSummary: string
  llmSummary: string
  recommendation: string
  highlights: string[]
}

export interface VoiceTranscribeApiRequest {
  audioBase64: string
  mimeType: string
  languageHint?: string
}

export interface NormalizedVoiceTranscription {
  text: string
  language: string
}

export interface VoiceSpeakApiRequest {
  text: string
  voice?: string
  format?: string
}

export interface VoiceSpeakApiResponse {
  audioBase64: string
  mimeType: string
}
