import type { PathCheck, ResearchMission, RuntimeEvent } from '@/types/runView'

/** Same-configuration diagnostics: current run, or an explicitly identified pre-start prefix. */
export function latestPathCheck(mission: ResearchMission, events: RuntimeEvent[]): PathCheck | undefined {
  const profile = mission.contract.runConfiguration
  if (!profile?.regionId || !profile.regionDigest) return undefined
  const draftPrefix = events.some(e => e.eventType === 'mission_created') && !events.some(e => e.eventType === 'mission_started')
  const payload = events.findLast(event => {
    const p = event.payload
    return event.eventType === 'path_check_completed' && p.missionId === mission.id &&
      (p.runId === mission.runId || (p.runId === null && draftPrefix)) &&
      p.runConfigDigest === mission.contract.runConfigDigest && p.regionDigest === profile?.regionDigest &&
      p.regionId === profile?.regionId && typeof p.pathCheckId === 'string' &&
      ['clear', 'unknown', 'blocked'].includes(String(p.geometryState)) &&
      p.controlApplied === false && p.executionEligible === false &&
      ['hypothetical', 'recorded_body'].includes(String(p.startSource)) &&
      Array.isArray(p.segments) && p.segments.length > 0 && p.segments.every((s, i) => s && s.index === i &&
        ['clear', 'unknown', 'blocked'].includes(s.state) && typeof s.lengthMeters === 'number' && Number.isFinite(s.lengthMeters) && s.lengthMeters >= 0 &&
        Array.isArray(s.reasons) && s.reasons.every((r: unknown) => typeof r === 'string')) &&
      Array.isArray(p.blockingReasons) && p.blockingReasons.every(r => typeof r === 'string') &&
      p.marginsMeters && typeof p.marginsMeters === 'object' && ['x', 'y', 'z'].every(k => {
        const value = (p.marginsMeters as Record<string, unknown>)[k]
        return typeof value === 'number' && Number.isFinite(value) && value >= 0
      })
  })?.payload
  return payload as unknown as PathCheck | undefined
}

export function parsePathLines(text: string, source: 'hypothetical' | 'recorded_body') {
  const lines = text.trim().split(/\r?\n/).filter(line => line.trim())
  const min = source === 'hypothetical' ? 2 : 1
  const max = source === 'hypothetical' ? 64 : 63
  if (lines.length < min || lines.length > max) throw new Error(`请输入 ${min}–${max} 行路径点。`)
  return lines.map((line, index) => {
    const numbers = line.trim().split(/[，,\s]+/).map(Number)
    if (numbers.length !== 3 || numbers.some(n => !Number.isFinite(n) || Math.abs(n) > 1_000_000)) throw new Error(`第 ${index + 1} 行需要三个有限的 NED 米坐标。`)
    return { x: numbers[0], y: numbers[1], z: numbers[2] }
  })
}
