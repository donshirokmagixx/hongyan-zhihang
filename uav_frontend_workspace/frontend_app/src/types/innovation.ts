import type { StrategyId } from '@/types/mission'

export type InnovationStatus = 'ready' | 'observing' | 'reserved' | 'warning'

export interface MissionMemoryRecord {
  mission_id: string
  user_task: string
  poi_sequence: string[]
  planner: StrategyId | 'residual_hybrid'
  risk_events: string[]
  rl_intervention_count: number
  path_length: number
  success: boolean
  report_summary: string
}

export interface LanguagePoiMapRecord {
  poi_id: string
  display_name: string
  coord: [number, number, number]
  semantic_tags: string[]
  risk_tags: string[]
  historical_missions: number
  recommended_strategy: StrategyId | 'residual_hybrid'
}

export interface SecurityOverlayTest {
  id: string
  name: string
  injection_method: string
  expected_response: string
  status: InnovationStatus
  metric: string
}

export interface RobustnessBenchmarkRow {
  environment: string
  algorithm: 'A*' | 'RL' | 'Hybrid' | 'Residual Hybrid'
  success_rate: number
  crash_rate: number
  path_deviation: number
  intervention_count: number
  safe_degradation_triggered: boolean
}

export interface HybridRuntimeStatus {
  strategy_id: StrategyId
  current_mode: 'Normal' | 'Obstacle-Rich' | 'Terminal' | 'Unsafe' | 'Report'
  switch_reason: string
  execution_strategy: string
  next_capability: string
  safety_degradation: 'standby' | 'monitoring' | 'triggered'
}
