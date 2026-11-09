import type { MissionScenario } from '@/types/mission'
import { buildJudgeReportViewModel } from '@/utils/reportPresentation'

interface MissionSummaryCardProps {
  scenario: MissionScenario
}

export function MissionSummaryCard({
  scenario,
}: MissionSummaryCardProps) {
  const presentation = buildJudgeReportViewModel(scenario)

  return (
    <section className="surface-card">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">执行摘要</p>
          <h2>任务执行摘要</h2>
        </div>
        <span className="panel-meta">{presentation.summary.statusLabel}</span>
      </div>

      <div className="report-summary">
        <div className="report-summary__hero">
          <strong>{presentation.summary.title}</strong>
          <span>{presentation.summary.summary}</span>
        </div>
        <div className="report-summary__facts">
          {presentation.summary.facts.map((fact) => (
            <div key={fact.label}>
              <span>{fact.label}</span>
              <strong>{fact.value}</strong>
            </div>
          ))}
        </div>
        <ul className="report-summary__highlights">
          {presentation.summary.highlights.map((highlight) => (
            <li key={highlight}>{highlight}</li>
          ))}
        </ul>
        {presentation.summary.taskResults.length > 0 && (
          <div className="report-summary__tasks">
            {presentation.summary.taskResults.map((taskResult) => (
              <article key={taskResult.id} className="report-summary__task">
                <div className="report-summary__task-head">
                  <span>{taskResult.orderLabel}</span>
                  <strong>{taskResult.title}</strong>
                </div>
                <p>{taskResult.summary}</p>
                <small>{taskResult.statusLabel}</small>
              </article>
            ))}
          </div>
        )}
      </div>
    </section>
  )
}
