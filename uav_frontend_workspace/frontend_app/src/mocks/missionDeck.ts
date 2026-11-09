import { phaseThreeBridges } from '@/services/agentBridge'
import {
  applyPhaseTwoLocalDemoData,
  phaseTwoAdapters,
} from '@/services/localDemoBridge'
import { astarScenario } from '@/mocks/astarScenario'
import { catalog } from '@/mocks/sharedMissionData'
import { hybridScenario } from '@/mocks/hybridScenario'
import { rlScenario } from '@/mocks/rlScenario'
import { simpleAvoidScenario } from '@/mocks/simpleAvoidScenario'
import type { MissionDeckSnapshot, MissionScenario, StrategyId } from '@/types/mission'

export function buildMissionDeck(): MissionDeckSnapshot {
  return applyPhaseTwoLocalDemoData({
    generatedAt: '2026-03-25T21:30:00+08:00',
    poiCatalog: catalog,
    scenarios: {
      astar: astarScenario,
      rl: rlScenario,
      simpleavoid: simpleAvoidScenario,
      hybrid: hybridScenario,
    } satisfies Record<StrategyId, MissionScenario>,
    integrations: {
      phaseTwoAdapters,
      phaseThreeBridges,
    },
  })
}
