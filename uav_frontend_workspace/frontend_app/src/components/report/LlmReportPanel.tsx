import { BrainCircuit, Sparkles } from 'lucide-react'
import type { MissionScenario } from '@/types/mission'
import { buildJudgeReportViewModel } from '@/utils/reportPresentation'

interface LlmReportPanelProps {
  scenario: MissionScenario
}

export function LlmReportPanel({ scenario }: LlmReportPanelProps) {
  const presentation = buildJudgeReportViewModel(scenario)

  return (
    <section className="surface-card llm-report-panel">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">智能任务助手</p>
          <h2>AI 执行总结</h2>
        </div>
        <span className="panel-meta">AI 总结</span>
      </div>

      <div className="llm-report">
        <div className="llm-report__hero">
          <div className="llm-report__hero-badge">
            <BrainCircuit size={18} />
            <span>AI 任务结论</span>
          </div>
          <strong>{presentation.insight.narrative}</strong>
          <p>
            当前总结由智能任务助手根据任务结果、路径表现和执行状态整理，可作为本次任务汇报的结论摘要。
          </p>
        </div>

        <div className="llm-report__facts">
          {presentation.insight.facts.map((fact) => (
            <div
              key={fact.label}
              className={`llm-report__fact ${fact.label === '当前任务' ? 'llm-report__fact--wide' : ''}`}
            >
              <span>{fact.label}</span>
              <strong>{fact.value}</strong>
            </div>
          ))}
        </div>

        <div className="llm-report__highlights">
          <div className="llm-report__section-head">
            <Sparkles size={15} />
            <span>系统结论要点</span>
          </div>
          <ul>
            {presentation.summary.highlights.map((highlight) => (
              <li key={highlight}>{highlight}</li>
            ))}
          </ul>
        </div>

        <div className="llm-report__recommendation">
          <div className="llm-report__section-head">
            <Sparkles size={15} />
            <span>后续任务建议</span>
          </div>
          <p>{presentation.insight.recommendation}</p>
        </div>
      </div>
    </section>
  )
}
