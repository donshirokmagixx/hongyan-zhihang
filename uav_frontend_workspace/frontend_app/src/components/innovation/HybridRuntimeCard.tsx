import { hybridRuntimeStatus } from '@/mocks/innovation'
import type { MissionScenario } from '@/types/mission'

interface HybridRuntimeCardProps {
  scenario: MissionScenario
}

const modeLabelMap = {
  Normal: '常规任务',
  'Obstacle-Rich': '障碍密集',
  Terminal: '终端接近',
  Unsafe: '安全复核',
  Report: '复盘沉淀',
} as const

const degradationLabelMap = {
  standby: '待命',
  monitoring: '监测中',
  triggered: '已触发',
} as const

export function HybridRuntimeCard({ scenario }: HybridRuntimeCardProps) {
  const status =
    hybridRuntimeStatus.find((item) => item.strategy_id === scenario.id) ?? hybridRuntimeStatus[0]

  return (
    <section className="surface-card innovation-hybrid-card">
      <div className="panel-headline">
        <div>
          <p className="panel-eyebrow">执行中枢</p>
          <h2>场景仲裁状态</h2>
        </div>
        <span className="panel-meta">{modeLabelMap[status.current_mode]}</span>
      </div>

      <div className="innovation-hybrid-card__body">
        <article>
          <span>切换依据</span>
          <strong>{status.switch_reason}</strong>
        </article>
        <article>
          <span>当前策略</span>
          <strong>{status.execution_strategy}</strong>
        </article>
      </div>

      <div className="innovation-hybrid-card__footer">
        <span>{status.next_capability}</span>
        <em>{degradationLabelMap[status.safety_degradation]}</em>
      </div>
    </section>
  )
}
