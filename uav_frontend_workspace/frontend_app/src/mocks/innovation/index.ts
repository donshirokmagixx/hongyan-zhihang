import hybridRuntimeStatusJson from './hybrid_runtime_status.json'
import languagePoiMapJson from './language_poi_map.json'
import missionMemoryJson from './mission_memory.json'
import robustnessBenchmarkJson from './robustness_benchmark.json'
import securityOverlayTestsJson from './security_overlay_tests.json'
import type {
  HybridRuntimeStatus,
  LanguagePoiMapRecord,
  MissionMemoryRecord,
  RobustnessBenchmarkRow,
  SecurityOverlayTest,
} from '@/types/innovation'

export const missionMemory = missionMemoryJson as MissionMemoryRecord[]
export const languagePoiMap = languagePoiMapJson as LanguagePoiMapRecord[]
export const securityOverlayTests = securityOverlayTestsJson as SecurityOverlayTest[]
export const robustnessBenchmark = robustnessBenchmarkJson as RobustnessBenchmarkRow[]
export const hybridRuntimeStatus = hybridRuntimeStatusJson as HybridRuntimeStatus[]
