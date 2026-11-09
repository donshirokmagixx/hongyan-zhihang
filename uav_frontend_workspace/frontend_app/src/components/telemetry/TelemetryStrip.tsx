import { Sparkline } from '@/components/telemetry/Sparkline'
import type { LightMetricSummary, TelemetryMetric } from '@/types/mission'

interface PresentationSummaryItem {
  label: string
  value: string
  helper: string
}

interface TelemetryStripProps {
  telemetry: TelemetryMetric[]
  historyMetrics: LightMetricSummary[]
  presentationMode?: boolean
  presentationSummary?: PresentationSummaryItem[]
}

export function TelemetryStrip({
  telemetry,
  historyMetrics,
  presentationMode = false,
  presentationSummary = [],
}: TelemetryStripProps) {
  if (presentationMode) {
    return (
      <section className="surface-card telemetry-strip telemetry-strip--presentation">
        <div className="panel-headline">
          <div>
            <p className="panel-eyebrow">结果摘要</p>
            <h2>关键结果</h2>
          </div>
          <span className="panel-meta">本轮执行</span>
        </div>

        <div className="telemetry-strip__grid telemetry-strip__grid--compact">
          {presentationSummary.slice(0, 2).map((item) => (
            <article key={item.label} className="telemetry-card telemetry-card--presentation">
              <span>{item.label}</span>
              <strong>{item.value}</strong>
              <em>{item.helper}</em>
            </article>
          ))}
        </div>
      </section>
    )
  }

  return (
    <section className="surface-card telemetry-strip">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">轻量遥测</p>
          <h2>实时仪表</h2>
        </div>
        <span className="panel-meta">不替代细节界面</span>
      </div>

      <div className="telemetry-strip__grid">
        {telemetry.map((item) => (
          <article key={item.id} className={`telemetry-card telemetry-card--${item.accent}`}>
            <span>{item.label}</span>
            <strong>
              {item.value}
              <small>{item.unit}</small>
            </strong>
            <em>{item.change}</em>
            <Sparkline values={item.trend} />
          </article>
        ))}
      </div>

      <div className="telemetry-strip__history">
        {historyMetrics.map((item) => (
          <article key={item.label} className="history-card">
            <div>
              <span>{item.label}</span>
              <strong>{item.value}</strong>
            </div>
            <small>{item.helper}</small>
            <Sparkline values={item.trend} />
          </article>
        ))}
      </div>
    </section>
  )
}
