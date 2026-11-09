import type { StrategyId } from '@/types/mission'

export type DemoCameraStreamState = 'idle' | 'connecting' | 'waiting' | 'live' | 'error'

export interface DemoCameraFrame {
  strategy: StrategyId
  state: DemoCameraStreamState
  cameraId: string
  mimeType: string
  imageBase64: string | null
  width: number | null
  height: number | null
  timestamp: string
  note: string
}

