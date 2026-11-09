import type { SurveyRecord } from '@/components/runtime/GeometrySurveyPanel'
import type { ResearchMission, RuntimeEvent } from '@/types/runView'

/** Reading a report never starts depth processing or fetches evidence from a future event. */
export function latestSurvey(mission: ResearchMission, events: RuntimeEvent[]): SurveyRecord | undefined {
  const regionDigest = mission.contract.runConfiguration?.regionDigest
  if (!regionDigest || !mission.runId) return undefined
  const event = events.findLast(event => {
    const p = event.payload
    if (!['geometry_survey_ready', 'geometry_survey_reviewed', 'geometry_survey_failed', 'geometry_survey_interrupted'].includes(event.eventType) ||
      p.missionId !== mission.id || p.runId !== mission.runId || p.runConfigDigest !== mission.contract.runConfigDigest || p.regionDigest !== regionDigest ||
      typeof p.id !== 'string' || !/^survey-[a-f0-9]{32}$/.test(p.id) || p.controlApplied !== false || p.executionEligible !== false ||
      !['ready', 'failed', 'interrupted'].includes(String(p.state)) || !Array.isArray(p.reviews) ||
      !p.reviews.every(r => r && typeof r.reviewer === 'string' && typeof r.comment === 'string' && ['needs_more_evidence', 'reject'].includes(r.verdict))) return false
    const usage = p.usage as Record<string, unknown> | undefined
    if (!usage || !['buildRequests', 'sourceObservationsRequested', 'artifactBytes'].every(k => typeof usage[k] === 'number' && Number.isFinite(usage[k]) && Number(usage[k]) >= 0)) return false
    if (p.state !== 'ready') return true
    const summary = p.summary as Record<string, unknown> | undefined
    return summary && ['observationCount', 'uniqueViewCount', 'cameraBaselineMeters', 'candidateCount', 'supportedCount', 'unknownCount', 'blockedCount'].every(k => typeof summary[k] === 'number' && Number.isFinite(summary[k])) &&
      Array.isArray(summary.gates) && summary.gates.every(g => g && ['id', 'label', 'state', 'reason'].every(k => typeof g[k] === 'string')) &&
      Array.isArray(summary.recommendations) && summary.recommendations.every(r => r && typeof r.candidateId === 'string' && typeof r.reason === 'string' && Number.isFinite(r.yawDegrees) && Number.isFinite(r.pitchDegrees)) &&
      typeof p.artifactSha256 === 'string'
  })
  return event?.payload as unknown as SurveyRecord | undefined
}
