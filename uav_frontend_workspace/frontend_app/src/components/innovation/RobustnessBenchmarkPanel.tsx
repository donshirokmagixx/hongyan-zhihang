import { robustnessBenchmark } from '@/mocks/innovation'

function formatRate(value: number) {
  return `${Math.round(value * 100)}%`
}

export function RobustnessBenchmarkPanel() {
  return (
    <section className="surface-card innovation-report-panel innovation-benchmark-panel">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">鲁棒性评测</p>
          <h2>退化环境 Benchmark</h2>
        </div>
        <span className="panel-meta">科研评测入口</span>
      </div>

      <div className="innovation-benchmark-table">
        <div className="innovation-benchmark-table__row innovation-benchmark-table__row--head">
          <span>环境</span>
          <span>算法</span>
          <span>成功率</span>
          <span>碰撞率</span>
          <span>偏差</span>
          <span>安全降级</span>
        </div>

        {robustnessBenchmark.map((row) => (
          <div
            className="innovation-benchmark-table__row"
            key={`${row.environment}-${row.algorithm}`}
          >
            <span>{row.environment}</span>
            <span>{row.algorithm}</span>
            <strong>{formatRate(row.success_rate)}</strong>
            <span>{formatRate(row.crash_rate)}</span>
            <span>{row.path_deviation.toFixed(1)}m</span>
            <em>{row.safe_degradation_triggered ? '已触发' : '未触发'}</em>
          </div>
        ))}
      </div>
    </section>
  )
}
