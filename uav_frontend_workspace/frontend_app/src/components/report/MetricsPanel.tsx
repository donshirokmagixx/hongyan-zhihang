import type { MissionScenario } from '@/types/mission'
import { buildJudgeReportViewModel } from '@/utils/reportPresentation'

interface MetricsPanelProps {
  scenario: MissionScenario
}

export function MetricsPanel({ scenario }: MetricsPanelProps) {
  const presentation = buildJudgeReportViewModel(scenario)

  return (
    <section className="surface-card">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">关键结果</p>
          <h2>任务关键指标</h2>
        </div>
        <span className="panel-meta">系统汇报</span>
      </div>

      <div className="metrics-grid">
        {presentation.metrics.map((metric) => (
          <article key={metric.label} className="metric-card metric-card--result">
            <span className="metric-card__label">{metric.label}</span>
            <strong className="metric-card__value">{metric.value}</strong>
            <small className="metric-card__note">{metric.note}</small>
          </article>
        ))}
      </div>
    </section>
  )
}
