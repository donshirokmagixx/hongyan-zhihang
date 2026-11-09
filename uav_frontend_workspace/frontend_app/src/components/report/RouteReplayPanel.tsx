import { MissionKeyframeCard } from '@/components/camera/MissionKeyframeCard'
import type { PoiCatalog, MissionScenario } from '@/types/mission'
import { MissionMapPanel } from '@/components/map/MissionMapPanel'
import { useMissionStore } from '@/stores/missionStore'

interface RouteReplayPanelProps {
  scenario: MissionScenario
  catalog: PoiCatalog
}

export function RouteReplayPanel({ scenario, catalog }: RouteReplayPanelProps) {
  const keyframe = useMissionStore((state) => state.reportKeyframes[scenario.id] ?? null)
  const currentTaskTitle =
    scenario.report.queueProgress?.currentTaskTitle ??
    scenario.parsedMission.tasks.find((task) => task.status === 'active')?.title ??
    scenario.parsedMission.tasks[0]?.title ??
    scenario.parsedMission.intent

  return (
    <div className="route-replay-panel">
      <MissionMapPanel
        catalog={catalog}
        presentation="report"
        presentationMode
        scenario={scenario}
      />
      <MissionKeyframeCard
        currentTaskTitle={currentTaskTitle}
        frame={keyframe}
        strategyLabel={scenario.label}
      />
    </div>
  )
}
