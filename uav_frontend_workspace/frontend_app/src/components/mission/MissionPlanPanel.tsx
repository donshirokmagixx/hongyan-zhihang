import type { MissionScenario } from '@/types/mission'
import { formatTaskStatus } from '@/utils/uiText'

interface MissionPlanPanelProps {
  scenario: MissionScenario
  presentationMode?: boolean
}

export function MissionPlanPanel({
  scenario,
  presentationMode = false,
}: MissionPlanPanelProps) {
  const visibleTasks = presentationMode
    ? scenario.parsedMission.tasks.slice(0, 3)
    : scenario.parsedMission.tasks

  return (
    <section className={`surface-card ${presentationMode ? 'mission-plan-panel--presentation' : ''}`}>
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">{presentationMode ? '解析结果' : '优先级规划'}</p>
          <h2>{presentationMode ? '优先级排序摘要' : '任务序列'}</h2>
        </div>
        <span className="panel-meta">
          {presentationMode ? '当前执行顺序' : `${scenario.parsedMission.tasks.length} 个任务`}
        </span>
      </div>

      <p className="support-copy">
        {presentationMode
          ? '当前任务已整理为清晰的执行序列，便于快速理解先后关系与当前重点。'
          : scenario.parsedMission.reasoningSummary}
      </p>

      <div className="plan-list">
        {visibleTasks.map((task) => (
          <article key={task.id} className={`plan-card plan-card--${task.status}`}>
            <div className="plan-card__priority">{task.priority}</div>
            <div className="plan-card__content">
              <div className="plan-card__topline">
                <strong>{task.title}</strong>
                <span>{formatTaskStatus(task.status)}</span>
              </div>
              <p>{task.reason}</p>
              {!presentationMode && <small>{task.coord.join(', ')}</small>}
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}
