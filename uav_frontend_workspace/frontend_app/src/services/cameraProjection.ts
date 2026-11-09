import type { GroundCameraJob } from '@/components/runtime/GroundCameraCollection'
import type { ResearchMission, RuntimeEvent } from '@/types/runView'

const cameraStates = new Set(['reserved', 'queued', 'waiting', 'pointing', 'pointed', 'restore_pending', 'recovery_pending', 'restoring', 'completed', 'cancelled', 'quarantined'])

/** A camera record belongs to one immutable mission reservation, including pre-run events. */
export function cameraJobForMission(mission: Pick<ResearchMission, 'id' | 'runId' | 'cameraJobId'>, value: unknown): GroundCameraJob | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
  const job = value as Record<string, unknown>
  if (typeof mission.cameraJobId !== 'string' || job.id !== mission.cameraJobId ||
    !/^camera-[a-f0-9]{32}$/.test(mission.cameraJobId) || job.missionId !== mission.id ||
    (job.runId !== undefined && job.runId !== mission.runId) ||
    !cameraStates.has(String(job.state)) || job.flightControlApplied !== false || job.controlScope !== 'ground_camera_only' ||
    !Array.isArray(job.plan) || job.plan.length !== 3 ||
    !job.plan.every(view => view && typeof view.yawDegrees === 'number' && Number.isFinite(view.yawDegrees) && typeof view.pitchDegrees === 'number' && Number.isFinite(view.pitchDegrees)) ||
    (job.viewIndex !== undefined && (!Number.isInteger(job.viewIndex) || Number(job.viewIndex) < -1 || Number(job.viewIndex) >= job.plan.length)) ||
    (job.restoreVerified !== undefined && typeof job.restoreVerified !== 'boolean') ||
    (job.pointingVerified !== undefined && typeof job.pointingVerified !== 'boolean') ||
    (job.reason !== undefined && typeof job.reason !== 'string')) return undefined
  return job as unknown as GroundCameraJob
}

/** Reports use only records contained in the selected event prefix; no HTTP lookup. */
export function latestGroundCameraJob(mission: ResearchMission, events: RuntimeEvent[]): GroundCameraJob | undefined {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index]
    if (event.missionId !== mission.id || !event.eventType.startsWith('camera_')) continue
    const job = cameraJobForMission(mission, event.payload)
    if (job) return job
  }
  return undefined
}
