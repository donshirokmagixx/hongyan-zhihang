import { missionMemory } from '@/mocks/innovation'
import type { MissionScenario } from '@/types/mission'
import { formatStrategyLabel } from '@/utils/uiText'

interface MissionMemoryPanelProps {
  scenario: MissionScenario
}

function scoreMemoryMatch(recordPoiIds: string[], currentPoiIds: Set<string>) {
  return recordPoiIds.reduce((score, poiId) => score + (currentPoiIds.has(poiId) ? 1 : 0), 0)
}

export function MissionMemoryPanel({ scenario }: MissionMemoryPanelProps) {
  const currentPoiIds = new Set(
    scenario.parsedMission.tasks
      .map((task) => task.poiId)
      .filter((poiId): poiId is string => Boolean(poiId)),
  )
  const memories = [...missionMemory]
    .sort(
      (left, right) =>
        scoreMemoryMatch(right.poi_sequence, currentPoiIds) -
        scoreMemoryMatch(left.poi_sequence, currentPoiIds),
    )
    .slice(0, 3)

  return (
    <section className="surface-card innovation-report-panel innovation-memory-panel">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">任务记忆</p>
          <h2>相似任务经验</h2>
        </div>
        <span className="panel-meta">{memories.length} 条经验</span>
      </div>

      <div className="innovation-memory-list">
        {memories.map((memory) => (
          <article key={memory.mission_id}>
            <div>
              <span>{memory.success ? '成功经验' : '风险样本'}</span>
              <strong>{memory.user_task}</strong>
            </div>
            <p>{memory.report_summary}</p>
            <div className="innovation-memory-list__meta">
              <span>
                {memory.planner === 'residual_hybrid'
                  ? 'Residual Hybrid'
                  : formatStrategyLabel(memory.planner)}
              </span>
              <span>{memory.path_length.toFixed(1)}m</span>
              <span>增强介入 {memory.rl_intervention_count} 次</span>
            </div>
            <div className="innovation-tags">
              {memory.risk_events.map((event) => (
                <span key={`${memory.mission_id}-${event}`}>{event}</span>
              ))}
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}
