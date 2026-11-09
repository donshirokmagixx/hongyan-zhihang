import { securityOverlayTests } from '@/mocks/innovation'
import type { InnovationStatus } from '@/types/innovation'

const statusLabelMap: Record<InnovationStatus, string> = {
  observing: '观测中',
  ready: '已配置',
  reserved: '待接入',
  warning: '需关注',
}

export function SecurityOverlayPanel() {
  return (
    <section className="surface-card innovation-report-panel innovation-security-panel">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">安全评测</p>
          <h2>Security Overlay</h2>
        </div>
        <span className="panel-meta">轻量测试集</span>
      </div>

      <div className="innovation-security-table">
        {securityOverlayTests.map((test) => (
          <article key={test.id}>
            <div>
              <strong>{test.name}</strong>
              <em>{statusLabelMap[test.status]}</em>
            </div>
            <p>{test.injection_method}</p>
            <span>{test.expected_response}</span>
            <small>{test.metric}</small>
          </article>
        ))}
      </div>
    </section>
  )
}
