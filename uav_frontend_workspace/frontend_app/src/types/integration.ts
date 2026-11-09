import type { StrategyId } from '@/types/mission'

export interface LocalDemoAdapterReservation {
  id: string
  title: string
  strategy: StrategyId
  sourceKind: 'file_snapshot' | 'state_machine' | 'evaluation_summary'
  sourcePath: string
  status: 'reserved' | 'connected'
  boundary: string
}

export interface AgentBridgeReservation {
  id: string
  title: string
  endpoint: string
  method: 'GET' | 'POST' | 'WS'
  status: 'reserved' | 'connected'
  purpose: string
}

export interface IntegrationReservations {
  phaseTwoAdapters: LocalDemoAdapterReservation[]
  phaseThreeBridges: AgentBridgeReservation[]
}
