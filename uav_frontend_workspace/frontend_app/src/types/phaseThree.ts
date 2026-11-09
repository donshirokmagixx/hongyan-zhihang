import type {
  AssistantMessage,
  MissionScenario,
  RuntimePhase,
  TaskLifecycle,
} from '@/types/mission'

export type PhaseThreeParseStatus = 'idle' | 'parsing' | 'ready'
export type PhaseThreeVoiceStatus = 'idle' | 'listening' | 'transcribing' | 'ready'
export type PhaseThreeStreamStatus =
  | 'idle'
  | 'connecting'
  | 'streaming'
  | 'paused'
  | 'completed'

export interface PhaseThreeRuntimeState {
  parseStatus: PhaseThreeParseStatus
  voiceStatus: PhaseThreeVoiceStatus
  streamStatus: PhaseThreeStreamStatus
  sourceMode: 'local_emulator' | 'fallback_local' | 'remote_api' | 'reserved'
  lastUpdatedAt: string | null
  lastNote: string
}

export interface PhaseThreeParseResult {
  scenario: MissionScenario
  note: string
}

export interface PhaseThreeVoiceResult {
  scenario: MissionScenario
  note: string
}

export interface PhaseThreeExecutionFrame {
  delayMs: number
  executionPhase: RuntimePhase
  taskStatus: TaskLifecycle
  progress: number
  goalDistance: number
  note: string
  message: AssistantMessage
}
